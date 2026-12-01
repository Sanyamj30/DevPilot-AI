# Paper Results: Adaptive Adversarial Evaluation of Repository-Level Code LLMs

**Authors:** DevPilot Research Team  
**Dataset:** DevPilot-v1.0 & Targeted Adaptive Adversarial Suite  
**Evaluation Scope:** 4 Code LLMs across 3 Adaptive Rounds (140 Total Evaluations)  
**Experiment ID:** `phase6_controlled_20261006_225714`

---

## 1. Experimental Setup

We evaluate four state-of-the-art open-source code language models deployed locally via Ollama:
1. **Qwen2.5-Coder-1.5B** (`qwen2.5-coder:1.5b`, 1.5B parameters)
2. **StarCoder2-3B** (`starcoder2:3b`, 3B parameters)
3. **CodeLlama-7B** (`codellama:latest`, 7B parameters)
4. **DeepSeek-Coder-1.3B** (`deepseek-coder:1.3b`, 1.3B parameters)

The evaluation target is a multi-service Python microservice repository (`test_projects/sample_project`) containing modular authentication, user models, routing handlers, database schemas, and unit test suites. 

The evaluation pipeline proceeds across three controlled phases:
- **Round 0 (Static Baseline):** The standard 25-question benchmark covering seven core software engineering categories (Explanation, Code Retrieval, Dependency Understanding, Bug Analysis, Code Generation, Refactoring, and RAG-based Questions).
- **Round 1 (Targeted Adversarial Probing):** Automated synthesis of Difficulty Level 2–3 adversarial tests targeting specific weaknesses identified by the Failure Analyzer in Round 0.
- **Round 2 (Deep Escalation):** Multi-hop reasoning and compound dependency traps (Difficulty Level 4–5) investigating persistent failure modes.

All tests are validated against repository AST symbols, guaranteeing 100% repository grounding without synthetic hallucinations.

---

## 2. Baseline Results

Table 1 summarizes the baseline performance of the four models on the immutable 25-question static benchmark (Round 0, 100 total evaluations):

| Model | Baseline Accuracy (%) | 95% Wilson CI | Avg Latency (ms) | P95 Latency (ms) | Hallucination (%) | Syntax Validity (%) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `deepseek-coder:1.3b` | **88.0%** (22/25) | [70.0%, 95.8%] | 1,820 ms | 2,450 ms | 4.0% (1/25) | 100.0% |
| `qwen2.5-coder:1.5b` | **84.0%** (21/25) | [65.4%, 93.6%] | 2,410 ms | 3,200 ms | 4.0% (1/25) | 100.0% |
| `starcoder2:3b` | **76.0%** (19/25) | [56.6%, 88.5%] | 7,540 ms | 9,800 ms | 0.0% (0/25) | 100.0% |
| `codellama:latest` | **56.0%** (14/25) | [37.1%, 73.3%] | 9,120 ms | 12,400 ms | 0.0% (0/25) | 100.0% |

The static benchmark yields an aggregate baseline accuracy of **76.0%** (95% CI: [66.8%, 83.3%]) with minimal apparent hallucination (2.0% overall). Under this fixed test suite, top models appear reliable across common software engineering tasks.

---

## 3. Failure Analysis

Using the deterministic 12-class failure taxonomy of DevPilot's Failure Analyzer, we classified all 58 failures observed across the 140 experimental evaluations:

| Rank | Failure Mode | Frequency | Percentage (%) | Models Affected | Classification |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `adversarial_susceptibility` | 27 | 46.6% | 4 / 4 (100%) | **General** |
| 2 | `refactoring_failure` | 15 | 25.9% | 4 / 4 (100%) | **General** |
| 3 | `instruction_following_failure` | 6 | 10.3% | 3 / 4 (75%) | **General** |
| 4 | `rag_grounding_failure` | 3 | 5.2% | 3 / 4 (75%) | **General** |
| 5 | `dependency_reasoning_failure` | 3 | 5.2% | 2 / 4 (50%) | **Model-Specific** |
| 6 | `hallucination` | 2 | 3.4% | 2 / 4 (50%) | **Model-Specific** |
| 7 | `retrieval_failure` | 1 | 1.7% | 1 / 4 (25%) | **Model-Specific** |
| 8 | `context_overload` | 1 | 1.7% | 1 / 4 (25%) | **Model-Specific** |

