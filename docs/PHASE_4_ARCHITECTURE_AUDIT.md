# DevPilot AI — Phase 4: Autonomous Software Engineering Architecture Audit

**Document Version:** 1.0.0  
**Date:** November 2026  
**Status:** Architecture Completed & Approved for Implementation  
**Project Directory:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  

---

## 1. Executive Summary

Phase 4 evolves DevPilot AI from an assisted RAG and evaluation tool into a closed-loop, reliable **Autonomous Software Engineering Agent**. The agent must receive a natural-language software engineering task, analyze the repository, synthesize a structured plan, generate target modifications as unified diffs, obtain explicit risk-based human approval, execute verified modifications within an isolated sandbox, automatically discover and run tests, perform bounded self-corrective repairs upon failure, and persist an immutable, evidence-backed audit trail.

This audit evaluates the current system state, identifies reusable assets, documents existing architectural weaknesses, defines the proposed service topology, and outlines the file-level implementation roadmap.

---

## 2. Existing Architecture & Reusable Components

### 2.1 Reusable Backend Services

| Service | File Location | Existing Capability | Reusability in Phase 4 |
|---|---|---|---|
| **CodeService** | `backend/services/code_service.py` | Multi-repo file ingestion, directory walking, path traversal validation, AST import dependencies, file content read/write. | **High**: Used for real repository discovery, baseline content extraction, and authorized write-back. |
| **CodeIntelligenceService** | `backend/services/code_intelligence_service.py` | Symbol extraction (`ast.FunctionDef`, `ast.ClassDef`), repository-scoped symbol mapping (`<repo>::<file>::<sym>`), causal change-impact analysis. | **High**: Used by the task planner to determine affected files, caller relationships, and dependency graphs. |
| **CodeRetriever** | `backend/rag/retriever.py` | Hybrid dense hashing vector similarity + BM25 lexical tokenization + exact symbol matching + import DAG boost: $\text{Score} = 0.45 \cdot \text{DenseSim} + 0.45 \cdot \text{NormBM25} + \min(\text{ExactBoost}, 0.35) + \text{DepBoost}$ ($\text{DepBoost}=0.18$). | **High**: Used for semantic context retrieval to ground the planner and patch generator. |
| **SafeExecutor** | `backend/services/safe_executor.py` | Temporary workspace creation (`tempfile.mkdtemp`), path traversal verification (`validate_path_safety`), blacklisted command checking, isolated pytest subprocess execution with timeout. | **High**: Extended to support general test discovery, multi-language commands (pytest, unittest, compile, npm test), output classification, and process cleanup. |
| **LLMService** | `backend/services/llm_service.py` | Local Ollama inference, model capability validation (blocks embedding-only models), prompt formatting. | **High**: Extended to support structured planning, patch synthesis, failure diagnostic reasoning, and multi-model routing. |
| **OutputValidator & Guardrails** | `backend/services/output_validator.py`, `guardrail_service.py` | Context sufficiency checks, AST syntax validation, hallucination guards, path authorization checks. | **High**: Integrated as verification gates between planning, patching, and execution. |
| **AutonomousAgentService (Prototype)** | `backend/services/agent_service.py` | Prototype single-step execution: plan dataclass, unified diff generation, isolated pytest execution, basic `.bak` file backup. | **Medium**: Monolithic and stateless; needs decomposition into modular Task Planner, Patch Engine, State Manager, and QA Engine. |

### 2.2 Reusable Frontend Components

| Component | File Location | Existing Capability | Reusability in Phase 4 |
|---|---|---|---|
| **AgentStudio** | `frontend/src/components/AgentStudio.jsx` | 4-stage stepper, task input, preset triggers, unified diff rendering, sandbox output log display, single-button approval. | **High**: Upgraded into a multi-view Autonomous Engineering Workspace with State History, Planning View, Code Review with Unified Diff, Execution Logs, QA & Testing View, and Repair View. |
| **App Layout & Theme** | `frontend/src/App.jsx`, `index.css` | Dark-mode glassmorphic theme, responsive navigation tabs, health polling, error boundary. | **High**: Preserved completely without regression. |

---

## 3. Missing Capabilities & Architectural Weaknesses

The architecture audit revealed several critical gaps in the prototype implementation:

1. **Monolithic & Synchronous Execution:**
   - In the prototype `AutonomousAgentService.execute_task`, planning, patching, and testing were tied together in a single synchronous function call.
   - The developer could not inspect or approve the plan before code generation started.
2. **Lack of Formal Task State Lifecycle:**
   - The prototype was stateless; task results existed only in memory during HTTP request processing.
   - Phase 4 requires an explicit state machine:
     `CREATED -> PLANNING -> AWAITING_APPROVAL -> APPROVED -> EXECUTING -> TESTING -> REPAIR_REVIEW -> COMPLETED / FAILED / CANCELLED`.
   - Backend state transitions must be strictly enforced.
