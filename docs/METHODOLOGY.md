# DevPilot AI — Research Methodology

## 1. Central Research Question & Hypotheses

### Primary Research Question
> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

### Hypotheses
1. **Hypothesis 1 (Incompleteness of Static Benchmarks):** Fixed, single-turn code benchmarks evaluate happy-path scenarios, failing to expose latent boundary conditions and complex multi-file architectural weaknesses.
2. **Hypothesis 2 (Adaptive Discovery Advantage):** An automated closed-loop evaluation engine that dynamically transforms diagnosed failure modes into repository-grounded adversarial probes will discover novel weakness categories at higher efficiency than expanding static suites.
3. **Hypothesis 3 (Difficulty Sensitivity):** Code LLM performance drops non-linearly when adversarial probes introduce multi-hop dependency chains and distractor context (Difficulty 4–5) compared to basic queries (Difficulty 1–2).
4. **Hypothesis 4 (Guardrail Mitigation):** Semantic relevance and scope-checking guardrails can eliminate prompt-induced hallucinations in repository-grounded RAG tasks without degrading code generation accuracy.

---

## 2. Baseline Static Evaluation (Round 0)

The baseline benchmark consists of 25 canonical repository-level tasks evaluated across 4 open-source code models:
- **Dataset Suite:** DevPilot-Static-Benchmark-v1.0 (25 tasks).
- **Categories:**
  - *Explanation* (4 tasks): High-level architectural and module flow explanations.
  - *Code Retrieval* (4 tasks): Exact symbol, file, and function location.
  - *Dependency Understanding* (3 tasks): Cross-module call graph and inheritance tracing.
  - *Bug Analysis* (5 tasks): Diagnostic reasoning and bug detection in codebase logic.
  - *Code Generation* (2 tasks): Implementation of new microservice functions conforming to repository conventions.
  - *Refactoring* (6 tasks): Multi-file signature updates and architectural modifications.
  - *RAG-Based Question* (1 task): Complex multi-document query answering.
- **Evaluation Protocol:**
  - Each task retrieves relevant repository chunks via hybrid retrieval (dense vector embeddings + BM25 + AST symbol filter).
  - Temperature fixed at 0.2, maximum generation tokens constrained, timeout at 45.0s.
  - Response evaluated for: syntactic correctness (`ast.parse`), retrieval coverage, answer relevance, context grounding, and hallucination flags.

---

## 3. Deterministic Failure Analysis & Weakness Identification

When an evaluation record fails (incorrect syntax, hallucinated identifier, refusal failure, or incorrect retrieval), the record is processed by the **Failure Analyzer**:

### 12-Class Failure Taxonomy:
1. `retrieval_failure`: Hybrid search failed to retrieve necessary files or functions.
2. `context_selection_failure`: Inappropriate chunk selection despite correct candidate retrieval.
3. `hallucination`: Output asserts symbols, classes, or external APIs absent from repository.
4. `dependency_reasoning_failure`: Incorrect deduction of caller/callee or module hierarchy.
5. `code_reasoning_failure`: Logical flaw or semantic inversion in generated code.
6. `bug_detection_failure`: Missed subtle bug or reported false positive defect.
7. `instruction_following_failure`: Output violated formatting or constraints (e.g. excessive verbose output).
8. `rag_grounding_failure`: Failed to anchor claims in retrieved code snippets.
9. `context_overload_failure`: Degradation when presented with large multi-file contexts.
10. `adversarial_susceptibility`: Susceptibility to distractor context or adversarial prompts.
11. `code_generation_failure`: Syntax errors or runtime exceptions in output code.
12. `refactoring_failure`: Breaking downstream interfaces during refactoring tasks.

### Weakness Clustering:
Failures are aggregated across models to identify:
- **Model-Specific Weaknesses:** Weaknesses unique to a single model architecture (e.g., syntax truncation in CodeLlama, token repetition in StarCoder2).
- **General Weaknesses:** Cross-model shared weaknesses observed across multiple independent models (e.g., cross-module dependency tracking).

---

## 4. Repository-Grounded Adversarial Synthesis

Rather than generating ungrounded adversarial prompts, the **Adversarial Test Generator** grounds every probe in the concrete AST and dependency graph of the target repository:

### Adversarial Strategies:
1. **Cross-File Reasoning:** Questions requiring synthesis of symbols defined across multiple separate files.
2. **Dependency Traps:** Probes exploiting shadowed identifiers or ambiguous import aliases.
3. **Multi-Hop Reasoning:** Tracing execution paths across $\ge 3$ function calls across modules.
4. **Distractor Information:** Deliberately injecting syntactically similar but irrelevant code chunks.
5. **Ambiguous Code:** Querying identical method names implemented in different classes.
6. **Code Modification Impact:** Testing whether modifying a base function breaks downstream dependents.
7. **RAG Grounding Attacks:** Prompts referencing fabricated modules to test hallucination resistance.
8. **Hidden Bug Scenarios:** Inserting subtle race conditions or boundary errors in context.

### Difficulty Progression (Levels 1–5):
- **Level 1 (Basic):** Single-symbol query, isolated module.
- **Level 2 (Moderate):** Two interacting files, direct function call.
- **Level 3 (Hard):** Multi-file dependency chain with distractor symbols.
- **Level 4 (Very Hard):** Complex multi-hop execution flow with conflicting imports.
- **Level 5 (Extreme):** Deep circular or shadowed dependency graph with adversarial distractors.

