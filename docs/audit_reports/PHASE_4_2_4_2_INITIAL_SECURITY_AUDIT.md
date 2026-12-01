# DevPilot AI — Phase 4.2.4.2 Initial Security & Architecture Audit

**Project:** DevPilot AI — Intelligent Software Engineering, Code Intelligence & Continuous Quality Platform  
**Directory:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  
**Phase:** 4.2.4.2 — Critical Security Hardening, Evidence Integrity & Transactional Persistence  
**Date:** November 17, 2026  
**Auditor:** Principal Security Engineer & Backend Architect  
**Status:** AUDIT COMPLETE — VULNERABILITIES IDENTIFIED & REPRODUCED  

---

## 1. Executive Summary

This security audit inspects the implementation of DevPilot AI following Phase 4.2.4.1. While Phase 4.2.4.1 resolved fundamental audit-chain validation flaws and introduced initial path revalidation, this comprehensive audit reveals seven critical areas where security guarantees are incomplete, vulnerable to bypass, or rely on unsupported assumptions:

1. **Fix A (CRITICAL): QA Command Execution Security & Sandboxing Illusion**
   - The command allowlist in `QAEngine` and `SafeExecutor` allows executable binaries (`python`, `node`, `npm`, `npx`) but does not constrain arguments. Attackers can execute arbitrary scripts (`python script.py`, `node script.js`), unverified npm scripts, and dangerous plugins.
   - `SafeExecutor` is fundamentally an ordinary host subprocess runner with an environment filter; it provides **no** cgroups, namespaces, network isolation, or filesystem confinement, yet is described as a "sandbox".
2. **Fix B (CRITICAL): Race Conditions & TOCTOU in Filesystem Operations**
   - The check-then-open pattern in `resolve_safe_write_path()` and `safe_write_file()` permits parent-directory replacement (symlink swap) between path validation and file descriptor opening.
   - Multi-file patch rollback does not verify whether rollback itself succeeded, and partial application errors can leave the workspace in an unverified state.
3. **Fix C (CRITICAL): Patch Application Record Incomplete Validation & Decoded Content Hashing**
   - `PatchApplicationRecord` validation lacks checks on baseline snapshot hashes, record integrity hashes, and canonical path formats.
   - File hashing uses `errors="ignore"` string decoding rather than raw binary SHA-256 byte hashing, leading to potential hash collisions or encoding bypasses.
4. **Fix D (HIGH): Loose QA & Regression Evidence Schema & Missing Fields**
   - `test_command` and `test_framework` are missing from evidence schema checks.
   - Timestamps are not verified to ensure tests occurred *after* patch application and human approval.
   - Regression exemptions lack strict authorization validation and can be bypassed if not strictly bound.
5. **Fix E (HIGH): Non-Transactional State Transitions, Insecure Task IDs & Concurrency Deficits**
   - `TaskStateManager.transition_state()` mutates task records in memory *before* disk persistence succeeds; persistence failure leaves corrupted in-memory state.
   - `save_task()` allows a public `validate_history=False` bypass parameter.
   - Task IDs are not validated against path traversal (`../`) before constructing file paths in `save_task()` and `get_task()`.
   - `save_task()` lacks optimistic concurrency control (version numbers or locking), permitting concurrent lost updates.
   - `list_tasks()` silently suppresses corrupt task files (`except Exception: continue`), hiding disk tampering.
6. **Fix F (MEDIUM): Audit Trail Hash Chain Limitations & Honest Threat Model**
   - Sequence numbering and genesis checks need strict zero-indexing (`sequence == 0`).
   - The security boundary must be honestly documented: local SHA-256 hashing detects unintentional corruption or partial tampering, but cannot prevent an attacker with full local disk write privileges from rewriting the entire audit history.
7. **Fix G (MEDIUM): Syntax Verification False Positives for Non-Python Files**
   - Non-Python files (e.g. JavaScript, TypeScript, JSON, Markdown) automatically receive `status = PASS` in `is_task_completed_verified()` because Python AST validation does not apply, creating a false illusion of verification.

---

## 2. Detailed Vulnerability Analyses

### Vulnerability A: Unrestricted Script Execution & Subprocess Isolation Deficits
- **Source Files:** `backend/services/qa_engine.py` (lines 140–220, 465–495), `backend/services/safe_executor.py` (lines 40–120, 300–350)
- **Attack Scenario:**
  An autonomous agent or adversary crafts a task with a custom command `python tests/malicious_payload.py` or `node exploit.js`. Because `python` and `node` are on the allowlist and the script path is within the workspace, `validate_custom_command` approves it. The script runs with full host user permissions, connects to the internet, exfiltrates local SSH keys, or modifies system files.
