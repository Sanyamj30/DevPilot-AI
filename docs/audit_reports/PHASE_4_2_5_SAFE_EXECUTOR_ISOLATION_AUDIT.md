# DEV PILOT AI — PHASE 4.2.5 SAFE EXECUTOR ISOLATION AUDIT

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-24  
**Evaluator:** Principal Security Engineer & Staff Architect  
**Audited Source File:** [backend/services/safe_executor.py](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/safe_executor.py)

---

## 1. SafeExecutor Architectural Overview

`SafeExecutor` is the foundational execution gateway in DevPilot AI responsible for isolating, executing, and monitoring autonomous commands, test suites, and repair verification runs. 

Historically, `SafeExecutor` relied primarily on Windows Job Objects and Linux process groups to limit resources on host subprocesses, while reporting its isolation level as `HOST_SUBPROCESS_UNSANDBOXED`. In Phase 4.2.5 Stage 3 hardening, `SafeExecutor` was re-architected to enforce genuine OS-level OCI containerization (via Docker or Podman) and strictly fail closed when container isolation is required but unavailable on the host.

### Core Security Guarantees:
1. **Container-Mandatory Execution**: Autonomous execution defaults to `require_isolation=True`.
2. **Honest Host Probing**: `get_container_engine()` actively probes `docker info` / `podman info` with strict 2-second timeouts. If no operational daemon responds, `is_os_isolation_available()` returns `False`.
3. **Pre-Spawn Fail-Closed Gate**: When `require_isolation=True` and no container engine is active, `SafeExecutor.execute_command` and `run_test_in_sandbox` abort before creating processes, returning:
   - `success=False`
   - `exit_code=-1`
   - `isolation_level="ISOLATION_UNAVAILABLE"`
   - `process_outcome="ISOLATION_UNAVAILABLE"`
   - `blocked_reason="OS-level isolation required but unavailable"`
4. **Prohibition of Unsanctioned Host Fallback**: Host subprocess execution is only permitted when `trusted_local_dev_mode=True` is explicitly configured. If an untrusted caller requests `require_isolation=False` without `trusted_local_dev_mode=True`, execution is rejected with `SECURITY_POLICY_VIOLATION`.

---

## 2. Source Code Inspection & Mechanism Analysis

### 2.1 Container Engine Detection (`get_container_engine`)
```python
@classmethod
def get_container_engine(cls) -> Optional[str]:
    """Detects available container engine (docker or podman). Returns None if neither is available."""
    for engine in ["docker", "podman"]:
        bin_path = shutil.which(engine)
        if bin_path:
            try:
                res = subprocess.run(
                    [bin_path, "info"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2
                )
                if res.returncode == 0:
                    return engine
            except Exception:
                pass
    return None
```
**Audit Finding:** Clean, non-blocking engine discovery. Probing verifies that the engine daemon is responsive (`res.returncode == 0`), not merely that a binary exists on `PATH`.

### 2.2 Container Command Formulation (`build_container_command`)
When an engine is present, commands are wrapped in a hardened OCI container invocation:
```python
@classmethod
def build_container_command(
    cls,
    engine: str,
    workspace_path: str,
    command_args: List[str],
    container_name: str,
    image: Optional[str] = None
) -> List[str]:
    # 1. Non-root execution: UID/GID 10001:10001
    # 2. Network isolation: --network none
    # 3. Read-only root filesystem: --read-only
    # 4. Capability drop: --cap-drop ALL
    # 5. Privilege restriction: --security-opt no-new-privileges:true
    # 6. Resource limits: --memory 512m --cpus 1.0 --pids-limit 100
    # 7. Isolated workspace mount: -v workspace_path:/workspace:rw
    # 8. Temporary writable scratch: --tmpfs /tmp:rw,noexec,nosuid,size=64m
```
**Audit Finding:** All standard CIS container benchmark isolation controls are programmatically enforced. The container root filesystem is immutable; network access is completely severed; all Linux capabilities are dropped; and memory/CPU/PIDs are strictly capped.

### 2.3 Subprocess Invocation Safety
Within `SafeExecutor`, `subprocess.Popen` is invoked with:
- `shell=False` unconditionally.
- Arguments passed as an explicit `List[str]`, never formatted shell strings.
- Standard input directed to `subprocess.DEVNULL`.
- Stdout and stderr captured via separate pipes.
- Custom sanitized environment containing only essential runtime variables (blocking leakage of API keys, JWT secrets, and AWS credentials).

### 2.4 Command Whitelisting & Injection Prevention
The `validate_command` method enforces a strict positive whitelist:
- Permitted test executables: `python`, `pytest`, `npm`, `node`.
- Permitted flags: strictly validated against canonical schemas (e.g. `-m`, `-v`, `--tb=short`, `-q`).
- Prohibited patterns: shell metacharacters (`;`, `&`, `|`, `` ` ``, `$`, `(`, `)`, `>`, `<`, `\n`), path traversal (`..`), and arbitrary executable injection are rejected with `SECURITY_POLICY_VIOLATION`.

### 2.5 Workspace Boundary Containment & Reparse Point Protection
All sandboxes are generated inside `SafeExecutor.base_temp_dir` (`<temp>/devpilot_sandboxes/`):
- `validate_workspace_path` resolves canonical paths via `os.path.realpath(os.path.abspath(workspace_path))`.
- Any workspace path attempting to escape `base_temp_dir` or reference the host root, Windows junctions, or reparse points is blocked immediately.
- Workspace cleanup (`cleanup_workspace`) recursively deletes temporary files with robust error handling for Windows file locks.

### 2.6 Process Tree Termination & Cleanup
- Subprocess timeouts trigger multi-stage termination:
  1. Primary process `terminate()`.
  2. For Windows: `taskkill /F /T /PID <pid>` to kill child process trees.
  3. For Unix/Linux: `os.killpg(os.getpgid(proc.pid), signal.SIGKILL)`.
  4. For Container execution: `docker kill <container_name>` followed by `docker rm -f <container_name>` in a guaranteed `finally` block.

---

## 3. Adversarial Analysis Summary

| Adversarial Vector | Attack Mechanism | SafeExecutor Defense | Observed Outcome |
|--------------------|------------------|----------------------|------------------|
| **Missing Engine** | Autonomous test on host without Docker | `is_os_isolation_available() == False` | Fails closed with `ISOLATION_UNAVAILABLE`; 0 processes spawned |
| **Silent Fallback** | Caller requests `require_isolation=False` | `not self.trusted_local_dev_mode` guard | Rejected with `SECURITY_POLICY_VIOLATION` |
| **Command Injection** | Arguments containing `; rm -rf /` or `& calc` | Whitelist validator regex & `shell=False` | Blocked before subprocess execution |
| **Plugin Injection** | Pytest arguments injecting `-c evil.ini` or `-o` | Strict argument parser rejects unknown flags | Rejected with `SECURITY_POLICY_VIOLATION` |
| **Secret Exfiltration** | Command dumping `os.environ` | Whitelist environment sanitizer | Secrets (`DEVPILOT_AUTH_*`, `AWS_*`, `TOKEN`) excluded |
| **Workspace Escape** | Symlink / junction pointing to `C:\Windows` | `validate_workspace_path` realpath checks | Rejected with `Path security violation` |
| **Resource Exhaustion** | Fork bomb or infinite loop in test | Container PID limit (100) / Execution timeout | Killed after timeout; workspace deleted |

---

## 4. Audit Verdict

`SafeExecutor`'s source code implementation adheres to strict fail-closed security principles. The code path correctly prevents unisolated host execution for autonomous operations.