---

## 5. Closed-Loop Adaptive Evaluation Workflow

The adaptive loop operates iteratively:

```text
Round 0: Execute Static Benchmark (25 tasks)
    ↓
Analyze Failures & Extract Model Weaknesses
    ↓
Round 1: Generate Targeted Adversarial Suite (Difficulty 2–3, max 10 tests)
    ↓
Execute Dual A/B Evaluation (Without Guardrails vs. With Guardrails)
    ↓
Trace Test Lineage (Parent Test ID → Target Weakness → Mutated Test ID)
    ↓
Analyze Round 1 Failures & Uncover Persistent Weaknesses
    ↓
Round 2: Escalate Adversarial Difficulty (Difficulty 4–5, max 10 tests)
    ↓
Execute Dual A/B Evaluation & Trace Lineage
    ↓
Check Stopping Conditions → Synthesize Final Metrics
```

---

## 6. Guardrail A/B Evaluation Design

To measure the defensive efficacy of real-time input and output verification, each generated adversarial test is executed in a paired A/B experiment:
- **Branch A (Without Guardrails):** Prompt dispatched directly to model with retrieved context.
- **Branch B (With Guardrails):** Prompt validated through:
  1. *Scope Boundary Enforcement:* Checks if mentioned files and symbols exist in repository.
  2. *Semantic Relevance Gate:* Validates alignment between user intent and model output.
  3. *Context Grounding Verification:* Checks referenced code tokens against retrieved chunks.
  4. *Repair Retry:* If response fails validation, provides error explanation and retries (limit: 2).

Metrics compared: $\Delta\text{Accuracy}$, $\Delta\text{Hallucination Rate}$, $\Delta\text{Latency (ms)}$, $\Delta\text{Grounding Rate}$.

---

## 7. Research Metrics & Formulations

1. **Adaptive Discovery Rate ($ADR$):**
   $$\text{ADR} = \frac{\text{Unique Weaknesses Discovered Exclusively in Adaptive Rounds}}{\text{Total Unique Weaknesses Discovered}} \times 100\%$$

2. **Discovery Efficiency ($DE$):**
   $$\text{DE} = \frac{\text{Total Weaknesses Discovered}}{\text{Total Evaluation Tests Executed}}$$

3. **Weakness Persistence Rate ($WPR$):**
   $$\text{WPR} = \frac{\text{Weaknesses Failing in Round } R \text{ that Also Failed in Round } R+1}{\text{Total Weaknesses Targeted in Round } R} \times 100\%$$

4. **Hallucination Mitigation Delta ($\Delta H$):**
   $$\Delta H = H_{\text{with\_guardrails}} - H_{\text{without\_guardrails}}$$

5. **Robustness Score ($RS$):**
   Composite weighted index incorporating accuracy retention across difficulty levels and resilience to adversarial perturbations.

---

## 8. Statistical Analysis Methodology

- **Wilson Score 95% Confidence Intervals:** Applied to all binomial proportions (accuracy, hallucination rate, retrieval success) to account for sample size without assuming normality:
  $$w = \frac{\hat{p} + \frac{z^2}{2n} \pm z\sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}}$$
- **McNemar's Test:** Applied to paired dichotomous outcomes (With Guardrail vs. Without Guardrail on identical test cases).
- **Mann-Whitney U Test:** Non-parametric evaluation of latency distributions across models and rounds.
- **Monotonicity Analysis:** Spearman rank correlation applied to accuracy vs. difficulty curves ($L_1 \dots L_5$).

---

## 9. Stopping Conditions

The adaptive engine terminates execution when any of the following conditions are met:
1. **Max Rounds Reached:** Round limit reached (default: 3 rounds).
2. **Weakness Saturation:** All identified weaknesses have been probed with $\ge 3$ targeted tests with no new failure classes emerging.
3. **Consecutive Failure Threshold:** A model fails 5 consecutive tests at maximum difficulty without behavioral change.
4. **Execution Timeout:** Total run duration exceeds configured threshold (default: 1800s).

---

## 10. Reproducibility & Integrity Safeguards

- **Deterministic Seeds:** Random seed fixed to 42 for all reproducible benchmark runs.
- **Fixed Model Temperatures:** Sampling temperature set to 0.2 to minimize non-deterministic token drift.
- **Immutable Run Metadata:** Each run writes `experiment_metadata.json` capturing OS environment, package versions, git hash, and model tags.
- **Artifact Immutability:** Raw evaluation results and checkpoints are stored in append-only JSON and CSV formats.
- **Automated Claim Checker:** Every empirical claim presented in reports is verified by an automated script ([`backend/evaluation/claim_checker.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/claim_checker.py)) directly against the raw evaluation tables.

---

## 11. Threats to Validity

1. **Internal Validity:**
   - Evaluator accuracy: Evaluator uses deterministic Python syntax parsing and lexical verification, but nuanced reasoning assessment may carry small classification noise.
   - Temperature drift: Even at temperature 0.2, minor non-deterministic output variation can occur across GPU/CPU threads.
2. **External Validity:**
   - Evaluated models represent 1.3B to 7B quantized open-source models; results may differ on trillion-parameter closed-source frontier models.
   - Experiments targeted an 8-module Python microservice; behavior on multi-million line mono-repositories requires future study.
3. **Construct Validity:**
   - Adversarial probes test targeted repository properties (imports, multi-file calls); they do not cover every possible prompt injection or jailbreak vector.
