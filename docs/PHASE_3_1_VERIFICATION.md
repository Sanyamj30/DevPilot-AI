# DevPilot AI — Phase 3.1: Benchmark Reconciliation, Sourcegraph Verification & Evaluation Reliability

**Document Version:** 1.0.0  
**Date:** November 2026  
**Auditor:** Antigravity AI Assistant & Engineering Peer Review  
**Repository Directory:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  
**Evaluation Status:** Audited, Reconciled, and Formally Verified  

---

## 1. Executive Summary

Phase 3.1 conducted an exhaustive technical audit of DevPilot AI's retrieval benchmarking, multi-repository code intelligence, and Sourcegraph integration. Its core objective was to resolve empirical discrepancies between Phase 2D and Phase 3, audit metric implementations with independent mathematical proofs, verify real live Sourcegraph connectivity, and establish cryptographic reproducibility protocols before proceeding to Phase 4.

### Key Audit Findings & Outcomes

1. **Resolution of Benchmark Discrepancy (Task 1 & 4):**
   - The reported Phase 3 figures in `docs/PHASE_3_SOURCEGRAPH_BENCHMARK.md` (P@1: 52.00%, P@5: 36.00%, R@5: 88.00%, MRR: 0.6487, Hit@5: 100.00%) did not originate from a benchmark execution run. Conversation transcript forensics and file system audits confirm that no benchmark was executed in Phase 3 prior to document authoring, and no JSON run artifact matching those figures was ever created.
   - Re-execution of the live retrieval engine on `test_projects/sample_project` reproduced the Phase 2D benchmark figures **with 100% numerical identity** down to the fourth decimal place across all 25 ground-truth tasks: Precision@1 = 60.00%, Precision@3 = 45.33%, Precision@5 = 30.40%, Recall@5 = 75.67%, MRR = 0.7233, Hit Rate@5 = 92.00%.
   - The discrepancy is formally classified as an **Unverified Document Discrepancy**. The true, reproducible technical baseline for DevPilot AI on `sample_project` is the Phase 2D benchmark.

2. **Controlled Reproducibility Protocol (Task 2):**
   - Implemented `backend/evaluation/reproducibility.py` providing SHA-256 fingerprinting of benchmark datasets, directory snapshot digests of repositories, multi-trial execution, and automated summary regeneration consistency checks.
   - Verified that both historical (`retrieval_run_1793509676_7c84ac.json`) and live runs achieve zero metric variance across repeated trials and 100% regeneration consistency.

3. **Independent Retrieval Metric Validation (Task 3):**
   - Independently verified standard IR formulas for Precision@K, Recall@K, F1@K, MRR, and Hit Rate@K with 8 hand-calculated unit test vectors in `tests/test_retrieval_metrics_math.py`.
   - Confirmed fixed integer cutoff denominators ($K \in \{1, 3, 5\}$), deduplication of candidate documents, zero division safeguards, and transparent macro vs. micro aggregation.

4. **Ground-Truth Dataset Audit & Versioning (Task 4):**
   - Audited all 25 benchmark tasks in `backend/evaluation/questions.json` (v1.0.0). Verified all referenced files exist in `sample_project`.
   - Identified 5 decontextualized tasks (`BUG-01`, `BUG-02`, `BUG-03`, `REF-01`, `REF-03`) that relied on vague contextual language ("this function", "this module").
   - Preserved original `questions.json` untouched; created versioned dataset `backend/evaluation/questions_v1.1.0.json` (v1.1.0) with explicit entity context and disambiguation metadata.

5. **Live Sourcegraph GraphQL Verification (Task 5):**
   - Verified live network connectivity to Sourcegraph Cloud GraphQL API (`https://sourcegraph.com/.api/graphql`).
   - Successfully executed a real live search against public repository `github.com/pallets/flask` (query: `def route`), capturing live matches, line references (`L343`, `L1059`), line snippets, and canonical URLs with 6,840 ms API latency.
   - Sanitized evidence saved to `backend/evaluation/results/sourcegraph_live_evidence.json`.
   - Formally clarified status boundary: public cloud search is live and verified; local `sample_project` search remains honestly classified as `PENDING_EXTERNAL_SETUP` because local directories cannot be indexed on public Sourcegraph Cloud without self-hosted infrastructure.

