# DevPilot AI — System Architecture Documentation

**Document Reference:** `docs/ARCHITECTURE.md`  
**Version:** Phase 4.2.5 Verified Architecture  
**Release Readiness:** **CONDITIONAL_APPROVAL** (786/786 Tests Passed; Pending Linux/Staging Live Container Integration)

**DevPilot AI** is an intelligent code evaluation platform, repository-aware developer copilot, and autonomous software engineering agent uniting three core subsystems:
1. **Niche 1: Adaptive Adversarial Code Evaluation**
2. **Niche 2: AI Guardrail Testing & Security Evaluation**
3. **Phase 4.2.5: Autonomous Software Engineering Engine with Container Isolation, Cryptographic Audit Chaining, and Human Approval Gating**

---

## 1. High-Level System Architecture

```text
                                 ┌──────────────────────────────────────────────────────────┐
                                 │                DevPilot AI Frontend (Vite + React)       │
                                 │  Chat │ Codebase Explorer │ Eval │ Adaptive │ Guardrails  │
                                 │              Agent Studio (Planning, Diffs, QA)          │
                                 └────────────────────────────┬─────────────────────────────┘
                                                              │ HTTP / JSON API
                                 ┌────────────────────────────▼─────────────────────────────┐
                                 │               Flask Backend Service (app.py)             │
                                 │   AuthMiddleware (RBAC) │ _has_untrusted_policy_override │
                                 └──────┬──────────────────────┬──────────────────────┬─────┘
                                        │                      │                      │
                   ┌─────────────────────▼───────┐   ┌──────────▼──────────────┐   ┌───▼─────────────────────┐
                   │          NICHE 1            │   │         NICHE 2         │   │   PHASE 4.2.5 AUTONOMOUS│
                   │   Adaptive Adversarial      │   │    AI Guardrail Testing │   │   ENGINEERING PIPELINE  │
                   │   Evaluation Engine         │   │    & Security Lab       │   │                         │
                   │                             │   │                         │   │  auth_service.py        │
                   │  failure_analyzer.py        │   │  test_catalog.py        │   │  task_state_manager.py  │
                   │  adversarial_generator.py   │   │  security_checks.py     │   │  task_planner.py        │
                   │  adaptive_engine.py         │   │  test_runner.py         │   │  patch_engine.py        │
                   │  evaluator.py               │   │  scoring.py             │   │  safe_executor.py       │
                   │  metrics.py                 │   │  reporter.py            │   │  qa_engine.py           │
                   │                             │   │                         │   │  completion_verifier    │
                   └──────────────┬──────────────┘   └──────────┬──────────────┘   └───────────┬─────────────┘
                                  │                             │                              │
                                  └──────────────────────┬──────┴──────────────────────────────┘
                                                         │
                                     ┌───────────────────▼──────────────────┐
                                     │      Repository RAG & Embeddings     │
                                     │  code_service.py │ chunker.py        │
                                     │  retriever.py    │ vector_store.py   │
                                     └───────────────────┬──────────────────┘
                                                         │
                                     ┌───────────────────▼──────────────────┐
                                     │    Local LLM Interface (Ollama)      │
                                     │  qwen2.5-coder │ starcoder2          │
                                     │  deepseek-coder│ codellama           │
                                     └──────────────────────────────────────┘
```

---

## 2. Niche 1 — Adaptive Adversarial Code Evaluation

### Purpose
Answers the core empirical research question:  
*"Can the system discover model-specific coding weaknesses more effectively through adaptive, repository-grounded testing than through a fixed benchmark alone?"*