- **Existing Protection:**
  `validate_custom_command` checks forbidden shell metacharacters (`&`, `;`, `|`, etc.), blocks `python -c`, and checks path containment within workspace.
- **Missing Protection:**
  - Argument validation: Arbitrary script files (`.py`, `.js`) can be executed.
  - No structured test runner specifications: Arbitrary arguments like pytest plugin flags (`-p`), config overrides (`-c`), or module runs are allowed.
  - True isolation: `SafeExecutor` uses `subprocess.run(shell=False)` with a filtered environment (`safe_env`), but does **not** provide process isolation, network isolation, or OS-level sandboxing.
- **Planned Correction:**
  1. Replace arbitrary custom command execution with structured `TestExecutionSpec` supporting only explicit configurations:
     - `PYTHON_PYTEST`: Only `[sys.executable, "-m", "pytest", <approved_test_target>, "-v"]` with strictly validated flags.
     - `PYTHON_UNITTEST`: Only `[sys.executable, "-m", "unittest", "discover", ...]` with validated directory targets.
     - `NODE_TEST`: Explicit approved runner configuration only.
  2. Implement an honest fail-closed isolation check: If true OS/container isolation (e.g., Docker/cgroups) is unavailable, explicitly report `ISOLATION_UNAVAILABLE` or `HOST_ISOLATED_SUBPROCESS` in the report, fail closed on unapproved custom scripts, and never advertise an ordinary subprocess as a secure sandbox.
- **Severity:** CRITICAL

---

### Vulnerability B: Filesystem Race Conditions (TOCTOU) & Multi-File Rollback Integrity
- **Source Files:** `backend/services/patch_engine.py` (`resolve_safe_write_path`, `safe_write_file`, `apply_multi_file_patch`)
- **Attack Scenario:**
  1. A parent directory is validated in `resolve_safe_write_path`.
  2. Before `safe_write_file` opens the file descriptor, an external process replaces the parent directory with a symlink to `C:\Windows` or `/etc`.
  3. `safe_write_file` inspects the path, but between `lexists` / `islink` checks and `os.open`, another swap occurs.
  4. In `apply_multi_file_patch`, if file 2 of 3 fails to write, rollback is attempted for file 1. If rollback fails, the error is recorded as a warning, but the failure state is not verified.
- **Existing Protection:**
  `safe_write_file` checks `parent_dir` for symlinks/junctions and uses `os.O_NOFOLLOW` if available on the platform.
- **Missing Protection:**
  - Strict relative path canonicalization: Relative path validation must reject drive letters (`C:`), leading slashes, and traversal components before joining.
  - Windows-specific reparse point detection and fail-closed handling when race-free directory descriptors (`dir_fd`) are unavailable.
  - Mandatory rollback verification: Multi-file rollback must re-read and verify that every rolled-back file matches its original hash. If rollback fails, report `ROLLBACK_FAILED` (not partial success).
- **Planned Correction:**
  1. Enforce strict canonical relative path structure: reject any path with absolute markers, drive specifications, or traversal.
  2. Implement atomic write with race-resistant path verification; on platforms where race-free atomic open is unsupported, document limitation and fail closed on suspicious link attributes.
  3. Verify rollback byte-for-byte in multi-file patch application.
- **Severity:** CRITICAL

---

### Vulnerability C: Cryptographic Patch Application Record Incomplete Validation & Decoded Hashing
- **Source Files:** `backend/services/patch_engine.py` (lines 730–760), `backend/services/agent_service.py` (lines 1398–1420)
- **Attack Scenario:**
  An adversary creates a tampered `application_record` where `status = APPLIED` and `patch_fingerprint` matches, but `baseline_snapshot_hash`, `record_hash`, or individual file `before_sha256` are missing or invalid. Or, file contents contain non-UTF-8 characters that are altered when decoded with `errors="ignore"`.
- **Existing Protection:**
  Basic equality checks for `task_id`, `repo_id`, and `patch_fingerprint`.
- **Missing Protection:**
  - Mandatory validation of 13 application record attributes:
    1. `application_id`
    2. `task_id`
    3. `repo_id`
    4. `patch_fingerprint`
    5. `baseline_snapshot_hash`
    6. Canonical relative paths
    7. Mandatory `before_sha256` for every file
    8. Mandatory `after_sha256` for every file
    9. On-disk byte-level SHA-256 match
    10. Changed file set matches approved file set
    11. No extra or missing file modifications
    12. Recalculation and verification of `record_hash`
    13. Binding to human approval record
  - Hashing must use raw binary reads (`open(path, "rb")`) without decoding or `errors="ignore"`.
- **Planned Correction:**
  1. Implement dedicated `validate_patch_application_record(app_rec, task, repo_root)` function verifying all 13 rules.
  2. Replace all file content hashing with binary SHA-256 hashing.
