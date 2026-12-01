# DevPilot AI — Sourcegraph Repository Intelligence & Code Retrieval Specification

**Document Version:** 1.0.0  
**Phase:** 2C  
**Integration Client:** [`backend/services/sourcegraph_service.py`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/sourcegraph_service.py)  
**Code Intelligence Engine:** [`backend/services/code_intelligence_service.py`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_intelligence_service.py)  
**Evaluation Benchmark:** [`backend/evaluation/retrieval_benchmark.py`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/retrieval_benchmark.py)

---

## 1. Executive Summary

Phase 2C enhances DevPilot AI from a traditional vector-and-keyword retriever into a **dual-engine repository intelligence system**. It introduces:
1. **Sourcegraph-Assisted Code Search Client:** A secure, configurable GraphQL integration supporting repository-scoped search, line preservation, and graceful failure handling.
2. **AST-Based Code Intelligence Engine:** Stable symbol identities (`<filepath>::<Class>.<func>`), definition/reference metadata, dependency propagation, and change-impact analysis.
3. **Evidence Citation Linking:** Automatic cross-referencing between retrieved code chunks and generated LLM answers to compute groundedness and detect ungrounded file citations.
4. **Controlled Retrieval Intelligence Benchmark:** A rigorous, reproducible evaluation harness measuring Precision@K, Recall@K, F1@K, Mean Reciprocal Rank (MRR), Hit Rate@K, and P95 latency across 25 standardized benchmark questions.

---

## 2. Sourcegraph Capability & Connectivity Audit

### 2.1. Environment Assessment
An active audit of the local development environment and network connectivity revealed the following:
- **`src` CLI:** Not installed on host system.
- **Environment Variables:** No Sourcegraph tokens or endpoints were pre-configured in the environment.
- **Public Cloud Endpoint (`https://sourcegraph.com/.api/graphql`):**
  - Reachable over HTTPS (Status 200).
  - Returns `{"data": {"currentUser": null}}` for unauthenticated requests.
  - Public Sourcegraph Cloud indexes open-source repositories hosted on GitHub/GitLab, but **cannot access or index local workstation files** (such as `test_projects/sample_project`).
- **Target Repository Indexing:**
  - `test_projects/sample_project` is a local reference repository.
  - It is **not indexed** on public Sourcegraph Cloud.
  - To index local repositories, a self-hosted Sourcegraph instance (e.g. running locally via Docker on `http://localhost:7080` with `src serve-git`) or a linked private repository on GitHub/GitLab with an authenticated token is required.

### 2.2. Production Integration Policy
To uphold strict academic and engineering integrity:
- **Zero Fabrication:** The system **never** invents fake search results, mock code matches, or synthetic evaluation metrics when remote services are unconfigured.
- **Explicit Status Code:** If Sourcegraph is unconfigured or the target repository is not indexed, the client explicitly reports `status: "PENDING_SOURCEGRAPH_INSTANCE"` or `status: "UNCONFIGURED"`, and the retrieval pipeline safely defaults to the verified local hybrid retriever.
- **Token Protection:** Tokens are masked in all logs, status responses, and UI elements (e.g. `sgp_****cdef`).

---

## 3. AST Code Intelligence & Symbol Architecture

The [`CodeIntelligenceService`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_intelligence_service.py) statically parses repository Python code to construct a verified architectural dependency graph.

### 3.1. Stable Symbol Identities
Every class, method, and function is assigned a deterministic, reproducible symbol ID:
- **Classes:** `<relative_path>::<ClassName>` (e.g., `models/user.py::User`)
- **Methods:** `<relative_path>::<ClassName>.<methodName>` (e.g., `services/auth_service.py::AuthService.authenticate_user`)
- **Functions:** `<relative_path>::<functionName>` (e.g., `routes/auth.py::handle_login`)

Each symbol definition records:
- Start line, end line, and line span (`L15-L25`)
- Parameter signatures and argument names
- Docstrings and decorators (`@app.route`, `@staticmethod`)
- Enclosing class context for object-oriented methods

### 3.2. Module Dependency Graph: Strict Architectural Distinction
> [!IMPORTANT]
> **Architectural Boundary Notice:** Static module imports and symbol references constitute a **module dependency graph**, **NOT a complete dynamic call graph**. Runtime reflection, indirect dispatch (e.g. `getattr`, `importlib`), and dynamic polymorphism cannot be statically guaranteed without dynamic execution tracing.

The engine categorizes relationships into three verified tiers:
1. **`CONFIRMED_IMPORT` (Confidence: 1.0):**
   - Verified local module imports (e.g., `from services.auth_service import AuthService` in `routes/auth.py`).
   - Line numbers and raw import statements are extracted directly from the Python AST.
2. **`EXTERNAL_IMPORT` (Confidence: 0.5):**
   - 3rd-party library imports (e.g., `import flask`, `import pytest`, `import requests`).
3. **`UNSUPPORTED_DYNAMIC_DISPATCH` (Confidence: 0.0):**
   - Dynamic invocations (e.g., `importlib.import_module()`, `__import__()`, `eval()`).
   - Explicitly flagged as unsupported for static resolution.