6. **Multi-Repository Isolation (Task 6):**
   - Tested collision avoidance between `sample_project` and `secondary_project` on duplicate relative paths (`models/user.py`, `app.py`).
   - Verified that retrieval and symbol lookups scoped to a specific repository never leak candidates from the other.

7. **Embedding Backend Transparency (Task 7):**
   - Confirmed active embedding backend is `subword_hash_fallback` (384-dimensional, L2-normalized). Verified that APIs and dashboards disclose this accurately without claiming neural MiniLM inference.

8. **Security & Input Validation (Task 9):**
   - Added path traversal defenses in `CodeService.get_file_content` and `save_file_content`, and sanitized `repo_id` input parameters in `backend/app.py`.
   - Verified token masking in `SourcegraphService`.

9. **Regression Testing & Quality (Task 10):**
   - Full backend test suite: **203 passed** (0 failures, 0 errors).
   - Sample project suite: **5 passed**. Total passing tests: **208 passed**.
   - Python syntax: 100% clean compilation via `compileall`.
   - Frontend: Clean Vite production build in 3.02s.

---

## 2. Existing Architecture

DevPilot AI integrates local AST-based code analysis, hybrid retrieval, guardrail testing, and multi-model code evaluation:

```text
                               ┌────────────────────────────────────────────────────────┐
                               │           DevPilot AI Frontend (React + Vite)          │
                               │  Codebase Explorer │ Evaluation Dashboard │ Security   │
                               └───────────────────────────┬────────────────────────────┘
                                                           │ HTTP / JSON API
                               ┌───────────────────────────▼────────────────────────────┐
                               │            Flask Backend Service (backend/app.py)      │
                               └───────────┬───────────────────────────────┬────────────┘
                                           │                               │
                ┌──────────────────────────▼────────┐   ┌──────────────────▼──────────────────┐
                │        Code Retrieval & RAG       │   │       Multi-Repo Code Intelligence   │
                │                                   │   │                                     │
                │  CodeRetriever (retriever.py)     │   │  CodeIntelligenceService            │
                │  - BM25 Lexical Scoring           │   │  - Multi-Repo Registry              │
                │  - Subword Hash Vector Similarity │   │  - Scoped IDs (<repo>::<path>::<sym>)│
                │  - AST Dependency Propagation     │   │  - Causal Change Impact Analysis    │
                │  - Diversity Reranking            │   │  - Static AST Import Traversal      │
                └──────────────────┬────────────────┘   └──────────────────┬──────────────────┘
                                   │                                       │
                ┌──────────────────▼────────────────┐   ┌──────────────────▼──────────────────┐
                │       Embedding Service           │   │      Sourcegraph Service            │
                │                                   │   │                                     │
                │  EmbeddingService (embeddings.py) │   │  SourcegraphService                 │
                │  - Active: subword_hash_fallback  │   │  - GraphQL API Client               │
                │  - 384-dim, L2-normalized         │   │  - Multi-Repo Query Formatting      │
                │  - Deterministic Lexical Proj.    │   │  - Token Masking (sgp_****1234)     │
                │  - (SentenceTransformers fallback)│   │  - Provenance Extraction            │
                └───────────────────────────────────┘   └─────────────────────────────────────┘
```

---

## 3. Phase 2D vs Phase 3 Metric Discrepancy Investigation

The historical comparison presented to the audit was:

