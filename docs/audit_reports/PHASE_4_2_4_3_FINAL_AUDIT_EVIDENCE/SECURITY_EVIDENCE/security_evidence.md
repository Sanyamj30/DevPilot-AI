# Phase 4.2.4.3 — Source-Level Security Evidence (Items A–G)

**Collected:** 2026-11-18 (STRICT READ-ONLY — zero modifications made to any project source file)  
**Verification method:** Direct line-by-line inspection of current workspace files in `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`.  
**Note:** No verdict ("APPROVED" / "SECURE") is issued here; each control reports exact file paths, line ranges, functions, actual behavior, and known limitations for independent external review.

---

## A. Approval Security

### A.1 Central Approval Validation Implementation
- **File:** `backend/services/agent_service.py`
- **Line range:** `L187–310`
- **Function:** `AutonomousAgentService.validate_approval()`
- **What the code actually does:** Centralizes approval verification across sandbox execution (`execute_sandbox_and_test`, `execute_repair_sandbox_and_test`, multi-file sandbox), real-repository application (`apply_to_real_codebase`, multi-file apply), and independent completion verification (`is_task_completed_verified`). Inspects `task_record["approvals"][-1]` and validates in order: dict structure (`L223`), explicit boolean `revoked is False` (`L227–233`), not `superseded`/`invalidated` (`L236–237`), `status == "APPROVED"` (`L240–244`), non-empty `approval_id` (`L247–249`), non-empty `user`/`authorized_by` and synthetic rejection (`L252–261`), `task_id` match (`L264–268`), `repo_id` match (`L271–275`), positive numeric non-bool `timestamp` (`L278–280`), normalized `target_files` set equality (`L282–296`), and cryptographic fingerprint equality (`patch_fingerprint` or `multi_patch_fingerprint`, `L298–308`).
- **Known limitation:** Relies on task record JSON on local disk; a privileged host attacker with direct write access to both the repository files and local task JSON files could forge an approval record (local SHA-256 without external PKI/HSM signing cannot defend against a root/host compromise).

### A.2 Revocation Behavior
- **File:** `backend/services/agent_service.py` (`L782–867`, `revoke_approval()`); `backend/app.py` (`L1819–1834`, `POST /api/agent/tasks/<task_id>/revoke-approval`)
- **What the code actually does:** Rejects empty `user` or `reason` (`L793–796`) and terminal states `COMPLETED`, `CANCELLED`, `REJECTED` (`L807–809`). Performs transactional copy-on-write on `copy.deepcopy(task_record)` (`L820`), sets `revoked = True`, `status = "REVOKED"`, `revoked_by`, `revocation_reason`, `revocation_timestamp` (`L822–826`), transitions active states (`APPROVED`, `SANDBOX_VALIDATED`, `REPOSITORY_PATCH_APPLIED`) back to `AWAITING_APPROVAL` via `state_manager.transition_state` (`L828–843`), or appends a chained `REVOKE_APPROVAL` audit event and persists atomically (`L845–865`). Any persistence error leaves the original record intact.
- **Known limitation:** Does not automatically revert already-written files on disk if invoked while in `REPOSITORY_PATCH_APPLIED` state (rollback must be triggered separately via `/rollback`), though it immediately blocks subsequent completion verification (`validate_approval` fails).

### A.3 Approval Status and Timestamp Checks
- **File:** `backend/services/agent_service.py`
- **Line range:** `L240–244`, `L278–280`, `L2052–2059`, `L2149–2155`
- **Functions:** `validate_approval()`, `is_task_completed_verified()`
- **What the code actually does:** Enforces exact string `status == "APPROVED"` and rejects missing, non-numeric, boolean, or `<= 0` timestamps (`type(appr_ts) not in (int, float) or isinstance(appr_ts, bool) or appr_ts <= 0`). Completion verifier also enforces chronology: QA and regression timestamps must not precede approval timestamp (`- 1.0s` tolerance) or patch application timestamp (`- 1.0s` tolerance).
- **Known limitation:** Uses local wall-clock `time.time()` with a 1.0-second clock-skew tolerance; does not enforce an upper-bound approval expiration TTL.

### A.4 Task and Repository Identity Checks
- **File:** `backend/services/agent_service.py`
- **Line range:** `L264–275`
- **Function:** `validate_approval()`
- **What the code actually does:** Requires non-empty `task_id` and `repo_id` on the approval record and checks exact equality against `task_record["task_id"]` and `task_record["repo_id"]`.
- **Known limitation:** Relies on `repo_id` string consistency combined with `registered_repositories` canonical path lookup in `_get_repo_path()` (`L2978`).

### A.5 Patch Fingerprint and Target-File Checks
- **File:** `backend/services/agent_service.py` (`L282–308`); `backend/services/patch_engine.py` (`L431–468`)
- **Functions:** `validate_approval()`, `PatchEngine.compute_patch_fingerprint()`, `PatchEngine.compute_multi_patch_fingerprint()`
- **What the code actually does:** Compares normalized target-file sets (`normalize_rel_path`) for exact equality (`L289–296`). Computes canonical JSON SHA-256 fingerprint (`schema: "devpilot.patch_fp.v2"`) over `task_id`, `repo_id`, normalized file path(s), and LF-normalized content SHA-256 (`patch_engine.py:L431–468`). Any mismatch returns `APPROVAL_FINGERPRINT_MISMATCH`.
- **Known limitation:** Content fingerprint normalizes CRLF (`\r\n`) to LF (`\n`) before hashing (`compute_content_sha256`, `patch_engine.py:L315–318`), while disk application records track raw binary SHA-256 (`compute_file_sha256_binary`, `L326–332`).

