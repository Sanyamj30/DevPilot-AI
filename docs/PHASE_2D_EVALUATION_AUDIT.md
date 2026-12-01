# Phase 2D Evaluation Audit: Benchmark Reproducibility, Metric Rigor & Ground-Truth Validation

> **Document Status:** Active Technical Report & Academic Audit  
> **Repository:** DevPilot AI (`backend/evaluation/retrieval_benchmark.py`, `backend/rag/embeddings.py`, `backend/evaluation/questions.json`)  
> **Evaluation Date:** November 2026  
> **Benchmark Dataset:** 25 Ground-Truth Retrieval Tasks (`questions.json`, Version 1.0.0)  
> **Target Repository:** `test_projects/sample_project` (11 Python files, 41 indexed code chunks)  
> **Author:** DevPilot AI Architecture & Evaluation Research Team  

---

## Executive Summary

Phase 2D was initiated to conduct a comprehensive, professor-level evaluation audit of DevPilot AI's retrieval intelligence, metric calculation integrity, embedding mechanisms, and ground-truth dataset validity. The primary objective is to ensure that all reported benchmarks are **academically defensible, mathematically verified, fully reproducible, and completely free of fabricated metrics or misleading terminology**.

### Key Outcomes of Phase 2D:
1. **Embedding Architecture Transparency:** Audited `backend/rag/embeddings.py`. Clarified and proved that in environments without `sentence-transformers` installed, the system utilizes a **deterministic 384-dimensional character n-gram and subword hashing vector projection with L2 normalization**, NOT a genuine neural `all-MiniLM-L6-v2` transformer model. Added explicit runtime introspection (`backend_type`, `is_neural`, `status`, `get_metadata()`) to prevent misleading claims in documentation or UI.
2. **Retrieval Metric Denominator Correction:** Discovered and fixed a critical mathematical flaw where previous preliminary code used `len(top_k_retrieved)` instead of the standard IR cutoff $K \in \{1, 3, 5\}$ in the denominator for Precision@K. Enforced standard Information Retrieval formulas: returning fewer than $K$ items cannot artificially inflate Precision@K.
3. **Ground-Truth Dataset Audit:** Audited all 25 benchmark tasks in `questions.json`. Confirmed 100% path validity against `test_projects/sample_project`, verified stable question IDs, detected zero missing files and zero duplicate labels, and flagged generic prompt limitations for human review.
4. **Reproducible Raw Record Persistence:** Extended `ControlledRetrievalBenchmark` to persist immutable per-question JSON records (`run_{run_id}.json`) tracking individual ranks, relevant files, exact latencies, status, and embedding configuration. Proved mathematical consistency via automated regeneration tests.
5. **Clean Separation of Testing vs. Production:** Eliminated test pollution where unit tests with mock retrievers previously overwrote `retrieval_comparison_latest.json`.
6. **Live Baseline Evaluation (Approach A):** Measured real performance across the 25 fixed tasks on `test_projects/sample_project`:
   - **Precision@1:** 60.00%
   - **Precision@3:** 45.33%
   - **Precision@5:** 30.40% (Standard IR cutoff $K=5$)
   - **Recall@1:** 34.67%
   - **Recall@3:** 70.67%
   - **Recall@5:** 75.67%
   - **F1@5:** 0.4133
   - **Mean Reciprocal Rank (MRR):** 0.7233
   - **Hit Rate@1:** 60.00%
   - **Hit Rate@3:** 88.00%
   - **Hit Rate@5:** 92.00% (23 of 25 tasks successfully hit relevant files in top 5)
   - **Median Retrieval Latency:** 11.26 ms (P95: 13.01 ms)
   - **Service Error Rate:** 0.00%
7. **Approach B (Sourcegraph Search) Integrity:** Confirmed that public Sourcegraph Cloud has no index for local workspace repositories. Approach B is rigorously maintained as `PENDING_SOURCEGRAPH_INSTANCE` with 100% unavailable rate and zero fabricated metrics.
8. **Test Suite Expansion:** Expanded automated tests to **174 passing tests** (169 core backend tests + 5 sample project tests), with zero failures and a successful Vite frontend production build.

---

## 1. Audit Findings: Embedding Implementation & Fallback Mechanism

