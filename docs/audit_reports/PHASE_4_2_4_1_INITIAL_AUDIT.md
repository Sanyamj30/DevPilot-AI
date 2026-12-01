# DevPilot AI — Phase 4.2.4.1 Initial Architecture & Vulnerability Audit

**Date:** November 16, 2026  
**Phase:** 4.2.4.1 — Final Security Corrections & Verification Integrity  
**Status:** AUDIT COMPLETE — IMPLEMENTATION READY  
**Workspace:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  

---

## 1. Executive Summary

This audit investigates seven specific security, verification, and persistence vulnerabilities identified in Phase 4.2.4:
1. **Permissive Legacy Audit Chaining & Silently Skipped Events** in `backend/services/task_state_manager.py`.
2. **Conditional and Permissive Audit Event Identity Validation** in `backend/services/task_state_manager.py`.
3. **Insecure, Non-Atomic Task Persistence & In-Place Record Overwrite** in `backend/services/task_state_manager.py`.
4. **Arbitrary Subprocess Execution & SafeExecutor Bypass in QA Custom Commands** in `backend/services/qa_engine.py`.
5. **Permissive Type Coercion & Incomplete Count Accounting in QA Evidence** in `backend/services/agent_service.py` and `backend/services/qa_engine.py`.
6. **Non-Transactional Approval Revocation & Partial State Inconsistencies** in `backend/services/agent_service.py`.
7. **Time-of-Check to Time-of-Use (TOCTOU) & Unrevalidated Filesystem Writes** in `backend/services/patch_engine.py`.

Each vulnerability was audited directly against the production source code and traced across cross-component interactions.

---

## 2. Detailed Vulnerability Analyses

### Bug 1: Reject Legacy and Incomplete Audit Chains (CRITICAL)

- **Exact File:** `backend/services/task_state_manager.py`
- **Function & Line Numbers:** `verify_audit_chain()`, lines 339–344
- **Vulnerable Code:**
  ```python
  # Check for legacy unhashed events
  if "event_hash" not in event:
      if not event.get("action") or not event.get("timestamp"):
          return False, f"Malformed audit evidence at index {idx}: missing mandatory action or timestamp."
      continue
  ```
- **Root Cause:**
  The verifier includes a backward-compatibility bypass that skips cryptographic validation for any event lacking `event_hash` as long as it has `action` and `timestamp`. This creates a gaping bypass where malicious or corrupted events without cryptographic hashes are silently accepted as part of a "verified" chain.
- **Reproduction Method:**
  Create an audit trail with a genesis event and append an unhashed event `{"action": "ANY_ACTION", "timestamp": time.time()}`. Call `verify_audit_chain(task)`.
- **Actual Behavior:**
  Returns `(True, "Audit chain verified intact...")`.
- **Expected Behavior:**
  Returns `(False, "Audit event at index 1 is missing mandatory 'event_hash'")`. Every event must have a valid SHA-256 hash.
- **Proposed Minimal Correction:**
  Remove the `if "event_hash" not in event:` bypass completely. Enforce strict, fail-closed validation on all 15 required fields: `event_id`, `sequence`, `timestamp`, `timestamp_iso`, `action`, `actor`, `from_state`, `to_state`, `event_type`, `policy_outcome`, `task_id`, `repo_id`, `prev_event_hash`, `event_hash`, and `details`. Reject legacy unhashed events, mixed chains, and unknown enum values without coercion.
- **Regression Tests Required:**
  - `test_valid_fully_hashed_chain_passes`
  - `test_legacy_unhashed_event_fails`
  - `test_mixed_hashed_unhashed_chain_fails`
  - `test_missing_mandatory_fields_fail`
  - `test_invalid_event_type_or_policy_outcome_fails`

---

### Bug 2: Enforce Mandatory Audit Event Identity (CRITICAL)