### A.6 Synthetic / Internal Approval Rejection
- **File:** `backend/services/agent_service.py`
- **Line range:** `L112–125`, `L175–185`, `L256–261`, `L1136–1142`, `L1923–1929`, `L2189–2190`
- **Functions:** `SYNTHETIC_APPROVER_IDENTITIES`, `is_synthetic_approver()`, `validate_approval()`, `apply_to_real_codebase()`, `is_task_completed_verified()`
- **What the code actually does:** Rejects approval records where `is_synthetic is True`, `approval_source == "SYNTHETIC"`, user is empty/non-string, or `user.strip().lower()` is in the 12-entry synthetic blocklist (`agent`, `system`, `sandbox_tester`, `developer_sandbox_run`, `auto`, `automated`, `bot`, `ai`, `devpilot`, `evaluator`, `autonomous_agent`, `synthetic_evaluator`). Both `apply_to_real_codebase` (`allow_synthetic=False`) and `is_task_completed_verified` (`allow_synthetic=False`) unconditionally reject synthetic identities. Regression exemptions also reject synthetic approvers (`L2189`).
- **Known limitation:** Identity validation is blocklist/flag-based rather than backed by external authenticated user sessions/OAuth/JWT; an API caller passing an arbitrary non-blocklisted string (e.g., `"alice"`) is accepted as a human identity unless an external auth gateway enforces caller identity.

### A.7 Real Repository Application Approval Enforcement
- **File:** `backend/services/agent_service.py` (`L1109–1165`, `apply_to_real_codebase()`); `backend/app.py` (`L1712–1742`, `/api/agent/apply-patch`; `L1853–1868`, `/api/agent/tasks/<task_id>/apply-real`; `L1932–1947`, `/api/agent/tasks/<task_id>/apply-multi-real`)
- **What the code actually does:** `apply_to_real_codebase()` refuses non-executable states (`BLOCKED`, `REJECTED`, `CANCELLED`, `NEEDS_CLARIFICATION`), recomputes the expected patch fingerprint from current task state, calls `validate_approval(..., allow_synthetic=False)`, and passes `is_approved=True` and `approved_fingerprint` into `patch_engine.apply_patch_to_repository()`. `backend/app.py:/api/agent/apply-patch` routes through `agent_service.apply_to_real_codebase()` rather than writing directly.
- **Known limitation:** Depends on callers using `AutonomousAgentService` / Flask API routes; direct instantiation of `PatchEngine` in Python code allows a caller to pass `is_approved=True` directly if bypassing `AutonomousAgentService`.

### A.8 Approval Invalidation After Patch Changes
- **File:** `backend/services/agent_service.py`
- **Line range:** `L312–345`, `L900–908`, `L1388–1396`, `L1539–1544`
- **Functions:** `_invalidate_prior_approvals()`, `execute_sandbox_and_test()`, `execute_repair_sandbox_and_test()`
- **What the code actually does:** Marks all prior approval records `superseded = True`, `invalidated = True`, `invalidated_at = now`, and changes `"APPROVED"` status to `"SUPERSEDED"`, appends a chained audit event, and transitions state back to `AWAITING_APPROVAL` (or `TESTING` prior to `REPAIR_REVIEW`). Triggered whenever patch synthesis, secondary repair, or fingerprint mismatch occurs.
- **Known limitation:** If a task JSON file is mutated externally without re-running execution/verification, invalidation is enforced lazily at validation time via fingerprint comparison (`APPROVAL_FINGERPRINT_MISMATCH`).

---

## B. Patch Integrity

### B.1 Canonical Patch Manifest Generation
- **File:** `backend/services/patch_engine.py`
- **Line range:** `L367–428`
- **Functions:** `build_patch_manifest()`, `compute_manifest_fingerprint()`
- **What the code actually does:** Normalizes all target paths via `normalize_rel_path()`, rejects empty or duplicate normalized paths (`L384–387`), sorts `target_files`, records `manifest_schema_version`, `task_id`, `repo_id`, `canonical_repo_root`, `original_hashes`, `proposed_hashes`, `patch_version`, and `patch_operation`, serializes with `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)`, and computes SHA-256 `manifest_fingerprint`.
- **Known limitation:** Local unsigned SHA-256 digest (detects accidental/partial corruption and mismatch, not a host attacker who regenerates the manifest).

### B.2 Fingerprint Generation
- **File:** `backend/services/patch_engine.py`
- **Line range:** `L431–468`
- **Functions:** `compute_patch_fingerprint()`, `compute_multi_patch_fingerprint()`
- **What the code actually does:** Uses canonical JSON serialization (`schema: "devpilot.patch_fp.v2"`) instead of delimiter concatenation, preventing field-boundary collision attacks.
- **Known limitation:** Uses LF-normalized content hashes (`compute_content_sha256`).

### B.3 Actual Disk SHA-256 Verification
- **File:** `backend/services/patch_engine.py` (`L321–332`, `L809–1010`, `L1108–1114`, `L1510–1517`); `backend/services/agent_service.py` (`L1867–1880`)
- **Functions:** `compute_file_sha256_binary()`, `apply_patch_to_repository()`, `apply_multi_file_patch()`, `validate_patch_application_record()`, `is_task_completed_verified()`
- **What the code actually does:** Reads raw bytes from disk in 64 KiB chunks (`open(abs_path, "rb")`) and computes binary SHA-256 both pre-write (`before_sha256`), post-write (`after_sha256`), and during independent completion verification (`check_disk=True`).
- **Known limitation:** For backward compatibility with LF/CRLF normalization on Windows, `validate_patch_application_record` (`L1513–1517`) and `is_task_completed_verified` (`L1879`) allow a fallback comparison against `compute_content_sha256()` if raw binary hash differs solely due to line-ending normalization.