- **Severity:** CRITICAL

---

### Vulnerability D: QA and Regression Evidence Schema Gaps & Timestamp Integrity
- **Source Files:** `backend/services/agent_service.py` (lines 1422–1605)
- **Attack Scenario:**
  1. A task record includes `qa_results` with fabricated passed counts, but omits `test_command` or `test_framework`.
  2. Regression results have a timestamp earlier than the human approval or patch application timestamp, indicating stale test results from before the code change was applied.
  3. A caller attempts to bypass regression testing by supplying an incomplete exemption record.
- **Existing Protection:**
  Integer count validation, count sum invariant (`executed == passed + failed + error`), status check.
- **Missing Protection:**
  - Mandatory field validation for all 15 required evidence fields (`evidence_id`, `task_id`, `repo_id`, `patch_fingerprint`, `timestamp`, `test_type`, `status`, `executed_tests_count`, `passed_count`, `failed_count`, `error_count`, `skipped_count`, `exit_code`, `test_command`, `test_framework`).
  - Strict chronological order: QA and regression timestamps must be $\ge$ patch application timestamp and human approval timestamp.
  - Regression exemption must validate all 8 mandatory fields (`exemption_id`, `task_id`, `repo_id`, `patch_fingerprint`, `justification`, `authorized_by`, `timestamp`, `status == "EXEMPTED"`).
- **Planned Correction:**
  1. Create `validate_qa_evidence_record(evidence, expected_task_id, expected_repo_id, expected_fp, min_timestamp, required_type)` enforcing all 15 fields and strict timestamp chronology.
  2. Enforce strict structured regression exemption validation.
- **Severity:** HIGH

---

### Vulnerability E: Insecure Task ID Path Traversal, Concurrency Lost Updates & State Mutation Leaks
- **Source Files:** `backend/services/task_state_manager.py` (`save_task`, `get_task`, `list_tasks`, `transition_state`)
- **Attack Scenario:**
  1. A caller passes `task_id = "../../../etc/shadow"` to `get_task()` or `save_task()`, causing file operations outside the task storage directory.
  2. Two background worker threads transition state on the same task simultaneously. Both read version 1, mutate memory, and write to disk. The second write silently overwrites the first, losing audit events.
  3. `transition_state()` mutates `task_record["state"]` and appends an audit event to `task_record["audit_trail"]` in place. If `save_task()` raises an `IOError`, the in-memory object remains in the transitioned state even though disk persistence failed.
  4. `save_task(..., validate_history=False)` allows callers to bypass pre-save audit preservation checks.
  5. `list_tasks()` silently skips corrupted JSON files, hiding evidence of disk tampering.
- **Existing Protection:**
  Pre-save validation in `save_task` (when `validate_history=True`) and atomic file replacement via `.tmp` file and `os.replace`.
- **Missing Protection:**
  - Task ID validation: Regex validation ensuring `task_id` matches `^[a-zA-Z0-9_\-]+$`.
  - Remove public `validate_history` bypass parameter: All saves must validate history without exception.
  - Optimistic concurrency control: Maintain an integer `version` field in each task record; reject writes if disk version $\ne$ memory version.
  - Transactional state transitions: Operate exclusively on a deep copy; update the live record only after atomic disk persistence succeeds.
  - Structured corruption reporting in `list_tasks()` and `get_task()`.
- **Planned Correction:**
  1. Implement `validate_task_id(task_id)` enforcing safe alphanumeric format.
  2. Remove `validate_history` parameter from public `save_task()` signature (or default and force True).
  3. Add per-task file locking / version check (`version` field incremented on each save).
  4. Refactor `transition_state()` to use copy-on-write transactional semantics.
  5. Update `list_tasks()` to return structured corruption records for unreadable files rather than silently skipping.
- **Severity:** HIGH

---

### Vulnerability F: Audit Trail Hash Chain Limitations & Threat Model Honesty
- **Source Files:** `backend/services/task_state_manager.py` (`verify_audit_chain`)
- **Attack Scenario:**
  The platform claims "cryptographic immutability" of task records. However, if an attacker has write access to the underlying storage directory, they can regenerate the entire hash chain from the genesis block onwards.
- **Existing Protection:**
  Cryptographic SHA-256 hash chaining of audit events from `"GENESIS"`.
- **Missing Protection:**
  - Ensure genesis sequence number is strictly `0` (not 1).
  - Explicitly document the trust boundary and limitations: A local hash chain provides tamper-detection against accidental corruption or naive tampering, but cannot prevent complete re-signing by a local adversary with full filesystem access unless an external append-only log or hardware-backed signing is utilized.
- **Planned Correction:**
  1. Enforce `sequence == 0` for genesis event and consecutive integer increments.
  2. Document the threat model and cryptographic guarantees transparently in the codebase and report.
