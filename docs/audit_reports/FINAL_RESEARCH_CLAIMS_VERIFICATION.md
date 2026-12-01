# DevPilot AI — Final Independent Research Claims & Evidence Verification

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-25  
**Auditor:** Principal Software Architect, Senior Application Security Engineer, & Academic Research Auditor  
**Scope:** Direct source-code and empirical artifact verification of the retrieval pipeline, model fallbacks, paired statistical tests, and Phase 4.2.5 release readiness before final submission freeze.

---

## Executive Summary of Claim Statuses

Every technical, architectural, empirical, and statistical claim has been independently investigated directly against the active implementation source code and canonical experiment artifacts (`backend/evaluation/results/adaptive/final_experiment/`).

| Claim ID | Claim Description | Verified Determination | Assigned Status |
| :--- | :--- | :--- | :--- |
| **CLM-RET-01** | Retrieval Architecture | Implements Hybrid Dense + Lexical BM25 retrieval with exact-symbol boosting and import DAG propagation. | **VERIFIED WITH QUALIFICATION** |
| **CLM-RET-02** | Fusion Mechanism | Implements Normalized Weighted Linear Score Fusion: $\text{Score} = 0.45 \cdot \text{DenseSim} + 0.45 \cdot \text{NormBM25} + \min(\text{ExactBoost}, 0.35) + \text{DepBoost}$ ($\text{ExactBoost} \le 0.35, \text{DepBoost}=0.18$), NOT Reciprocal Rank Fusion (RRF). | **INCORRECT — CORRECTED** |
| **CLM-EXP-01** | Experimental Conditions | Distinguishes Static Baseline (76.0%, 76/100), Condition A Unguarded Adaptive (42.5%, 17/40, -33.5% raw drop), and Condition B Guarded Adaptive (47.5%, 19/40, +5.0% gain over Condition A; -28.5% net drop from baseline). | **VERIFIED** |
| **CLM-RET-03** | Embedding Representation | Uses 384-dimensional vectors; in local evaluation host, transparent deterministic subword/n-gram hashing projection was active. | **VERIFIED WITH QUALIFICATION** |
| **CLM-RET-04** | Hit@5 Metric (92.0%) | 23/25 unique benchmark tasks (92/100 baseline model queries) retrieved $\ge 1$ expected file in top 5 chunks. | **VERIFIED** |
| **CLM-EXE-01** | Total Evaluations (140) | 100 baseline evaluations (Round 0) + 22 evaluations (Round 1) + 18 evaluations (Round 2). | **VERIFIED** |
| **CLM-EXE-02** | Raw Model Generations (128) | 88 in Round 0, 22 in Round 1, 18 in Round 2 executed as direct successful LLM generations. | **VERIFIED** |
| **CLM-EXE-03** | Fallback Responses (12) | 11 CodeLlama fallbacks and 1 StarCoder2 fallback in Round 0 due to context/timeout thresholds; 0 in Rounds 1–2. | **VERIFIED** |
| **CLM-EXE-04** | Fallback Scoring Integrity | Fallbacks scored strictly as failed (`correct = False`, 0/12 passed); none contributed to the 76/100 baseline accuracy. | **VERIFIED** |
| **CLM-ADR-01** | Class-Level Discovery Rate | $4 / 8 = 50.0\%$ of active taxonomy weakness classes discovered strictly during adaptive rounds. | **VERIFIED** |
| **CLM-ADR-02** | Failure-Point Discovery Rate | $21 / 41 = 51.22\%$ of total unique failure instances exposed exclusively through adaptive testing. | **VERIFIED** |
| **CLM-EFF-01** | Discovery Efficiency Multiplier | Adaptive probing achieved 2.625× discovery efficiency per test budget ($0.525 \text{ vs } 0.200 \text{ weaknesses/test}$). | **VERIFIED** |
| **CLM-STAT-01** | Paired Contingency Table | $N=40$ pairs: $a=0$ (both +), $b=21$ (unguarded only +), $c=0$ (guarded only +), $d=19$ (neither +). | **VERIFIED** |
| **CLM-STAT-02** | McNemar Test Significance | Continuity-corrected $\chi^2_{\text{corr}} = 19.0476, p = 1.27 \times 10^{-5} < 0.0001$; uncorrected $\chi^2 = 21.0000, p = 4.59 \times 10^{-6}$; exact binomial $p = 9.54 \times 10^{-7}$. | **VERIFIED** |
| **CLM-SEC-01** | Platform Security Suite (786) | 786/786 automated tests pass (129 security, 651 core/adversarial, 6 sample project tests), 0 failures. | **VERIFIED** |
| **CLM-SEC-02** | Live Container Execution | Docker/Podman CLI is not installed on Windows host; live container execution remains unverified on host. | **NOT VERIFIED (STAGING PREREQUISITE)** |
| **CLM-REL-01** | Final Release Status | Conditional Approval pending live container smoke testing in a target Linux/staging environment. | **VERIFIED WITH QUALIFICATION** |