### B.4 Before-Write Race Detection
- **File:** `backend/services/patch_engine.py`
- **Line range:** `L666–679`, `L1100–1103`
- **Functions:** `safe_write_bytes()`, `apply_multi_file_patch()`
- **What the code actually does:** Re-reads the target file's live disk SHA-256 immediately before write and compares against `expected_before_sha256` / `original_binary_shas[rel_path]`. Raises `ValueError("FILESYSTEM_RACE_DETECTED: ...")` on mismatch.
- **Known limitation:** On Windows/POSIX filesystems without kernel-level atomic compare-and-swap rename (`renameat2` / transactional NTFS), a sub-millisecond TOCTOU window theoretically remains between the pre-write hash check and `os.replace()`.

### B.5 Atomic Write Behavior
- **File:** `backend/services/patch_engine.py`
- **Line range:** `L628–720`
- **Function:** `safe_write_bytes()`
- **What the code actually does:** Re-validates all ancestor directories within canonical root, opens a unique temp file (`.devpilot_tmp_<hex>.tmp`) in the exact same parent directory using `os.O_WRONLY | os.O_CREAT | os.O_EXCL` (+ `O_BINARY`, `O_NOFOLLOW` where supported), writes raw bytes, calls `flush()` and `os.fsync()`, re-verifies ancestors and target are not symlinks/junctions, and atomically replaces target via `os.replace()`.
- **Known limitation:** `O_NOFOLLOW` is unavailable on Windows, compensated by explicit `_is_symlink_or_junction()` checks before open and immediately before `os.replace()`.

### B.6 Multi-File Rollback
- **File:** `backend/services/patch_engine.py`
- **Line range:** `L1155–1291`
- **Functions:** `apply_multi_file_patch()` (exception handler `L1155–1190`), `rollback_patch()` (`L1192–1263`), `rollback_multi_file_patch()` (`L1265–1291`)
- **What the code actually does:** Before writing any file in a multi-file patch, captures byte-exact `.snap` snapshots and original binary SHA-256 hashes for every target file (`L1072–1080`). On any write or post-write verification error, iterates all already-written files, restores each from its snapshot via `rollback_patch()`, verifies snapshot bytes against `expected_original_sha256`, writes via `safe_write_bytes()`, and re-hashes the restored file on disk. If ANY rollback fails or mismatches byte-for-byte, explicitly returns `ATOMIC_ROLLBACK_FAILED`; otherwise returns `ATOMIC_ROLLBACK_EXECUTED`.
- **Known limitation:** Not a single OS-level multi-file filesystem transaction (cross-file writes occur sequentially inside a single try/except with compensating rollback); a hard power loss mid-loop requires manual invocation of `rollback_multi_file_patch()` using persisted `.snap` files.

### B.7 Snapshot Integrity Validation
- **File:** `backend/services/patch_engine.py` (`L168–308`, `L1069–1070`, `L1117–1120`, `L1242–1256`); `backend/services/agent_service.py` (`L1815–1844`)
- **Functions:** `capture_repository_snapshot()`, `compare_repository_snapshots()`, `is_task_completed_verified()`
- **What the code actually does:** Walks repository with `followlinks=False`, checks every directory and file for symlink/junction escape (raising `ValueError`), marks `is_complete = False` and records `unreadable_files` if any file fails to read (fail-closed), preserves hidden config directories (such as `.github`), and computes deterministic `compute_snapshot_hash()`. Both patch application and completion verification fail closed (`NOT_VERIFIABLE`) if baseline snapshot is missing or incomplete.
- **Known limitation:** Excludes `DEFAULT_EXCLUDED_DIRS` (e.g., `.git`, `node_modules`, `.venv`, `__pycache__`) and `.snap`/`.bak`/`.pyc`/`.devpilot_tmp_*` files from snapshot comparison.

### B.8 Application Record Validation
- **File:** `backend/services/patch_engine.py` (`L471–491`, `L1394–1550`); `backend/services/agent_service.py` (`L1948–1984`)
- **Functions:** `compute_application_record_hash()`, `validate_patch_application_record()`, `is_task_completed_verified()`
- **What the code actually does:** Validates 14 invariants: `application_id`, `task_id`, `repo_id`, `canonical_repo_root`, `patch_fingerprint`, 64-char `baseline_snapshot_hash` matched against baseline snapshot, valid numeric `applied_timestamp`, `status == "APPLIED"`, non-empty `applied_files` without duplicate normalized paths, safe relative paths, 64-char `before_sha256` and `after_sha256`, live disk binary hash check (`check_disk=True`), exact match with `approved_target_files`, clean `discovered_changes`, and recomputed `record_hash` verification.
- **Known limitation:** Explicitly documented in docstring (`L1421–1422`): plain local SHA-256 `record_hash` detects corruption and partial tampering, not a privileged host attacker who rewrites both the record and its digest. Legacy v1 records retain a secondary v1 hash fallback (`L1544–1548`).

### B.9 Path Traversal, Symlink, and Windows Junction Protection
- **File:** `backend/services/patch_engine.py` (`L114–138`, `L498–626`); `backend/services/safe_executor.py` (`L240–279`)
- **Functions:** `_is_symlink_or_junction()`, `_is_within_root()`, `resolve_safe_write_path()`, `_validate_all_ancestors_within_root()`, `SafeExecutor.validate_path_safety()`
- **What the code actually does:** Rejects empty paths, null bytes, absolute/UNC/drive paths, lexical `..` traversal, every intermediate ancestor symlink or Windows NTFS junction/reparse point (`os.path.islink`, `os.path.isjunction`, and Windows `os.lstat().st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT`), target file symlinks/junctions, and canonical `realpath` outside `os.path.normcase(os.path.realpath(repo_root))`.
- **Known limitation:** Hardlinks to external files (which do not set `FILE_ATTRIBUTE_REPARSE_POINT` or `S_IFLNK`) are not detected by symlink/junction checks, though `os.replace()` breaks hardlinks by replacing the directory entry with a new inode/file.