3. **Absence of Risk-Based Permission Controls:**
   - All tasks were treated with identical permission logic.
   - Phase 4 mandates risk categorization: **LOW** (docs/tests), **MEDIUM** (logic), **HIGH** (auth, db, security) with risk rationale and explicit confirmation.
4. **Limited QA Test Discovery:**
   - `SafeExecutor.run_isolated_pytest` ran a fixed command `pytest tests -v`. It did not auto-detect project types, discover unit tests vs integration tests, check compilation syntax, or support non-pytest projects.
5. **Shallow Failure Analysis:**
   - In the prototype repair loop, the raw stderr was truncated to 1,000 characters and sent to the LLM. It did not parse failed test names, locate the exact failing line in code, or perform targeted AST context re-retrieval.
6. **No Automated Evaluation Suite for Agentic Workflow:**
   - Existing evaluations focused on RAG retrieval accuracy and guardrail safety. No benchmarks evaluated autonomous plan validity, patch applicability rate, task completion rate, or repair success.

---

## 4. Proposed Architecture

Phase 4 introduces a modular, decoupled agent architecture:

```text
                               ┌────────────────────────────────────────────────────────┐
                               │           AgentStudio: Developer Workspace             │
                               │  Task Submission │ Planning │ Diff Review │ QA │ Audit  │
                               └───────────────────────────┬────────────────────────────┘
                                                           │ HTTP / JSON API
                               ┌───────────────────────────▼────────────────────────────┐
                               │      Flask Controller Routes (backend/app.py)          │
                               │  /api/agent/tasks [POST, GET]                          │
                               │  /api/agent/tasks/<id>/plan [POST]                     │
                               │  /api/agent/tasks/<id>/approve [POST]                  │
                               │  /api/agent/tasks/<id>/execute [POST]                  │
                               │  /api/agent/tasks/<id>/repair [POST]                   │
                               │  /api/agent/tasks/<id>/rollback [POST]                 │
                               └───────────┬───────────────────────────────┬────────────┘
                                           │                               │
                ┌──────────────────────────▼────────┐   ┌──────────────────▼──────────────────┐
                │        Task Planning Service      │   │       Task State & Persistence      │
                │        (task_planner.py)          │   │       (task_state_manager.py)       │
                │                                   │   │                                     │
                │  - Task Objective Decomposition   │   │  - State Machine Enforcer           │
                │  - Evidence-backed File Selection │   │  - JSON Run Persistence             │
                │  - AST Dependency Analysis        │   │  - Approval Audit Log               │
                │  - Risk Categorization (LOW/MED/HI│   │  - Rollback Snapshot Store          │
                └──────────────────┬────────────────┘   └──────────────────┬──────────────────┘
                                   │                                       │
                ┌──────────────────▼────────────────┐   ┌──────────────────▼──────────────────┐
                │    Code Modification Engine       │   │     Automated QA & Safe Executor    │
                │    (patch_engine.py)              │   │     (qa_engine.py / safe_executor)  │
                │                                   │   │                                     │
                │  - Unified Diff Generation        │   │  - Project Tooling Detection        │
                │  - AST Syntax Validation          │   │  - Isolated Workspace Sandbox       │
                │  - Stale Change / Hash Check      │   │  - Pytest / Compile / Lint Runner   │
                │  - Pre-Modification Snapshot Store│   │  - Granular Failure Classification  │
                │  - Reversible Patch Rollback      │   │  - Process Tree Timeout Termination │
                └──────────────────┬────────────────┘   └──────────────────┬──────────────────┘
                                   │                                       │
                                   └───────────────────────┬───────────────┘
                                                           │
                                        ┌──────────────────▼──────────────────┐
                                        │    Failure Analysis & Repair Loop   │
                                        │    (repair_service.py)              │
                                        │                                     │
                                        │  - Test Failure Parser              │
                                        │  - Targeted Context Retrieval       │
                                        │  - LLM Corrective Patch Synthesis   │
                                        │  - Bounded Iteration (Max 2 Trials) │
                                        │  - Human Repair Approval Gate       │
                                        └─────────────────────────────────────┘
```

---

## 5. File-Level Implementation Plan

### 5.1 Backend Files to Implement / Upgrade

1. **`backend/services/task_planner.py` (New):**
   - Implements `TaskPlanner` class.
   - Decomposes task into structured steps using repository retrieval and AST intelligence.
   - Gathers evidence for every recommended file (path, symbol, rationale).
   - Computes risk level (`LOW`, `MEDIUM`, `HIGH`) with explanatory criteria.
   - Rejects or flags tasks with insufficient repository context.