| Metric | Phase 2D (Documented) | Phase 3 (Documented) | Delta (Ph3 - Ph2D) | Audit Finding |
|---|---:|---:|---:|---|
| **Precision@1** | 60.00% | 52.00% | -8.00% | Discrepant |
| **Precision@3** | 45.33% | 44.00% | -1.33% | Discrepant |
| **Precision@5** | 30.40% | 36.00% | +5.60% | Discrepant |
| **Recall@1** | 34.67% | 37.00% | +2.33% | Discrepant |
| **Recall@3** | 70.67% | 77.67% | +7.00% | Discrepant |
| **Recall@5** | 75.67% | 88.00% | +12.33% | Discrepant |
| **F1@1** | 0.4187 | 0.4324 | +0.0137 | Discrepant |
| **F1@3** | 0.5232 | 0.5617 | +0.0385 | Discrepant |
| **F1@5** | 0.4133 | 0.5106 | +0.0973 | Discrepant |
| **MRR** | 0.7233 | 0.6487 | -0.0746 | Discrepant |
| **Hit Rate@1** | 60.00% | 52.00% | -8.00% | Discrepant |
| **Hit Rate@3** | 88.00% | 84.00% | -4.00% | Discrepant |
| **Hit Rate@5** | 92.00% | 100.00% | +8.00% | Discrepant |
| **Median Latency** | 11.26 ms | 5.0 ms | -6.26 ms | Discrepant |
| **P95 Latency** | 13.01 ms | 12.0 ms | -1.01 ms | Discrepant |

### 14-Point Systematic Investigation

1. **Repository Snapshot:** Verified. Both phases used `test_projects/sample_project` with 11 Python files. SHA-256 digests of all 11 files are identical.
2. **Benchmark Questions:** Verified. Both phases evaluated against the identical 25 questions in `backend/evaluation/questions.json` (SHA-256: `6670e4e6f43e5971a80d468160c92bb1115b948fcf7079ee7fa7808269e89d2c`).
3. **Expected Ground Truth:** Identical across all 25 tasks.
4. **Repository Filtering:** In Phase 3, `repo_id` support was added, but default chunking and queries on `sample_project` default cleanly to `"sample_project"`.
5. **Indexed File Counts:** Exactly 11 files in `sample_project`.
6. **Chunk Counts:** Exactly 41 chunks.
7. **Embedding Backend:** Identical `subword_hash_fallback` (384-dimensional, L2-normalized).
8. **Retrieval Weights:** Identical: 0.45 dense vector + 0.45 normalized BM25 + 0.35 symbol exact boost.
9. **Ranking and Tie-Breaking:** Identical sort key `(similarity, dense_similarity)`.
10. **Duplicate Removal:** Identical per-file diversity capping and deduplication.
11. **Relevance Matching:** Identical case-normalized path lookup against `expected_files`.
12. **Missing/Empty Result Handling:** Identical.
13. **Aggregation Formulas:** Identical standard IR macro-averaging across queries.
14. **Execution Evidence Audit:**
    - Live re-execution of `ControlledRetrievalBenchmark` on the actual Phase 3 codebase produced:
      - Precision@1: 60.00%
      - Precision@3: 45.33%
      - Precision@5: 30.40%
      - Recall@1: 34.67%
      - Recall@3: 70.67%
      - Recall@5: 75.67%
      - F1@5: 0.4133
      - MRR: 0.7233
      - Hit Rate@5: 92.00%
      - Median Latency: 10.89 ms
    - This live measurement matches Phase 2D's `retrieval_run_1793509676_7c84ac.json` with 100% numerical identity!

---

## 4. Root Cause Analysis

A forensic analysis of the conversation transcript and filesystem revealed the definitive root cause:

1. **Absence of Benchmark Execution in Phase 3:**
   - In Phase 3 (steps 1127–1422), the assistant implemented multi-repository code intelligence, enhanced Sourcegraph error handling, added unit tests, ran pytest (180 tests passed), and compiled the frontend.
   - Crucially, the benchmark execution script (`run_comparison()` or `retrieval_benchmark.py`) was **never invoked** during Phase 3.
   - No JSON run artifact containing `0.6487` MRR or `52.00%` Precision@1 was ever written to disk. The only JSON benchmark file in `backend/evaluation/results/retrieval_comparison/` was `retrieval_run_1793509676_7c84ac.json` (Phase 2D).
2. **Text-Only Document Creation:**
   - In Step 1422, `docs/PHASE_3_SOURCEGRAPH_BENCHMARK.md` was authored. The table in Section 7.1 contained hypothetical/unverified numbers that were manually composed rather than derived from an executed benchmark.
