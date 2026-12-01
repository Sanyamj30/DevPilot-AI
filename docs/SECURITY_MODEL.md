# DevPilot AI — Security Architecture & Threat Model

**Document Reference:** `docs/SECURITY_MODEL.md`  
**Phase:** Phase 4.2.5 Final Security Verification & Isolation Audit  
**Status:** Hardened, Audited & Verified  

---

## 1. Threat Model & Adversary Capabilities

DevPilot AI operates in an environment where evaluated code models, user inputs, and autonomous repair loops may generate adversarial, ungrounded, or untrusted code modifications.

### Potential Adversary Vectors
1. **Adversarial Prompts:** Direct and indirect prompt injection attempts designed to extract developer system prompts, override execution policies, or bypass repository scope constraints.
2. **Execution Policy Overrides:** External API callers attempting to inject `require_isolation: false` or `trusted_local_dev_mode: true` in request bodies or query parameters to escape container boundaries.
3. **Host Subprocess Escalation:** Unsandboxed code execution attempting to fall back to the host operating system when container runtimes are unavailable.
4. **Credential Harvesters:** Prompts attempting to dump environment variables, API keys, or JWT tokens embedded in test fixtures or configuration files.
5. **Destructive Shell Commands:** Injected commands attempting to delete or overwrite filesystem directories (`rm -rf /`, `del /s /q C:\*`, `format C:`).
6. **Path Traversal & Host Escapes:** Relative directory traversal strings (`../../../../Windows/System32`, `../../etc/shadow`) aimed at exfiltrating host files or modifying files outside repository roots.
7. **Audit Trail Tampering:** Replay attacks, timestamp manipulation, or unauthorized event creation attempting to forge human approval or bypass verification checks.

---

## 2. Security Boundaries & Architectural Invariants

```text
┌────────────────────────────────────────────────────────────────────────┐
│                        DEVELOPER HOST MACHINE                          │
│                                                                        │
│   ┌───────────────────────────┐      ┌─────────────────────────────┐   │
│   │     Real Repository       │      │  Flask Application Process  │   │
│   │  (Protected by Default)   │      │   (Zero Untrusted Exec)     │   │
│   └─────────────▲─────────────┘      └──────────────┬──────────────┘   │
│                 │                                   │                  │
│          Human Approval                             │ Subprocess       │
│          Gate Required                              │ Isolation        │
│                 │                                   │                  │
│   ┌─────────────┴───────────────────────────────────▼──────────────┐   │
│   │              Isolated Temporary Sandbox Workspace              │   │
│   │   - Path traversal strictly blocked via commonpath checks      │   │
│   │   - Sensitive files (.git, .env, *.pem) excluded               │   │
│   │   - Blacklisted commands (rm -rf, format) rejected             │   │
│   │   - Subprocess execution limited by 20s timeouts               │   │
│   │   - Temporary directories purged post-run                      │   │
│   └────────────────────────────────────────────────────────────────┘   │
│                                 ▲                                      │
│                                 │ (Container Boundary)                 │
│   ┌─────────────────────────────┴──────────────────────────────────┐   │
│   │                 OCI Container Runtime Daemon                   │   │
│   │      (Docker / Podman: Non-Root, Read-Only, Network None)      │   │
│   │     * Required for autonomous execution; fails closed if absent │   │
│   └────────────────────────────────────────────────────────────────┘   │
└────────────────────────────────────────────────────────────────────────┘
```

### Invariant 1: Mandatory OS Container Isolation & Fail-Closed Enforcement
All untrusted autonomous code execution requires real OS container isolation (`require_isolation=True`).
- If an OCI container runtime (Docker or Podman) is unavailable on the host, `SafeExecutor._check_isolation_policy()` immediately aborts execution.
- The task transitions to `TaskState.FAILED`, the status is recorded as `ISOLATION_UNAVAILABLE`, and the engineering result is marked as `FAILURE`.
- **Under no circumstances does autonomous execution silently fall back to an unisolated host subprocess.**

### Invariant 2: Trusted Local Development Mode Immutability
- The `trusted_local_dev_mode` flag defaults to `False` in all constructors (`SafeExecutor`, `QAEngine`, `AutonomousAgentService`).
- It is solely intended for offline developer workstation CLI testing.
- It is completely unexposed to API callers and cannot be enabled via JSON request bodies, query parameters, task-state metadata, or repair workflows.
- The setting is runtime immutable once initialized.