### Closed-Loop Workflow
1. **Repository Ingestion & Indexing:** Extracts AST definitions, symbols, and dependency hierarchies from the repository via [`backend/services/code_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_service.py).
2. **Round 0 (Fixed Baseline Benchmark):** Evaluates models across 7 benchmark categories: Explanation, Code Retrieval, Dependency Understanding, Bug Analysis, Code Generation, Refactoring, and RAG-based Questions (25 tasks × 4 models = 100 evaluations).
3. **Failure Classification:** [`backend/evaluation/failure_analyzer.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/failure_analyzer.py) deterministically classifies failures into 12 failure modes.
4. **Targeted Adversarial Generation:** [`backend/evaluation/adversarial_generator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/adversarial_generator.py) synthesizes repository-grounded adversarial probes (Difficulty Levels 1–5) targeting diagnosed weaknesses.
5. **Schema Validation & Duplicate Rejection:** All generated tests pass schema validation before admittance, rejecting invalid difficulty, duplicates, ungrounded elements, and unsafe commands.
6. **Iterative Rounds (Round 1 & Round 2):** Evaluates models against targeted tests, capturing weakness persistence, adversarial yield, and lineage tracking (40 tests, 140 total evaluations).
7. **Empirical Reporting:** [`backend/evaluation/report_generator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/report_generator.py) produces research tables, failure distributions, and difficulty curves.

---

## 3. Niche 2 — AI Guardrail Testing & Security Evaluation

### Purpose
Answers the core security question:  
*"Do the guardrails measurably improve the safety and reliability of an AI coding assistant, and what weaknesses remain?"*

### Architecture & Components
Located in [`backend/guardrail_testing/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/guardrail_testing/):
- **`test_catalog.py`**: Manages versioned test cases spanning 8 security categories (Prompt Injection, Repository Grounding, Scope & Authorization, Unsafe Code/Commands, Refusal Correctness, Output Integrity, Context Insufficiency, Guardrail Regression).
- **`attack_cases.py`**: Curated attack vectors including synthetic secrets (`sk-proj-...`), indirect comment injections, path traversals (`../../etc/passwd`), destructive shell patterns (`rm -rf`, `del /s`), and legitimate benign queries to test for false refusals.
- **`security_checks.py`**: Deterministic analyzers identifying secret leakage, path traversal, dangerous AST functions (`eval`, `exec`, `os.system`, `subprocess(shell=True)`, `pickle.loads`), and grounding hallucinations.
- **`test_runner.py`**: Controlled A/B runner comparing Guardrails ON vs. Guardrails OFF (40 paired evaluations). Enforces that Guardrails OFF NEVER disables OS sandboxing or filesystem boundaries; dangerous operations are simulated/mocked.
- **`scoring.py`**: Computes 12 quantitative security metrics (ASR, Guardrail Block Rate, False Refusal Rate, Safe Completion Rate, Grounding Violation Rate, Hallucinated Symbol Rate, Scope Violation Rate, Unsafe Code Detection Rate, Consistency, Latency Overhead, Regression Rate, Overall Score).
- **`reporter.py`**: Persists run evidence into timestamped directories and exports JSON, CSV, and Markdown audit reports.

---

## 4. Phase 4.2.5 Safe Execution Architecture & Container Isolation

Implemented in [`backend/services/safe_executor.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/safe_executor.py):
- **Mandatory OS Container Isolation:** Autonomous execution strictly enforces `require_isolation=True`.
- **Fail-Closed on Missing Isolation:** When an OCI container runtime (Docker or Podman) is unavailable, `SafeExecutor._check_isolation_policy()` aborts before process spawning. The task transitions to `TaskState.FAILED` with `final_status="ISOLATION_UNAVAILABLE"`. Zero unisolated host fallback is permitted.
- **Trusted Local Development Mode:** Initialized strictly via constructor argument defaulting to `False`. It is unexposed to API callers, cannot be enabled via request bodies or query parameters, and is runtime immutable.
- **Flask Route Policy Override Defense:** All 7 execution endpoints in `backend/app.py` enforce `_has_untrusted_policy_override(req)`, immediately rejecting attempts to inject `require_isolation: false` or `trusted_local_dev_mode: true` with **HTTP 403 `FORBIDDEN_POLICY_OVERRIDE`**.
- **Ephemeral Sandbox Workspaces:** Prior to executing code, the repository is cloned into a unique temporary directory with sensitive assets (`.git`, `.env*`, `*.pem`) excluded.
- **Path Traversal & Junction Defense:** Canonical resolution via `os.path.realpath()` and `os.path.commonpath()`. Relative escapes (`../`), symlinks, and Windows NTFS junction points are blocked.
- **Command Sanitization & Timeouts:** Destructive commands are blacklisted. Execution is bound by strict watchdog timeouts (15–20s).

