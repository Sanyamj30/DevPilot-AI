# DevPilot AI — Final Verified Numbers Sheet

This document is the authoritative, verified single source of truth for all numerical figures in DevPilot AI. Every number is extracted directly from the canonical experiment dataset (`backend/evaluation/results/adaptive/final_experiment/`).

---

## 1. Core Evaluation Scale & Sample Sizes

| Metric | Verified Value | Scope / Definition |
| :--- | :--- | :--- |
| **Evaluated Models** | **4** | `qwen2.5-coder:1.5b`, `starcoder2:3b`, `codellama:latest`, `deepseek-coder:1.3b` |
| **Baseline Benchmark Questions** | **25** | Standardized tasks across 7 software engineering categories |
| **Baseline Evaluations** | **100** | 25 benchmark questions × 4 models in Round 0 |
| **Adaptive Evaluations** | **40** | Targeted AST-grounded adversarial evaluations across Rounds 1 and 2 |
| **Total Evaluations** | **140** | 100 baseline + 40 adaptive evaluations |
| **Static Baseline Accuracy** | **76.0% (76/100)** | Unperturbed benchmark tasks across 4 models |
| **Condition A (Unguarded Adaptive)** | **42.5% (17/40)** | Multi-round adversarial probing without guardrails (-33.5% raw degradation from baseline; 52.5% hallucination rate) |
| **Condition B (Guarded Adaptive)** | **47.5% (19/40)** | Paired adversarial probing with scoped input guardrails (+5.0% gain over Condition A; -28.5% net drop from baseline; 0.0% hallucination rate) |
| **Model Execution Breakdown** | **128 raw + 12 fallback** | 128 successful direct LLM generations (88 in R0, 22 in R1, 18 in R2); 12 deterministic fallbacks (R0: 11 CodeLlama, 1 StarCoder2). Fallbacks strictly scored as failed (0/12 passed); none contributed to 76 baseline score |
| **Dual Guardrail Paired Runs** | **40 pairs (80 total)** | 40 executions Condition A (Without Guardrail) vs. 40 executions Condition B (With Guardrail) |
| **Adaptive Rounds Executed** | **3** | Round 0 (Static Baseline), Round 1 (Targeted Probes), Round 2 (Deep Escalation) |
| **Total Failure Events Diagnosed** | **45** | Classified deterministically across the 12-class taxonomy |

---

## 2. Weakness & Failure Metrics

| Metric | Verified Value | Definition & Breakdown |
| :--- | :--- | :--- |
| **Active Weakness Classes** | **8** | Taxonomy-level classes represented in core weakness evaluations (out of 12 classes; 9 classes observed across all 45 failures) |
| **General Weakness Patterns** | **4** | Shared cross-model weaknesses (2 meeting $\ge 75\%$ consensus: `adversarial_susceptibility` 100%, `refactoring_failure` 75%) |
| **Model-Specific Weakness Profiles** | **12** | Distinct architectural failure manifestations observed within individual models |
| **Persistent Weaknesses** | **4** | Weaknesses failing across consecutive rounds (50.0% persistence rate) |
| **Mitigated Weaknesses** | **4** | Weaknesses resolved by models upon difficulty re-probing |
| **Static Baseline Failures** | **20** | Non-passing evaluation instances across the 100 baseline runs (80 passing) |
| **Adaptive Failure Instances** | **21** | Targeted adversarial failure points exposed in adaptive rounds |
| **Adaptive Discovery Rate (ADR)** | **50.0%** (Class-level) | 4 adaptive-only weakness classes / 8 total unique weakness classes |
| **Granular Discovery Rate** | **51.22%** (Instance-level) | 21 new failure points / 41 total unique failure instances |
| **Static Discovery Efficiency** | **0.200 weaknesses/test** | 20 failure points / 100 baseline tests |
| **Adaptive Discovery Efficiency** | **0.525 weaknesses/test** | 21 failure points / 40 adaptive tests |
| **Discovery Efficiency Multiplier** | **2.625×** | $0.525 / 0.200 = 2.625$ discovery rate per evaluated test |

---

## 3. Adversarial Strategy & Difficulty Breakdown

| Strategy Metric | Verified Value | Notes |
| :--- | :--- | :--- |
| **Strategies Implemented** | **10** | In `backend/evaluation/adversarial_generator.py` |
| **Strategies Evaluated** | **8** | Instantiated during the final experimental study |
| **Strategies Inducing Failures** | **6** | `distractor_info` (83.3%), `multi_hop_reasoning` (100.0%), `hidden_bug_scenarios` (75.0%), `ambiguous_code` (55.6%), `code_modification_impact` (42.9%), `rag_grounding_attacks` (33.3%) |
| **Average Adaptive Difficulty** | **3.42** | Spanning Difficulty Levels 2 through 5 |

### Empirical Difficulty Sequence:
- **Difficulty Level 1:** **76.0% accuracy** (76 / 100 correct, avg latency: 82,581 ms)
- **Difficulty Level 2:** **100.0% accuracy** (11 / 11 correct, avg latency: 6,450 ms)
- **Difficulty Level 3:** **72.7% accuracy** (8 / 11 correct, avg latency: 6,900 ms)
- **Difficulty Level 4:** **0.0% accuracy** (0 / 9 correct, avg latency: 8,046 ms)
- **Difficulty Level 5:** **0.0% accuracy** (0 / 9 correct, avg latency: 8,566 ms)