- **Exact File:** `backend/services/task_state_manager.py`
- **Function & Line Numbers:** `build_audit_event()` (lines 273–314), `verify_audit_chain()` (lines 356–363), `transition_state()` (lines 441–493)
- **Vulnerable Code:**
  ```python
  ev_tid = event.get("task_id")
  if ev_tid and task_id and ev_tid != task_id:
      return False, f"Audit event task mismatch at index {idx}: expected '{task_id}', found '{ev_tid}'."

  ev_rid = event.get("repo_id")
  if ev_rid and repo_id and ev_rid != repo_id:
      return False, f"Audit event repository mismatch at index {idx}: expected '{repo_id}', found '{ev_rid}'."
  ```
- **Root Cause:**
  Identity comparisons use conditional truthiness (`if ev_tid and task_id:`). If an event omits `task_id` or `repo_id` (or if `task_id` is empty), the mismatch check is silently skipped. In `build_audit_event()`, empty string defaults are permitted.
- **Reproduction Method:**
  Construct an audit event where `task_id=""` or `repo_id=""`. Compute a valid SHA-256 hash over the canonical fields and append to `task["audit_trail"]`. Run `verify_audit_chain(task)`.
- **Actual Behavior:**
  Verification passes because missing identifiers bypass the conditional equality check.
- **Expected Behavior:**
  Verification fails immediately because `task_id` and `repo_id` are mandatory, non-empty, and must strictly match the containing task.
- **Proposed Minimal Correction:**
  In `build_audit_event()`, require valid non-empty strings for `task_id`, `repo_id`, `actor`, and `action` (raise `ValueError` if missing or whitespace-only). In `verify_audit_chain()`, check that `task_id` and `repo_id` are present and non-empty on both the task and every event, and enforce strict equality `ev_tid == task_id` and `ev_rid == repo_id`.
- **Regression Tests Required:**
  - `test_missing_task_id_in_event_fails`
  - `test_missing_repo_id_in_event_fails`
  - `test_foreign_task_id_in_event_fails`
  - `test_foreign_repo_id_in_event_fails`
  - `test_valid_hash_with_wrong_task_id_fails`

---

### Bug 3: Secure Task Persistence and Audit History (CRITICAL)

- **Exact File:** `backend/services/task_state_manager.py`
- **Function & Line Numbers:** `save_task()` (lines 494–502), `get_task()` (lines 503–513)
- **Vulnerable Code:**
  ```python
  def save_task(self, task_record: Dict[str, Any]):
      task_id = task_record.get("task_id")
      if not task_id:
          return
      file_path = os.path.join(self.storage_dir, f"{task_id}.json")
      with open(file_path, "w", encoding="utf-8") as f:
          json.dump(task_record, f, indent=2)
  ```
- **Root Cause:**
  1. No pre-save validation: An existing task record can be overwritten with corrupted, altered, or deleted historical events without checking against the existing file.
  2. Non-atomic writes: `open(file_path, "w")` truncates the file before writing, risking data loss or zero-byte corrupted files if the process or disk fails mid-write.
  3. No load-time validation: `get_task()` parses JSON and returns whatever dictionary is on disk without validating the audit chain or checking structure.
- **Reproduction Method:**
  1. Create a task and save it.
  2. Mutate an earlier audit event in memory and call `save_task(task)`.
  3. Notice the corrupted record overwrites the valid historical record on disk without error.
- **Actual Behavior:**
  Corrupted task is saved, overwriting existing audit history.
- **Expected Behavior:**
  `save_task()` loads the existing file, verifies its audit chain, verifies task and repo identity, verifies historical events are preserved and unmodified, verifies new events append to the chain, and writes atomically using a temporary file and `os.replace()`. `get_task()` validates the audit chain upon loading.
- **Proposed Minimal Correction:**
  1. In `save_task()`: If the file exists, load the existing record. Validate its audit chain. Verify that every existing event is preserved identically (index, event_id, event_hash). Verify the new audit trail is a strict valid extension. Write to temporary file in the same directory (`.tmp`), flush and `fsync`, then atomically replace with `os.replace()`.
  2. In `get_task()`: Validate JSON structure, verify `task_id` matches filename and content, verify audit chain via `verify_audit_chain()`, and surface corruption explicitly.