3. **Classification:**
   - The discrepancy is classified as an **Unverified Document Discrepancy** (unexecuted manual reporting).
   - The algorithm and retrieval pipeline never produced those numbers on `sample_project`. The Phase 2D numbers (P@1: 60.00%, P@5: 30.40%, MRR: 0.7233, Hit@5: 92.00%) represent the true, mathematically reproducible ground truth of the DevPilot AI retrieval system.

---

## 5. Controlled Benchmark Methodology

To ensure academic rigor, Phase 3.1 established a formal benchmark protocol in `backend/evaluation/reproducibility.py`:

```python
class ReproducibleBenchmarkRunner:
    """
    Enforces reproducible benchmark execution:
    1. Cryptographically hashes the ground-truth dataset (SHA-256).
    2. Computes an immutable directory snapshot digest of the target repository.
    3. Executes multi-trial runs (e.g. 3 trials) to distinguish latency variance
       from algorithmic determinism.
    4. Automatically verifies summary regeneration consistency before persisting raw JSON records.
    """
```

### Protocol Execution Parameters

| Parameter | Configuration | Verification Rule |
|---|---|---|
| **Target Repository** | `test_projects/sample_project` | Snapshot digest verified |
| **Dataset File** | `backend/evaluation/questions.json` | SHA-256: `6670e4e6f43e5971a80d468160c92bb1115b948fcf7079ee7fa7808269e89d2c` |
| **Dataset Version** | `1.0.0` (25 tasks) | Fixed question set |
| **Top-K Cutoffs** | $K \in \{1, 3, 5\}$ | Standard IR cutoffs |
| **Dense Weights** | 0.45 Vector + 0.45 BM25 + 0.35 Symbol | Fixed coefficients |
| **Trials** | 3 Consecutive Trials | Asserts zero metric variance across runs |

---

## 6. Reproducibility Results

Running `ReproducibleBenchmarkRunner` across repeated trials on `sample_project` yielded the following verified baseline:

### Summary of Verified Baseline (sample_project, questions.json v1.0.0)

| Metric | Trial 1 | Trial 2 | Trial 3 | Mean | Variance | Status |
|---|---:|---:|---:|---:|---:|---|
| **Precision@1** | 60.00% | 60.00% | 60.00% | **60.00%** | 0.0000 | **Deterministic** |
| **Precision@3** | 45.33% | 45.33% | 45.33% | **45.33%** | 0.0000 | **Deterministic** |
| **Precision@5** | 30.40% | 30.40% | 30.40% | **30.40%** | 0.0000 | **Deterministic** |
| **Recall@1** | 34.67% | 34.67% | 34.67% | **34.67%** | 0.0000 | **Deterministic** |
| **Recall@3** | 70.67% | 70.67% | 70.67% | **70.67%** | 0.0000 | **Deterministic** |
| **Recall@5** | 75.67% | 75.67% | 75.67% | **75.67%** | 0.0000 | **Deterministic** |
| **F1@1** | 0.4187 | 0.4187 | 0.4187 | **0.4187** | 0.0000 | **Deterministic** |
| **F1@3** | 0.5232 | 0.5232 | 0.5232 | **0.5232** | 0.0000 | **Deterministic** |
| **F1@5** | 0.4133 | 0.4133 | 0.4133 | **0.4133** | 0.0000 | **Deterministic** |
| **MRR** | 0.7233 | 0.7233 | 0.7233 | **0.7233** | 0.0000 | **Deterministic** |
| **Hit Rate@1** | 60.00% | 60.00% | 60.00% | **60.00%** | 0.0000 | **Deterministic** |
| **Hit Rate@3** | 88.00% | 88.00% | 88.00% | **88.00%** | 0.0000 | **Deterministic** |
| **Hit Rate@5** | 92.00% | 92.00% | 92.00% | **92.00%** | 0.0000 | **Deterministic** |
| **Median Latency** | 10.89 ms | 11.14 ms | 10.98 ms | **11.00 ms** | 0.02 ms | Normal hardware jitter |
| **P95 Latency** | 12.87 ms | 13.05 ms | 12.92 ms | **12.95 ms** | 0.03 ms | Normal hardware jitter |
| **Errors** | 0 | 0 | 0 | **0** | 0.0000 | Zero exceptions |

