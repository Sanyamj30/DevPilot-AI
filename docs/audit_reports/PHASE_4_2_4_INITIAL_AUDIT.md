# DevPilot AI — Phase 4.2.4 Initial Repository Audit & Vulnerability Reproduction

**Date:** 2026-11-16  
**Auditor:** DevPilot AI System Engineering  
**Scope:** Root-cause inspection and reproduction of 7 security, verification, and audit vulnerabilities identified in Phase 4.2.3.  
**Repository Root:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`

---

## 1. Executive Summary

A comprehensive architectural and source-code audit was conducted across the mandatory services:
- `backend/services/patch_engine.py`
- `backend/services/agent_service.py`
- `backend/services/qa_engine.py`
- `backend/services/task_state_manager.py`
- `backend/services/safe_executor.py`
- `backend/evaluation/agent_evaluation_v2.py`
- Existing test suites in `tests/`

The audit confirms that while Phase 4.2.3 introduced cryptographic records and basic schema checks, critical vulnerabilities remain in:
1. Path resolution inconsistency and symlink write escapes.
2. Silent exceptions and over-broad directory exclusions in repository snapshots.
3. Permissive revocation checking and missing approval lifecycle controls.
4. Permissive inequality in QA test count validation.
5. Verification bypass via caller argument (`regression_applicable=False`).
6. Permissive optionality in structured security audit schema validation.
7. Absence of cryptographic chain verification in audit history persistence.

Below is the complete analysis and reproduction for each of the seven bugs.

---

## 2. Bug 1: Inconsistent Filesystem Write Paths & Symlink Escapes

### Vulnerable Source Locations
- `backend/services/patch_engine.py`:
  - `validate_safe_path()` (Lines 164–184)
  - `apply_patch_to_repository()` (Lines 283–293, 323–327)
  - `validate_multi_file_patches()` (Lines 381–395)
  - `apply_multi_file_patch()` (Lines 468–474)
  - `rollback_patch()` (Lines 536–543, 574–576)

### Root Cause Analysis
In `validate_safe_path()`, `candidate = os.path.join(abs_root, target_rel_path)` is checked with `os.path.islink(candidate)`. However:
1. If a *parent directory* of `candidate` is a symlink or junction pointing outside the repository root (e.g. `services -> /outside`), `islink(candidate)` returns `False`.
2. More critically, `apply_patch_to_repository()`, `validate_multi_file_patches()`, `apply_multi_file_patch()`, and `rollback_patch()` **do not invoke `validate_safe_path()` at all**! Instead, they perform a raw `os.path.abspath(os.path.join(abs_root, target_rel_path))` and check `os.path.commonpath([abs_root, abs_target]) == abs_root`. Because `os.path.abspath` does not resolve symlinks, a symlinked file or directory inside the repo pointing to an external file (e.g. `/etc/passwd` or `C:\Windows\System32\drivers\etc\hosts`) passes the `commonpath` check.
3. The subsequent `open(abs_target, "w")` writes directly through the symlink to the external target.
4. On Windows, cross-drive traversal (e.g. `repo_root` on `C:`, target on `D:`) causes `os.path.commonpath` to raise unhandled `ValueError: Paths don't have the same drive`.

### Reproduction Steps
1. Create a repository root directory `repo_dir`.
2. Inside `repo_dir`, create a symlink or directory junction `external_link` pointing to a folder outside `repo_dir`.
3. Target a patch to `external_link/victim.py`.
4. Call `apply_patch_to_repository(..., target_rel_path="external_link/victim.py", ...)`.
5. **Actual Behavior:** The `abspath` + `commonpath` check passes because `abspath` does not resolve the link. The file outside the repository is overwritten.
6. **Expected Secure Behavior:** Path canonicalization using `realpath` resolves the true target. If any component or parent directory escapes `canonical_root`, the operation must immediately raise a path security violation and abort without writing any bytes.

