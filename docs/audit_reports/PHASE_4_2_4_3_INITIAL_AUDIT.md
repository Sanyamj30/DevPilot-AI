# DevPilot AI — Phase 4.2.4.3 Initial Source-Code Audit

**Date:** 2026-11-17  
**Workspace:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  
**Phase:** Phase 4.2.4.3 — Final End-to-End Security, Trust Boundary & Evidence Integrity Remediation  
**Audit Scope:** Complete end-to-end inspection of all security-critical services, API endpoints, repair workflow, evaluator, frontend UI, and baseline test suite.

---

## 1. Inspected Components & Routes

### Core Security-Critical Services
1. `backend/services/safe_executor.py` (426 lines)
2. `backend/services/qa_engine.py` (677 lines)
3. `backend/services/patch_engine.py` (1,104 lines)
4. `backend/services/task_state_manager.py` (798 lines)
5. `backend/services/agent_service.py` (2,232 lines)

### Supporting Services, API & UI
6. `backend/services/repair_service.py` (640 lines)
7. `backend/services/task_planner.py` (306 lines)
8. `backend/services/code_service.py` (182 lines)
9. `backend/app.py` (1,946 lines)
10. `backend/evaluation/agent_evaluation_v2.py` (1,581 lines)
11. `frontend/src/components/AgentStudio.jsx` (1,328 lines)

---

## 2. Baseline Regression Test Execution (Pre-Remediation)

**Command:** `python -m pytest tests/ -q`  
**Exit Code:** `1`  
**Results:** `108 failed, 414 passed` (522 total tests collected in 98.01s)

### Key Baseline Failure Root Causes Observed
1. `patch_engine.py:981` — `validate_patch_application_record()` missing `check_disk: bool = True` parameter, causing `TypeError` across Phase 4.2.4.2 Area C tests.
2. `task_state_manager.py:53` — `CriterionStatus` missing `NOT_SUPPORTED`, causing `AttributeError` in `agent_service.py:1323` on non-Python/non-JSON files.
3. `agent_service.py:1433` — `UnboundLocalError: cannot access local variable 'base_snap'` whenever `applied_to_workspace` is `False`.
4. `agent_service.py:1295` — Content-normalized SHA-256 compared against raw binary disk SHA-256, failing on Windows CRLF line endings.
5. `agent_service.py:973` — `NameError: name 'expected_fp' is not defined` inside `execute_repair_sandbox_and_test()`.
6. `task_state_manager.py:771` — `list_tasks()` marks corrupted records with `"corrupted": True` instead of `"_corrupted": True`, failing `test_e08`.
7. `task_state_manager.py:644` — `save_task()` runs `verify_audit_chain()` before historical deletion validation, masking the historical deletion error in `test_e10`.
8. `tests/test_agent_security_audit.py:181` — Environment variable sanitization test invoked `python inspect_env.py`, which is blocked by the policy prohibiting direct Python script execution.

---

## 3. End-to-End Trust Boundary Trace & Findings