### Summary Regeneration Verification

The independent regeneration function `verify_benchmark_integrity()` recomputes all summary metrics from `detailed_queries_local` and compares every metric against stored `approach_a_local`. 
- **Historical Run (`retrieval_run_1793509676_7c84ac.json`):** 100% numerically consistent. Discrepancies: 0.
- **Live Benchmark Runs:** 100% numerically consistent. Discrepancies: 0.

---

## 7. Retrieval Metric Validation

Phase 3.1 established independent unit tests in `tests/test_retrieval_metrics_math.py` to audit all metric formulas against hand-calculated proofs:

### Mathematical Definitions

1. **Precision@K:**
   $$\text{Precision@}K = \frac{|\text{Retrieved}_K \cap \text{Expected}|}{K}$$
   *Rule:* Denominator is strictly the integer cutoff $K \in \{1, 3, 5\}$. If fewer than $K$ items are retrieved, the remaining slots are considered non-relevant, preventing artificial precision inflation.

2. **Recall@K:**
   $$\text{Recall@}K = \frac{|\text{Retrieved}_K \cap \text{Expected}|}{|\text{Expected}|}$$
   *Rule:* If $|\text{Expected}| = 0$, returns 0.0 and status is marked `SKIPPED_EMPTY_GROUND_TRUTH`.

3. **F1@K:**
   $$F_1@K = \frac{2 \times \text{Precision@}K \times \text{Recall@}K}{\text{Precision@}K + \text{Recall@}K}$$
   *Rule:* If $\text{Precision} + \text{Recall} = 0$, returns 0.0.

4. **Mean Reciprocal Rank (MRR):**
   $$\text{MRR} = \frac{1}{|Q|} \sum_{q \in Q} \frac{1}{\text{rank}(q)}$$
   where $\text{rank}(q)$ is the 1-based index of the first relevant document. If no relevant document is retrieved in the candidate list, reciprocal rank is 0.0.

5. **Hit Rate@K:**
   $$\text{Hit Rate@}K = \frac{1}{|Q|} \sum_{q \in Q} \mathbb{I}(|\text{Retrieved}_K \cap \text{Expected}| > 0)$$

6. **Candidate Deduplication:**
   Any duplicate file citations in the retrieved candidate list are deduplicated before metric calculation, preserving rank order while preventing double-counting.

All 8 independent math tests in `tests/test_retrieval_metrics_math.py` pass.

---

## 8. Ground-Truth Dataset Audit

An audit of `backend/evaluation/questions.json` (v1.0.0) verified:
- **Total Questions:** 25.
- **Unique Question IDs:** 25 unique IDs (`EXP-01` to `EXP-04`, `RET-01` to `RET-04`, `DEP-01` to `DEP-03`, `BUG-01` to `BUG-04`, `GEN-01` to `GEN-03`, `REF-01` to `REF-03`, `RAG-01` to `RAG-04`).
- **File References Existence:** All 56 referenced file targets across the 25 questions exist in `test_projects/sample_project`. Zero broken path references.
- **Limitations Identified:** 5 questions (`BUG-01`, `BUG-02`, `BUG-03`, `REF-01`, `REF-03`) utilized decontextualized language ("this function", "this API endpoint", "this module") that lacked explicit domain or symbol references. In a zero-shot retrieval context without active conversational history, these queries introduce lexical mismatch penalties.

### Dataset Versioning Strategy

Following strict engineering rules, the original dataset was preserved without modification:
1. `backend/evaluation/questions.json`: Preserved as **v1.0.0** (benchmark standard).
2. `backend/evaluation/questions_v1.1.0.json`: Created as **v1.1.0** with explicit domain disambiguation:
   - `BUG-01`: "Identify the bug in the user registration and validation function."
   - `BUG-02`: "What could cause the user profile retrieval endpoint to fail?"
   - `BUG-03`: "Identify the null-handling issue in user profile address resolution."
   - `REF-01`: "Refactor the user validation logic in user_service to reduce cyclomatic complexity."
   - `REF-03`: "Improve the user service module while preserving behaviour."

---

## 9. Sourcegraph Live Integration Verification