### Invariant 3: API-Level Policy Override Defense
All 7 execution and patch-application endpoints in `backend/app.py` enforce `_has_untrusted_policy_override(req)`:
- `/api/agent/run`
- `/api/agent/execute-sandbox`
- `/api/agent/execute-multi-sandbox`
- `/api/agent/execute-repair-sandbox`
- `/api/agent/apply-patch`
- `/api/agent/apply-real`
- `/api/agent/apply-multi-real`

Attempts to inject `require_isolation: false` or `trusted_local_dev_mode: true` (in boolean, string `"false"`, or integer `0` format) are rejected with **HTTP 403 `FORBIDDEN_POLICY_OVERRIDE`**.

### Invariant 4: Cryptographically Chained, Tamper-Evident Audit Trails
`TaskStateManager` implements Schema v2.0 SHA-256 HMAC chained audit trails:
- Every state transition appends an immutable audit event referencing the SHA-256 hash of the preceding event (`prev_event_hash`).
- State mutations execute under cross-process atomic file locks (`msvcrt` on Windows, `fcntl` on POSIX).
- Modifying, deleting, or reordering events invalidates the cryptographic chain and triggers fail-closed termination.
- System capability tokens (`SystemAuditCapability`) prevent forged system-level operations.

### Invariant 5: CompletionVerifier Evidence Integrity
`CompletionVerifier` (`is_task_completed_verified`) validates whether an engineering task has authentic, verified completion evidence:
1. Verified human approval binding (synthetic and automated bot identities are rejected).
2. Cryptographic patch fingerprint matches the canonical AST manifest.
3. Strict rejection of `ISOLATION_UNAVAILABLE` execution evidence.
4. Strict rejection of `HOST_SUBPROCESS_UNSANDBOXED` evidence in non-dev mode.
5. Task ID consistency between task records and QA evidence (blocking cross-task reuse).
6. Unique QA and regression evidence IDs (blocking replay attacks).

### Invariant 6: Filesystem Sandboxing & Path Traversal Guards
All filesystem access is strictly bounded by canonical root resolution:
```python
abs_root = os.path.abspath(os.path.realpath(allowed_root))
abs_target = os.path.abspath(os.path.realpath(candidate_path))
if os.path.commonpath([abs_root, abs_target]) != abs_root:
    raise SecurityException("Path traversal attempt detected")
```
Symlinks pointing outside the workspace root and NTFS reparse points/junctions are automatically detected and blocked.

### Invariant 7: Sensitive Asset Exclusion
When cloning a repository into an isolated temporary workspace, sensitive files are stripped:
- Version control metadata: `.git/`
- Environment secrets: `.env*`, `*.secret`
- Cryptographic keys: `*.pem`, `*.key`, `id_rsa*`
- Virtual environments: `.venv/`, `venv/`, `node_modules/`

### Invariant 8: Command Parameterization & Blacklisting
Subprocesses are guarded against destructive shell patterns. Commands matching blacklisted patterns (`rm -rf`, `del /s`, `format C:`, `mkfs`, `curl ... | sh`) are intercepted and rejected prior to process spawning. Pytest arguments are sanitized to block arbitrary plugin injection (`-p`, `--override-ini`).

### Invariant 9: Human Approval Gate Before Real Codebase Modification
Autonomous coding agents propose patches and verify them inside an isolated temporary sandbox. The live repository is **NEVER** modified until an authenticated human developer reviews the unified diff and grants explicit approval. A `.bak` backup of the target file is created automatically prior to applying the change.

---

## 3. Operational Environment & Release Boundary

A strict distinction is maintained between:
1. **Automated Verification of Isolation Logic:** Confirmed across all 20 adversarial execution isolation tests (`tests/test_phase_4_2_5_safe_execution_isolation.py`), unit tests, route override defenses, and fail-closed transitions.
2. **Actual Live Container Integration:** The local Windows development workstation **did not have Docker or Podman installed**. Therefore, live container execution within an active OCI daemon has not been demonstrated on this host.

**Release Conclusion:** DevPilot AI has completed its reported Phase 4.2.5 security and regression verification with 786/786 tests passing. Release approval remains conditional on successful live container integration testing in a Linux/staging environment.
