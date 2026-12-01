# DEV PILOT AI — PHASE 4.2.5 FINAL EXECUTION PATH MATRIX

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-24  
**Evaluator:** Principal Security Engineer & Staff Architect  
**Repository Working Directory:** `c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI`

---

## 1. Executive Summary

This matrix establishes the definitive, source-level trace of every execution path in DevPilot AI from Flask API routes through authentication middleware, RBAC authorization, AutonomousAgentService, QAEngine, RepairService, down to SafeExecutor and OS process boundaries.

Every route capable of initiating code execution has been audited to guarantee:
1. **Explicit Authentication & RBAC**: Anonymous and unauthorized callers are rejected at the HTTP boundary before any task or execution service is touched.
2. **Strict Container Isolation Policy**: Autonomous execution unconditionally requires OS-level container isolation (`require_isolation=True`).
3. **No Silent Host Fallback**: In the absence of an active OCI container runtime (Docker/Podman), execution terminates immediately with `ISOLATION_UNAVAILABLE` (HTTP 422 / process exit -1) without spawning unisolated host subprocesses.
4. **Policy Tamper Resistance**: Callers cannot override security policies via JSON payload (`require_isolation: false` or `trusted_local_dev_mode: true` returns HTTP 403 `FORBIDDEN_POLICY_OVERRIDE`).

---

## 2. Complete Execution Path Matrix

| # | Route Path & Methods | Authentication & RBAC Requirements | Downstream Call Chain | SafeExecutor Invocation Mode | Enforced Isolation Level | Fail-Closed Behavior on Isolation Absence | Status |
|---|----------------------|------------------------------------|-----------------------|------------------------------|--------------------------|-------------------------------------------|--------|
| **1** | `POST /api/agent/run` | Bearer Token (Human/Service)<br>`ROLE_OPERATOR`, `ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:run_agent_task` -> `AutonomousAgentService.execute_task` -> `AutonomousAgentService.execute_sandbox_and_test` -> `SafeExecutor.run_test_in_sandbox` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` (fails closed if engine absent) | HTTP 422 `ISOLATION_UNAVAILABLE`; 0 subprocesses spawned | **VERIFIED** |
| **2** | `POST /api/agent/tasks/<task_id>/execute-sandbox` | Bearer Token (Human/Service)<br>`ROLE_OPERATOR`, `ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:execute_agent_task_sandbox` -> `AutonomousAgentService.execute_sandbox_and_test` -> `SafeExecutor.run_test_in_sandbox` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | HTTP 422 `ISOLATION_UNAVAILABLE`; task transitioned to `FAILED` | **VERIFIED** |
| **3** | `POST /api/agent/tasks/<task_id>/execute-multi-sandbox` | Bearer Token (Human/Service)<br>`ROLE_OPERATOR`, `ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:execute_multi_file_sandbox` -> `AutonomousAgentService.execute_multi_file_sandbox_and_test` -> `SafeExecutor.run_test_in_sandbox` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | HTTP 422 `ISOLATION_UNAVAILABLE`; task transitioned to `FAILED` | **VERIFIED** |
| **4** | `POST /api/agent/tasks/<task_id>/execute-repair-sandbox` | Bearer Token (Human/Service)<br>`ROLE_OPERATOR`, `ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:execute_repair_sandbox` -> `AutonomousAgentService.execute_repair_sandbox_and_test` -> `SafeExecutor.run_test_in_sandbox` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | HTTP 422 `ISOLATION_UNAVAILABLE`; task transitioned to `FAILED` | **VERIFIED** |
| **5** | `POST /api/agent/apply-patch` | Explicit Human Approval Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:apply_agent_patch` -> `AutonomousAgentService.apply_patch_to_workspace` -> `PatchEngine.apply_patch` -> `QAEngine.run_tests` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | Post-apply verification blocks completion if QA is unisolated | **VERIFIED** |
| **6** | `POST /api/agent/tasks/<task_id>/apply-real` | Explicit Human Approval Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:apply_real_repository_patch` -> `AutonomousAgentService.apply_patch_to_workspace` -> `PatchEngine.apply_patch` -> `QAEngine.run_tests` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | Post-apply verification blocks completion if QA is unisolated | **VERIFIED** |
| **7** | `POST /api/agent/tasks/<task_id>/apply-multi-real` | Explicit Human Approval Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:apply_multi_patch_to_real_repo` -> `AutonomousAgentService.apply_multi_patch_to_workspace` -> `PatchEngine.apply_multi_patch` -> `QAEngine.run_tests` | `require_isolation=True`<br>`trusted_local_dev_mode=False` | `OCI_CONTAINER_ISOLATED` | Post-apply verification blocks completion if QA is unisolated | **VERIFIED** |
| **8** | `POST /api/agent/tasks/<task_id>/approve` | Human Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:approve_agent_task` -> `AutonomousAgentService.approve_task` (Binds patch fingerprint to task state) | No subprocess execution | N/A (State transition only) | Operator / synthetic actors receive HTTP 403 `AuthorizationDeniedError` | **VERIFIED** |
| **9** | `POST /api/agent/tasks/<task_id>/approve-multi` | Human Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:approve_multi_patch` -> `AutonomousAgentService.approve_multi_patch` (Binds multi-patch fingerprint) | No subprocess execution | N/A (State transition only) | Operator / synthetic actors receive HTTP 403 `AuthorizationDeniedError` | **VERIFIED** |
| **10** | `POST /api/agent/tasks/<task_id>/approve-repair` | Human Gate<br>Bearer Token (Human ONLY)<br>`ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:approve_repair_proposal` -> `AutonomousAgentService.approve_repair` (Binds repair patch fingerprint) | No subprocess execution | N/A (State transition only) | Operator / synthetic actors receive HTTP 403 `AuthorizationDeniedError` | **VERIFIED** |
| **11** | `GET /api/agent/tasks/<task_id>/verify-completion` | Read-only Verifier<br>Bearer Token (Human/Service)<br>`ROLE_OPERATOR`, `ROLE_APPROVER`, `ROLE_SECURITY_ADMIN` | `app.py:verify_task_completion` -> `AutonomousAgentService.is_task_completed_verified` | No subprocess execution | Fail-closed verifier | Fails verification (`verified=False`) if evidence indicates `ISOLATION_UNAVAILABLE` or `HOST_SUBPROCESS_UNSANDBOXED` | **VERIFIED** |