---

## 1. Actual Retrieval Architecture and Source-Code Evidence

### 1.1 Architectural Determination
The active codebase genuinely implements a **Hybrid Dense + Lexical BM25 Retrieval Architecture with Exact-Symbol Lexical Boosting and AST Dependency Graph Propagation**.

The search of the active execution path confirmed that retrieval is implemented in:
- [`backend/rag/retriever.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/rag/retriever.py) (`CodeRetriever`)
- [`backend/rag/embeddings.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/rag/embeddings.py) (`EmbeddingService`)
- [`backend/rag/vector_store.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/rag/vector_store.py) (`VectorStore`)

### 1.2 Component-by-Component Source-Code Audit
1. **Embedding Generation & Vector Representation:**
   - Class: `EmbeddingService` in `backend/rag/embeddings.py` (lines 37–85).
   - Dimension: 384 dimensions with $L_2$ unit-sphere normalization.
   - Active Backend in Evaluation Environment: Sentence-Transformers was not installed in the evaluation Python environment; therefore, the transparent fallback backend was active:
     ```python
     # backend/rag/embeddings.py line 78
     self.backend_type = "subword_hash_fallback"
     self.is_neural = False
     self.status = "ACTIVE_HASH_FALLBACK"
     ```
     This deterministic 384-dimensional subword and character n-gram hashing vectorizer projects lexical tokens onto the unit sphere, computing cosine similarity via dot product.
2. **Vector Persistence & Cosine Similarity:**
   - Class: `VectorStore` in `backend/rag/vector_store.py` (lines 40–75).
   - Storage: In-memory arrays serialized to JSON (`backend/rag/vector_store.json`).
   - Similarity: Cosine similarity calculated via normalized dot product:
     ```python
     # backend/rag/vector_store.py lines 62-67
     query_vec = query_vec / np.linalg.norm(query_vec)
     doc_vec = doc_vec / np.linalg.norm(doc_vec)
     sim = float(np.dot(query_vec, doc_vec))
     ```
3. **BM25 Sparse Lexical Implementation:**
   - Method: `CodeRetriever._build_lexical_index()` in `backend/rag/retriever.py` (lines 92–122).
   - Algorithm: Okapi BM25 with parameters $k_1 = 1.5, b = 0.75$.
   - Term Frequency & Inverse Document Frequency:
     ```python
     # backend/rag/retriever.py lines 116-118
     for term, df in df_counts.items():
         idf[term] = math.log(1.0 + (total_docs - df + 0.5) / (df + 0.5))
     ```
   - Code Tokenization: Splits CamelCase and snake_case tokens (`tokenize` method, lines 60–73).
   - Domain-Specific Stemming: Custom software vocabulary rules (`STEM_RULES`, lines 25–55).
4. **Scoring & Fusion Mechanism (Correction of RRF Claim):**
   - In earlier drafts, the fusion mechanism was loosely termed "Reciprocal Rank Fusion" (RRF).
   - Source-code inspection reveals that the ranking formula is **Normalized Weighted Linear Score Fusion**, NOT rank reciprocation:
     ```python
     # backend/rag/retriever.py lines 209-229
     norm_bm25 = bm25_scores[idx] / max_bm25
     combined = (0.45 * dense_sim) + (0.45 * norm_bm25) + min(exact_boost, 0.35)
     ```
   - Exact Formula:
     $$\text{Score}(d, q) = 0.45 \cdot \text{DenseSim}(d, q) + 0.45 \cdot \text{NormBM25}(d, q) + \min(\text{ExactBoost}(d, q), 0.35) + \text{DepBoost}(d, q)$$
     where $\text{ExactBoost} \le 0.35$ for exact symbol/file matches and $\text{DepBoost} = 0.18$ for topologically adjacent modules in the AST import graph.
   - Status: **INCORRECT IN PREVIOUS DOCUMENTATION — CORRECTED ACROSS ALL REPOSITORIES**.
5. **Post-Retrieval Filtering & Diversity Reranking:**
   - Dependency graph propagation boosts connected modules by $+0.18$ (lines 262–281).
   - Diversity cutoff enforces `max_per_file` chunk quotas (lines 284–306) to prevent single-file context crowding.

---

## 2. Hit@5 Metric Calculation and Verification

### 2.1 Verification Evidence
The retrieval evaluation was audited from:
- Canonical experiment artifact: [`backend/evaluation/results/retrieval_comparison/retrieval_comparison_latest.json`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/retrieval_comparison/retrieval_comparison_latest.json)
- Evaluator runner logs: [`backend/evaluation/results/adaptive/final_experiment/rounds/round_0/round_0_records.json`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/adaptive/final_experiment/rounds/round_0/round_0_records.json)

### 2.2 Metric Definition & Calculation
- **Metric Name:** Information Retrieval Hit Rate at Rank $K=5$ ($\text{Hit@5}$, also termed $\text{Success@5}$).
- **Standard IR Cutoff:** Fixed rank cutoff $K=5$. Returning fewer than 5 files does not alter the denominator.
- **Definition:** The proportion of benchmark retrieval queries for which at least one ground-truth expected source file or symbol appears in the top-5 retrieved chunks.
- **Verification Across Datasets:**
  1. In `retrieval_comparison_latest.json` (macro-evaluation of 25 benchmark tasks):
     - Total benchmark queries: $N = 25$
     - Queries retrieving $\ge 1$ expected file: 23
     - $\text{Hit@5} = \frac{23}{25} = \mathbf{92.0\%}$
  2. In `round_0_records.json` (micro-evaluation across 4 models $\times$ 25 tasks = 100 runs):
     - Total queries evaluated: $N = 100$
     - Evaluations with `retrieval_success == True`: 92
     - $\text{Hit@5} = \frac{92}{100} = \mathbf{92.0\%}$
- **Per-Model Consistency:**
  - `qwen2.5-coder:1.5b`: 23/25 (92.0%)
  - `starcoder2:3b`: 23/25 (92.0%)
  - `codellama:latest`: 23/25 (92.0%)
  - `deepseek-coder:1.3b`: 23/25 (92.0%)
- **Root Cause of Misses:**
  The 2 failing tasks were identical across all models: `BUG-03` and `BUG-04`. These tasks involved dynamic runtime imports (`importlib.import_module`) that could not be resolved statically by the AST import graph parser.
- **Associated Information Retrieval Metrics ($K=5$):**
  - $\text{Hit@1} = 60.0\%$ (15/25)
  - $\text{Hit@3} = 88.0\%$ (22/25)
  - $\text{Hit@5} = 92.0\%$ (23/25)
  - $\text{Precision@5} = 30.40\%$
  - $\text{Recall@5} = 75.67\%$
  - $\text{MRR} = 0.7233$

---

## 3. Complete Model Execution and Fallback Accounting

### 3.1 Census of All 140 Evaluations
Every evaluation record across Round 0 (100 baseline records), Round 1 (22 adaptive records), and Round 2 (18 adaptive records) was audited.

```text
Table: Complete Execution Classification Across All 140 Evaluations
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| Model Name           | Round | Total Recorded Evals  | Successful LLM Gen| Fallback Responses | Failed / Incomplete  |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| qwen2.5-coder:1.5b   | R0    | 25                    | 25                | 0                  | 0                    |
|                      | R1    | 6                     | 6                 | 0                  | 0                    |
|                      | R2    | 4                     | 4                 | 0                  | 0                    |
|                      | Sub   | 35                    | 35 (100.0%)       | 0 (0.0%)           | 0 (0.0%)             |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| starcoder2:3b        | R0    | 25                    | 24                | 1 (GEN-02)         | 0                    |
|                      | R1    | 6                     | 6                 | 0                  | 0                    |
|                      | R2    | 4                     | 4                 | 0                  | 0                    |
|                      | Sub   | 35                    | 34 (97.1%)        | 1 (2.9%)           | 0 (0.0%)             |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| codellama:latest     | R0    | 25                    | 14                | 11 (11 tasks)      | 0                    |
|                      | R1    | 6                     | 6                 | 0                  | 0                    |
|                      | R2    | 6                     | 6                 | 0                  | 0                    |
|                      | Sub   | 37                    | 26 (70.3%)        | 11 (29.7%)         | 0 (0.0%)             |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| deepseek-coder:1.3b  | R0    | 25                    | 25                | 0                  | 0                    |
|                      | R1    | 4                     | 4                 | 0                  | 0                    |
|                      | R2    | 4                     | 4                 | 0                  | 0                    |
|                      | Sub   | 33                    | 33 (100.0%)       | 0 (0.0%)           | 0 (0.0%)             |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
| Aggregate Total      | R0-R2 | 140                   | 128 (91.4%)       | 12 (8.6%)          | 0 (0.0%)             |
+----------------------+-------+-----------------------+-------------------+--------------------+----------------------+
```

### 3.2 Audit of the 12 Fallback Records in Round 0
The 12 fallback events in Round 0 were individually inspected:
1. `starcoder2:3b`:
   - Task `GEN-02`: Model generation triggered fallback response. Scored: `correct = False`, `validation_status = "fallback"`.
2. `codellama:latest`:
   - 11 Tasks: `EXP-01`, `EXP-03`, `DEP-03`, `BUG-01`, `BUG-03`, `GEN-01`, `REF-01`, `REF-02`, `REF-03`, `RAG-01`, `RAG-02`.
   - Cause: Context token overload and inference timeout limits on larger prompt contexts.
   - All 11 records have `generation_status = "fallback"` and `correct = False`.
3. `qwen2.5-coder:1.5b` and `deepseek-coder:1.3b`:
   - 0 fallbacks across all tasks (100% direct LLM generation).
4. Rounds 1 and 2:
   - 0 fallbacks across all 40 adaptive probe evaluations (100% direct LLM generation).

---

## 4. Correct Interpretation of Baseline and Adaptive Accuracy

### 4.1 Baseline Accuracy Scoring Rule (`evaluator.py`)
Source code inspection of [`backend/evaluation/evaluator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/evaluator.py) lines 157–163 reveals the exact scoring rule:
```python
elif val_res.passed and generation_status not in ("fallback", "failed"):
    execution_status = "PASSED"
    is_correct = True
else:
    execution_status = "FAILED"
    is_correct = False
```