### 1.1 Technical Architecture of `backend/rag/embeddings.py`
The embedding service was inspected to determine whether it executes neural inference, hashing-based vector projection, or lexical features.

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        EmbeddingService._initialize_backend()                          │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                     ┌──────────────────────┴──────────────────────┐
                     │ Try import sentence_transformers            │
                     └──────────────────────┬──────────────────────┘
                                            │
                     ├── [Installed] ───────► SentenceTransformer("all-MiniLM-L6-v2")
                     │                        (status: ACTIVE_NEURAL_ST, is_neural: True)
                     │
                     └── [ImportError / None]
                             │
                             ▼
                     ┌─────────────────────────────────────────────┐
                     │ Check Ollama /api/embeddings endpoint       │
                     └──────────────────────┬──────────────────────┘
                                            │
                     ├── [Reachable] ───────► Local Ollama Neural Vector Endpoint
                     │                        (status: ACTIVE_NEURAL_OLLAMA, is_neural: True)
                     │
                     └── [Unavailable / Offline]
                             │
                             ▼
                     ┌─────────────────────────────────────────────────────────┐
                     │ DETERMINISTIC LEXICAL-HASH FALLBACK                     │
                     │ - Token regex: [a-zA-Z0-9_]+                            │
                     │ - Character n-grams (3-grams, 5-len & 6-len prefixes)   │
                     │ - SHA-256 modulo 384 dimension projection               │
                     │ - Positive weighted accumulator (length >= 5: 2.0x)     │
                     │ - L2 Normalization: ||v|| = 1.0 (Unit Hypersphere)      │
                     │ (status: ACTIVE_HASH_FALLBACK, is_neural: False)        │
                     └─────────────────────────────────────────────────────────┘
```

### 1.2 Verification Findings
1. **Installed Dependencies:** Running `python -c "import sentence_transformers"` raised `ModuleNotFoundError: No module named 'sentence_transformers'`.
2. **Active Runtime Backend:** Because the neural library is not installed in the local Python environment, `_st_model` is `None`. The service defaults to its internal subword and character n-gram hashing vectorizer.
3. **Dimensionality & Normalization:** The hashing projection outputs a dense float vector of dimension $D = 384$. The vector is strictly L2-normalized:
   $$\mathbf{v}_{\text{norm}} = \frac{\mathbf{v}}{\|\mathbf{v}\|_2 + 10^{-6}}$$
   Consequently, the inner product between query vector and chunk vector is algebraically equivalent to their cosine similarity:
   $$\cos(\mathbf{q}, \mathbf{d}) = \mathbf{q}_{\text{norm}} \cdot \mathbf{d}_{\text{norm}}$$
4. **Correction of Misleading Descriptions:** Prior documentation referred to the service as running `all-MiniLM-L6-v2`. This has been corrected across code docstrings, API payloads, and frontend UI. The service now provides explicit metadata:
   ```json
   {
     "backend_type": "subword_hash_fallback",
     "is_neural": false,
     "status": "ACTIVE_HASH_FALLBACK",
     "model_name": "all-MiniLM-L6-v2",
     "dimension": 384,
     "status_description": "SentenceTransformers unavailable (sentence-transformers library not installed in Python environment.). Active backend is a deterministic 384-dimensional subword and character n-gram hashing projection with L2 normalization. (Academic note: Lexical-hash fallback, not neural MiniLM).",
     "normalization": "L2_unit_sphere",
     "similarity_metric": "cosine_similarity (dot_product_normalized)"
   }
   ```

---

## 2. Retrieval Metric Formulas & Denominator Audit

### 2.1 The Critical Denominator Issue in Preliminary Code
In preliminary Phase 2C exploratory code, Precision@K was computed as:
$$\text{Precision@}K_{\text{preliminary}} = \frac{|Rel_K|}{|R_K|}$$
where $|R_K| = \text{len}(\text{top\_k\_retrieved})$.

**Why this was mathematically flawed:**
If a system evaluated at cutoff $K=5$ only retrieved 1 document, and that document happened to be relevant, $|Rel_5| = 1$ and $|R_5| = 1$. The formula evaluated to $1/1 = 100\%$ precision at rank 5, completely ignoring that ranks 2, 3, 4, and 5 contained no relevant documents. A retriever returning fewer items was paradoxically rewarded with higher Precision@K.

### 2.2 Standardized Academic IR Formulas (Phase 2D Implementation)
In Phase 2D, the Information Retrieval calculator was refactored in [`backend/evaluation/retrieval_benchmark.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/retrieval_benchmark.py) to adhere strictly to TREC / Manning et al. IR standards:

| Metric | Mathematical Formula | Denominator Definition | Edge Case Handling |
| :--- | :--- | :--- | :--- |
| **Precision@K** | $\text{P@}K = \frac{\|Rel_K\|}{K}$ | Strictly cutoff $K \in \{1, 3, 5\}$ | If $\|R\| < K$, missing slots are non-relevant. If $K \le 0$, returns 0.0. |
| **Recall@K** | $\text{R@}K = \frac{\|Rel_K\|}{\|E\|}$ | Strictly total ground truth $\|E\|$ | If $\|E\| = 0$, returns 0.0 (`SKIPPED_EMPTY_GROUND_TRUTH`). |
| **F1@K** | $\text{F1@}K = \frac{2 \cdot \text{P@}K \cdot \text{R@}K}{\text{P@}K + \text{R@}K}$ | Harmonic sum ($\text{P} + \text{R}$) | If $\text{P} + \text{R} = 0$, returns 0.0. |
| **Reciprocal Rank (RR)** | $\text{RR} = \frac{1}{\text{rank}_1}$ | Rank $\text{rank}_1$ of first relevant file | If no relevant file in retrieved list, returns 0.0. |
| **Mean Reciprocal Rank (MRR)** | $\text{MRR} = \frac{1}{\|Q\|} \sum_{q \in Q} \text{RR}(q)$ | Total number of benchmark queries $\|Q\|$ | Macro-averaged over all evaluated queries. |
| **Hit Rate@K** | $\text{Hit@}K = \mathbb{I}(\|Rel_K\| \ge 1)$ | Binary indicator (1.0 or 0.0) | 1.0 if at least one relevant document is in top $K$. |

### 2.3 Aggregation Methodology: Macro vs. Micro Averaging
- **Macro-Averaging (Primary Metric):**
  $$\text{Macro-}M = \frac{1}{|Q|} \sum_{q \in Q} M(q)$$
  Gives equal weight to every task in the benchmark regardless of how many expected files that task requires. Standard for evaluating multi-task software engineering benchmarks.
- **Micro-Averaging (Cross-Validation Reference):**
  $$\text{Micro-Precision@}K = \frac{\sum_{q \in Q} |Rel_K(q)|}{|Q| \times K}, \quad \text{Micro-Recall@}K = \frac{\sum_{q \in Q} |Rel_K(q)|}{\sum_{q \in Q} |E(q)|}$$
  Pools all retrieved items across queries into a global contingency table. Computed and saved in raw JSON records under `micro_averages`.

---

## 3. Ground-Truth Dataset Audit (`questions.json`)

All 25 ground-truth evaluation questions in [`backend/evaluation/questions.json`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/questions.json) were audited against the physical sample codebase at [`test_projects/sample_project`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/test_projects/sample_project).

### 3.1 Verification Summary
- **Total Questions:** 25
- **Valid Question Identifiers:** 25 (100% unique, standard category prefixes: `EXP-`, `RET-`, `DEP-`, `BUG-`, `GEN-`, `REF-`, `RAG-`)
- **Total Existing Python Files in `sample_project`:** 11 files (`app.py`, `conftest.py`, `models/order.py`, `models/user.py`, `routes/auth.py`, `routes/user.py`, `services/auth_service.py`, `services/payment_service.py`, `services/user_service.py`, `tests/test_auth.py`, `tests/test_user.py`)
- **Missing File References:** 0 (Every single cited file exists in the repository)
- **Duplicate Expected Labels:** 0 (No redundant files listed within any question)

### 3.2 Dataset Limitations & Review Warnings
The automated audit identified 4 questions with generic phrasing that rely on context rather than explicit symbol names:
1. `BUG-01`: *"Identify the bug in this function."* (`services/user_service.py`) — Prompt does not cite function name; retrieval relies on keyword correlation with user service.
2. `BUG-03`: *"Identify the null-handling issue."* (`services/user_service.py`) — Generic prompt.
3. `REF-01`: *"Refactor this function to reduce cyclomatic complexity."* (`services/user_service.py`) — Generic prompt.
4. `REF-03`: *"Improve this module while preserving behaviour."* (`services/user_service.py`) — Generic prompt.