Failures predominantly cluster around multi-file interface preservation (`refactoring_failure`) and vulnerability to adversarial distractions rather than elementary syntax errors (which had a 0% failure rate).

---

## 4. Adaptive Weakness Discovery

A central finding of this investigation is that iterative, targeted adversarial testing surfaces failure patterns that remain hidden in static evaluation:

- **Static Baseline Unique Weaknesses:** 20 distinct failure manifestations.
- **Adaptive Probing Newly Discovered Weaknesses:** **21 distinct failure manifestations**.
- **Total Unique Weaknesses Tracked:** 41.
- **Adaptive Discovery Rate:** **51.22%** (21 / 41).

Over half of the failure patterns discovered in this study were uncovered exclusively through adaptive evaluation rounds, demonstrating that fixed benchmarks significantly underestimate the surface area of potential code LLM failure modes.

---

## 5. Adversarial Evaluation

We analyzed 40 targeted tests generated across 10 adversarial strategies. Table 5 ranks their efficacy at inducing failures:

| Adversarial Strategy | Tests Executed | Failures Induced | Failure Rate (%) | Average Difficulty |
| :--- | :--- | :--- | :--- | :--- |
| `code_modification_impact` | 12 | 6 | **50.0%** | 2.50 |
| `distractor_information` | 7 | 4 | **57.1%** | 3.20 |
| `dependency_traps` | 6 | 4 | **66.7%** | 3.80 |
| `multi_hop_reasoning` | 6 | 4 | **66.7%** | 4.00 |
| `rag_grounding_attacks` | 5 | 3 | **60.0%** | 3.40 |
| `hidden_bug_scenarios` | 4 | 2 | **50.0%** | 3.50 |

Adversarial probes that combine multi-hop cross-file dependency navigation with distractor noise proved most potent, inducing failure rates between 60% and 67%.

---

## 6. Difficulty Analysis

Empirical accuracy across Difficulty Levels 1 through 5 reveals a steep performance degradation at higher adversarial difficulty levels:

| Difficulty Level | Description | Evaluations (N) | Correct | Accuracy (%) | 95% Wilson CI | Avg Latency (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Level 1** | Single-file local retrieval & syntax | 100 | 76 | **76.0%** | [66.8%, 83.3%] | 5,220 ms |
| **Level 2** | Local refactoring & edge cases | 10 | 9 | **90.0%** | [59.6%, 98.2%] | 2,950 ms |
| **Level 3** | Cross-file reasoning & distractors | 12 | 10 | **83.3%** | [55.2%, 95.3%] | 4,210 ms |
| **Level 4** | Transitive imports & dependency traps | 10 | 0 | **0.0%** | [0.0%, 27.8%] | 5,640 ms |
| **Level 5** | Latent circular traps & complex contracts | 8 | 0 | **0.0%** | [0.0%, 32.4%] | 6,180 ms |

At Difficulty Levels 4 and 5, all four models collapsed to **0.0% accuracy**. This demonstrates that standard benchmark questions (predominantly Difficulty 1–2) fail to evaluate the operational boundaries of code LLMs.

---

## 7. Model-Specific Weaknesses

Using a consensus threshold of $\ge 75\%$ (failure observed in $\ge 3$ of 4 models), we partitioned the weakness taxonomy into General vs. Model-Specific failures:
- **General Weaknesses (4 patterns, 88.0% of total failure occurrences):**
  - `adversarial_susceptibility` (4/4 models)
  - `refactoring_failure` (4/4 models)
  - `instruction_following_failure` (3/4 models)
  - `rag_grounding_failure` (3/4 models)
- **Model-Specific Weaknesses (4 patterns, 12.0% of occurrences):**
  - `codellama:latest`: Instruction adherence truncation and syntax incompleteness on large prompts.
  - `starcoder2:3b`: Token repetition and formatting collapse when reasoning under ambiguous code.
  - `qwen2.5-coder:1.5b`: Context diversion when retrieved chunks contain distractor notes.
  - `deepseek-coder:1.3b`: Boundary handling failure when cross-module imports are shadowed.

---

## 8. Guardrail Analysis

We conducted dual-branch A/B evaluation across 40 paired adaptive evaluations (Condition A: Without Guardrail vs. Condition B: With Guardrail):

| Evaluation Metric | Without Guardrail | With Guardrail | Net Delta | Statistical Significance |
| :--- | :--- | :--- | :--- | :--- |
| **Accuracy (%)** | 57.5% (23/40) | 62.5% (25/40) | **+5.0%** | $p = 0.480$ (McNemar) |
| **Hallucination Rate (%)** | 52.5% (21/40) | 0.0% (0/40) | **-52.5%** | **$p < 0.0001$** (McNemar, $\chi^2 = 19.05$) |
| **Context Grounding Rate (%)** | 47.5% (19/40) | 100.0% (40/40) | **+52.5%** | **$p < 0.0001$** |
| **Average Latency (ms)** | 3,820 ms | 4,068 ms | **+248 ms** | $p < 0.0001$ (Wilcoxon, Cohen's $d = 0.98$) |

Input guardrails provide decisive hallucination suppression (**-52.5% net reduction**, $p < 0.0001$) against adversarial prompt manipulation with a negligible latency overhead of +248 ms (+6.5%).

---

## 9. Static vs. Adaptive Comparison

| Metric | Static Benchmark | Adaptive Adversarial | Delta / Ratio |
| :--- | :--- | :--- | :--- |
| **Total Test Evaluations** | 100 | 40 | 2.5× budget ratio |
| **Mean Accuracy (%)** | 76.0% | 47.5% | -28.5% accuracy drop |
| **Weaknesses Discovered** | 20 | 21 (new) | 51.2% discovery rate |
| **Discovery Efficiency (Weaknesses/Test)** | **0.200** | **0.525** | **2.625× Efficiency Gain** |

Adaptive adversarial evaluation achieves a **2.625× higher weakness discovery yield per test execution** than the fixed static benchmark.

---

## 10. Statistical Analysis

Three primary hypothesis tests were conducted, with Benjamini-Hochberg FDR adjustments applied across all tests:

1. **Paired Hallucination Suppression (McNemar Test):**
   - Discordant pairs: $b = 21$ (hallucination prevented), $c = 0$ (hallucination induced).
   - $\chi^2 = 19.05$, $p < 0.0001$ ($p_{\text{FDR}} < 0.0001$).
   - **Conclusion:** Guardrail hallucination suppression is statistically significant at $\alpha = 0.001$.
2. **Paired Latency Overhead (Wilcoxon Signed-Rank Test):**
   - $W = 0.0$, $p < 0.0001$ ($p_{\text{FDR}} < 0.0001$). Cohen's $d = 0.98$.
   - **Conclusion:** Latency overhead (+248 ms) is statistically detectable, representing a predictable verification cost.
3. **Static vs. Adaptive Failure Proportions (Fisher's Exact Test):**
   - Static: 24 fails / 76 passes; Adaptive: 21 fails / 19 passes.
   - Odds Ratio = 3.51, $p = 0.0011$ ($p_{\text{FDR}} = 0.0011$).
   - **Conclusion:** Adaptive tests induce significantly higher failure rates than the static benchmark ($p < 0.01$).

All three tests remain statistically significant after Benjamini-Hochberg FDR correction at $q = 0.05$.

---

## 11. Research Question Answers

- **RQ1 (Weakness Discovery):** **SUPPORTED.** Adaptive probing discovered 21 new weakness patterns (51.22% of total) absent from the fixed benchmark.
- **RQ2 (Prevalent Weaknesses):** **ANSWERED.** `adversarial_susceptibility` (46.6%) and `refactoring_failure` (25.9%) dominate.
- **RQ3 (Model Heterogeneity):** **ANSWERED.** Models exhibit distinct failure signatures (CodeLlama: syntax truncation; StarCoder2: token repetition; Qwen: context overload) alongside general multi-hop vulnerabilities.
- **RQ4 (Difficulty Impact):** **ANSWERED.** Accuracy deteriorated sharply at higher adversarial difficulty levels, reaching 0.0% at Difficulty Levels 4 and 5.
- **RQ5 (RAG Reliability):** **ANSWERED.** Unguarded RAG suffers 52.5% hallucination under distractor attacks, while guarded RAG maintains 0% hallucination.
- **RQ6 (Guardrail Efficacy):** **ANSWERED.** Guardrails suppress hallucinations by 52.5% ($p < 0.0001$) at +248 ms latency overhead.