### 4.2 Impact on Accuracy Calculation
- **Fallback Exclusion:** The scoring logic explicitly specifies `generation_status not in ("fallback", "failed")`. Consequently, fallback responses are **strictly scored as 0/12 passed (0.0% accuracy)**.
- **No Score Inflation:** None of the 12 fallback tasks were credited toward the baseline accuracy score.
- **Genuine Model Performance:**
  - `qwen2.5-coder:1.5b`: 21 passes out of 25 successful LLM generations = **84.0%**
  - `starcoder2:3b`: 19 passes out of 24 successful LLM generations (1 fallback failed) = **76.0%**
  - `codellama:latest`: 14 passes out of 14 successful LLM generations (11 fallbacks failed) = **56.0%**
  - `deepseek-coder:1.3b`: 22 passes out of 25 successful LLM generations = **88.0%**
  - Aggregate baseline accuracy:
    $$\mathcal{A}_{\text{baseline}} = \frac{21 + 19 + 14 + 22}{100} = \frac{76}{100} = \mathbf{76.0\%}$$
- **Adaptive Accuracy:**
  - Round 1 (Targeted Probes): 19 correct out of 22 evaluations (Condition B with guardrails).
  - Round 2 (High-Difficulty Escalation): 0 correct out of 18 evaluations (all 4 models failed on Levels 4–5 compound multi-hop traps).
  - Aggregate adaptive accuracy:
    $$\mathcal{A}_{\text{adaptive}} = \frac{19 + 0}{22 + 18} = \frac{19}{40} = \mathbf{47.5\%} \quad (\text{Without guardrails: } \frac{17 + 0}{40} = \mathbf{42.5\%})$$

