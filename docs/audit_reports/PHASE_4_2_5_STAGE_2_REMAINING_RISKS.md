# DevPilot AI — Phase 4.2.5 Stage 2 Residual Risks & Security Boundary Analysis

**Date:** 2026-11-22  
**Scope:** Phase 4.2.5 Stage 2 Security Architecture & Runtime Environment  
**Status:** **STAGE 2 VERIFIED & SECURE (Residual Risks Documented for Stage 3 Planning)**

---

## 1. Executive Summary

Phase 4.2.5 Stage 2 successfully eliminated all application-level authorization bypasses, SYSTEM principal impersonation vectors, capability replay attacks, state corruption hazards, and concurrent race conditions in DevPilot AI.

This document formally records the explicit trust boundaries, physical host limitations, and architectural residual risks inherent to Python-level security controls, as well as recommendations for Phase 4.2.5 Stage 3.

---

## 2. Threat Model & Trust Boundaries

```
+-----------------------------------------------------------------------------------+
| HOST / OPERATING SYSTEM BOUNDARY                                                  |
| (OS permissions, file system ACLs, raw disk access, root/admin processes)         |
|                                                                                   |
|   +---------------------------------------------------------------------------+   |
|   | DEVPILOT AI PYTHON RUNTIME (Phase 4.2.5 Application Boundary)             |   |
|   |                                                                           |   |
|   |   +-----------------------+           +-------------------------------+   |   |
|   |   |     AuthService       |           |      TaskStateManager         |   |   |
|   |   | - IssuedSessionStore  |           | - SystemAuditCapability HMAC  |   |   |
|   |   | - RBAC Enforcement    |           | - Audit Event Provenance      |   |   |
|   |   | - Policy Verification |           | - Cross-Process File Lock     |   |   |
|   |   +-----------+-----------+           | - Atomic fsync & replace      |   |   |
|   |               |                       +---------------+---------------+   |   |
|   |               +---------------------------------------+                   |   |
|   +---------------------------------------------------------------------------+   |
+-----------------------------------------------------------------------------------+
```

### Trust Boundary Distinctions:
1. **Application-Level Integrity (In-Scope, Enforced):**
   - No untrusted or ordinary application code can forge SYSTEM capabilities, claim unverified human roles, replay single-use tokens, or corrupt task audit chains.
   - Any modification or tampering of on-disk JSON task records or capability stores is detected immediately upon read and fails closed (`AuditIntegrityError`).

2. **Operating System Boundary (Out-of-Scope for Python Application):**
   - Python code cannot defend against an attacker possessing OS root/administrator privileges who can manipulate memory via debuggers or alter disk files while simultaneously re-signing hashes with host-extracted keys.
   - Defense against root adversaries requires host-level OS hardening (e.g., TPM/SELinux/AppArmor, kernel write protection, file system encryption).

---

## 3. Residual Risks & Host Constraints

### Risk 1: In-Process Memory Boundary & CSPRNG Service Key
- **Description:** The `_internal_service_key` is generated at `TaskStateManager` initialization using `secrets.token_hex(32)`. Any module executing within the same Python process has physical access to process memory.
- **Impact:** If an un-sandboxed third-party dependency executes arbitrary Python bytecode in the backend process, it could theoretically inspect instance variables to obtain `_internal_service_key`.
- **Mitigation:**
  - Sandboxed execution is strictly enforced for agent tasks and untrusted patches via `SafeExecutor`.
  - Production backend processes must disallow arbitrary script execution in the main web server process.
  - Future improvement: Move capability signing to an isolated hardware security module (HSM) or dedicated microservice with separate OS process privileges.

### Risk 2: OS-Level File Locking Semantics (Windows vs POSIX)
- **Description:** Cross-process file locking uses `msvcrt.locking` on Windows and `fcntl.flock` on Linux/macOS. 
- **Impact:**
  - On Windows, mandatory locking applies; attempting to open or write to a locked file from another process fails immediately with `OSError` / `PermissionError` (handled safely with backoff retry in `_cross_process_file_lock`).
  - Across distributed network file systems (e.g., NFS, CIFS/SMB), file lock semantics can be flaky or non-atomic depending on server mount options.
- **Mitigation:**
  - DevPilot AI storage directories (`storage_dir`, `_sessions.json`, `_consumed_capabilities.json`) must reside on a local POSIX or NTFS filesystem, not on a network mount.
  - All critical lock acquisitions include exponential backoff and timeout fail-closed behavior (`ConcurrencyConflictError`).

### Risk 3: Disk Full & Storage Exhaustion
- **Description:** Atomic writes depend on creating a temporary sibling file (`.{name}.tmp.{nonce}`), writing contents, calling `os.fsync()`, and renaming via `os.replace()`.
- **Impact:** If the underlying disk partition runs out of inodes or free space during atomic write, the write fails.
- **Mitigation:**
  - Temp file creation is wrapped in `try/finally` to clean up incomplete `.tmp` files.
  - Existing primary files remain untouched if temp file creation fails.
  - Recommendation: Monitor host disk space and enforce quotas on task log directories.

### Risk 4: Legacy Task Migration Rollback & Backups
- **Description:** `migrate_v1_task_to_v2()` creates a `{task_id}.v1.bak` backup using exclusive creation flags. If the backup already exists, it is preserved without truncation.
- **Impact:** If an administrator attempts to migrate a task whose `.v1.bak` was manually corrupted or truncated by an external tool, migration fails closed (`AuditIntegrityError`).
- **Mitigation:**
  - Administrator must investigate corrupted backup files using `get_corrupted_task_for_diagnostics()`.
  - Manual backup manipulation outside of DevPilot AI APIs is strictly discouraged.

---

## 4. Recommendations for Phase 4.2.5 Stage 3

When Stage 3 (`backend/services/patch_engine.py`) is officially unlocked:
1. **Preserve Stage 2 Invariants:** Never bypass `TaskStateManager.verify_task_integrity()` or mint SYSTEM capabilities for patch operations.
2. **Strict Human Approval Enforcement:** Ensure all patch application steps require genuine human `ROLE_APPROVER` or `ROLE_SECURITY_ADMIN` authorization tokens validated via `AuthService`.
3. **Sandbox Isolation:** Ensure patch dry-runs and tests execute in isolated sandbox environments without network access and without write permissions to the `.diagnostic_access.jsonl` or `.consumed_capabilities.json` stores.
4. **Zero Weakened Tests:** Maintain 100% test pass rate across the full 717-test regression suite.

---

## 5. Formal Sign-off

- **Remediation Status:** Complete & Verified
- **Stage 2 Verdict:** **APPROVED**
- **Stage 3 Status:** **STRICTLY LOCKED**

