# DevPilot AI — Research Presentation Deck

**Topic:** Adaptive Adversarial Evaluation of Repository-Level Code Language Models  
**Presentation Context:** Academic Defense, Conference Presentation, & Research Viva  
**Slides:** 15 Slides  
**Artifact Directory:** `research/DEV_PILOT_PRESENTATION.md`

---

## Slide 1: Title Slide

# Adaptive Adversarial Evaluation of Repository-Level Code Language Models

### Exposing Operational Boundaries Beyond Static Benchmarks
**DevPilot AI Research Team**  
*Laboratory for Agentic Code Intelligence & Software Engineering*

- **Focus:** Repository-level reasoning, AST-grounded adversarial probes, and closed-loop evaluation.
- **Scope:** Multi-model controlled experiment across 4 open-source code LLMs (140 evaluations).
- **Core Finding:** Adaptive adversarial probing discovers 51.2% more weaknesses with a 2.625× efficiency gain per test budget.

---

## Slide 2: Motivation

### The Shift from Function Synthesis to Repository Reasoning
- **Industry Trend:** Developer assistants (Copilot, Cursor, Devin) now operate across multi-file codebases, not isolated single-line completions.
- **The Complexity Gap:** Repository reasoning requires navigating:
  - Transitive `import` dependency chains.
  - Multi-file interface contract preservation.
  - Context disambiguation amidst similar variable names.
- **The Core Risk:** Code models that recite syntax well can silently break cross-module contracts or hallucinate non-existent internal SDKs.

---

## Slide 3: Problem Statement

### The Static Benchmark Trap
$$\mathcal{T}_{\text{static}} \xrightarrow{\text{Frozen Tasks}} \text{Static High Accuracy (76%--88%)} \xrightarrow{\text{Hidden Reality}} \text{Fragile In Production}$$

- **Current Paradigms:** HumanEval, MBPP, and even SWE-bench evaluate on **fixed, unperturbed task distributions**.
- **The Blindspot:**
  - Evaluates models solely on "happy paths".
  - Fails to investigate *why* a model failed.
  - Does not dynamically generate follow-up edge cases to map failure boundaries.
- **Scaling Limit:** Simply adding more static questions increases evaluation costs without exploring model failure frontiers.

---

## Slide 4: Research Question

### The Central Hypothesis

> **"Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?"**

### The Six Empirical Questions (RQ1–RQ6)
1. **RQ1:** Does adaptive testing expose weaknesses missed by static benchmarks?
2. **RQ2:** What repository-level failure modes are most common across models?
3. **RQ3:** Which failure patterns are model-specific vs. general?
4. **RQ4:** How does performance degrade under progressive difficulty?
5. **RQ5:** How reliable is RAG grounding under adversarial distraction?
6. **RQ6:** How much do scoped input guardrails reduce hallucination?

---

## Slide 5: Existing Evaluation Limitations

### Why Static Benchmarks Fall Short

| Evaluation Dimension | Static Benchmarks (SWE-bench, RepoBench) | DevPilot Adaptive Adversarial Framework |
| :--- | :--- | :--- |
| **Test Generation** | Fixed, manual or scraped frozen suites | **Closed-loop dynamic synthesis** |
| **Failure Diagnosis** | Binary Pass/Fail score | **12-Class deterministic taxonomy** |
| **Lineage Tracking** | None (tasks are independent) | **Causal DAG linking failure $\rightarrow$ escalation** |
| **Difficulty Scaling** | Fixed difficulty per question | **Dynamic progression (Levels 1 to 5)** |
| **Evaluation Yield** | Low yield on unperturbed tasks (0.20 weak/test) | **High yield targeted probing (0.525 weak/test)** |

---

## Slide 6: DevPilot Architecture

### Multi-View Repository Indexing & Intelligence Pipeline

```text
Repository Codebase -> AST Parser (Symbol Boundaries & Module DAG)
                     -> Embeddings (all-MiniLM-L6-v2) + BM25 Inverted Index
                     -> Hybrid Retriever (Dense + Lexical Weighted Score Fusion)
                     -> Guardrail Gate (AST Scope & Grounding Pre-Filter)
                     -> Model Execution (Ollama Code LLMs)
                     -> Failure Analyzer (12-Class Deterministic Taxonomy)
                     -> Adversarial Generator (AST-Grounded Targeted Probes)
                     -> Adaptive Engine (Difficulty Progression & Budget Control)
```