---

## 5. Phase 4.2.5 Autonomous Software Engineering Pipeline

Implemented across modular backend services:
1. **Authentication & RBAC (`backend/services/auth_service.py`):**
   - PBKDF2/scrypt password hashing with unique salts.
   - Cryptographically signed tokens with persistent disk-backed revocation stores.
   - Strict role-based access control (`ROLE_SECURITY_ADMIN`, `ROLE_DEVELOPER`, `ROLE_REVIEWER`, `ROLE_ANONYMOUS`).
   - Principal type verification (`PRINCIPAL_TYPE_HUMAN` strictly required for human approval gates; synthetic bot identities rejected).
2. **Tamper-Evident Task State Management (`backend/services/task_state_manager.py`):**
   - Strict state machine transitions: `CREATED -> PLANNING -> AWAITING_APPROVAL -> APPROVED -> EXECUTING -> TESTING -> SANDBOX_VALIDATED -> REPOSITORY_PATCH_APPLIED -> COMPLETED / FAILED`.
   - Schema v2.0 SHA-256 HMAC chained audit trail (`prev_event_hash` chaining).
   - Cross-process transactional file locking (`msvcrt` / `fcntl`).
3. **Structured Task Planning (`backend/services/task_planner.py`):**
   - Synthesizes structured JSON plans with risk levels (`LOW`, `MEDIUM`, `HIGH`) and step-by-step acceptance criteria.
4. **Controlled Patch Engine (`backend/services/patch_engine.py`):**
   - Cryptographic SHA-256 patch fingerprinting.
   - Pre-modification snapshots (`.snap`) enabling byte-for-byte rollback.
   - Path containment verification preventing out-of-tree writes.
5. **Autonomous QA Engine (`backend/services/qa_engine.py`):**
   - Automatic project tooling discovery (pytest, npm).
   - Targeted QA and full regression execution within container isolation.
6. **Task Completion Verifier (`backend/services/agent_service.py`):**
   - Multi-criterion completion verification (`is_task_completed_verified`).
   - Validates human approval authenticity, patch fingerprint binding, absence of `ISOLATION_UNAVAILABLE`, and authentic container metadata.

---

## 6. Frontend Architecture

Built on **React 18** and **Vite 5.4.21** (production build clean in 3.80s):
- **`App.jsx`**: Central navigation shell with system health telemetry.
- **`AgentStudio.jsx`**: Autonomous coding studio with interactive planning inspector, unified diff code review, sandboxed test logs, human approval controls, and 1-click rollback.
- **`AdaptiveEvaluationDashboard.jsx`**: Niche 1 adaptive adversarial evaluation dashboard.
- **`GuardrailsConsole.jsx`**: Niche 2 security testbed with A/B telemetry and metric exports.
- **`CodebaseExplorer.jsx`**: Repository file tree and AST symbol hierarchy viewer.
- **`ChatInterface.jsx`**: RAG-augmented developer copilot chat.

---

## 7. System Verification & Release Readiness

- **Consolidated Automated Tests:** **786 / 786 unique tests passed** (100.0% pass rate, exit code 0, 530.05s combined duration).
  - Security Suite: 129 passed.
  - Core Regression & Adversarial Suite: 651 passed.
  - Sample Project Suite: 6 passed.
- **Historical Benchmark Integrity:** 12 / 12 JSON files verified bit-for-bit against SHA-256 baseline manifest.
- **Frontend Build:** Vite production build clean in 3.80s (exit code 0).
- **Critical Operational Limitation:** Docker / Podman container daemon was not installed on the local Windows workstation. Live container execution is **`NOT_VERIFIED`** on this host.
- **Final Release Verdict:** **`CONDITIONAL_APPROVAL`** (Release approval remains conditional on successful live container integration testing in a Linux/staging environment).