---

## 3. Execution Service Call Chains & Gates

### Chain A: Autonomous Run & Sandbox Verification
```mermaid
sequenceDiagram
    autonumber
    actor Caller as Untrusted HTTP Caller
    participant Flask as Flask /api/agent/run
    participant Auth as AuthService (RBAC)
    participant Agent as AutonomousAgentService
    participant QA as QAEngine
    participant Safe as SafeExecutor
    participant Engine as OCI Engine (Docker/Podman)

    Caller->>Flask: POST /api/agent/run {task, payload}
    Flask->>Flask: Inspect payload for forbidden overrides (require_isolation: false)
    alt Payload override detected
        Flask-->>Caller: 403 FORBIDDEN_POLICY_OVERRIDE
    end
    Flask->>Auth: authenticate_token() & authorize_operation()
    alt Unauthorized
        Flask-->>Caller: 401 / 403 Forbidden
    end
    Flask->>Safe: SafeExecutor.is_os_isolation_available()
    alt Docker/Podman absent
        Flask-->>Caller: 422 ISOLATION_UNAVAILABLE
    end
    Flask->>Agent: execute_task()
    Agent->>Safe: run_test_in_sandbox()
    Safe->>Engine: build_container_command() & run_container_execution()
    Engine-->>Safe: SafeExecutionResult(exit_code, isolation_level="CONTAINER_ISOLATED")
    Safe-->>Agent: Execution Result
    Agent-->>Flask: AgentWorkflowResult
    Flask-->>Caller: 200 OK
```

### Chain B: Post-Approval Real Repository Application & Verification
```mermaid
sequenceDiagram
    autonumber
    actor Human as Human Approver
    participant Flask as Flask /api/agent/tasks/{id}/apply-real
    participant Auth as AuthService (Human RBAC)
    participant Agent as AutonomousAgentService
    participant Patch as PatchEngine
    participant QA as QAEngine
    participant Verifier as CompletionVerifier

    Human->>Flask: POST /apply-real (with Human Bearer Token)
    Flask->>Auth: authorize_operation(require_human=True)
    alt Synthetic or Service Principal
        Flask-->>Human: 403 AuthorizationDeniedError
    end
    Flask->>Agent: apply_patch_to_workspace()
    Agent->>Patch: apply_patch(repo_path, patch_content)
    Patch-->>Agent: PatchApplicationRecord
    Agent->>QA: run_tests(require_isolation=True)
    alt OCI Engine absent
        QA-->>Agent: QATestReport(status="ISOLATION_UNAVAILABLE")
    end
    Agent->>Verifier: is_task_completed_verified()
    Verifier->>Verifier: Check Criterion 1b & 9: EXECUTION_ISOLATION
    alt Isolation is ISOLATION_UNAVAILABLE or HOST_SUBPROCESS
        Verifier-->>Agent: VerificationResult(verified=False, failed_criteria=["EXECUTION_ISOLATION"])
    end
    Agent-->>Flask: TaskRecord
    Flask-->>Human: JSON Task Response
```

---

## 4. Security Invariant Validations

1. **Zero Host Execution in Production**:
   Direct OS subprocesses (`HOST_SUBPROCESS_UNSANDBOXED`) cannot be initiated through any Flask API route when running in production mode (`trusted_local_dev_mode=False`).
2. **Pre-Spawn Fail-Closed Enforcement**:
   When container isolation is required but unavailable on the host, the API rejects execution at HTTP ingress with code 422 before allocating sandbox directories or executing any command.
3. **CompletionVerifier Isolation Gate**:
   `AutonomousAgentService.is_task_completed_verified` independently inspects test evidence. If `isolation_level` is `ISOLATION_UNAVAILABLE` or `HOST_SUBPROCESS_UNSANDBOXED` (in non-dev mode), task verification fails closed with failed criterion `EXECUTION_ISOLATION`.