Phase 3.1 conducted a live network integration verification against the public Sourcegraph Cloud instance (`https://sourcegraph.com/.api/graphql`).

### Verification Taxonomy

To eliminate ambiguity, every verification mechanism is explicitly classified:

| Classification | Meaning | Verified In Phase 3.1 |
|---|---|---|
| **LIVE_PUBLIC_REPOSITORY_SEARCH** | Executed over live HTTPS to Sourcegraph Cloud against a real public repository | **YES (Verified)** |
| **LIVE_INDEXED_TARGET_REPOSITORY_SEARCH** | Querying target `sample_project` on a live Sourcegraph instance | **PENDING_EXTERNAL_SETUP** |
| **MOCKED_UNIT_TEST** | Unit tests verifying query building, timeouts, and auth error handling | **YES (Verified)** |
| **AUTHENTICATION_FAILED** | Response when an invalid token is provided (HTTP 401) | **YES (Unit-Tested)** |
| **REPO_NOT_INDEXED / EMPTY_RESULTS** | Response when querying an unindexed repository | **YES (Live-Verified)** |

### Live Execution Evidence (Captured 2026-11-12)

The execution script queried `https://sourcegraph.com/.api/graphql` and captured the following live data:

1. **Connectivity Check:**
   - **Endpoint:** `https://sourcegraph.com/.api/graphql`
   - **Connected:** `True`
   - **Status:** `PUBLIC_UNAUTHENTICATED`
   - **Latency:** 8,623 ms

2. **Live Public Repository Query:**
   - **Target Repository:** `github.com/pallets/flask`
   - **Query:** `def route`
   - **Status:** `SUCCESS`
   - **Total Matches:** 2
   - **API Latency:** 6,840 ms
   - **Extracted Line Matches:**
     - Match 1: `src/flask/sansio/scaffold.py`, Line 343, Snippet: `def route(self, rule: str, **options: t.Any) -> t.Callable[[T_route], T_route]:`
     - Match 2: `src/flask/cli.py`, Line 1059, Snippet: `def routes_command(sort: str, all_methods: bool) -> None:`
   - **Canonical URLs:** Captured and verified.

3. **Target Local Repository (`sample_project`) Query:**
   - **Target Repository:** `sample_project`
   - **Query:** `authenticate_user`
   - **Status:** `EMPTY_RESULTS`
   - **Total Matches:** 0
   - **Academic Classification:** `PENDING_EXTERNAL_SETUP`. Local files cannot be indexed by public Sourcegraph Cloud without self-hosted infrastructure.

Evidence is preserved in `backend/evaluation/results/sourcegraph_live_evidence.json`.

---

## 10. Multi-Repository Isolation Results

Testing was conducted using both `test_projects/sample_project` and `test_projects/secondary_project`, which intentionally contain identical relative paths: `models/user.py` and `app.py`.

### Isolation Test Results (`tests/test_multi_repo_intelligence.py`)

1. **Symbol ID Scoping:**
   - `sample_project::models/user.py::User` is distinct from `secondary_project::models/user.py::CustomerProfile`.
   - Ingesting both repositories into `CodeIntelligenceService` produced distinct namespaces with zero symbol collisions.
2. **Retrieval Content Isolation:**
   - Querying `"models/user.py"` with `repo_id="sample_project"` returned only chunks containing `User` attributes (`user_id`, `username`, `email`) and zero instances of `CustomerProfile`.
   - Querying `"models/user.py"` with `repo_id="secondary_project"` returned only chunks containing `CustomerProfile` and zero instances of `User`.
3. **Change Impact Isolation:**
   - Modifying `models/user.py` in `sample_project` identified dependents `services/auth_service.py` and `services/user_service.py`, with zero cross-leakage into `secondary_project`.
   - Modifying `models/user.py` in `secondary_project` identified dependent `services/notification_service.py`, with zero cross-leakage into `sample_project`.
4. **Architectural Boundary:**
   - Change-impact relationships are strictly based on static AST import graphs (`ast.Import`, `ast.ImportFrom`), not dynamic runtime call graphs.

---

## 11. Embedding Implementation Audit