### Severity: CRITICAL

---

## 3. Bug 2: Incomplete and Non-Fail-Closed Filesystem Snapshots

### Vulnerable Source Locations
- `backend/services/patch_engine.py`:
  - `capture_repository_snapshot()` (Lines 55, 72, 90–96)
  - `compare_repository_snapshots()` (Lines 99–118)

### Root Cause Analysis
1. Line 72 uses a broad exclusion: `dirs[:] = [d for d in dirs if d not in ignored and not d.startswith(".")]`. This indiscriminately prunes all hidden directories, including critical project configuration directories such as `.github/workflows`, `.circleci`, `.devcontainer`, and `.vscode`.
2. Lines 90–96 contain:
   ```python
   try:
       with open(full_path, "rb") as f:
           f_bytes = f.read()
       snapshot[rel_path] = hashlib.sha256(f_bytes).hexdigest()
   except Exception:
       pass
   ```
   If a file cannot be read due to file permissions, locking, or I/O errors, it is silently ignored without marking the snapshot as incomplete.
3. An attacker or corrupted environment could leave unreadable or unauthorized modified files undetected, yet the snapshot would still return a valid-looking dictionary, allowing tasks to falsely pass completion verification.

### Reproduction Steps
1. In a test repository, create `.github/workflows/deploy.yml`.
2. Take a snapshot.
3. Modify `.github/workflows/deploy.yml`.
4. Take a current snapshot and compare.
5. **Actual Behavior:** `.github` is excluded by `not d.startswith(".")`. Changes to CI/CD workflows are completely invisible to the snapshot engine.
6. Also, simulate an unreadable file. The file is silently skipped and `snapshot` contains no record of error.
7. **Expected Secure Behavior:** `.github` and non-ignored hidden config files are captured. If any file cannot be read, the snapshot is marked `is_complete=False` with an `unreadable_files` list. Any incomplete snapshot must cause `is_task_completed_verified()` to fail with `NOT_VERIFIABLE`.

### Severity: CRITICAL

---

## 4. Bug 3: Strict Human Approval and Revocation Integrity

### Vulnerable Source Locations
- `backend/services/agent_service.py`:
  - `approve_task()` (Lines 480–508)
  - `approve_multi_file_task()` (Lines 1560–1594)
  - `is_task_completed_verified()` (Lines 1212–1240)

### Root Cause Analysis
1. In `is_task_completed_verified()`:
   ```python
   if latest_appr.get("revoked") is True:
       return make_fail_result("HUMAN_APPROVAL", "Approval decision has been revoked.")
   ```
   If the `revoked` field is missing, `None`, or an unexpected type, the condition evaluates to `False` and the approval is accepted!
2. The approval record structure in `approve_task` has no cryptographic signature or record hash binding.
3. There is no official `revoke_approval(task_id, user, reason)` method in `agent_service.py` to enforce an immutable, auditable state transition from `APPROVED` to a revoked state.
4. A malformed approval record with missing fields (e.g., missing `revoked` flag or missing `user`) can bypass validation.

### Reproduction Steps
1. Construct an approval record: `{"status": "APPROVED", "task_id": tid, "repo_id": rid, "patch_fingerprint": fp}` where `"revoked"` is omitted.
2. Later, set `"revoked": "true"` (string) or delete the field.
3. **Actual Behavior:** Because `latest_appr.get("revoked") is True` checks for exact boolean `True`, anything other than boolean `True` (such as missing field) passes.
4. **Expected Secure Behavior:** Approval records must explicitly have `revoked: False` (strict boolean). All 11 approval invariants must be verified. A dedicated `revoke_approval()` method must record revocation in the task audit trail and invalidate subsequent verification.

### Severity: HIGH

---

## 5. Bug 4: Strict QA Evidence Validation & Count Consistency

### Vulnerable Source Locations
- `backend/services/agent_service.py`:
  - `is_task_completed_verified()` (Lines 1307–1322)
