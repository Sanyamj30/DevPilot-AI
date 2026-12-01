# DevPilot AI — Phase 4.2.5 Stage 3 Architecture Specification

**Document ID:** DEV-PH425-S3-ARCH-001  
**Version:** 1.0.0-PROD  
**Author:** Principal Software Architect  
**Date:** 2026-11-24  
**Project:** DevPilot AI  
**Scope:** Stage 3 Architectural Blueprints, State Models, Data Flow, and Subsystem Contracts  
**Status:** IMPLEMENTED & VERIFIED  

---

## 1. System Overview & Component Topography

DevPilot AI provides an autonomous, secure, fail-closed software engineering platform. Stage 3 expands the architecture to orchestrate intelligence, planning, atomic file mutation, safe subprocess execution, and automated verification within a tamper-evident audit ledger.

```mermaid
flowchart TD
    subgraph Presentation & Client Layer
        UI["Agent Studio (React / Vite)"]
        CLI["DevPilot CLI / API Client"]
    end

    subgraph Security & Access Control
        AUTH["AuthService (scrypt / HMAC)"]
        REG["Authoritative Principal Registry"]
        REV["Persistent Revocation Store (flock / msvcrt)"]
        SESS["Authoritative Session Store"]
    end

    subgraph Orchestration & State Machine
        TSM["TaskStateManager"]
        AAS["AutonomousAgentService"]
        AUDIT["Tamper-Evident SHA-256 Ledger"]
    end

    subgraph Intelligence & Planning
        TP["TaskPlanner"]
        CIS["CodeIntelligenceService (AST / Embeddings)"]
        SG["SourcegraphService (GraphQL + Retry)"]
    end

    subgraph Execution & Verification
        PE["PatchEngine (Atomic Multi-File AST Rollback)"]
        SE["SafeExecutor (Process Group Sandbox + Timeout)"]
        QA["QAEngine (Test Discovery + Rationales)"]
        CV["CompletionVerifier (Disk & Artifact Audit)"]
    end

    UI --> AUTH
    CLI --> AUTH
    AUTH --> REG
    AUTH --> REV
    AUTH --> SESS

    UI --> AAS
    AAS --> TSM
    TSM --> AUDIT
    
    AAS --> TP
    TP --> CIS
    TP --> SG

    AAS --> PE
    AAS --> SE
    AAS --> QA
    AAS --> CV
```

---

## 2. Explicit Task State Machine Architecture

Stage 3 introduces four new explicit engineering lifecycle states (`PLANNED`, `QA_RUNNING`, `REPAIR_PROPOSED`, `REPAIR_AWAITING_APPROVAL`) into `TaskStateManager`. These states prevent opaque jumps and ensure full human visibility into automated repair cycles.

```mermaid
stateDiagram-v2
    [*] --> CREATED: Task Initialized
    CREATED --> PLANNING: START_PLANNING
    PLANNING --> PLANNED: FINISH_PLAN
    PLANNING --> FAILED: Context Insufficient
    
    PLANNED --> AWAITING_APPROVAL: REQUEST_APPROVAL
    AWAITING_APPROVAL --> APPROVED: Human Approver Signature
    AWAITING_APPROVAL --> REJECTED: Human Approver Rejection
    
    APPROVED --> EXECUTING: START_EXECUTION
    EXECUTING --> QA_RUNNING: Tests Initiated
    EXECUTING --> FAILED: AST Validation Error (Rollback)

    QA_RUNNING --> COMPLETED: All Tests Passed
    QA_RUNNING --> REPAIR_PROPOSED: Tests Failed (Repair Drafted)
    
    REPAIR_PROPOSED --> REPAIR_AWAITING_APPROVAL: REQUEST_REPAIR_APPROVAL
    REPAIR_AWAITING_APPROVAL --> APPROVED: Human Approver Signature
    REPAIR_AWAITING_APPROVAL --> REJECTED: Human Rejection
    
    REJECTED --> [*]
    FAILED --> [*]
    COMPLETED --> [*]
```

---

## 3. End-to-End Sequence: Autonomous Task Execution & Human Verification