- **Regression Tests Required:**
  - `test_valid_save_and_reload`
  - `test_save_rejects_historical_event_modification`
  - `test_save_rejects_historical_event_deletion`
  - `test_save_rejects_historical_event_reordering`
  - `test_atomic_write_preserves_original_on_failure`
  - `test_get_task_surfaces_corruption`

---

### Bug 4: Restrict Custom QA Command Execution (CRITICAL)

- **Exact File:** `backend/services/qa_engine.py`
- **Function & Line Numbers:** `run_tests()`, lines 308–310, lines 331–338
- **Vulnerable Code:**
  ```python
  if custom_command:
      cmd = custom_command.split()
      cmd_str = custom_command
  ...
  proc = subprocess.run(
      cmd,
      cwd=workspace_dir,
      capture_output=True,
      text=True,
      timeout=timeout,
      env=safe_env
  )
  ```
- **Root Cause:**
  When `custom_command` is provided, `QAEngine.run_tests()` splits the command string on whitespace (`.split()`) and directly passes it to `subprocess.run()`. It completely ignores `ALLOWED_TEST_BINARIES`, does not validate the executable against an allowlist, does not check for dangerous command options (like `python -c` arbitrary code execution), does not check for chaining or shell metacharacters, and does not validate the working directory boundaries.
- **Reproduction Method:**
  Call `qa_engine.run_tests(workspace_dir, custom_command="python -c import(os).system('calc')")` or `custom_command="cmd.exe /c whoami"`.
- **Actual Behavior:**
  Arbitrary commands and code execute outside SafeExecutor controls.
- **Expected Behavior:**
  `QAEngine` rejects arbitrary executables, rejects shell metacharacters (`&&`, `;`, `|`, `>`, `<`, `$`, backticks), rejects `python -c`, enforces allowed test binaries (`python`, `pytest`, `npm`, `npx`), validates workspace directory containment, sanitizes the environment, and reports execution failure honestly as a policy rejection.