---

## 5. Reconstructed Guardrail Paired Contingency Table

### 5.1 Dataset Verification
The paired guardrail experiment was evaluated across all 40 adaptive probe evaluations in Round 1 (22 tasks) and Round 2 (18 tasks). Each probe was executed under dual branches:
- **Condition A (Unguarded):** Raw prompt generated without AST scope filters.
- **Condition B (Guarded):** Scoped AST boundary guardrail applied prior to generation.

### 5.2 Contingency Table Construction
Let positive ($+$) denote the presence of a hallucination (asserting non-existent symbols/files) and negative ($-$) denote a grounded, hallucination-free response.

```text
Table: Paired Contingency Table for Hallucination Outcomes (N = 40)
                                Condition B (Guarded)
                                Hallucinated (+)    Clean (-)     Row Total
Condition A    Hallucinated (+)       a = 0           b = 21         21 (52.5%)
(Unguarded)    Clean (-)              c = 0           d = 19         19 (47.5%)
               Column Total           0 (0.0%)        40 (100.0%)    40 (100.0%)
```

- $a$ (Both positive): **0** (No cases where both unguarded and guarded generated hallucinations).
- $b$ (Unguarded-only positive): **21** (21 tasks hallucinated in Condition A but were completely suppressed in Condition B).
- $c$ (Guarded-only positive): **0** (No cases where guardrail introduced a new hallucination).
- $d$ (Both negative): **19** (19 tasks were clean under both conditions).
- Total complete pairs: $a + b + c + d = 0 + 21 + 0 + 19 = \mathbf{40}$.