```mermaid
sequenceDiagram
    autonumber
    actor Developer as Human Developer (Approver)
    participant UI as Agent Studio Frontend
    participant Auth as AuthService
    participant AAS as AutonomousAgentService
    participant Planner as TaskPlanner
    participant Patch as PatchEngine
    participant Safe as SafeExecutor
    participant QA as QAEngine
    participant Verifier as CompletionVerifier

    Developer->>UI: Submit Task Prompt
    UI->>Auth: Authenticate Session Token
    Auth-->>UI: Valid AuthenticatedPrincipal
    UI->>AAS: Create & Plan Task
    AAS->>Planner: create_plan(prompt, repo_id)
    Planner-->>AAS: StructuredPlan (Complexity, Assumptions, Expected Tests)
    AAS-->>UI: State = PLANNED

    Developer->>UI: Review Plan & Click "Request Approval"
    UI->>AAS: Transition to AWAITING_APPROVAL
    Developer->>UI: Review Patch & Confirm Approval
    UI->>Auth: authorize_operation(require_human=True)
    Auth-->>UI: Approval Signature Granted
    UI->>AAS: apply_approved_patch(fingerprint, signature)

    AAS->>Patch: apply_multi_file_patch(files, approved_fingerprint)
    Note over Patch: In-memory AST pre-validation<br/>Atomic write with rollback on error
    Patch-->>AAS: Patch Applied Successfully

    AAS->>QA: discover_relevant_tests(workspace, target_files)
    QA-->>AAS: List of tests + Selection Rationales
    AAS->>Safe: execute_command(pytest, workspace)
    Safe-->>AAS: ProcessOutcome = SUCCESS (Exit 0)

    AAS->>Verifier: is_task_completed_verified(task_id)
    Verifier-->>AAS: Verified = True (Disk modified, Tests passed)
    AAS-->>UI: State = COMPLETED
    UI-->>Developer: Complete Task Summary & Audit Trail
```

---

## 4. Subsystem Specifications & Contracts

### 4.1 `CodeIntelligenceService`
- **AST Symbol Extraction:** Extracts class definitions, function signatures, docstrings, and cross-file import edges.
- **Incremental Indexing API:**
  - `update_file_index(relative_path: str, new_content: str, repo_id: str) -> dict`: Updates symbols and dependency edges in-memory without full repository rescanning.
  - `remove_file_index(relative_path: str, repo_id: str) -> None`: Safely removes deleted files and cleans dependent symbol references.
- **Embedding Disclosure Contract:**
  - `embedding_backend_info -> {"backend_type": str, "is_neural": bool, "dimension": int}`.

### 4.2 `SourcegraphService`
- **Bounded Exponential Retry:** Retries on HTTP 502/503/504 errors up to `max_retries` with exponential backoff (`0.25 * (2 ** attempt)`).
- **Classified Failure State:** Returns explicit classification:
  - `UNCONFIGURED`: Missing endpoint.
  - `AUTHENTICATION_FAILED`: HTTP 401.
  - `FORBIDDEN`: HTTP 403.
  - `TIMEOUT`: Request timeout.
  - `CONNECTION_ERROR`: Network connectivity failure.
  - `GRAPHQL_ERROR`: Server-side GraphQL validation error.
  - `EMPTY_RESULTS`: Query succeeded but returned 0 matches (zero hallucination).

### 4.3 `TaskPlanner`
- **Output:** `StructuredPlan` dataclass:
  - `task_id: str`
  - `repo_id: str`
  - `target_files: List[str]`
  - `actionable_steps: List[str]`
  - `risk_level: str` (`"LOW"`, `"MEDIUM"`, `"HIGH"`)
  - `estimated_complexity: str` (`"LOW"`, `"MEDIUM"`, `"HIGH"`)
  - `assumptions: List[str]` (Explicit assumptions regarding code conventions, dependencies, and test coverage)
  - `expected_tests: List[str]` (Matched test suite paths)
  - `context_sufficient: bool`
  - `clarification_needed: Optional[str]`

### 4.4 `PatchEngine`
- **Multi-File Atomic Patching:**
  - In-memory AST pre-validation across all files before touching disk.
  - Checksum validation against `approved_fingerprint`.
  - Automatic complete disk rollback to original file states if any single file in the batch fails AST syntax validation or disk write.

### 4.5 `SafeExecutor`
- **Isolation Policy:** Fails closed (`ISOLATION_UNAVAILABLE`) if `require_isolation=True` is specified and no container runtime is available.
- **Command Sanitization:** Bounded blacklist blocks destructive commands (`rm -rf /`, `curl | sh`, `mkfs`, `del /s /q`).
- **Timeout Management:** Enforces timeout limits and terminates process trees cleanly (`taskkill /F /T` on Windows, `SIGKILL` on POSIX).

### 4.6 `QAEngine`
- **Test Discovery Contract:**
  - `discover_relevant_tests(workspace_root: str, target_files: List[str], code_intel_service: Optional[CodeIntelligenceService]) -> List[Dict[str, Any]]`
  - Each item: `{"test_file": str, "relevance": "HIGH"|"MEDIUM"|"REGRESSION", "selection_reason": str}`.

### 4.7 `AuthService`
- **Session Tokens:** HMAC-SHA256 session tokens with UUID `jti`, subject `sub`, issuance `iat`, expiration `exp`, and `session_signature`.
- **Authoritative Server Registry:** Discards client-provided role claims; strictly loads authoritative roles from server registry.
- **Human Gate:** `authorize_operation(..., require_human=True)` ensures `is_human` is true and rejects service accounts or synthetic identities.