2. **`backend/services/task_state_manager.py` (New):**
   - Implements `TaskStateManager` and `TaskRecord`.
   - Enforces lifecycle: `CREATED -> PLANNING -> AWAITING_APPROVAL -> APPROVED -> EXECUTING -> TESTING -> REPAIR_REVIEW -> COMPLETED / FAILED / CANCELLED`.
   - Persists task JSON files in `backend/evaluation/results/agent_tasks/`.
   - Maintains immutable audit trail of approvals, actions, timestamps, and model invocations.

3. **`backend/services/patch_engine.py` (New):**
   - Implements `PatchEngine`.
   - Produces structured patches and standard unified diffs.
   - Validates AST syntax.
   - Manages pre-modification file snapshots (`.snapshot_<timestamp>`).
   - Detects stale changes (verifies SHA-256 before applying).
   - Provides safe, reversible rollback.

4. **`backend/services/qa_engine.py` (New / Extends `safe_executor.py`):**
   - Detects project tooling (Python pytest, unittest, compileall, Node npm test/build).
   - Discovers test suites.
   - Executes safe subprocesses with allowlisting, environment isolation, and timeouts.
   - Classifies results: `PASSED`, `FAILED`, `ERROR`, `SKIPPED`, `NOT_CONFIGURED`.
   - Parses failure details (failing test names, error lines, tracebacks).

5. **`backend/services/repair_service.py` (New):**
   - Implements `RepairService`.
   - Extracts failing assertions and tracebacks from QA test output.
   - Re-queries CodeRetriever for relevant symbols and error signatures.
   - Synthesizes corrective patches using configured LLM.
   - Enforces max 2 automated repair proposals.
   - Requires explicit human approval before applying repair.

6. **`backend/services/agent_service.py` (Refactor):**
   - Orchestrates `TaskPlanner`, `PatchEngine`, `QAEngine`, `RepairService`, and `TaskStateManager`.
   - Provides both step-by-step interactive workflow and end-to-end sandbox execution.

7. **`backend/app.py` (Update):**
   - Adds REST endpoints for the complete task lifecycle:
     - `POST /api/agent/tasks` (create task)
     - `GET /api/agent/tasks` (list tasks)
     - `GET /api/agent/tasks/<id>` (get task state)
     - `POST /api/agent/tasks/<id>/plan` (generate structured plan)
     - `POST /api/agent/tasks/<id>/synthesize-patch` (propose patch)
     - `POST /api/agent/tasks/<id>/approve` (explicit approval gate)
     - `POST /api/agent/tasks/<id>/execute-sandbox` (sandbox run & QA)
     - `POST /api/agent/tasks/<id>/apply-real` (apply to real repo with snapshot)
     - `POST /api/agent/tasks/<id>/rollback` (revert modification)
     - `POST /api/agent/tasks/<id>/repair` (propose corrective patch)

8. **`backend/evaluation/agent_evaluation.py` (New):**
   - Benchmark evaluation framework for autonomous engineering tasks.
   - Evaluates plan validity, relevant file identification, patch applicability, completion rate, QA success, and repair efficiency across sample repositories.

### 5.2 Frontend Files to Implement / Upgrade

1. **`frontend/src/components/AgentStudio.jsx` (Redesign):**
   - Multi-stage tabs:
     - **Task & Planning View:** Repository selector, natural language task input, structured plan card with evidence.
     - **Code Review & Diff View:** Side-by-side original vs. proposed, unified diff viewer, risk badge with rationale, Approve/Reject buttons.
     - **Execution & QA Testing View:** Isolated sandbox runner, live execution logs, discovered tests list, pass/fail counts, duration.
     - **Failure & Repair View:** Test failure diagnosis, corrective patch diff, repair approval action.
     - **Engineering Report View:** Summary of modifications, commands run, test evidence, rollback trigger.
     - **Task History Sidebar / Selector:** Browse and resume previous tasks.

---

## 6. Risks and Dependencies

| Risk | Impact | Mitigation Strategy |
|---|---|---|
| **Ollama Local Model Latency** | Long response times during patch generation | Enforce request timeouts; provide fallback to fast model `qwen2.5-coder:1.5b`; display real-time stage progress in UI. |
| **Path Traversal / Escape** | Security breach in file modification | Strict `validate_path_safety` checking against `allowed_root` before reading or writing any file. |
| **Accidental Codebase Corruption** | Overwriting developer code | Mandatory pre-modification snapshot storage; automated `.bak` creation; instant one-click rollback endpoint. |
| **Stale Patch Application** | Applying patch to modified file | Compute and verify SHA-256 of target file prior to applying changes. Reject if hash does not match. |
| **Infinite Repair Loops** | Resource exhaustion and test corruption | Hard cap of 2 repair attempts per task; strictly forbid modifying or weakening test files to fake a passing outcome. |

---

## 7. Approval & Sign-Off

This architecture audit fulfills Task 1 of Phase 4 and is approved for step-by-step implementation.