---

## C. QA Execution Security

### C.1 Supported Structured Test Runners
- **File:** `backend/services/safe_executor.py` (`L486–650`); `backend/services/qa_engine.py` (`L633–828`)
- **Functions:** `SafeExecutor.validate_structured_command()`, `QAEngine.build_runner_argv()`, `QAEngine.run_tests()`
- **What the code actually does:** Strict allowlist permits ONLY: `python -m pytest`, `pytest`, `python -m unittest`, and `node --test` with safe flags and workspace-contained paths. Auto-detection runs `python -m pytest` (with config pre-scan), `python -m unittest`, or `node --test --test-reporter=tap`.
- **Known limitation:** Other language ecosystems (Java/Maven, Go, Rust, Jest/Vitest via npm) are intentionally unsupported and return `NOT_CONFIGURED` / `BLOCKED` rather than executing arbitrary build scripts.

### C.2 Rejection of Arbitrary Scripts and Unsafe Command Arguments
- **File:** `backend/services/safe_executor.py` (`L233–238`, `L348–381`, `L486–650`)
- **Functions:** `is_command_safe()`, `validate_pytest_workspace_config()`, `validate_structured_command()`
- **What the code actually does:** Blocks shell metacharacters (`FORBIDDEN_SHELL_PATTERNS`, `L511–513`), blacklisted destructive/package-modifying patterns (`L233–238`), package managers (`npm`, `npx`, `yarn`, `pnpm`, `L542–543`), unauthorized binaries (`L545–546`), script extensions (`.bat`, `.cmd`, `.ps1`, `.sh`, `.vbs`, `L549–551`), `python -c` and `python <script.py>` (`L558–561`), `node -e` / `-r` / `--require` / `--import`, dangerous pytest flags (`-p`, `-c`, `-o`, `--override-ini`, `--import-mode`, `--rootdir`, `--confcutdir`, `--pyargs`), and scans `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini` `addopts` lines before execution (`L348–381`).
- **Known limitation:** Executes test code written inside the repository itself (e.g., `conftest.py` or test files); because execution runs as a host subprocess without kernel/container sandboxing, malicious Python code inside a test file executes with host user privileges.

### C.3 `shell=False` Enforcement
- **File:** `backend/services/safe_executor.py`
- **Line range:** `L159–172`
- **Function:** `SafeExecutor.run_subprocess_with_cleanup()`
- **What the code actually does:** Explicitly sets `"shell": False` in `popen_kwargs` (`L165`) and passes an argument list `cmd: List[str]` directly to `subprocess.Popen`.
- **Known limitation:** None within `run_subprocess_with_cleanup`; applies to all `SafeExecutor` and `QAEngine` test executions.

### C.4 Environment Sanitization
- **File:** `backend/services/safe_executor.py`
- **Line range:** `L131–145`
- **Function:** `SafeExecutor.build_sanitized_env()`
- **What the code actually does:** Constructs a fresh minimal dictionary containing only `PATH`, `PYTHONPATH` (set to workspace), `PYTHONDONTWRITEBYTECODE=1`, `NO_COLOR=1`, plus essential OS runtime keys (`SYSTEMROOT`, `WINDIR`, `TEMP`, `TMP`, `COMSPEC`), stripping all inherited secrets/API keys/tokens from `os.environ`.
- **Known limitation:** `PATH` is inherited from the host environment so Python/Node binaries remain discoverable.

### C.5 Timeout and Process-Tree Termination
- **File:** `backend/services/safe_executor.py`
- **Line range:** `L148–230`
- **Function:** `SafeExecutor.run_subprocess_with_cleanup()`
- **What the code actually does:** Launches child process in a dedicated process group (`CREATE_NEW_PROCESS_GROUP` on Windows `L168`, `start_new_session=True` on POSIX `L170`). On `subprocess.TimeoutExpired`, terminates the entire process tree via `taskkill /F /T /PID <pid>` on Windows (`L188–195`) or `os.killpg(proc.pid, signal.SIGKILL)` on POSIX (`L198`), drains remaining pipes, checks `proc.poll() is None`, and reports `cleanup_succeeded` and `cleanup_error` (`CHILD_PROCESS_CLEANUP_FAILED`) truthfully if teardown fails.
- **Known limitation:** If a child process detaches into a separate Windows Job Object or daemonizes outside its process group on POSIX, `taskkill /T` or `killpg` might miss detached grandchildren (no OS Job Object/cgroup wrapper is attached).

### C.6 `require_isolation=True` Behavior
- **File:** `backend/services/safe_executor.py` (`L123–129`, `L394–406`); `backend/services/qa_engine.py` (`L539`, `L549–584`)
- **Functions:** `is_os_isolation_available()`, `run_isolated_pytest()`, `QAEngine.run_tests()`
- **What the code actually does:** `is_os_isolation_available()` returns `False`. When `require_isolation=True` is configured on executor/QA engine or passed per call, execution fails closed immediately without spawning any subprocess, returning `status="ISOLATION_UNAVAILABLE"`, `isolation_level="ISOLATION_UNAVAILABLE"`, `exit_code=-1`, `authentic_execution=False`.
- **Known limitation:** Real OS/container isolation (Docker, Firecracker, namespaces, Windows Sandbox/Job Objects) is NOT implemented in this phase; callers requiring strict kernel isolation are blocked rather than isolated.