### 3.1 Human Approval Enforcement (`agent_service.py`, `app.py`, `AgentStudio.jsx`)
- **Fragmented checks**: No centralized approval validator exists. Approval validation is duplicated unevenly across `execute_sandbox_and_test`, `apply_to_real_codebase`, `execute_multi_file_sandbox_and_test`, `apply_multi_file_patch_to_real`, `execute_repair_sandbox_and_test`, and `is_task_completed_verified`.
- **Bypass in `execute_repair_sandbox_and_test` (`agent_service.py:920-945`)**: Only checks `task_record["state"] == APPROVED`. Never verifies `approvals`, `revoked`, `status`, `task_id`, `repo_id`, `target_files`, `timestamp`, or `patch_fingerprint` — and crashes at line 973 with `NameError` on undefined `expected_fp`.
- **Bypass in `apply_to_real_codebase` (`agent_service.py:803-833`) & `apply_multi_file_patch_to_real` (`agent_service.py:1983-2002`)**: Neither checks `revoked is False`, `status == "APPROVED"`, `task_id`, `repo_id`, `target_files`, `timestamp`, nor rejects synthetic approvals. A revoked or rejected approval can overwrite real repository files.
- **Bypass in `/api/agent/apply-patch` (`app.py:1712-1734`) & `apply_approved_patch` (`agent_service.py:2113-2122`)**: Accepts a raw client JSON boolean `"approved": true` and writes directly to the repository with `approved_fingerprint=None`.
- **Bypass in `/api/codebase/save-file` (`app.py:294-306`)**: Direct unapproved write to active repository using prefix-check `full_path.startswith(...)` (`code_service.py:167`), vulnerable to symlink escape and directory-prefix collision.
- **Synthetic approval conflation (`agent_service.py:2170`, `AgentStudio.jsx:343`, `agent_evaluation_v2.py:794,919,949`)**: Internal/automated identities (`sandbox_tester`, `evaluator`, `agent`, `system`, `developer_sandbox_run`) produce approval records indistinguishable from genuine human approvals and are accepted by `is_task_completed_verified`.
- **Incomplete invalidation (`agent_service.py:420-435, 763-770, 1046-1052, 1765-1780`)**: Re-synthesizing a patch or generating a repair proposal appends an audit event but leaves prior approval records with `status: "APPROVED", revoked: False` instead of explicitly marking them superseded/invalidated.

### 3.2 Patch Application & Filesystem Integrity (`patch_engine.py`, `agent_service.py`)
- **Ambiguous delimiter fingerprints (`patch_engine.py:510-523`)**: `compute_patch_fingerprint` and `compute_multi_patch_fingerprint` concatenate strings with `:` and `;`, risking ambiguity/collision instead of using a canonical JSON patch manifest with sorted keys.
- **In-memory fabricated hashes (`patch_engine.py:595, 752`; `agent_service.py:683, 967, 1911`)**: `after_sha256` is computed from in-memory strings instead of reading actual written file bytes from disk. Multi-file sandbox records set `before_sha256: None`.
- **Non-atomic writes (`patch_engine.py:445-456`)**: `safe_write_file` truncates and writes directly in-place instead of writing to a same-directory temporary file with `flush()` + `os.fsync()` + `os.replace()`.
- **Swallowed snapshot errors (`patch_engine.py:585-605, 719-741`)**: Exceptions during baseline or post-modification snapshot capture are silently ignored with `except Exception: pass` and fabricated `diff` dicts.
- **Text-mode snapshots (`patch_engine.py:475-487, 832-850`)**: Snapshots read/write UTF-8 text with `errors="replace"`, breaking byte-exact binary restoration and failing to verify restored bytes against original hashes.
- **Windows junction / ancestor symlink gaps (`patch_engine.py:117, 136, 313-366, 406-443`)**: `capture_repository_snapshot` omits `os.path.isjunction()` and `os.path.normcase()`; `safe_write_file` only checks the immediate parent directory rather than all ancestor directories inside `repo_root`.
- **Incomplete `record_hash` & unused `baseline_snapshot` (`patch_engine.py:627, 765, 989, 1094`)**: `record_hash` only hashes 5 header fields (excluding `applied_files`, `baseline_snapshot_hash`, `applied_timestamp`, `canonical_repo_root`). `validate_patch_application_record` ignores the `baseline_snapshot` parameter completely and does not detect duplicate normalized target paths.