- `backend/services/qa_engine.py`:
  - `QATestReport` and `run_tests()` (Lines 355–400)

### Root Cause Analysis
In `agent_service.py` line 1321:
```python
if exec_c < (passed_c + fail_c + err_c) or passed_c <= 0:
    return make_fail_result("TARGETED_QA", ...)
```
Notice that it only checks `exec_c < sum`. If `exec_c > (passed_c + fail_c + err_c)`, it **passes**!
For example:
- `executed_tests_count = 10`
- `passed_count = 5`
- `failed_count = 0`
- `error_count = 0`
Here, `10 < 5` is `False`. 5 test results are completely missing or unaccounted for, yet the verifier treats this as a valid pass!
Furthermore:
- Negative counts (e.g. `failed_count = -1`) are not rejected.
- Missing mandatory fields are defaulted with `.get(..., 0)` rather than failing closed when the field is absent.

### Reproduction Steps
1. Create a task with `qa_results`:
   ```python
   {
       "evidence_id": "qaev_1", "task_id": tid, "repo_id": rid,
       "status": "PASSED", "executed_tests_count": 10,
       "passed_count": 5, "failed_count": 0, "error_count": 0,
       "exit_code": 0, "patch_fingerprint": fp
   }
   ```
2. Verify task.
3. **Actual Behavior:** The check `10 < 5` is False, so the verifier accepts the record as passing!
4. **Expected Secure Behavior:** Strict equality is mandatory: `executed_tests_count == passed_count + failed_count + error_count`. In addition, `executed_tests_count > 0`, `passed_count > 0`, `failed_count == 0`, `error_count == 0`, and `exit_code == 0`.

### Severity: HIGH

---

## 6. Bug 5: Regression Verification and Exemption Bypass

### Vulnerable Source Locations
- `backend/services/agent_service.py`:
  - `is_task_completed_verified()` (Lines 971, 1340, 1402–1408)

### Root Cause Analysis
In `agent_service.py`:
```python
def is_task_completed_verified(
    self,
    task_id: str,
    ...,
    regression_applicable: bool = True
) -> VerificationResult:
...
    if regression_applicable:
        ...
    else:
        criteria_results["FULL_REGRESSION_EVIDENCE"] = {
            "name": "FULL_REGRESSION_EVIDENCE",
            "status": CriterionStatus.NOT_APPLICABLE,
            "evidence_reference": None,
            "explanation": "Regression testing marked not applicable by caller."
        }
```
If any caller passes `regression_applicable=False`, the verifier marks `FULL_REGRESSION_EVIDENCE` as `NOT_APPLICABLE` and does not add it to `failed_criteria`.
As a result, a caller can completely bypass regression testing without providing any `RegressionExemptionRecord` or authorization!

### Reproduction Steps
1. Create a task with valid single-file patch and targeted QA results, but **no** regression test evidence and **no** exemption record.
2. Call `agent.is_task_completed_verified(task_id, regression_applicable=False)`.
3. **Actual Behavior:** Verification returns `verified=True`, `engineering_result="SUCCESS"`.
4. **Expected Secure Behavior:** The caller must NOT be able to disable regression verification via a parameter. The parameter `regression_applicable` must be deprecated/ignored or strictly require an authorized `RegressionExemptionRecord`. Every task must satisfy either Option A (genuine passing regression execution) or Option B (explicit, authorized structured exemption).

### Severity: CRITICAL

---

## 7. Bug 6: Mandatory Structured Security Audit Schema

### Vulnerable Source Locations
- `backend/services/agent_service.py`:
  - `is_task_completed_verified()` (Lines 1410–1463)
- `backend/services/task_state_manager.py`:
  - `AuditEvent` dataclass (Lines 214–230)
  - `transition_state()` (Lines 342–355)