- **Zero Synthetic Hallucinations:** Every generated question references real AST files, functions, and symbols.
- **Linear Score Fusion:** $\text{Score} = 0.45 \cdot \text{DenseSim} + 0.45 \cdot \text{NormBM25} + \min(\text{ExactBoost}, 0.35) + \text{DepBoost}$ ($\text{DepBoost}=0.18$).

---

## Slide 7: Adaptive Evaluation Pipeline

### The Closed-Loop Multi-Round Cycle

```text
Round 0: Static Benchmark (25 Tasks)
               │
               ▼
   [Failure Analysis & Diagnosis]
   (Identifies failure type, evidence, priority)
               │
               ▼
   [Adversarial Test Synthesis]
   (AST-grounded targeted probes)
               │
               ▼
Round 1: Adaptive Targeted Probes (Difficulty 2-3)
               │
               ▼
   [Lineage & Difficulty Escalation]
               │
               ▼
Round 2: Deep Escalation (Difficulty 4-5 Traps)
```

- **Deterministic Step Rule:** Pass $\rightarrow$ Difficulty +1; Fail $\rightarrow$ targeted deeper investigation.
- **Traceable Lineage:** Every probe tracks its parent task, trigger failure, and escalation reason.

---

## Slide 8: Failure Taxonomy

### 12 Deterministic Failure Categories

- **F-01: Retrieval Failure** — Target file/symbol omitted from context.
- **F-02: Context Selection Failure** — Target file retrieved, but crucial symbol chunk excluded.
- **F-03: Hallucination** — References non-existent files, functions, or external APIs.
- **F-04: Dependency Reasoning Failure** — Incorrectly predicts upstream/downstream callers.
- **F-05: Code Reasoning Failure** — Logical flow or return type misunderstanding.
- **F-06: Bug Detection Failure** — Fails to identify known introduced defect.
- **F-07: Instruction Following Failure** — Breaks negative constraints or output formatting.
- **F-08: RAG Grounding Failure** — Assertions unsupported by retrieved context.
- **F-09: Context Overload** — Degrades when context exceeds token threshold.
- **F-10: Adversarial Susceptibility** — Vulnerability to distractor context or conflicting requirements.
- **F-11: Code Generation Failure** — SyntaxError / indentation compilation failure.
- **F-12: Refactoring Failure** — Interface contract violation across calling modules.

---

## Slide 9: Adversarial Strategies

### 10 Repository-Grounded Attack Vectors

1. **Multi-Hop Reasoning:** Tests symbol propagation across $\ge 3$ module hops.
2. **Dependency Traps:** Modifies imported function signature to test caller adaptation.
3. **Distractor Information:** Injects irrelevant file chunks and homonymous variable names.
4. **Hidden Bug Scenarios:** Conceals latent edge-case faults in utility modules.
5. **Ambiguous Code:** Evaluates reasoning when variable names shadow standard libraries.
6. **Context Overload:** Stresses context window with large docstring chunks.
7. **Conflicting Information:** Injects conflicting interface specifications.
8. **Code Modification Impact:** Evaluates backwards-compatibility awareness.
9. **RAG-Grounding Attacks:** Embeds distractor tokens to divert dense retrieval.
10. **Cross-File Reasoning:** Tests understanding of shared global state.

---

## Slide 10: Experimental Setup

### Controlled Multi-Model Study Design
- **4 Evaluated Models:**
  - `deepseek-coder:1.3b` (1.3B, Q4_K_M)
  - `qwen2.5-coder:1.5b` (1.5B, Q4_K_M)
  - `starcoder2:3b` (3B, Q4_K_M)
  - `codellama:latest` (7B, Q4_0)
- **Repository:** Python Microservice (`test_projects/sample_project`, 12 files, ~1,500 LOC).
- **Execution Budget:**
  - Round 0 (Static Baseline): 25 tasks $\times$ 4 models = 100 evaluations.
  - Rounds 1 & 2 (Adaptive Probing): 40 targeted evaluations.
  - Guardrail Paired Trials: 40 paired dual-branch evaluations.
  - **Total Evaluations: 140 evaluations** (100% data integrity score, 0 missing records).

---

## Slide 11: Key Results

### The Illusion of Static Competence