- **Proposed Minimal Correction:**
  Implement strict command parsing and validation in `QAEngine`:
  1. Reject non-string, empty, or whitespace commands.
  2. Reject shell chaining operators (`&&`, `||`, `;`, `|`, `>`, `<`, `$`, `` ` ``, `\n`).
  3. Parse arguments safely using `shlex.split()`.
  4. Validate that the base binary is strictly within `{"python", "pytest", "npm", "npx"}`.
  5. If binary is `python`, reject `-c` (code execution flag), `-m pip`, `-m http.server`, etc.; only allow `-m pytest` or `-m unittest` or script files within the workspace.
  6. Reject script files (`.bat`, `.cmd`, `.ps1`, `.sh`).
  7. Validate that `workspace_dir` exists, is a directory, and has no traversal or symlink escapes.
  8. Return `QATestReport(status="ERROR", exit_code=-1, verification_notes="Command execution blocked by security policy: ...")`.
- **Regression Tests Required:**
  - `test_custom_command_python_c_rejected`
  - `test_custom_command_cmd_exe_rejected`
  - `test_custom_command_powershell_rejected`
  - `test_custom_command_curl_wget_rejected`
  - `test_custom_command_chaining_operators_rejected`
  - `test_custom_command_valid_pytest_allowed`
  - `test_custom_command_workspace_traversal_rejected`

---

### Bug 5: Strict QA Evidence Types and Count Accounting (HIGH)

- **Exact File:** `backend/services/agent_service.py` (lines 1404–1440, lines 1482–1510) and `backend/services/qa_engine.py` (lines 174–216, lines 345–356)
- **Vulnerable Code:**
  ```python
  # agent_service.py
  exec_c = int(qa["executed_tests_count"])
  passed_c = int(qa["passed_count"])
  fail_c = int(qa["failed_count"])
  err_c = int(qa["error_count"])
  ```
- **Root Cause:**
  1. In Python, `isinstance(True, int)` is `True` and `int(True) == 1`. Type coercion and loose numeric checks accept boolean values, float values (`1.0`), and numeric strings (`"5"`).
  2. `QAEngine` and the completion verifier do not account for skipped tests (`skipped_count`). If all tests in a test suite are skipped, `failed == 0` and `error == 0`, which could be classified as `PASSED` without any positive test execution having verified behavioral correctness.
- **Reproduction Method:**
  1. Pass `qa_results = {"executed_tests_count": True, "passed_count": True, "failed_count": 0, "error_count": 0}`.
  2. Notice it is accepted because `int(True) == 1`.
  3. Pass a test report where 5 tests were skipped, 0 passed, 0 failed, 0 errors, with `status: "PASSED"`. Notice zero tests actually passed.
- **Actual Behavior:**
  Type coercion accepts non-integer values; all-skipped suites can pass.
- **Expected Behavior:**
  Reject boolean, string, and float types with strict `type(val) is int`. Enforce that `passed_count >= 1`. Account for `skipped_count`. Reject suites where all tests were skipped.
- **Proposed Minimal Correction:**
  1. In `agent_service.py`: Enforce strict type validation: `if type(val) is not int or isinstance(val, bool): return make_fail_result(...)`. Enforce count conservation: $\text{exec\_c} == \text{passed\_c} + \text{fail\_c} + \text{err\_c}$. Require $\text{passed\_c} \ge 1$.
  2. In `qa_engine.py`: Extract `skipped_count` from test runner outputs. Add `skipped_count` to `QATestReport`. If all discovered tests are skipped ($\text{passed} == 0$), set status to `SKIPPED` rather than `PASSED`.
- **Regression Tests Required:**
  - `test_qa_boolean_counts_rejected`
  - `test_qa_numeric_string_counts_rejected`
  - `test_qa_float_counts_rejected`
  - `test_qa_all_skipped_suite_fails_completion`
  - `test_qa_mixed_passed_and_skipped_suite_handled`

---

### Bug 6: Make Approval Revocation Transactional (HIGH)

- **Exact File:** `backend/services/agent_service.py`
- **Function & Line Numbers:** `revoke_approval()`, lines 510–560
- **Vulnerable Code:**
  ```python
  latest_appr = approvals[-1]
  latest_appr["revoked"] = True
  latest_appr["revoked_by"] = user
  latest_appr["revocation_reason"] = reason
  latest_appr["revocation_timestamp"] = time.time()
  # Transition state attempted after in-place mutation
  ```
- **Root Cause:**
  `latest_appr` in `task_record["approvals"]` is mutated in-place before verifying that the state transition succeeds and before checking preconditions (e.g., active approval status, matching repository, matching fingerprint, authorized user). If `transition_state()` fails, the task is left in a corrupted state with a revoked approval but no valid lifecycle state transition.
- **Reproduction Method:**
  Call `revoke_approval()` on a task that is in an invalid lifecycle state (e.g. `CANCELLED` or `COMPLETED`), or provide an invalid user. Observe that `task["approvals"][-1]["revoked"]` becomes `True` even though the transition fails.
- **Actual Behavior:**
  In-memory record is corrupted with partial revocation on failure.
- **Expected Behavior:**
  Revocation is transactional: validate preconditions on a deep-copied task record, execute transition and approval update together, persist atomically, and ensure the original record is untouched if any step fails.
- **Proposed Minimal Correction:**
  Refactor `revoke_approval()` to:
  1. Validate task existence and identity.
  2. Validate caller authorization and non-empty revocation reason.
  3. Verify current audit chain integrity.
  4. Locate active approval (`status == "APPROVED"` and `revoked is False`).
  5. Validate lifecycle state (`TaskState.APPROVED`, `TaskState.EXECUTING`, `TaskState.TESTING`, `TaskState.REPAIR_REVIEW`).
  6. Clone task record via `copy.deepcopy()`.
  7. Apply transition to `AWAITING_APPROVAL` with `action="REVOKE_APPROVAL"` and `policy_outcome=PolicyOutcome.BLOCKED_SAFE_TERMINATION`.
  8. Update approval record on cloned task.
  9. Persist atomically via `save_task()`.
  10. Return success only when persistence succeeds; on any failure, leave original record untouched.
- **Regression Tests Required:**
  - `test_revoke_approval_success`
  - `test_revoke_approval_invalid_state_preserves_task`
  - `test_revoke_approval_empty_user_or_reason_rejected`
  - `test_revoke_approval_already_revoked_rejected`
  - `test_revoke_approval_persistence_failure_preserves_task`

---

### Bug 7: Revalidate Filesystem Security at the Actual Write (HIGH)

- **Exact File:** `backend/services/patch_engine.py`
- **Function & Line Numbers:** `resolve_safe_write_path()` (lines 260–358), `apply_patch_to_repository()` (lines 465–503), `apply_multi_file_patch()` (lines 638–642), `rollback_patch()` (lines 707–744)
- **Vulnerable Code:**
  ```python
  # Path checked early:
  abs_target = self.resolve_safe_write_path(target_rel_path, repo_root, must_exist=True)
  ...
  # Later written without checking if symlink was introduced in between:
  with open(abs_target, "w", encoding="utf-8") as f_out:
      f_out.write(new_content)
  ```
- **Root Cause:**
  Time-of-Check to Time-of-Use (TOCTOU): between calling `resolve_safe_write_path()` and the subsequent `open(..., "w")`, an external process or symlink could replace the target file or its parent directory. Standard `open(abs_target, "w")` follows symlinks by default.
- **Reproduction Method:**
  Resolve path for a file, then replace the target file with a symlink pointing outside the repository before opening for write.
- **Actual Behavior:**
  File write follows symlink and writes outside the repository root.
- **Expected Behavior:**
  Write operation re-validates that the target is not a symlink immediately before write, verifies parent directory canonical containment, and uses no-follow file creation flags (`os.O_NOFOLLOW` / `os.open` with `O_CREAT | O_WRONLY | O_TRUNC`) to prevent following symlinks.
- **Proposed Minimal Correction:**
  Implement `safe_write_file(abs_target, content, repo_root)` helper in `PatchEngine`:
  1. Re-validate canonical ancestor containment of `os.path.dirname(abs_target)`.
  2. Reject if `os.path.islink(abs_target)` or if `os.path.islink(os.path.dirname(abs_target))`.
  3. On Windows, check for reparse points.
  4. Open file descriptor with `os.O_WRONLY | os.O_CREAT | os.O_TRUNC` and `getattr(os, "O_NOFOLLOW", 0)`.
  5. Wrap file descriptor with `open(fd, "w", encoding="utf-8")`, write content, flush and `os.fsync(fd)`.
  6. Apply uniformly across single-file patch, multi-file patch, rollback, and snapshot creation.
- **Regression Tests Required:**
  - `test_write_revalidation_rejects_symlink_target`
  - `test_write_revalidation_rejects_symlinked_parent`
  - `test_rollback_revalidates_safe_path`
  - `test_safe_write_normal_file_succeeds`

---

## 3. Implementation Order & Strategy

1. **TaskStateManager**: Fix Bug 1 (strict fail-closed audit chain) & Bug 2 (mandatory identity) & Bug 3 (atomic validated persistence).
2. **QAEngine**: Fix Bug 4 (secure custom commands & allowlists).
3. **AgentService & QAEngine**: Fix Bug 5 (strict typing & count accounting) & Bug 6 (transactional approval revocation).
4. **PatchEngine**: Fix Bug 7 (atomic write-boundary revalidation).
5. **New Test Suite**: Build `tests/test_phase_4_2_4_1_final_security_corrections.py`.
6. **Verification & Regression**: Run all test suites in prescribed order.
7. **Reports**: Author `PHASE_4_2_4_1_FINAL_SECURITY_CORRECTIONS_REPORT.md` and `PHASE_4_2_4_1_BUG_TRACKER.md`.