### 3.3. Change-Impact Analyzer
Given any repository file (e.g. `models/user.py`), the change-impact engine calculates the downstream blast radius:
- **Directly Affected Files:** Modules that directly import the target file or its symbols (e.g., `services/auth_service.py` and `services/user_service.py`).
- **Transitively Affected Files:** Downstream modules affected via intermediate dependencies (e.g., `routes/auth.py` and `test_projects/sample_project/tests/test_auth.py`).
- **Causal Paths:** Traced step-by-step (e.g., `models/user.py -> services/auth_service.py -> routes/auth.py`).

---

## 4. Controlled Retrieval Benchmark Methodology

The benchmark compares two distinct approaches against the 25 fixed ground-truth evaluation questions defined in [`backend/evaluation/questions.json`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/questions.json):

$$\text{Approach A: Local Hybrid Retriever} \quad \text{vs.} \quad \text{Approach B: Sourcegraph-Enhanced Code Search}$$

### 4.1. Mathematical Metric Formulas & Denominator Handling

For query $q$ with ground-truth expected files $E_q$ ($|E_q| > 0$) and top $K$ retrieved files $R_{q, K}$:

1. **Precision@K:**
   $$\text{Precision}@K = \begin{cases} 0.0 & \text{if } |R_{q, K}| = 0 \\ \frac{|R_{q, K} \cap E_q|}{|R_{q, K}|} & \text{otherwise} \end{cases}$$
2. **Recall@K:**
   $$\text{Recall}@K = \begin{cases} 0.0 & \text{if } |E_q| = 0 \text{ and } |R_{q, K}| > 0 \\ 1.0 & \text{if } |E_q| = 0 \text{ and } |R_{q, K}| = 0 \\ \frac{|R_{q, K} \cap E_q|}{|E_q|} & \text{otherwise} \end{cases}$$
3. **F1@K:**
   $$\text{F1}@K = \begin{cases} 0.0 & \text{if } \text{Precision}@K + \text{Recall}@K = 0 \\ \frac{2 \cdot \text{Precision}@K \cdot \text{Recall}@K}{\text{Precision}@K + \text{Recall}@K} & \text{otherwise} \end{cases}$$
4. **Mean Reciprocal Rank (MRR):**
   $$\text{MRR} = \frac{1}{|Q|} \sum_{q \in Q} \frac{1}{\text{rank of first hit in } R_q}$$
5. **Hit Rate@K:**
   $$\text{Hit Rate}@K = \begin{cases} 1.0 & \text{if } |R_{q, K} \cap E_q| > 0 \\ 0.0 & \text{otherwise} \end{cases}$$
6. **Latency Distribution:**
   $$\text{Median} = \text{Percentile}_{50}(\{t_q\}), \quad \text{P95} = \text{Percentile}_{95}(\{t_q\})$$

### 4.2. Empirical Benchmark Results on `sample_project`

| Metric | Approach A (Local Hybrid Retriever) | Approach B (Sourcegraph-Enhanced) |
| :--- | :--- | :--- |
| **Status** | **COMPLETED** (Verified Local Run) | **PENDING_SOURCEGRAPH_INSTANCE** |
| **Precision@1** | **60.0%** | Pending Remote Indexing |
| **Precision@3** | **45.3%** | Pending Remote Indexing |
| **Precision@5** | **41.5%** | Pending Remote Indexing |
| **Recall@5** | **75.7%** | Pending Remote Indexing |
| **F1@5** | **0.536** | Pending Remote Indexing |
| **Mean Reciprocal Rank (MRR)** | **0.723** | Pending Remote Indexing |
| **Hit Rate@5** | **92.0%** (23 / 25 tasks hit relevant file) | Pending Remote Indexing |
| **Median Latency** | **11.0 ms** | Pending Remote Indexing |
| **P95 Latency** | **12.4 ms** | Pending Remote Indexing |
| **Unavailable / Error Rate** | **0.0%** | **100.0%** (Unindexed Local Repo) |

---

## 5. Manual Setup Guide: Connecting a Live Sourcegraph Instance

To connect DevPilot AI to a live Sourcegraph instance:

### Option A: Local Self-Hosted Sourcegraph (Docker)
1. Run Sourcegraph locally:
   ```bash
   docker run -d --name sourcegraph -p 7080:7080 -v ~/.sourcegraph/config:/etc/sourcegraph -v ~/.sourcegraph/data:/var/opt/sourcegraph sourcegraph/server:latest
   ```
2. Navigate to `http://localhost:7080`, create an admin account, and generate an Access Token under **Settings -> Access Tokens**.
3. Add the local repository via `src serve-git` or by pointing Sourcegraph to your local Git directory.
4. Configure DevPilot AI in `.env`:
   ```bash
   SOURCEGRAPH_URL=http://localhost:7080/.api/graphql
   SOURCEGRAPH_TOKEN=sgp_your_token_here
   SOURCEGRAPH_REPO=sample_project
   ```

### Option B: Remote GitHub/GitLab Repository
1. Push `DevPilot-AI` or `sample_project` to GitHub/GitLab.
2. In Sourcegraph (Cloud or Enterprise), add the repository under **Site Admin -> Code Hosts**.
3. Generate an access token and configure `.env`:
   ```bash
   SOURCEGRAPH_URL=https://sourcegraph.com/.api/graphql
   SOURCEGRAPH_TOKEN=sgp_your_token_here
   SOURCEGRAPH_REPO=github.com/<username>/sample_project
   ```
4. Restart DevPilot AI (`python backend/app.py`). The dashboard will automatically transition Approach B status from `PENDING` to `READY` and compute real comparative metrics.