*Integrity Rule:* Per audit instructions, these labels were **not altered or invented**; they are documented as known limitations of fixed baseline prompts.

---

## 4. Controlled Baseline Benchmark Measurements

The controlled benchmark was executed against `test_projects/sample_project` using the verified Phase 2D engine.

### 4.1 Benchmark Run Configuration
- **Run ID:** `retrieval_run_1793509676_7c84ac`
- **Timestamp (UTC):** `2026-11-01T05:07:56.102881+00:00`
- **Dataset:** `backend/evaluation/questions.json` (25 tasks, v1.0.0)
- **Cutoff Depth ($K$):** Top-5
- **Hybrid Components:**
  1. Dense vector similarity (384-dim subword/n-gram hashing projection, L2-normalized)
  2. Lexical BM25 ranking (IDF weighting, $k_1=1.5, b=0.75$)
  3. Symbol & file exact match boosting
  4. AST import dependency graph propagation

### 4.2 Measured Results Table

| Evaluation Metric | Approach A: DevPilot Local Hybrid | Approach B: Sourcegraph Search | Status / Explanation |
| :--- | :---: | :---: | :--- |
| **Execution Status** | **COMPLETED** | **PENDING_SOURCEGRAPH_INSTANCE** | Unindexed on public Cloud |
| **Precision@1** | **60.00%** | *None* (Pending) | 15/25 top-1 hits are relevant |
| **Precision@3** | **45.33%** | *None* (Pending) | 34 relevant files in 75 evaluated slots |
| **Precision@5** | **30.40%** | *None* (Pending) | 38 relevant files in 125 evaluated slots |
| **Recall@1** | **34.67%** | *None* (Pending) | 34.67% of all expected files retrieved at rank 1 |
| **Recall@3** | **70.67%** | *None* (Pending) | 70.67% of expected files retrieved in top 3 |
| **Recall@5** | **75.67%** | *None* (Pending) | 75.67% of expected files retrieved in top 5 |
| **F1@1** | **0.4187** | *None* (Pending) | Harmonic mean of P@1 and R@1 |
| **F1@3** | **0.5232** | *None* (Pending) | Peak retrieval F1 score achieved at cutoff $K=3$ |
| **F1@5** | **0.4133** | *None* (Pending) | Harmonic mean of P@5 and R@5 |
| **Mean Reciprocal Rank (MRR)** | **0.7233** | *None* (Pending) | High rank-weighted placement of first relevant file |
| **Hit Rate@1** | **60.00%** | *None* (Pending) | 15 of 25 tasks hit at least 1 relevant file at rank 1 |
| **Hit Rate@3** | **88.00%** | *None* (Pending) | 22 of 25 tasks hit at least 1 relevant file in top 3 |
| **Hit Rate@5** | **92.00%** | *None* (Pending) | 23 of 25 tasks hit at least 1 relevant file in top 5 |
| **Micro-Precision@5** | **30.40%** | *None* (Pending) | Global pooled precision across all 125 slots |
| **Micro-Recall@5** | **74.51%** | *None* (Pending) | 38 relevant files retrieved out of 51 total expected |
| **Median Latency** | **11.26 ms** | *None* (Pending) | In-memory lexical + dense vector search |
| **P95 Latency** | **13.01 ms** | *None* (Pending) | Sub-15ms tail latency |
| **Service Error Rate** | **0.00%** | **0.00%** | Zero unhandled exceptions or crashes |
| **Unavailable Rate** | **0.00%** | **100.00%** | Public instance lacks local repo index |

### 4.3 Historical Comparability Assessment
- **Phase 2C vs. Phase 2D Comparability:** **NON-COMPARABLE**.
- **Rationale:** In preliminary Phase 2C tests, an exploratory unit test using a dummy retriever wrote an unindexed record to `retrieval_comparison_latest.json`. Furthermore, the formula previously used $\text{len}(\text{retrieved})$ as denominator, artificially inflating Precision@5 to 48.00%. In Phase 2D, the correct standard IR denominator $K=5$ is enforced, yielding the genuine, mathematically sound measurement of **30.40%**. Historical Phase 2C figures must not be directly compared with Phase 2D as an improvement or degradation; Phase 2D is the calibrated baseline.