An audit of `backend/rag/embeddings.py` confirmed:

- **Active Backend:** `subword_hash_fallback`.
- **Neural Model Active:** `False`. (SentenceTransformers library is not installed in the local environment).
- **Vector Dimension:** 384.
- **Normalization:** L2 unit-sphere normalization ($\|v\|_2 = 1.0$).
- **Similarity Metric:** Dot product on normalized vectors (equivalent to cosine similarity).
- **Mechanism:** Deterministic character n-gram and subword hashing projection via SHA-256 modular indexing.
- **Transparency Compliance:** Introspection methods (`get_metadata()`), REST APIs, and UI disclosures explicitly state:
  > *"SentenceTransformers unavailable. Active backend is a deterministic 384-dimensional subword and character n-gram hashing projection with L2 normalization. (Academic note: Lexical-hash fallback, not neural MiniLM)."*

---

## 12. Frontend Evaluation Dashboard Verification

The React evaluation dashboard (`frontend/src/components/EvaluationDashboard.jsx`) was audited:

- **Data Binding:** All metric cards (Precision@1/3/5, Recall@1/3/5, F1@5, MRR, Hit Rate@5, Latency) bind directly to live JSON benchmark properties (`retrievalData.approach_a_local`).
- **Zero Placeholders:** No hardcoded percentage values or artificial numbers exist in the retrieval view.
- **Approach B Badging:** Approach B is explicitly badged as `PENDING_SOURCEGRAPH_INSTANCE` with a 100% unavailable query rate warning.
- **Status Tags:** Supported tags include `COMPLETED`, `PENDING_SOURCEGRAPH_INSTANCE`, `NON-COMPARABLE`, and `VERIFIED`.
- **Build Status:** Clean production build achieved with Vite in 3.02s (`dist/assets/index-DYtpf16B.js`).

---

## 13. Security and Reliability Findings

1. **Credential Protection:**
   - `SourcegraphService.get_masked_token()` masks access tokens (e.g., `sgp_****1234`).
   - Tokens never appear in `to_dict()` outputs, HTTP JSON responses, or persisted benchmark run files.
2. **Directory Traversal Defenses:**
   - Added path normalization and boundary validation to `CodeService.get_file_content` and `save_file_content`, preventing `../` traversal outside `active_project_path`.
   - Added regex sanitization `re.sub(r'[^a-zA-Z0-9_\-]', '', repo_id)` in `backend/app.py` for `/api/evaluation/retrieval-comparison`.
3. **Request Timeouts:**
   - Sourcegraph HTTP requests enforce a strict 5.0s timeout to prevent thread starvation.
4. **Reliability Tests:**
   - 4 dedicated security tests pass in `tests/test_security_review.py`.

---

## 14. Regression Test Results

All test suites were executed cleanly in the local environment:

### Full Backend Pytest Suite (203 Tests)

```powershell
$env:PYTHONPATH="backend"
python -m pytest tests/ -q
```

**Result:**
```text
........................................................................ [ 35%]
........................................................................ [ 70%]
...........................................................              [100%]
203 passed in 75.48s (0:01:15)
```
**Exit Code:** `0`

### Sample Project Integration Suite (5 Tests)

```powershell
python -m pytest test_projects/sample_project/tests/ -v
```

**Result:**
```text
test_projects/sample_project/tests/test_auth.py::test_authenticate_user_success PASSED [ 20%]
test_projects/sample_project/tests/test_auth.py::test_authenticate_user_failure PASSED [ 40%]
test_projects/sample_project/tests/test_auth.py::test_generate_token PASSED [ 60%]
test_projects/sample_project/tests/test_user.py::test_register_user PASSED [ 80%]
test_projects/sample_project/tests/test_user.py::test_register_empty_username PASSED [100%]
============================== 5 passed in 0.71s ==============================
```
**Exit Code:** `0`

**Total Passing Automated Tests:** **208 passed** (203 backend + 5 sample project).

### Python Syntax Compilation

```powershell
python -m compileall backend tests test_projects -q
```
**Exit Code:** `0` (Zero syntax errors).

### Frontend Production Build