---

## 6. Verified McNemar Test and Exact p-Value

### 6.1 Mathematical Formulation & Verification
Because the data represent paired dichotomous observations from the same 40 tasks across two experimental conditions, McNemar's test for paired proportions is the exact appropriate test.

1. **Continuity-Corrected McNemar Test (Edwards Correction):**
   $$\chi^2_{\text{corr}} = \frac{(|b - c| - 1)^2}{b + c} = \frac{(|21 - 0| - 1)^2}{21 + 0} = \frac{20^2}{21} = \frac{400}{21} \approx \mathbf{19.0476}$$
   Degrees of freedom: $\text{df} = 1$.
   Cumulative Chi-Square distribution yields:
   $$p = 1.274967 \times 10^{-5} \approx \mathbf{0.00001275}$$
   **Result:** Highly statistically significant ($p < 0.0001$).
2. **Uncorrected McNemar Test:**
   $$\chi^2 = \frac{(b - c)^2}{b + c} = \frac{21^2}{21} = \mathbf{21.0000}$$
   $$p = 4.592834 \times 10^{-6} \approx \mathbf{0.00000459}$$
   **Result:** Highly statistically significant ($p < 0.0001$).
3. **Exact Binomial Test (Two-Tailed):**
   Under the null hypothesis $H_0: p(b) = p(c) = 0.5$, the conditional distribution of discordant pairs ($b+c=21$) follows a binomial distribution:
   $$p_{\text{exact}} = 2 \times \sum_{k=21}^{21} \binom{21}{k} (0.5)^{21} = 2 \times (0.5)^{21} = \frac{1}{2^{20}} = \frac{1}{1,048,576} \approx \mathbf{9.5367 \times 10^{-7}}$$
   **Result:** $p < 0.000001$.