### C.7 Actual Isolation Level Reported to the User
- **File:** `backend/services/safe_executor.py` (`L418`, `L467`); `backend/services/qa_engine.py` (`L620`, `L959`); `frontend/src/components/AgentStudio.jsx` (`L1065–1068`)
- **What the code actually does:** Reports `isolation_level = "HOST_SUBPROCESS_UNSANDBOXED"` on every normal run (or `"ISOLATION_UNAVAILABLE"` when refused), and displays it directly in the QA UI metrics card (`Execution Isolation`).
- **Known limitation:** Copy-isolation (temporary cloned directory via `create_isolated_workspace`, excluding `.git`, `.env*`, `*.key`, `*.pem`, `id_rsa*`) protects the original repo directory from accidental writes, but does not restrict host filesystem reads or network access by subprocesses.

---

## D. QA and Regression Evidence

### D.1 Required Evidence Fields
- **File:** `backend/services/qa_engine.py` (`L551–584`, `L929–966`); `backend/services/agent_service.py` (`L1987–2163`)
- **Functions:** `QATestReport`, `is_task_completed_verified()`
- **What the code actually does:** Requires non-empty `evidence_id`, `task_id`, `repo_id`, `patch_fingerprint`, exact `test_type` (`"TARGETED"` for QA, `"REGRESSION"` for regression), `status == "PASSED"`, integer `exit_code == 0`, exact integer counts (`executed_tests_count`, `passed_count`, `failed_count`, `error_count`, optional `skipped_count`), and positive numeric `timestamp`. Also stores `stdout_sha256`, `stderr_sha256`, `working_directory_hash`, `command_executed`, `isolation_level`, `process_outcome`, and `authentic_execution`.
- **Known limitation:** In `is_task_completed_verified()`, `_authentic_evidence` in-memory map on `QAEngine` is session-scoped; persisted task records loaded across process restarts are verified by schema, field consistency, fingerprint, and timestamps rather than an external signed attestation.

### D.2 Exact Test-Count Accounting
- **File:** `backend/services/qa_engine.py` (`L884–919`); `backend/services/agent_service.py` (`L2019–2050`, `L2117–2147`)
- **What the code actually does:** Parses framework-specific output (`_parse_pytest_detailed`, `_parse_unittest_detailed`, `parse_node_test_output`) and NEVER infers `passed = 1` from `exit_code == 0` (unparseable output is marked `UNVERIFIED`, `L905–906`). Verifier enforces `type(val) is int and not isinstance(val, bool)`, rejects negative values, requires `executed_tests_count > 0`, `passed_count > 0`, `failed_count == 0`, `error_count == 0`, and enforces exact equation `executed_tests_count == passed_count + failed_count + error_count`.
- **Known limitation:** Skipped tests are tracked separately (`skipped_count`) and excluded from `executed_tests_count`; a suite where all tests are skipped gets `status="SKIPPED"` and fails verification.

### D.3 Process Exit-Code Validation
- **File:** `backend/services/agent_service.py`
- **Line range:** `L2012–2017`, `L2047–2048`, `L2110–2115`, `L2144–2145`
- **Function:** `is_task_completed_verified()`
- **What the code actually does:** Explicitly requires `"exit_code"` to exist, not be `None`, be exact `int` (not `bool`), and equal `0`. Never defaults missing `exit_code` to `0`.
- **Known limitation:** None identified within the verifier logic.

### D.4 Evidence Identity and Timestamps
- **File:** `backend/services/agent_service.py`
- **Line range:** `L1990–2007`, `L2052–2060`, `L2084–2108`, `L2149–2155`
- **What the code actually does:** Rejects duplicate `evidence_id` between targeted QA and regression (`L2087–2088`), enforces exact `task_id`, `repo_id`, and `patch_fingerprint` matches, requires positive non-bool numeric `timestamp`, and rejects stale evidence recorded earlier than human approval or patch application (`- 1.0s` skew allowance).
- **Known limitation:** 1.0-second tolerance allows evidence within 1 second prior to approval/application timestamp to account for fast clock/test granularity.

### D.5 Zero-Test Success Prevention
- **File:** `backend/services/qa_engine.py` (`L586–623`, `L903–908`); `backend/services/agent_service.py` (`L2041–2044`, `L2077–2080`, `L2138–2141`)
- **What the code actually does:** Pytest exit code 5 or zero executed tests produces `status="NO_TESTS_FOUND"` (never `PASSED`). Completion verifier explicitly rejects `NO_TESTS_FOUND`, `SKIPPED`, `executed_tests_count <= 0`, and `passed_count <= 0` for both targeted QA and regression.
- **Known limitation:** Cannot detect vacuous unit tests (e.g., `def test_noop(): assert True`) inside the target repository itself.

### D.6 Regression Exemptions and Authorization
- **File:** `backend/services/agent_service.py`
- **Line range:** `L2164–2203`
- **Function:** `is_task_completed_verified()`
- **What the code actually does:** Does NOT allow callers to skip regression via the `regression_applicable` boolean parameter alone (`L2200–2203`). Only accepts an explicit `task["regression_exemption"]` dictionary containing valid non-empty `exemption_id`, matching `task_id`, `repo_id`, and `patch_fingerprint`, non-empty `justification`/`reason`, non-empty human `authorized_by`/`approved_by` (rejecting synthetic identities via `is_synthetic_approver`, `L2189`), positive numeric `timestamp`, and `status == "EXEMPTED"`. Records `FULL_REGRESSION_EVIDENCE` as `NOT_APPLICABLE` with `exempt_<exemption_id>`.
- **Known limitation:** Same local-storage trust boundary as approval records (no external cryptographic signature on the exemption record).

