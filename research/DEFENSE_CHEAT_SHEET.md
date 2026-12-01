# DevPilot AI — Oral Defense & Viva Cheat Sheet

**Project:** DevPilot AI: Adaptive Adversarial Evaluation of Repository-Level Code Language Models  
**Purpose:** Quick-reference defense guide for oral examinations, thesis vivas, and technical interviews.

---

## 1. Project in One Sentence
DevPilot AI is a closed-loop adaptive adversarial evaluation framework that automatically diagnoses model failures, synthesizes repository-grounded adversarial probes, and escalates task difficulty to expose latent architectural weaknesses that fixed static benchmarks fail to detect.

---

## 2. Research Gap
Existing code intelligence benchmarks (HumanEval, MBPP, static repository suites) evaluate models on frozen, single-turn "happy paths." They suffer from ceiling effects, treat failures passively, and fail to explore *why* models fail or where their operational failure boundaries lie in multi-file software engineering.

---

## 3. Central Research Question
> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

---

## 4. Novel Scientific Contribution
1. **Closed-Loop Evaluation Engine:** Moves beyond open-loop scoring by translating diagnosed failures into targeted code probes.
2. **Deterministic 12-Class Failure Taxonomy:** A rule-based diagnostic layer eliminating human subjectivity in error classification.
3. **Repository-Grounded Adversarial Generator:** Uses Python Abstract Syntax Tree (AST) symbol hierarchies and import DAGs to synthesize concrete code traps across 5 difficulty levels.
4. **Evaluation Budget Discovery Metric:** Demonstrates a 2.625× discovery efficiency multiplier per test budget over static suites.
5. **Deterministic Scoping Guardrails:** Demonstrates statistically significant hallucination suppression with negligible latency cost.

---

## 5. System Architecture
```text
Repository Ingestion → AST Parsing (symbols & DAG) → Hybrid RAG (Dense + BM25) 
  → LLM Generation (tau=0.2) → Output Validation → Static Benchmark (Round 0) 
  → Failure Analysis (12 classes) → Adversarial Generator (L1–L5) 
  → Adaptive Evaluation (Rounds 1–2) → Guardrail A/B → Research Metrics & Lineage
```

---

## 6. Evaluated Models
Four open-source models executed locally via Ollama with fixed quantization and temperature ($\tau=0.2$):
1. `qwen2.5-coder:1.5b` (1.5B parameters, Alibaba)
2. `starcoder2:3b` (3.0B parameters, BigCode/ServiceNow)
3. `codellama:latest` (7.0B parameters, Meta)
4. `deepseek-coder:1.3b` (1.3B parameters, DeepSeek)

---

## 7. Benchmark Suite
- **Repository:** 8-module microservice (`test_projects/sample_project`), 42 functions/classes, 30 AST symbol nodes.
- **Tasks:** 25 standardized repository tasks across 7 categories: Explanation (4), Retrieval (4), Dependencies (3), Bug Analysis (5), Code Generation (2), Refactoring (6), RAG Questions (1).
- **Scale:** 100 baseline evaluations (25 tasks × 4 models in Round 0).

---

## 8. Adaptive Evaluation Loop
- **Round 0 (Static Baseline):** Establishes baseline accuracy (76.0% aggregate) and logs initial failures.
- **Round 1 (Targeted Probes):** Failure Analyzer diagnoses root causes; generator synthesizes Level 2–3 probes targeted at those weaknesses; traces parent-to-child lineage.
- **Round 2 (Deep Escalation):** Escalate persistent weaknesses to compound Level 4–5 multi-hop dependency traps.
- **Evaluation Total:** 100 baseline + 40 adaptive = **140 total evaluations** (plus 40 paired guardrail runs).

---

## 9. Main Metrics
- **Adaptive Discovery Rate (ADR):** $\frac{|\mathcal{W}_{\text{adaptive\_new}}|}{|\mathcal{W}_{\text{total\_unique}}|} = 50.0\%$ (4 new / 8 total classes).
- **Discovery Efficiency:** $\frac{\Delta \mathcal{W}}{\Delta \mathcal{T}} = \frac{21}{40} = 0.525$ weaknesses/test adaptively vs. $\frac{20}{100} = 0.200$ statically (**2.625× multiplier**).
- **Weakness Persistence Rate:** 50.0% (4 persistent weakness classes across consecutive rounds).
- **Relative Latency Overhead:** $+3.46\%$ (+248 ms on guardrails).

---

## 10. Key Numerical Results
- **Static Baseline Accuracy:** 76.0% (Qwen 84%, DeepSeek 88%, StarCoder 76%, CodeLlama 56%).
- **Adaptive Probing Accuracy:** 47.5% (Net drop: -28.5%).
- **Failure Points Exposed:** 20 in static baseline $\rightarrow$ **21 additional targeted failure instances** in adaptive rounds.
- **Difficulty Curve Breakdown:**
  - Level 1: 76.0%
  - Level 2: 100.0%
  - Level 3: 72.7%
  - Level 4: 0.0%
  - Level 5: 0.0%
- *Wording rule:* Accuracy deteriorated sharply at higher difficulty levels, reaching 0.0% at Levels 4 and 5 (not strictly monotonic).

---