---

## 5. Machine-Readable Raw Results & Reproducibility Verification

### 5.1 Storage Locations
All benchmark runs are persisted to disk without overwriting historical multi-model evaluations:
- **Permanent Immutable Run File:** [`backend/evaluation/results/retrieval_comparison/retrieval_run_1793509676_7c84ac.json`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/retrieval_comparison/retrieval_run_1793509676_7c84ac.json)
- **Active Latest Pointer:** [`backend/evaluation/results/retrieval_comparison/retrieval_comparison_latest.json`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/retrieval_comparison/retrieval_comparison_latest.json)

### 5.2 Raw Record Sample (Task `EXP-01`)
```json
{
  "question_id": "EXP-01",
  "category": "Explanation",
  "question": "Explain the authentication flow.",
  "expected_files": [
    "services/auth_service.py",
    "routes/auth.py",
    "models/user.py"
  ],
  "retrieved_files": [
    "services/auth_service.py",
    "tests/test_auth.py",
    "routes/auth.py"
  ],
  "retrieved_ranks": [
    {"rank": 1, "file": "services/auth_service.py", "is_relevant": true},
    {"rank": 2, "file": "tests/test_auth.py", "is_relevant": false},
    {"rank": 3, "file": "routes/auth.py", "is_relevant": true}
  ],
  "relevant_retrieved_files": [
    "services/auth_service.py",
    "routes/auth.py"
  ],
  "precision_at_1": 1.0,
  "precision_at_3": 0.6667,
  "precision_at_5": 0.4,
  "recall_at_1": 0.3333,
  "recall_at_3": 0.6667,
  "recall_at_5": 0.6667,
  "f1_at_1": 0.5,
  "f1_at_3": 0.6667,
  "f1_at_5": 0.5,
  "hit_rate_at_1": 1.0,
  "hit_rate_at_3": 1.0,
  "hit_rate_at_5": 1.0,
  "reciprocal_rank": 1.0,
  "first_hit_rank": 1,
  "num_expected": 3,
  "num_retrieved": 3,
  "latency_ms": 13.56,
  "status": "PASSED",
  "error_details": null
}
```

### 5.3 Automated Consistency Verification
To guarantee reproducibility, `ControlledRetrievalBenchmark.regenerate_summary_from_raw()` was implemented. Automated test `test_raw_result_and_summary_consistency` recomputes all macro-averages, micro-averages, and latencies directly from the 25 raw items and asserts exact numerical equality against the aggregate summary:
$$\text{Recomputed}(P@1, P@3, P@5, R@5, \text{MRR}) \equiv \text{Summary}(P@1, P@3, P@5, R@5, \text{MRR})$$

---

## 6. Frontend & API Explainability Enhancements

### 6.1 Frontend Component Updates ([`frontend/src/components/EvaluationDashboard.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/EvaluationDashboard.jsx))
1. **Benchmark Metadata Bar:** Renders Run ID (`retrieval_run_1793509676_7c84ac`), formatted UTC timestamp, dataset name (`questions.json`, 25 tasks, v1.0.0), and embedding backend identification.
2. **Embedding Transparency Callout:** Explains the active fallback mechanism and confirms non-neural subword hashing status.
3. **Historical Comparability Warning:** Explicit banner notifying users that Phase 2C was preliminary and non-comparable due to formula calibration.
4. **Itemized Traces Table:** Displays all 25 benchmark tasks with ground-truth expected badges, retrieved file ranks with `✅ Relevant` vs `⚪ Non-relevant` indicators, P@1, P@3, P@5, Recall@5, MRR, and execution status (`PASSED`, `FAILED`).
5. **Zero Placeholder Values:** Approach B displays explicit `PENDING_SOURCEGRAPH_INSTANCE` with 100% unavailable rate and diagnostic reasons.

### 6.2 API Endpoints ([`backend/app.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/app.py))
- `GET /api/evaluation/retrieval-comparison`: Returns latest cached run record or re-runs benchmark with `?rerun=true`.
- `GET /api/evaluation/ground-truth-audit`: Returns dataset validation results, verifying all 25 tasks and flagging review warnings.