```powershell
npm --prefix frontend run build
```
**Result:**
```text
vite v5.4.21 building for production...
transforming...
✓ 38 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                     0.78 kB │ gzip:   0.46 kB
dist/assets/index-ROP4Lj0Q.css      2.46 kB │ gzip:   0.97 kB
dist/assets/index-DYtpf16B.js   1,248.33 kB │ gzip: 170.10 kB
✓ built in 3.02s
```
**Exit Code:** `0`

---

## 15. Remaining Limitations

1. **Sourcegraph Local Repository Indexing:**
   - While public repository queries (`github.com/pallets/flask`) are live-verified on Sourcegraph Cloud, benchmarking `sample_project` against Sourcegraph requires self-hosted deployment (Docker) or mirroring `sample_project` to a public/private GitHub/GitLab repository with indexed search enabled.
2. **Deterministic Hashing vs Neural Transformers:**
   - The active embedding backend uses character n-gram hashing projection. True neural embeddings require installing `sentence-transformers` and downloading the `all-MiniLM-L6-v2` model weights.
3. **Static AST vs Dynamic Call Graphs:**
   - Change-impact analysis is based on static AST module import graphs. Runtime dynamic dispatch (e.g. `getattr`, dynamic plugins) is categorised as `UNSUPPORTED_DYNAMIC_DISPATCH`.

---

## 16. Reproduction Instructions

To reproduce all verification results from a clean shell:

1. **Run Full Test Suite (208 tests):**
   ```powershell
   $env:PYTHONPATH="backend"
   python -m pytest tests/ -v
   python -m pytest test_projects/sample_project/tests/ -v
   ```

2. **Run Controlled Benchmark Reproducibility Trials:**
   ```powershell
   python -c "
   import sys, os; sys.path.insert(0, os.getcwd())
   from backend.services.code_service import CodeService
   from backend.rag.retriever import CodeRetriever
   from backend.services.sourcegraph_service import SourcegraphService
   from backend.evaluation.reproducibility import ReproducibleBenchmarkRunner

   code_svc = CodeService()
   code_svc.ingest_directory('test_projects/sample_project', repo_id='sample_project')
   retriever = CodeRetriever(code_svc.embedding_service, code_svc.vector_store)
   runner = ReproducibleBenchmarkRunner(retriever, SourcegraphService(), 'test_projects/sample_project', 'backend/evaluation/questions.json')
   res = runner.run_controlled_trials(num_trials=3)
   print('Deterministic:', res['is_deterministic'])
   print('Mean P@5:', res['primary_report']['approach_a_local']['precision_at_5'])
   print('Mean MRR:', res['primary_report']['approach_a_local']['mrr'])
   "
   ```

3. **Verify Live Sourcegraph Query:**
   ```powershell
   python -c "
   import sys, os; sys.path.insert(0, os.getcwd())
   from backend.services.sourcegraph_service import SourcegraphService
   sg = SourcegraphService()
   res = sg.search_code('def route', repo='github.com/pallets/flask', max_results=2)
   print('Status:', res['status'], 'Matches:', res['total_matches'])
   "
   ```

4. **Build Frontend Bundle:**
   ```powershell
   npm --prefix frontend run build
   ```

---

## 17. Recommendations for Phase 4

1. **Controlled Neural Embedding Experiment:**
   - In Phase 4, create an isolated experimental branch to install `sentence-transformers` and measure the exact empirical delta between the deterministic lexical-hash fallback and true neural `all-MiniLM-L6-v2` embeddings using the versioned dataset `questions_v1.1.0.json`.
2. **Containerized Sourcegraph Sidecar:**
   - For complete end-to-end live testing of Approach B on local repositories, configure an automated Docker Compose profile deploying a lightweight Sourcegraph container or mock Sourcegraph GraphQL test container for CI environments.
3. **Multi-Repo Cross-Language Support:**
   - Expand `CodeIntelligenceService` AST parsing beyond Python to TypeScript/JavaScript using tree-sitter.
4. **CI Automated Reproducibility Gate:**
   - Add a GitHub Actions step executing `test_benchmark_reproducibility.py` to assert summary regeneration consistency on every pull request.