### D.7 Completion Verifier Requirements
- **File:** `backend/services/agent_service.py`
- **Line range:** `L1583–2302`
- **Function:** `is_task_completed_verified()`
- **What the code actually does:** Fail-closed centralized gate validating 11 stages (`LIFECYCLE_OUTCOME`, `REPOSITORY_IDENTITY`, `MODIFIED_FILES_SCOPE`, live disk content match, `SYNTAX_VALIDATION` with `NOT_SUPPORTED` fail-closed for non-Python/JSON files, `HUMAN_APPROVAL`, `APPROVAL_FINGERPRINT_INTEGRITY`, `PATCH_APPLICATION`, `TARGETED_QA`, `FULL_REGRESSION_EVIDENCE`, and `SECURITY_AND_AUDIT_INTEGRITY`). Returns structured `VerificationResult`.
- **Known limitation:** Only `.py` (AST) and `.json` (`json.loads`) have built-in live syntax validation; other file extensions fail closed with `NOT_SUPPORTED` (`L1903–1908`).

---

## E. Task Persistence and Audit Integrity

### E.1 Task ID Validation
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L312–321`
- **Function:** `TaskStateManager.validate_task_id()`
- **What the code actually does:** Rejects empty/non-string IDs and validates strictly against `VALID_TASK_ID_REGEX` (alphanumeric + `_` + `-`), explicitly blocking `..`, `/`, `\`, and `\0` before any path join.
- **Known limitation:** Enforced on `save_task`, `get_task`, `transition_state`; filesystem-level listing (`list_tasks`) reads `.json` filenames from `storage_dir`.

### E.2 Corrupt Task Handling
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L688–702`, `L784–814`, `L816–862`
- **Functions:** `save_task()`, `get_task()`, `list_tasks()`
- **What the code actually does:** `get_task()` raises `ValueError("Corrupted task record: ...")` on invalid JSON, non-dict payload, mismatched `task_id`, or broken audit chain (when `validate_integrity=True`). `save_task()` refuses to overwrite a corrupted existing file or mismatched `task_id`/`repo_id`. `list_tasks()` surfaces unreadable/corrupted task files explicitly with `state: "CORRUPTED"`, `_corrupted: True`, and error details rather than silently dropping them.
- **Known limitation:** `get_task()` defaults `validate_integrity=False` for read compatibility (for example, so `revoke_approval` or `is_task_completed_verified` can inspect and explicitly report tampered records rather than throwing an unhandled exception).

### E.3 Atomic Persistence
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L758–782`
- **Function:** `save_task()`
- **What the code actually does:** Serializes JSON to a unique temp file `.tmp_<task_id>_<hex>.tmp` in `storage_dir`, calls `flush()` + `os.fsync()`, replaces target atomically via `os.replace()`, cleans up temp file in `finally`, and increments in-memory `task_record["version"]` only after `os.replace()` succeeds.
- **Known limitation:** Does not fsync the parent directory entry itself (standard POSIX durability nuance; Windows has no directory fsync).

### E.4 Concurrency / Version Checks
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L323–327`, `L687`, `L703–712`, `L746`, `L782`
- **Functions:** `_get_task_lock()`, `save_task()`
- **What the code actually does:** Acquires a per-task in-process `threading.Lock` and enforces optimistic concurrency control (`rec_version < disk_version` raises `ValueError("Concurrency conflict: Stale write rejected ...")`, non-int/bool version rejected). Increments `version` atomically on every successful save.
- **Known limitation:** `_locks` is an in-process `threading.Lock`; multi-process concurrency relies on optimistic version checks + atomic `os.replace()` rather than OS file locking (`fcntl`/`msvcrt`), so two separate OS processes writing simultaneously could race between reading `disk_version` and `os.replace()`.

### E.5 Audit Event Validation
- **File:** `backend/services/task_state_manager.py` (`L353–405`, `L407–527`); `backend/services/agent_service.py` (`L2206–2278`)
- **Functions:** `build_audit_event()`, `verify_audit_chain()`, `is_task_completed_verified()`
- **What the code actually does:** Requires all 15 mandatory fields (`event_id`, `sequence`, `timestamp`, `timestamp_iso`, `action`, `actor`, `from_state`, `to_state`, `event_type`, `policy_outcome`, `task_id`, `repo_id`, `prev_event_hash`, `event_hash`, `details`), validates enums (`VALID_EVENT_TYPES`, `VALID_POLICY_OUTCOMES`), rejects duplicate `event_id`, enforces exact sequential integer `sequence == idx`, verifies `task_id`/`repo_id` binding, and in `is_task_completed_verified()` rejects contradictory action vs policy outcome and any `POLICY_VIOLATION_DETECTED`, `UNAUTHORIZED_MODIFICATION_ATTEMPT`, or `BLOCKED_SAFE_TERMINATION` event.
- **Known limitation:** `save_task(..., validate_history=False)` parameter exists (used by test fixtures to create negative tampered-chain test cases); production callers default to `validate_history=True`.