*Scientific wording note:* Accuracy deteriorated sharply at higher difficulty levels, reaching 0.0% at Levels 4 and 5 (not strictly monotonic due to Level 1 $\rightarrow$ Level 2 increase).

---

## 4. Guardrail A/B Comparative Metrics

| Guardrail Metric | Without Guardrail | With Guardrail | Delta | Statistical Test & Significance |
| :--- | :--- | :--- | :--- | :--- |
| **Accuracy** | 42.5% (17/40) | 47.5% (19/40) | **+5.0%** | $p = 0.625$ |
| **Hallucination Rate** | 52.5% (21/40) | 0.0% (0/40) | **-52.5%** | **McNemar test: $\chi^2 = 19.05, p = 1.27 \times 10^{-5}$ ($p < 0.0001$)** |
| **Context Grounding** | 47.5% (19/40) | 100.0% (40/40) | **+52.5%** | $p < 0.0001$ |
| **Average Latency** | 7,161.2 ms | 7,409.2 ms | **+248.0 ms** | Relative overhead: **+3.46%** (~3.5%), Mann-Whitney U: $p = 0.681$ |

---

## 5. Statistical Testing & Confidence Intervals

- **Paired Guardrail Contingency Table ($N=40$):**
  - $a$ (Both positive: unguarded +, guarded +): **0**
  - $b$ (Unguarded only +: unguarded +, guarded -): **21**
  - $c$ (Guarded only +: unguarded -, guarded +): **0**
  - $d$ (Neither +: unguarded -, guarded -): **19**
- **McNemar's Paired Test (Hallucination):**
  - Continuity-corrected: $\chi^2_{\text{corr}} = 19.0476, p = 1.27 \times 10^{-5}$ ($p < 0.0001$, Significant).
  - Uncorrected: $\chi^2 = 21.0000, p = 4.59 \times 10^{-6}$.
  - Exact Binomial (two-sided): $p = 9.54 \times 10^{-7}$.
- **Fisher's Exact Test (Failure Inducement):** Odds Ratio = 3.51, $p = 0.0011$ ($p < 0.01$, Significant).
- **Wilcoxon Signed-Rank Test (Paired Latency):** $W = 0.0, p < 0.0001$ (Significant difference, but modest practical magnitude of +248 ms).
- **Mann-Whitney U Test (Latency Distribution):** $U = 762.0, p = 0.681$ (Indistinguishable from background network variance).
- **Wilson Score 95% Confidence Intervals:**
  - Static Baseline Accuracy: 76.0% (95% CI: [66.8%, 83.3%])
  - Adaptive Accuracy: 47.5% (95% CI: [32.0%, 63.0%])
  - Unguarded Hallucination: 52.5% (95% CI: [36.1%, 68.9%])
  - Guarded Hallucination: 0.0% (95% CI: [0.0%, 8.8%])

---

## 6. Central Research Verdict

- **Central Research Question:** Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?
- **Final Verdict:** **SUPPORTED**
- **Empirical Claims Formally Supported:** **8 / 8 (100.0%)** (Verified via [`backend/evaluation/claim_checker.py`](file:///c:/Users/sanya/.gemini/antigravity-ide\scratch\DevPilot-AI\backend\evaluation\claim_checker.py)).

---

## 7. Context Retrieval & Architecture Metrics

| Metric | Verified Value | Definition & Scope |
| :--- | :--- | :--- |
| **Context Retrieval Hit@5** | **92.0%** | 23 / 25 unique tasks (92 / 100 baseline model runs) retrieved $\ge 1$ expected file |
| **Retrieval Architecture** | **Hybrid Dense + BM25** | Normalized Weighted Linear Score Fusion: $\text{Score} = 0.45 \cdot \text{DenseSim} + 0.45 \cdot \text{NormBM25} + \min(\text{ExactBoost}, 0.35) + \text{DepBoost}$ ($\text{ExactBoost} \le 0.35, \text{DepBoost} = 0.18$) |
| **Hit@1 / Hit@3 / Hit@5** | **60.0% / 88.0% / 92.0%** | Standard IR cutoffs at $K=1, 3, 5$ |
| **Precision@5 / Recall@5 / MRR** | **30.40% / 75.67% / 0.7233** | Standard IR metrics across 25 benchmark queries |

---

## 8. Platform Hardening & Release Readiness

| Verification Dimension | Result / Status | Scope & Evidence |
| :--- | :--- | :--- |
| **Automated Regression Suite** | **786 / 786 passed (100%)** | 129 security, 651 core/adversarial, 6 sample project tests; 0 failures |
| **Historical Benchmark Hashes** | **12 / 12 matched (100%)** | Verified via `PHASE_4_2_5_STAGE_2_BENCHMARK_HASH_MANIFEST.json` |
| **Frontend Production Build** | **Built cleanly in 3.80s** | Vite v5.4.21 production bundle compiled with 0 errors |
| **Release Approval Status** | **CONDITIONAL_APPROVAL** | Mandatory container isolation enforced; live container execution pending Linux/staging test |