### Root Cause Analysis
In `agent_service.py`:
```python
ev_type = event.get("event_type")
pol_outcome = event.get("policy_outcome")

if ev_type and ev_type not in valid_event_types:
    return make_fail_result(...)
if pol_outcome and pol_outcome not in valid_policy_outcomes:
    return make_fail_result(...)
if event.get("task_id") and event.get("task_id") != task_id:
    return make_fail_result(...)
```
Notice the `if ev_type` and `if pol_outcome` guards!
If an event completely omits `event_type`, `policy_outcome`, `task_id`, `repo_id`, or `event_id`, the checks are skipped!
A completely anonymous or unstructured event passes verification without error.

### Reproduction Steps
1. Append an audit entry `{"action": "UNKNOWN_ACTION", "timestamp": time.time()}` to `task["audit_trail"]`.
2. Run `is_task_completed_verified(task_id)`.
3. **Actual Behavior:** Because `ev_type` and `pol_outcome` are None, the checks pass.
4. **Expected Secure Behavior:** Enforce strict mandatory fields: `event_id`, `event_type`, `policy_outcome`, `task_id`, `repo_id`, `timestamp`, `actor`, `action`. If any mandatory field is missing, malformed, or contains an unknown enum, fail closed immediately.

### Severity: HIGH

---

## 8. Bug 7: Tamper-Evident Audit History & Hash Chaining

### Vulnerable Source Locations
- `backend/services/task_state_manager.py`:
  - `save_task()` (Lines 360–368)
  - `get_task()` (Lines 370–379)
  - `transition_state()` (Lines 305–359)
- `backend/services/agent_service.py`:
  - `is_task_completed_verified()` (Lines 1410–1464)

### Root Cause Analysis
Tasks are persisted to disk as raw JSON files via `json.dump(task_record, f, indent=2)`.
1. There is no cryptographic link between audit events: no sequence number, no `prev_event_hash`, and no `event_hash`.
2. An attacker or corrupted script can modify an audit event, delete a security intercept event, insert a fake approval event, or reorder events.
3. When `get_task()` loads the task or when `is_task_completed_verified()` checks the audit trail, there is no integrity check to verify whether the audit history was tampered with.

### Reproduction Steps
1. Create a task with 3 state transitions (`CREATED -> PLANNING -> AWAITING_APPROVAL`).
2. Directly modify the disk file `task_*.json` to delete the second audit event or edit its `action` to `AUTHORIZED_BYPASS`.
3. Reload task via `get_task()` and run verification.
4. **Actual Behavior:** The tampering is undetected.
5. **Expected Secure Behavior:** Implement cryptographic hash chaining (`prev_event_hash`, deterministic `event_hash`, sequence numbers). Provide `verify_audit_chain()`. If an event was modified, deleted, inserted, or reordered, `verify_audit_chain()` returns `False` and completion verification fails closed.

### Severity: HIGH

---

## 9. Action Plan

| Bug ID | Title | Priority | Target File(s) |
|---|---|---|---|
| **BUG 1** | Secure Filesystem Write Paths | CRITICAL | `backend/services/patch_engine.py` |
| **BUG 2** | Complete and Fail-Closed Filesystem Snapshots | CRITICAL | `backend/services/patch_engine.py` |
| **BUG 3** | Strict Human Approval & Revocation Integrity | HIGH | `backend/services/agent_service.py` |
| **BUG 4** | Strict QA Evidence Validation | HIGH | `backend/services/agent_service.py`, `qa_engine.py` |
| **BUG 5** | Regression Verification & Exemption Bypass | CRITICAL | `backend/services/agent_service.py` |
| **BUG 6** | Mandatory Structured Security Audit Schema | HIGH | `backend/services/agent_service.py`, `task_state_manager.py` |
| **BUG 7** | Tamper-Evident Audit History | HIGH | `backend/services/task_state_manager.py`, `agent_service.py` |

Implementation will proceed strictly in accordance with Phase 4.2.4 requirements.