## 11. Main Weaknesses Discovered
- **Dominant Failure Mode:** `adversarial_susceptibility` (46.7% of all failures, general across all 4 models).
- **Category Vulnerability:** Refactoring is the weakest category (35.7% accuracy, 64.3% failure rate).
- **Model Personalities:**
  - *CodeLlama:* Syntax truncation and multi-file grounding failures.
  - *StarCoder2:* Instruction-following token repetition loops.
  - *Qwen 2.5:* Context overload and shadowed import confusion.
  - *DeepSeek Coder:* Shadowed import traps and multi-hop routing confusion.

---

## 12. Guardrail Result
- **Condition A (Without Guardrail):** 42.5% accuracy, 52.5% hallucination rate, 47.5% grounding rate.
- **Condition B (With Guardrail):** 47.5% accuracy, 0.0% hallucination rate, 100.0% grounding rate.
- **Net Delta:** -52.5% hallucination reduction ($p < 0.0001$, McNemar test), +52.5% grounding increase, +248 ms (+3.5%) latency overhead.
- *Wording rule:* Under evaluated conditions across the 40 paired trials, the guardrail condition was associated with an observed reduction in hallucinations from 52.5% to 0.0%.

---

## 13. Statistical Results
- **McNemar's Paired Test:** $\chi^2 = 19.05, p = 1.27 \times 10^{-5}$ ($p < 0.0001$). Statistically significant hallucination suppression.
- **Fisher's Exact Test:** Odds Ratio = 3.51, $p = 0.0011$. Adaptive generation induces significantly higher failure rates than static benchmarks.
- **Latency Test:** Mann-Whitney U test yields $p = 0.681$, confirming that guardrail latency is practically negligible compared to network jitter.

---

## 14. Main Limitations
1. Evaluated quantized models up to 7B parameters due to local compute constraints; frontier 70B+ models were not tested.
2. Grounded in a controlled 8-module Python microservice rather than million-line enterprise mono-repos.
3. Deterministic AST parser currently targets Python grammars.
4. Adaptive evaluation discovers weaknesses; it does not claim to alter model weights or guarantee universal robustness.

---

## 15. Final Scientific Conclusion
**SUPPORTED:** Closed-loop adaptive adversarial evaluation characterizes code LLM operational boundaries far more effectively than fixed benchmarks, uncovering 50% more weakness classes at 2.6× higher budget efficiency.

---

## 16. Top 10 Hardest Viva Questions & Model Answers

### Q1: Why not simply add 500 more static questions to your benchmark?
**Answer:** "Adding static questions scales evaluation costs linearly while testing the same unperturbed problem distribution. DevPilot's adaptive loop focuses test budget on the model's diagnosed failure frontier, achieving a 2.625× higher weakness discovery rate per evaluated test."

### Q2: Isn't it obvious that tests designed around a model's weaknesses will cause it to fail?
**Answer:** "The objective of an evaluation benchmark is not to prove that an LLM can pass easy tests, but to find where its operational boundaries lie before deployment. Adaptive testing maps the exact boundary where reasoning collapses, which static benchmarks completely miss."

### Q3: Why is your difficulty curve not strictly monotonic?
**Answer:** "Accuracy is 76% at Level 1, rises to 100% at Level 2, and then drops to 72.7% at Level 3 and 0% at Levels 4 and 5. Level 2 tests isolated two-file calls where explicit context actually clarifies intent. However, once compound multi-hop traps are introduced at Levels 4 and 5, accuracy deteriorates sharply to 0.0%."

### Q4: How do you verify that generated adversarial tests are fair and valid?
**Answer:** "Every adversarial test is strictly grounded in the repository's verified Abstract Syntax Tree. The generator verifies that referenced files, functions, and import chains actually exist before dispatching the test, preventing synthetic hallucinations."

### Q5: Can you claim that your guardrails improve the underlying model?
**Answer:** "No. Guardrails do not alter the model's neural weights. They provide an external architectural safety boundary that filters distractor context and out-of-scope prompts, which was associated with an observed reduction in hallucinations from 52.5% to 0%."

### Q6: What is the exact difference between a weakness class and a model-specific profile?
**Answer:** "A weakness class is an abstract failure category in our 12-class taxonomy, like `instruction_following_failure`. A model-specific profile is the unique mechanical manifestation within an architecture—for example, StarCoder2 manifested this as infinite token repetition loops, while CodeLlama manifested it as syntax truncation."

### Q7: Why use McNemar's test instead of a standard t-test for guardrails?
**Answer:** "Our guardrail experiment is a paired design where the exact same 40 adversarial tests were evaluated under Condition A and Condition B. Because the outcome metric is dichotomous (pass vs. fail, hallucination vs. clean), McNemar's test is the mathematically rigorous choice."

### Q8: What does your p-value ($p = 1.27 \times 10^{-5}$) mean in plain terms?
**Answer:** "It means there is less than a 1-in-70,000 probability that the observed reduction in hallucinations from 52.5% to 0% occurred purely by random chance, decisively rejecting the null hypothesis."

### Q9: Could your failure analyzer itself make mistakes?
**Answer:** "Yes, semantic classifications can have minor classification noise. However, we minimized this by anchoring our analyzer to deterministic Python `ast.parse` syntax checks and exact symbol set intersections, and validating all empirical claims with an automated claim checker."

### Q10: What would invalidate your research conclusion?
**Answer:** "Our conclusion would be invalidated if fixed benchmarks could discover the same failure modes with equal or lower test budget, or if the discovered adversarial failures were artifacts of invalid, unsolvable synthetic prompts rather than grounded repository dependencies."