### 3.3 QA Execution Security & Authenticity (`safe_executor.py`, `qa_engine.py`)
- **Repository-controlled script execution (`qa_engine.py:207-212, 500-502`; `safe_executor.py:311-369`)**: Both permit `npm test` and `npm run <script>`, allowing arbitrary command execution via repository `package.json`. `safe_executor.py` also permits `git` (arbitrary config hooks), `python -m <any_module>`, and unvalidated `pytest` flags (`-c`, `-o`, `-p`).
- **No structured runner schema**: Custom commands are accepted as raw strings rather than structured test runner configurations with strict argument schemas.
- **Isolation mislabeling (`safe_executor.py:27`, `qa_engine.py:57`)**: Reports `HOST_SUBPROCESS` instead of `HOST_SUBPROCESS_UNSANDBOXED`, and has no fail-closed isolation enforcement option (`require_isolation=True`).
- **Process tree cleanup (`safe_executor.py:186, 386`, `qa_engine.py:520`)**: Uses `subprocess.run(timeout=...)` without killing spawned child process trees on timeout.
- **Fabricated test pass counts (`qa_engine.py:539-544, 559-560`)**: For any non-pytest/non-unittest command (including `node --test` or unparseable output), `qa_engine.py` fabricates `passed = 1 if exit_code == 0 else 0`, violating test-count authenticity.
- **Incomplete evidence schema & premature timestamp (`qa_engine.py:428, 86-103`)**: Captures `timestamp` before subprocess execution instead of `started_at`/`completed_at`; lacks `stdout_sha256`, `stderr_sha256`, `working_directory`, `runner_config`, `process_outcome`, `evidence_schema_version`, and authentic execution registry.

### 3.4 Independent Completion Verification & Sandbox Separation (`agent_service.py`, `task_state_manager.py`)
- **Sandbox vs real-repo conflation (`agent_service.py:729-738, 1013-1026, 1953-1961`)**: Sandbox test execution sets `state = COMPLETED`, `final_status = "SUCCESS"`, `engineering_result = SUCCESS` even though the user's real repository was never modified.
- **Missing explicit outcome taxonomy (`task_state_manager.py:37-51`)**: Lacks `SANDBOX_VALIDATED`, `REPOSITORY_PATCH_APPLIED`, `ENGINEERING_SUCCESS`, `ENGINEERING_FAILURE`.
- **Verifier bypasses (`agent_service.py:1347-1635`)**:
  - Defaults missing `exit_code` to `0` (lines 1494, 1582).
  - Skips `task_id` / `repo_id` checks on `regression_results` if missing (lines 1547-1550).
  - Skips `test_type` check on `qa_results` if missing (line 1463) and never checks `test_type == "REGRESSION"` on `regression_results`.
  - Allows missing `timestamp` on approvals, QA results, and regression results.
  - Defaults missing `user` in approval to `"developer"` (line 1347).
  - Does not reject duplicate `evidence_id` shared between QA and regression.
  - Does not reject synthetic approvals.

### 3.5 Persistence, Concurrency, Repository Identity & UI (`task_state_manager.py`, `agent_service.py`, `app.py`, `AgentStudio.jsx`)
- **Silent repository fallback (`agent_service.py:2214-2223`)**: `_get_repo_path()` silently falls back to `sample_project` for any unregistered/unknown `repo_id`.
- **Hardcoded repo_id in repair (`repair_service.py:535`)**: `generate_repair_proposal()` hardcodes `repo_id = "sample_project"`.
- **In-memory version mutation before disk commit (`task_state_manager.py:698-723`)**: `save_task` increments `task_record["version"]` before `os.replace()` succeeds.
- **API & UI drift (`app.py:1740-1943`, `AgentStudio.jsx`)**:
  - `AgentStudio.jsx` sends `task_prompt` while `app.py` expects `task`/`prompt`.
  - Missing `/api/agent/tasks/<task_id>/revoke-approval` endpoint.
  - UI renders generic green `✅ COMPLETED` for sandbox-only runs and hardcodes green checks in Repair Pre-Validation & Regression cards even on failure.

---

## 4. Historical Benchmark Preservation Check
All 12 historical benchmark files in `backend/evaluation/results/agent_evaluations/` were inventoried and will remain strictly unmodified throughout Phase 4.2.4.3.