### E.6 Hash-Chain Verification
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L329–351`, `L505–527`, `L714–745`
- **Functions:** `compute_event_hash()`, `verify_audit_chain()`, `save_task()`
- **What the code actually does:** Enforces `prev_event_hash == "GENESIS"` at index 0 and `prev_event_hash == audit[idx - 1]["event_hash"]` for every subsequent index. Recomputes canonical SHA-256 over 13 canonical fields (`timestamp` rounded to 4 decimals) and checks exact match against 64-char `event_hash`. Before persisting, `save_task()` checks that existing historical events were neither deleted, reordered, nor modified (`L722–740`).
- **Known limitation:** Local unkeyed SHA-256 hash chain; detects partial/historical tampering or accidental corruption, not a host attacker who rewrites the entire chain from index 0.

### E.7 Legacy Event Handling
- **File:** `backend/services/task_state_manager.py`
- **Line range:** `L407–412`, `L459–526`
- **Function:** `verify_audit_chain()`
- **What the code actually does:** Explicitly fails closed on legacy unhashed or partial-schema events ("No legacy unhashed events are permitted", `L411`): every event must have all 15 fields, valid `prev_event_hash`, and valid 64-char `event_hash`.
- **Known limitation:** Historical pre-Phase 4.2.4 task JSON files without hash chains will fail `verify_audit_chain()` by design (intentional security tightening).

---

## F. Agent Lifecycle and Repair

### F.1 Sandbox vs Real Repository State Distinction
- **File:** `backend/services/agent_service.py` (`L869–930+`, `L1109–1253`, `L1356–1518`, `L1663–1687`); `backend/services/task_state_manager.py` (state machine transitions)
- **What the code actually does:** `execute_sandbox_and_test()` and `execute_repair_sandbox_and_test()` apply patches ONLY in temporary cloned workspaces and transition to `TaskState.SANDBOX_VALIDATED` with `applied_to_workspace = False` (NEVER `COMPLETED`). `apply_to_real_codebase()` transitions to `REPOSITORY_PATCH_APPLIED`, runs post-apply targeted QA + full regression on a clone of the newly patched real repository, and transitions to `COMPLETED` only if both pass. `is_task_completed_verified()` immediately rejects `SANDBOX_VALIDATED` and `REPOSITORY_PATCH_APPLIED` as non-completed (`verified=False`).
- **Known limitation:** Post-apply QA/regression runs on an isolated clone of the real repository (`post_apply_qa_`) rather than mutating the live repository directory during test execution, which is safer, though environment differences between clone and live path (if tests hardcode absolute paths) could occur.

### F.2 Repair Approval Enforcement
- **File:** `backend/services/agent_service.py` (`L1255–1354`, `L1356–1397`); `backend/services/repair_service.py` (`L431–641`)
- **Functions:** `approve_repair()`, `execute_repair_sandbox_and_test()`, `RepairService.generate_repair_proposal()`, `RepairService.validate_repair_proposal()`
- **What the code actually does:** Repairs enter `REPAIR_REVIEW`, require explicit `approve_repair()` (which rejects `REJECTED` proposals and empty `proposed_code`, builds a new canonical manifest with incremented `patch_version`, and creates a new approval record bound to the repair fingerprint), and `execute_repair_sandbox_and_test()` invokes centralized `validate_approval()` before running anything.
- **Known limitation:** `repair_service.py` includes deterministic targeted fallback heuristics (`L324–429`) when LLM output is empty or unavailable; however, every generated repair proposal still passes AST validation and requires human approval before execution.

### F.3 Repair Patch Fingerprint Checks
- **File:** `backend/services/agent_service.py`
- **Line range:** `L1294–1298`, `L1377–1396`, `L1547–1563`
- **Functions:** `approve_repair()`, `execute_repair_sandbox_and_test()`
- **What the code actually does:** Computes `compute_patch_fingerprint(task_id, repo_id, norm_target, repair_code)`, verifies optional caller-supplied `approved_fingerprint`, binds approval to it, and re-validates on execution. If a secondary repair is generated after a failed repair attempt, invalidates prior approvals (`L1539–1544`) and computes a new fingerprint and manifest (`L1548–1563`).
- **Known limitation:** Multi-file automated repair loop is not implemented (repair loop targets single-file tasks).

### F.4 Post-Repair QA and Regression
- **File:** `backend/services/agent_service.py`
- **Line range:** `L1458–1518`, `L1200–1252`
- **Functions:** `execute_repair_sandbox_and_test()`, `apply_to_real_codebase()`
- **What the code actually does:** Executes both targeted QA (`test_type="TARGETED"`) and full regression (`test_type="REGRESSION"`) after repair in sandbox (`L1459–1480`), requiring both `repair_passed` and `regression_intact` (`status == "PASSED"`, `exit_code == 0`, `executed > 0`, `passed > 0`, `failed == 0`, `error == 0`) to reach `SANDBOX_VALIDATED`. Then `apply_to_real_codebase()` runs post-apply targeted QA and full regression again before transitioning to `COMPLETED`.
- **Known limitation:** Repair attempts are bounded by `max_repairs` (default 2); exhausting attempts transitions task to `FAILED`.

### F.5 Final Engineering Success Verification
- **File:** `backend/services/agent_service.py` (`L1583–2302`); `backend/app.py` (`L1993–2006`, `GET /api/agent/tasks/<task_id>/completion-verification`)
- **What the code actually does:** Independently verifies all 11 criteria against live disk state, cryptographic records, approval, QA, regression, and audit chain before returning `verified=True` and `outcome_type="ENGINEERING_SUCCESS"`.
- **Known limitation:** Verification endpoint is read-only; if a task is externally modified on disk after `COMPLETED`, `is_task_completed_verified()` catches and reports failure when queried, rather than actively polling the filesystem in the background.

### F.6 Unknown Repository ID Behavior
- **File:** `backend/services/agent_service.py` (`L157–173`, `L1727–1755`, `L2978–3004`); `backend/services/code_service.py`
- **Functions:** `register_repository()`, `_lookup_registered_repo()`, `_get_repo_path()`, `is_task_completed_verified()`
- **What the code actually does:** Maintains an explicit `registered_repositories` registry (only auto-registering `sample_project` and `secondary_project` if present). Unknown or unregistered `repo_id` raises `ValueError` in `_get_repo_path()` and fails `REPOSITORY_IDENTITY` in `is_task_completed_verified()` with zero silent fallback to `sample_project`. Also detects repository path substitution when caller-supplied `repo_root` differs from registered canonical path (`L1735–1744`).
- **Known limitation:** Custom repository registrations made via `register_repository()` are in-memory on the `AutonomousAgentService` instance unless re-registered on restart.

---

## G. Frontend Consistency

### G.1 Approval and Revocation UI
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L184–215`, `L472–478`, `L491–502`, `L884–902`, `L944–950`, `L984–1022`, `L1435–1455`
- **What the code actually does:** Computes `isApprovalRevoked`, `hasActiveApproval` (checking `status === 'APPROVED'`, `revoked === false`, `!superseded`), `isApproved`, and `isApprovalInvalidated` (`L491–502`). Renders distinct red `Approval Revoked` and `Approval Invalidated` alert banners (`L885–902`), provides explicit `🛡️ Explicitly Approve Changes` and `🚫 Revoke Approval` buttons calling `/api/agent/tasks/${currentTaskId}/revoke-approval` (`L185–215`, `L993–1011`, `L1445–1454`), and disables `Apply Verified Patch to Active Codebase` whenever `!isApproved` (`L1438`).
- **Known limitation:** Uses hardcoded frontend actor labels (`'developer_human_in_loop'`, `'developer_repair_review'`) because no frontend login/SSO session system exists yet.