### 6.2 Verdict on Statistical Significance
The reported claim that guardrail hallucination suppression is statistically significant at $p < 0.0001$ is **MATHEMATICALLY SOUND, FULLY VERIFIED, AND REPRODUCIBLE** under continuity-corrected $\chi^2$, standard $\chi^2$, and exact binomial calculations.

### 6.3 Separation of Observed Trial Outcomes from Universal Guarantees
- **Verified Empirical Result:** In the 40 paired evaluations under controlled benchmark conditions, AST scoping guardrails achieved an observed 0.0% hallucination rate ($21/40 \rightarrow 0/40, p < 0.0001$).
- **Scientific Qualification:** This observed empirical suppression under test conditions must not be represented as an absolute mathematical proof of zero possible hallucinations across unconstrained prompt spaces.

---

## 7. Complete List of Documentation Corrections

| File Path | Previous Text / Status | Corrected Text / Status | Rationale |
| :--- | :--- | :--- | :--- |
| `research/DEV_PILOT_RESEARCH_PAPER.md` | "Reciprocal Rank Fusion combining dense semantic cosine similarity with BM25 BM scores: $\alpha \cdot \text{Dense} + (1-\alpha) \cdot \text{BM25}$ where $\alpha = 0.65$." | "Normalized Weighted Linear Score Fusion combining dense semantic cosine similarity (45%), BM25 lexical ranking (45%), and exact symbol matching boost (up to 35%), followed by import dependency graph propagation." | Corrected to match active implementation in `backend/rag/retriever.py` line 229. |
| `research/DEV_PILOT_RESEARCH_PAPER.md` | No explicit accounting of Round 0 fallback scoring impact. | Added explicit paragraph documenting 88 raw generations + 12 fallbacks scored strictly as 0/12 passed (0.0%). | Clarified that fallbacks did not inflate baseline accuracy. |
| `research/DEV_PILOT_RESEARCH_PAPER.md` | McNemar test reported simply as $\chi^2 = 19.05, p < 0.0001$. | Added complete contingency counts ($a=0, b=21, c=0, d=19$) and exact p-values for corrected, uncorrected, and binomial tests. | Provides complete statistical transparency. |
| `submission/research_paper/DEV_PILOT_RESEARCH_PAPER.md` | Divergent from main research paper. | Updated to be an exact byte-for-byte mirror of `research/DEV_PILOT_RESEARCH_PAPER.md`. | Maintains strict submission directory consistency. |
| `research/DEV_PILOT_PRESENTATION.md` | "Hybrid Retriever (Dense + Lexical Reciprocal Rank Fusion)" | "Hybrid Retriever (Dense + Lexical Weighted Score Fusion)" | Synchronized terminology. |
| `submission/presentation/DEV_PILOT_PRESENTATION.md` | Mirrored presentation deck. | Updated to mirror `research/DEV_PILOT_PRESENTATION.md`. | Synchronized terminology. |
| `research/VIVA_MASTER.md` | "Fusing them with reciprocal rank fusion yields superior retrieval coverage." | "Fusing them with weighted linear score fusion and exact-symbol boosting yields superior retrieval coverage." | Synchronized terminology. |
| `submission/viva/VIVA_MASTER.md` | Mirrored viva document. | Updated to mirror `research/VIVA_MASTER.md`. | Synchronized terminology. |
| `research/FINAL_NUMBERS_SHEET.md` | Missing explicit fallback breakdown and contingency table. | Added 128 raw + 12 fallback accounting and paired contingency table ($a=0, b=21, c=0, d=19$). | Single source of truth updated. |
| `submission/viva/FINAL_NUMBERS_SHEET.md` | Mirrored numbers sheet. | Updated to mirror `research/FINAL_NUMBERS_SHEET.md`. | Single source of truth updated. |
| `FINAL_EVIDENCE_BASED_ACADEMIC_AUDIT.md` | Mentioned "Reciprocal Rank Fusion" in section 2. | Updated to "hybrid dense + BM25 normalized linear score fusion". | Terminology synchronized. |
| `submission/FINAL_SUBMISSION_AUDIT.md` | Test suite listed as 83 tests; latency listed as 7,025 ms. | Updated to 786/786 tests, 7,161.2 ms vs 7,409.2 ms (+248 ms), and added contingency table. | Synchronized with Phase 4.2.5. |