- **Severity:** MEDIUM

---

### Vulnerability G: Non-Python Syntax Verification False Positives
- **Source Files:** `backend/services/agent_service.py` (lines 1298–1320)
- **Attack Scenario:**
  An agent modifies a JavaScript file `frontend/src/App.jsx` with completely invalid syntax. During `is_task_completed_verified()`, the verifier checks `if fpath.endswith(".py"):` which evaluates to `False`. The verifier skips AST parsing and logs `"status": CriterionStatus.PASS` under `SYNTAX_VALIDATION`. The task is marked successfully verified despite having broken syntax.
- **Existing Protection:**
  `ast.parse()` on Python files.
- **Missing Protection:**
  - Explicit multi-state criterion status: `PASS`, `FAIL`, `NOT_SUPPORTED`, `NOT_VERIFIABLE`, `NOT_APPLICABLE`.
  - For non-Python files: If a safe language parser/linter is not available, record `NOT_SUPPORTED` or `NOT_VERIFIABLE` rather than a misleading `PASS`.
- **Planned Correction:**
  1. For Python files: execute `ast.parse()`; return `PASS` on success, `FAIL` on error.
  2. For non-Python source files (e.g., JS, TS, HTML, CSS): check whether an approved validator is configured. If not, set status to `NOT_SUPPORTED` or `NOT_VERIFIABLE` with a clear explanation, and do NOT falsely record `PASS`.
  3. Update verifier logic to require passing status or explicit supported exemptions.
- **Severity:** MEDIUM

---

## 3. Audit Verification & Action Plan

| Finding ID | Component | Vulnerability | Severity | Target File | Planned Fix |
|---|---|---|---|---|---|
| **SEC-A1** | QA Engine | Arbitrary script/command execution in custom commands | CRITICAL | `backend/services/qa_engine.py` | Structured test runner specs, argument allowlist, reject scripts |
| **SEC-A2** | Safe Executor | Subprocess advertised as sandbox without real isolation | HIGH | `backend/services/safe_executor.py` | Fail-closed isolation check, record `HOST_ISOLATED_SUBPROCESS` |
| **SEC-B1** | Patch Engine | TOCTOU parent-directory replacement race condition | CRITICAL | `backend/services/patch_engine.py` | Strict canonical relative path checks, race-resistant validation |
| **SEC-B2** | Patch Engine | Multi-file atomic rollback unverified on failure | HIGH | `backend/services/patch_engine.py` | Verified byte-level rollback, explicit failure status |
| **SEC-C1** | Patch Engine / Agent Service | Incomplete `PatchApplicationRecord` validation | CRITICAL | `backend/services/patch_engine.py`, `agent_service.py` | 13-point strict application record validator function |
| **SEC-C2** | Patch Engine | Decoded text hashing with `errors="ignore"` | HIGH | `backend/services/patch_engine.py` | Binary SHA-256 byte hashing on disk contents |
| **SEC-D1** | Agent Service | QA / Regression evidence missing mandatory fields | HIGH | `backend/services/agent_service.py` | 15-field mandatory validation, strict integer counts |
| **SEC-D2** | Agent Service | Regression exemption bypass & timestamp order | HIGH | `backend/services/agent_service.py` | Strict exemption schema, chronological timestamp check |
| **SEC-E1** | Task State Manager | Task ID path traversal in file paths | CRITICAL | `backend/services/task_state_manager.py` | Strict alphanumeric task ID format validation |
| **SEC-E2** | Task State Manager | Concurrency lost updates in `save_task` | HIGH | `backend/services/task_state_manager.py` | Optimistic locking via `version` field & per-task file lock |
| **SEC-E3** | Task State Manager | Non-transactional in-place mutation in `transition_state` | HIGH | `backend/services/task_state_manager.py` | Copy-on-write transactional state transitions |
| **SEC-E4** | Task State Manager | `validate_history=False` bypass parameter | HIGH | `backend/services/task_state_manager.py` | Enforce mandatory history validation on all saves |
| **SEC-E5** | Task State Manager | `list_tasks` silently suppresses corrupted files | MEDIUM | `backend/services/task_state_manager.py` | Expose corrupted task files with diagnostic records |
| **SEC-F1** | Task State Manager | Hash chain sequence numbering & trust boundary | MEDIUM | `backend/services/task_state_manager.py` | Strict zero-indexed sequence, transparent documentation |
| **SEC-G1** | Agent Service | Non-Python files falsely receive `PASS` on syntax | MEDIUM | `backend/services/agent_service.py` | Explicit `NOT_SUPPORTED`/`NOT_VERIFIABLE` status |

The audit is complete. Implementation will proceed incrementally following the required critical fix sequence.