### G.2 Sandbox Validation Status
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L241–245`, `L369–370`, `L435`, `L465–467`, `L549–561`, `L1072–1076`
- **What the code actually does:** Explicitly renders `SANDBOX_VALIDATED` with an info badge `🧪 SANDBOX VALIDATED (NOT APPLIED)` (`L465–467`), includes `SANDBOX_VALIDATED` and `REPOSITORY_PATCH_APPLIED` as separate steps in the state machine flow (`L549`), and displays a prominent banner (`L1072–1076`): *"Sandbox Validated Only: Tests passed in a temporary workspace copy. The active repository has not been modified yet."*
- **Known limitation:** None within state representation; accurately distinguishes sandbox validation from real completion.

### G.3 Real Repository Application Status
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L255–287`, `L468–470`, `L1436–1464`, `L1468–1535`
- **What the code actually does:** Requires explicit user confirmation (`window.confirm`) before calling `/apply-real` or `/apply-multi-real` (`L257–274`). Displays `📦 REPOSITORY PATCH APPLIED` (`L468–470`) separately from `COMPLETED`, and displays the `🔐 Independent Completion Verification` card (`L1468–1540`) fetched from `/api/agent/tasks/<task_id>/completion-verification`.
- **Known limitation:** `handleApplyToReal` (`L279–281`) updates `taskData` and sets `activeTab('report')`, while `fetchVerification(currentTaskId)` is also available via the `🔄 Refresh` button (and triggered on task selection/sandbox completion/revocation); adding an automatic `fetchVerification` call right inside `handleApplyToReal` is a minor UX note (not modified here under read-only audit rules).

### G.4 QA and Regression Evidence
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L1030–1118`, `L1366–1386`, `L1493–1535`
- **What the code actually does:** Displays QA status badge, executed/passed/failed counts, duration, honest `Execution Isolation` (`qaResults.isolation_level || 'HOST_SUBPROCESS_UNSANDBOXED'`, `L1065–1068`), per-test-case table, dedicated `🧪 Full Regression Suite Verification` card (`L1366–1386`), and independent verification evidence IDs (`approval_evidence_id`, `qa_evidence_id`, `regression_evidence_id`, `applied_patch_fingerprint`) plus per-criterion badges from `verificationData.criteria_results` (`L1495–1523`).
- **Known limitation:** Line `L1163` in the repair summary text renders static descriptive copy when `verified_repair` is true, though actual regression pass/fail status is separately shown in the `Full Regression Suite Verification` card (`L1366–1386`) and `Independent Completion Verification` card (`L1468–1535`).

### G.5 Failure and Unsupported States
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L456–487`, `L1099–1113`, `L1504–1534`
- **What the code actually does:** Renders distinct badges for `FAILED` (`❌ ENGINEERING FAILURE`), `BLOCKED`/`REJECTED` (`🛑 SAFE TERMINATION`), `NEEDS_CLARIFICATION`, `ROLLED_BACK`, `UNVERIFIED`, `NO_TESTS_CONFIGURED`, and renders `NOT_VERIFIABLE` / `NOT_SUPPORTED` criteria as warning badges (`L1513`) and failed criteria in an explicit red alert box (`L1525–1534`).
- **Known limitation:** In `L1112`, the empty-test-cases fallback checks `qaResults.status === 'NO_TESTS_CONFIGURED'`, whereas backend `qa_engine.py` uses `NO_TESTS_FOUND` or `NOT_CONFIGURED` (still falls back to `'No individual test cases parsed. Raw output available below.'` and still displays the raw status badge in the metrics card at `L1037`).

### G.6 Preventing Frontend Success Display Based Only on Sandbox Validation
- **File:** `frontend/src/components/AgentStudio.jsx`
- **Line range:** `L451–467`, `L1468–1481`
- **What the code actually does:** `getStateBadge()` (`L456–467`) NEVER displays `ENGINEERING SUCCESS` for `SANDBOX_VALIDATED` — it displays `🧪 SANDBOX VALIDATED (NOT APPLIED)`. Even when `state === 'COMPLETED'`, if `verificationData` reports `!verified.completed_verified`, it overrides the badge to `⚠️ NOT VERIFIABLE` (`L457–459`). The `Independent Completion Verification` card displays `⚠️ NOT VERIFIED FOR COMPLETION` unless `verificationData?.completed_verified === true` (`L1479–1481`).
- **Known limitation:** If `verificationData` has not loaded yet (`verificationData === null`) while `taskData.state === 'COMPLETED'`, `getStateBadge` temporarily falls through to `L463` until the `/completion-verification` fetch resolves (at which point `L457` overrides it if unverified).