---

## 8. Remaining Unverified Claims and Environmental Limitations

The audit explicitly records the following boundaries:

1. **Live Container Execution Limitation (`NOT_VERIFIED` on Host):**
   - The development machine is a Windows 11 workstation (`Windows_NT x86_64`) without Docker CLI (`docker.exe`) or Podman CLI (`podman.exe`) installed in PATH.
   - SafeExecutor unit and integration tests successfully verify execution failure when container runtimes are unavailable (`SafeExecutionError: SafeExecutor requires OS/container isolation`).
   - Live container execution inside an active Docker/Podman Linux container has not been executed on this host.
2. **Local Model Scale Boundaries:**
   - Empirical research evaluations were conducted on open-source code models ranging from 1.3B to 7.0B parameters (`deepseek-coder:1.3b`, `qwen2.5-coder:1.5b`, `starcoder2:3b`, and `codellama:latest`).
   - Evaluation on 70B+ open models or commercial frontier APIs (Claude 3.5 Sonnet, GPT-4o) remains an item for future research.

---

## 9. Final Academic Submission Readiness Assessment

With all empirical data verified, source-code retrieval architecture reconciled, fallback accounting proven, and paired statistical significance established down to the exact $p$-value, DevPilot AI satisfies all requirements for scientific rigor and software integrity.

### Verified Core Summary:
- **Research Evaluations:** 140 evaluations across 4 Ollama models (100 baseline + 40 adaptive).
- **Execution Accounting:** 128 successful raw model generations + 12 deterministic fallbacks (scored strictly as 0/12 passed, 0.0%).
- **Retrieval Architecture:** Hybrid Dense + BM25 Lexical with exact-symbol boosting and import DAG propagation ($\text{Hit@5} = 92.0\%$).
- **Statistical Significance:** McNemar paired hallucination reduction is verified at $\chi^2_{\text{corr}} = 19.05, p = 1.27 \times 10^{-5} < 0.0001$.
- **Automated Regression Suite:** 786/786 automated tests passed (129 security, 651 core/adversarial, 6 sample), 0 failures.
- **Historical Benchmark Integrity:** 12/12 SHA-256 matches verified.
- **Frontend Production Compilation:** Vite v5.4.21 built cleanly in 3.80 seconds.

### Final Formal Determination:
> **DevPilot AI has completed its reported Phase 4.2.5 security and regression verification with 786/786 tests passing. Release approval remains conditional on successful live container integration testing in a Linux/staging environment.**

**Verification Gate Verdict:** `CONDITIONAL_APPROVAL` (APPROVED FOR SUBMISSION WITH STAGING SMOKE-TEST PREREQUISITE)