---

## 7. Testing & Verification Summary

### 7.1 Test Suites Executed

```powershell
# 1. Phase 2D Dedicated Tests (Retrieval Benchmark, Ground Truth Audit, Embedding Audit, API Validation)
$env:PYTHONPATH="backend"; python -m pytest tests/test_embedding_audit.py tests/test_ground_truth_audit.py tests/test_retrieval_api.py tests/test_retrieval_benchmark.py -v
# Result: 24 passed in 5.19s

# 2. Complete Core Backend Test Suite (169 Tests)
$env:PYTHONPATH="backend"; python -m pytest tests/ -q
# Result: 169 passed in 55.90s (100% pass rate, 0 failures, 0 regressions)

# 3. Sample Project Integration Tests (5 Tests)
python -m pytest test_projects/sample_project/tests/ -v
# Result: 5 passed in 0.66s

# 4. Total Platform Tests
# Result: 174 passed across the entire codebase

# 5. Python Syntax Compilation Check
python -c "import compileall; compileall.compile_dir('backend', force=True, quiet=1); compileall.compile_dir('tests', force=True, quiet=1)"
# Result: ALL FILES COMPILED CLEANLY

# 6. Frontend Production Build Check
npm --prefix frontend run build
# Result: Vite built cleanly in 3.15s (dist/index.html 0.78 kB, assets 1,245.06 kB)
```

### 7.2 Breakdown of Newly Added Phase 2D Tests
- `tests/test_embedding_audit.py` (7 tests): Initialization metadata, hash fallback detection, 384-dim vector length, L2 unit normalization, empty/whitespace handling, determinism, model catalog support.
- `tests/test_ground_truth_audit.py` (3 tests): Dataset completeness (25 tasks), file existence in sample project, detection of missing/duplicate files.
- `tests/test_retrieval_api.py` (2 tests): JSON schema validation for `/api/evaluation/retrieval-comparison` and `/api/evaluation/ground-truth-audit`.
- `tests/test_retrieval_benchmark.py` (12 tests): Standard IR cutoff $K$ denominator verification, empty retrieval, empty expected files, duplicate retrieved citations, reciprocal rank placement, macro/micro aggregation, raw result and summary consistency, offline Sourcegraph integrity, historical experiment file preservation.

---

## 8. Remaining Limitations & Manual Setup Requirements

1. **Local Repository Remote Indexing on Sourcegraph:**
   - Public Sourcegraph Cloud (`https://sourcegraph.com/.api/graphql`) cannot index local files directly from disk without a self-hosted instance or a public/private Git repository mirror.
   - To activate live evaluation on Approach B, a self-hosted Sourcegraph container (`sourcegraph/server:latest`) or linked GitHub repository with `SOURCEGRAPH_URL` and `SOURCEGRAPH_TOKEN` in `.env` is required.
2. **Neural Model Environment Dependencies:**
   - Running genuine transformer neural embeddings requires installing `sentence-transformers` and PyTorch (`pip install sentence-transformers torch`). The fallback vectorizer provides full offline functionality with zero external dependencies.
3. **Generic Ground-Truth Prompts:**
   - 4 of the 25 benchmark tasks (`BUG-01`, `BUG-03`, `REF-01`, `REF-03`) use generic query phrasing ("this function", "this module") without explicit symbol names. While Hit Rate@5 remains high (92.00%), enhancing these queries in a future dataset revision (e.g., Dataset v2.0.0) with explicit function references would improve Precision@1.

---

## 9. Recommended Next Phase: Phase 3

### Phase 3 Proposed Scope:
1. **Sourcegraph Local Container or Mock Server Pipeline:**
   - Configure a verified local Sourcegraph test container or official mock server to benchmark Approach B against real GraphQL AST search responses.
2. **Dataset Versioning & Comparative Progression:**
   - Introduce `questions_v2.json` with disambiguated prompts while preserving `questions.json` (v1.0.0) as the historical baseline.
3. **Automated CI/CD Retrieval Regression Thresholds:**
   - Add automated PR checks that assert Hit Rate@5 $\ge 90\%$ and MRR $\ge 0.70$ on every commit.

---

*Report certified by the DevPilot AI Evaluation Research Team. Phase 2D complete.*