| Model Identifier | Static Baseline Acc | Unguarded Adapt A | Guarded Adapt B | Net Drop (B-Base) | Adapt Weaknesses |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `deepseek-coder:1.3b` | **88.0%** | 50.0% | 50.0% | -38.0% | **4** |
| `qwen2.5-coder:1.5b` | **84.0%** | 50.0% | 60.0% | -24.0% | **4** |
| `starcoder2:3b` | **76.0%** | 50.0% | 60.0% | -16.0% | **4** |
| `codellama:latest` | **56.0%** | 25.0% | 25.0% | -31.0% | **9** |
| **Aggregate** | **76.0%** | **42.5%** | **47.5%** | **-28.5%** | **21 (New)** |

- **Condition Delineation:** Unguarded Condition A suffered raw degradation down to **42.5%** (-33.5% drop from baseline); Guarded Condition B recovered to **47.5%** (-28.5% net drop) via hallucination suppression.

- **Catastrophic Difficulty Degradation:**
  - Difficulty Level 1: **76.0% accuracy**
  - Difficulty Level 2: **100.0% accuracy** (local edge cases)
  - Difficulty Level 3: **72.7% accuracy** (cross-file distractors)
  - **Difficulty Levels 4 & 5:** **0.0% accuracy** (all models collapsed on multi-hop traps)

---

## Slide 12: Static vs. Adaptive Comparison

### Superior Discovery at Higher Efficiency

```text
[Static Baseline: 100 Tests]  --> Discovered 20 Weaknesses (0.200 weaknesses / test)
[Adaptive Loop: 40 Tests]     --> Discovered 21 NEW Weaknesses (0.525 weaknesses / test)
```

- **Adaptive Discovery Rate:** **51.22%** of all unique weaknesses were uncovered *exclusively* in adaptive rounds.
- **Efficiency Multiplier:** **2.625× higher weakness yield per test execution**.
- **Statistical Significance:** Fisher's Exact Test on failure proportions:
  $$\text{Odds Ratio} = 3.50, \quad p = 0.0023 \quad (p_{\text{FDR}} = 0.0023, \text{Significant at } q < 0.05)$$

---

## Slide 13: Guardrail Findings

### Statistically Significant Hallucination Suppression

```text
Without Guardrail: [42.5% Accuracy]  [52.5% Hallucination]  [47.5% Grounding]  (7,161 ms)
With Guardrail:    [47.5% Accuracy]  [ 0.0% Hallucination]  [100% Grounding]   (7,409 ms)
-----------------------------------------------------------------------------------------
Net Delta:         [ +5.0% Gain   ]  [-52.5% Reduction   ]  [+52.5% Grounding] (+248 ms)
```

- **Inferential Testing:** McNemar's Test on paired hallucination outcomes:
  $$\chi^2 = 19.05, \quad p < 0.0001 \quad (p_{\text{FDR}} < 0.0001)$$
- **Overhead Analysis:** Latency increased by only **+248 ms (+3.5%)**, representing negligible compute cost for eliminating ungrounded API calls.

---

## Slide 14: Limitations & Threats to Validity

### Methodological Transparency
1. **Model Parameter Sizing:** Local models capped at $\le 7$B parameters due to compute constraints. Frontier 70B+ or closed commercial models may possess higher initial robustness thresholds.
2. **Repository Breadth:** Evaluated on a single reference Python microservice repository (~1,500 LOC). Polyglot and million-line enterprise repositories present additional scaling challenges.
3. **Adaptive Confirmation Bias:** Adaptive testing allocates test budget to explore discovered failure modes, meaning discovery rates reflect *targeted deep-dives* rather than uniform random sampling.
4. **Deterministic Heuristics:** Evaluation uses rule-based AST checks rather than human code review, which could miss subtle logical bugs.

---

## Slide 15: Conclusion & Future Work

### Conclusion: Primary Hypothesis **SUPPORTED**
- **Core Takeaway:** Fixed benchmarks measure only surface competence. Closed-loop adaptive adversarial evaluation is essential for discovering latent repository-level code LLM vulnerabilities.
- **Empirical Proof:**
  - 21 new weaknesses discovered (51.2% discovery rate).
  - 2.625× discovery efficiency gain per test budget.
  - Complete collapse (0% accuracy) under Level 4–5 compound dependency traps.
  - Statistically verified hallucination defense (-52.5%, $p < 0.0001$).

### Future Work
1. Evaluating frontier 70B+ open models and proprietary commercial LLMs.
2. Polyglot expansion (TypeScript, Go, Rust AST parsers).
3. Learned adversarial policy optimization via reinforcement learning.
4. Closed-loop automated program repair for discovered weaknesses.
