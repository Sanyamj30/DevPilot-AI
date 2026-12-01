# DevPilot AI — Comprehensive Viva & Defense Master Guide

This guide is structured into 18 core disciplines. For every question, it provides:
- **Question:** The examination query.
- **Short Answer:** A concise, punchy 15–30 second answer suitable for speaking during an oral viva or defense.
- **Detailed Answer:** A comprehensive technical breakdown explaining mechanisms, evidence, and code context.
- **Follow-up Question:** The likely probe an examiner or professor will ask next.
- **Follow-up Answer:** The follow-up response defending the design decision.

---

## 1. Project Overview

### Question
What is DevPilot AI, and what is its core purpose?
### Short Answer
DevPilot AI is a closed-loop adaptive adversarial evaluation framework and repository-level code assistant designed to discover, characterize, and stress-test latent weaknesses in code language models that fixed static benchmarks fail to expose.
### Detailed Answer
While current code benchmarks like HumanEval and MBPP evaluate single-file syntax generation along happy paths, real-world development happens across multi-file code repositories. DevPilot AI implements an automated closed loop: it starts with a static 25-task baseline, analyses model failures using a deterministic 12-class taxonomy, synthesizes repository-grounded adversarial probes, and adaptively escalates task difficulty to map the true operational boundaries of code LLMs.
### Follow-up Question
Is DevPilot an evaluation tool or a developer coding assistant?
### Follow-up Answer
DevPilot is both. It contains an interactive developer assistant with full RAG and AST exploration, but its primary scientific contribution is the closed-loop evaluation engine that stress-tests LLMs within the repository environment.

---

## 2. Research Motivation

### Question
What is the exact research gap that motivated this work?
### Short Answer
Static code benchmarks suffer from happy-path bias and ceiling effects. They cannot dynamically investigate *why* a model fails or probe deeper into identified failure modes, thus overestimating real-world reliability.
### Detailed Answer
Existing evaluations present models with a frozen test suite. If an LLM scores 84% on 25 tasks, the evaluation ends without investigating the 16% failure cases. In production, however, software vulnerabilities lurk precisely in edge-case dependency chains. The research gap is the lack of an automated closed-loop evaluation system that converts observed code failures into targeted, repository-grounded adversarial probes.
### Follow-up Question
Why not simply add 500 more static questions to the benchmark?
### Follow-up Answer
Expanding static suites increases linear evaluation cost without responsiveness. An adaptive framework targets the model's exact failure frontier, achieving a 2.625× higher discovery efficiency per test budget than unfocused static suites.

---

## 3. Architecture

### Question
Walk through the architectural pipeline from repository ingestion to research analysis.
### Short Answer
Repository files are parsed into an AST symbol hierarchy, chunked semantically, indexed via hybrid vector and BM25 stores, queried by code LLMs, validated for syntax and grounding, analyzed for failures, and adaptively re-probed with targeted tests.
### Detailed Answer
The pipeline consists of:
1. `code_service.py`: Traverses code and parses AST trees into functions, classes, and import graphs.
2. `retriever.py`: Hybrid search fusing dense embeddings with BM25 keyword matching and AST symbol filtering.
3. `llm_service.py`: Standardized local inference over Ollama with controlled sampling ($\tau=0.2$).
4. `output_validator.py`: AST syntactic validation and hallucination checks.
5. `failure_analyzer.py`: Deterministic 12-class taxonomy classification.
6. `adversarial_generator.py`: AST-grounded attack synthesis.
7. `adaptive_engine.py`: Multi-round difficulty escalation with test lineage tracing.
8. `report_generator.py` & `research_analysis.py`: Metric calculation, statistical testing, and automated claim checking.
### Follow-up Question
How do components communicate without tight coupling?
### Follow-up Answer
Components communicate via strongly-typed data structures and JSON schemas, with a clean separation of concerns and REST APIs exposed in `backend/app.py`.

---

## 4. Retrieval-Augmented Generation (RAG)

### Question
Why is RAG necessary for repository-level code models?
### Short Answer
Even large context windows cannot guarantee zero-distraction reasoning over thousands of files. RAG isolates high-relevance architectural context, reduces token overhead, and anchors model reasoning in concrete source code.
### Detailed Answer
LLMs suffer from the "lost-in-the-middle" phenomenon and prompt token limits when fed entire multi-megabyte codebases. RAG extracts precisely the relevant method definitions, caller/callee signatures, and data models needed for the task, providing grounding context that dramatically minimizes ungrounded generation.
### Follow-up Question
How do you measure retrieval success in your evaluation?
### Follow-up Answer
Retrieval success is measured by checking whether the retrieved chunks contain the canonical set of ground-truth files and symbols required to answer the prompt, achieving 92.0% mean retrieval success on our baseline.

---

## 5. Abstract Syntax Tree (AST) Parsing

### Question
Why use AST parsing instead of simple text or regex chunking?
### Short Answer
AST parsing preserves syntactic boundaries so functions and classes are never sliced mid-statement, while capturing true import dependencies and qualified symbol hierarchies.
### Detailed Answer
Naive sliding token windows often cut a function in half, destroying scope, indentation, and docstring bindings. Using Python's `ast` module, DevPilot extracts exact method spans, docstrings, decorators, and call hierarchies, enabling semantic chunking that reflects actual program structure.
### Follow-up Question
How does AST parsing support adversarial test generation?
### Follow-up Answer
It provides the generator with ground-truth symbols, allowing it to systematically construct shadowed variable traps, import conflicts, and multi-hop function call chains without hallucinating non-existent entities.

---

## 6. Embeddings

### Question
What embedding model is used, and how are code embeddings generated?
### Short Answer
We use SentenceTransformers (`all-MiniLM-L6-v2`) to encode semantic function summaries, with a robust TF-IDF fallback if GPU or neural weights are unavailable.
### Detailed Answer
Each code chunk is formatted with its file path, symbol name, parameter types, and docstring before being converted into a 384-dimensional dense vector. This ensures that semantic queries like "validate user credentials" align closely with functions named `authenticate_user`.
### Follow-up Question
Why not use specialized code embeddings like CodeBERT or StarCoder embeddings?
### Follow-up Answer
`all-MiniLM-L6-v2` offers an optimal balance between execution speed, small memory footprint (80 MB), and high semantic recall on docstring and identifier pairs, running seamlessly on developer laptops.

---

## 7. Retrieval

### Question
Why use both BM25 and dense vector embeddings?
### Short Answer
Dense embeddings capture conceptual meaning, while BM25 captures exact token identifiers. Combining them solves the common failure where vector search confuses identically named functions across packages.
### Detailed Answer
In codebases, a query often contains exact symbol names like `handle_register` or `SECRET_KEY`. Dense vector search can rank semantically similar but incorrect symbols higher. BM25 provides high lexical scoring for exact identifiers, while dense search recovers paraphrase matches. Fusing them with weighted linear score fusion and exact-symbol boosting yields superior retrieval coverage.

The exact implemented ranking formula is:
$$\text{Score}(d, q) = 0.45 \cdot \text{DenseSim}(d, q) + 0.45 \cdot \text{NormBM25}(d, q) + \min(\text{ExactBoost}(d, q), 0.35) + \text{DepBoost}(d, q)$$
where:
- $\text{DenseSim}(d, q)$: Cosine similarity from dense vector representations (weight 0.45).
- $\text{NormBM25}(d, q)$: Lexical BM25 score normalized by max BM25 score (weight 0.45).
- $\text{ExactBoost}(d, q)$: Additive boost capped at 0.35 (+0.35 for exact symbol match, +0.25 for filename match, +0.30 for $\ge 2$ compound stem overlap, +0.10 for single stem overlap).
- Test file penalty: Multiplier of 0.65 (architectural queries) or 0.85 (standard queries) when test files are queried without explicit test keywords.
- $\text{DepBoost}(d, q)$: Topological boost (+0.18) propagated from the top candidate modules along the AST import dependency graph.
- Diversity reranking: Enforces per-file chunk caps (max 1 or 2 chunks per file) to avoid single-file crowding.
### Follow-up Question
How do you prevent irrelevant context from overwhelming the model?
### Follow-up Answer
We enforce strict similarity thresholds, deduplicate overlapping chunks from the same file, and cap maximum prompt context to a curated token budget.

---

## 8. Large Language Models (LLMs)

### Question
Which models were evaluated and why were they selected?
### Short Answer
We evaluated four open-source code models locally via Ollama: Qwen 2.5 Coder 1.5B, StarCoder 2 3B, CodeLlama 7B, and DeepSeek Coder 1.3B, representing diverse architectures and parameter scales.
### Detailed Answer
These four models represent state-of-the-art open-weights code intelligence across distinct training lineages: Qwen (Alibaba), StarCoder2 (BigCode/ServiceNow), CodeLlama (Meta), and DeepSeek Coder (DeepSeek). Running locally under fixed quantization and temperature (0.2) ensured controlled, cost-free, and fully reproducible evaluation.
### Follow-up Question
Why were closed-source models like GPT-4o or Claude 3.5 Sonnet not evaluated locally?
### Follow-up Answer
Commercial APIs change model weights unpredictably over time, charge API fees per test run, and cannot be run in offline, reproducible academic sandbox environments.

---

## 9. Failure Analysis

### Question
How does the Failure Analyzer classify errors deterministically?
### Short Answer
It evaluates output test results against a rule-based 12-class decision tree, inspecting syntax validity, symbol grounding, retrieval coverage, and refusal behavior without human subjectivity.
### Detailed Answer
Each model output undergoes deterministic checks: `ast.parse` checks syntax, string set intersections check identifier grounding against retrieved chunks, and regex checks detect refusal failures. The analyzer maps failure triggers directly to categories like `adversarial_susceptibility`, `rag_grounding_failure`, or `refactoring_failure`.
### Follow-up Question
Can a single response have multiple failure modes?
### Follow-up Answer
Yes. While a primary root-cause failure is designated for lineage clustering, all secondary failure tags are recorded in the granular evaluation checkpoint.

---

## 10. Adversarial Testing

### Question
Why are your generated tests called 'adversarial'?
### Short Answer
They are adversarial because they are deliberately synthesized to exploit diagnosed model blindspots, injecting distractor symbols, shadowed imports, and multi-hop traps to test robustness limits.
### Detailed Answer
In machine learning, an adversarial perturbation exposes vulnerability to worst-case inputs. Our generator does not create random text; it analyzes the model's specific failure history and systematically generates valid repository tasks designed to mislead naive pattern matching.
### Follow-up Question
Can the adversarial generator introduce evaluation bias?
### Follow-up Answer
Bias is prevented because all tests are grounded in the repository's verified AST symbol table and must pass the same objective syntactic and semantic validity gates as baseline questions.

---

## 11. Adaptive Evaluation

### Question
How does the system decide what to test in the next round?
### Short Answer
It aggregates failures from the current round, clusters them into weakness signatures, and synthesizes harder targeted probes corresponding specifically to those unresolved weaknesses.
### Detailed Answer
If a model fails on cross-file refactoring due to missed import side effects, the engine selects the `code_modification_impact` strategy at an escalated difficulty level (e.g., Level 3 to Level 4), generating probes with deeper dependency chains.
### Follow-up Question
What happens when a model passes an adversarial test?
### Follow-up Answer
The weakness is marked as non-persistent for that lineage branch, and the engine moves on to probe remaining unresolved weaknesses or terminates upon saturation.

---

## 12. Metrics

### Question
Why is static accuracy alone insufficient to evaluate code LLMs?
### Short Answer
Static accuracy masks fragility. A model scoring 84% on basic questions can drop to 0% on multi-hop dependencies. Metrics must measure discovery efficiency and degradation under stress.
### Detailed Answer
Static accuracy assumes test cases are representative of all production scenarios. In software engineering, corner cases cause catastrophic outages. We introduce **Adaptive Discovery Rate (ADR)** to quantify hidden weaknesses discovered, and **Discovery Efficiency (DE)** to measure weaknesses discovered per test execution.
### Follow-up Question
What is the formula for Adaptive Discovery Rate?
### Follow-up Answer
$\text{ADR} = \frac{\text{Unique Weaknesses Discovered in Adaptive Rounds}}{\text{Total Unique Weaknesses Discovered}} \times 100\%$. In our study, ADR was 50.0% (4 out of 8 unique weakness classes).

---

## 13. Guardrails

### Question
What are the guardrails and how do they function?
### Short Answer
They are deterministic pre- and post-generation safety gates that enforce semantic prompt relevance, repository scope boundaries, and context grounding with automated repair retries.
### Detailed Answer
The guardrail system checks:
1. *Scope Boundary:* Rejects queries referencing out-of-scope files or libraries.
2. *Semantic Gate:* Verifies model answers align with task objectives (e.g. rejecting generic math code for authentication queries).
3. *Context Grounding:* Flags assertions not supported by retrieved chunks, triggering repair retries up to 2 times.
### Follow-up Question
What was the empirical effect of guardrails in your study?
### Follow-up Answer
In paired A/B testing of 40 adversarial cases, guardrails eliminated hallucinations from 52.5% down to 0.0% ($p < 0.0001$, McNemar test) while adding only 248 ms (+3.5%) latency overhead.

---

## 14. Experiments

### Question
Describe the experimental setup and sample size.
### Short Answer
We evaluated 4 code LLMs across 3 rounds on an 8-module microservice, executing 100 baseline tests and 40 targeted adaptive tests for a total of 140 evaluations.
### Detailed Answer
The study ran on Windows 11 with Python 3.12, local Ollama inference, random seed 42, and temperature 0.2. The target repository (`sample_project`) comprises 8 modules, 42 functions and classes, and 30 AST symbol nodes. Evaluated tasks spanned Explanation, Retrieval, Dependencies, Bugs, Code Generation, Refactoring, and RAG.
### Follow-up Question
Why 140 evaluations instead of thousands?
### Follow-up Answer
Each evaluation involves multi-turn RAG retrieval, AST parsing, and local LLM generation. 140 evaluations across 4 models yielded high statistical power ($p < 0.0001$ on guardrails, tight Wilson confidence bounds) within feasible local compute budgets.

---

## 15. Statistical Analysis

### Question
Why use Wilson score confidence intervals and McNemar's test?
### Short Answer
Wilson score intervals provide accurate confidence bounds for binomial proportions without assuming normal distributions. McNemar's test is the standard statistical test for paired dichotomous outcomes.
### Detailed Answer
Normal approximation confidence intervals fail on small sample sizes or extreme proportions near 0% or 100%. Wilson score intervals maintain coverage across all sample sizes. For guardrail comparison, since the same 40 adversarial tests were evaluated With and Without guardrails, observations are paired, making McNemar's test the mathematically sound choice.
### Follow-up Question
What does your McNemar p-value ($p = 1.27 \times 10^{-5}$) mean in plain terms?
### Follow-up Answer
It means there is less than a 1-in-70,000 probability that the observed reduction in hallucinations occurred by random chance, conclusively rejecting the null hypothesis.

---

## 16. Results

### Question
Summarize the top three findings of your research.
### Short Answer
First, adaptive testing uncovered 50% more weaknesses at 2.6× higher efficiency. Second, model accuracy collapsed from 76% at Difficulty 1 to 0% at Difficulty 4–5. Third, guardrails eliminated hallucinations completely.
### Detailed Answer
1. **Adaptive Discovery & Experimental Conditions:** 
   - **Static Baseline ($N=100$):** Models achieve 76.0% accuracy (76/100) on unperturbed tasks, exposing 20 failure points.
   - **Condition A (Unguarded Adaptive, $N=40$):** Under raw multi-round adversarial probing without guardrails, accuracy drops to **42.5%** (17/40) with 21 hallucinations (52.5% hallucination rate), representing an unmitigated **-33.5 percentage point degradation** from baseline.
   - **Condition B (Guarded Adaptive, $N=40$):** In paired evaluation with scoped input guardrails, hallucinations are eliminated to **0.0%** (0/40), lifting accuracy to **47.5%** (19/40, a +5.0 percentage point gain over Condition A; -28.5% net drop relative to baseline).
   - Across both adaptive rounds, 21 new unique failure points were exposed across only 40 tests (0.525 weaknesses/test versus 0.200 for static), confirming a 2.625× discovery efficiency multiplier.
2. **The Difficulty Cliff:** Performance drops sharply between Difficulty 3 (72.7%) and Difficulty 4 (0.0%), proving models lack multi-hop compositional reasoning.
3. **Guardrail Defense:** Hallucinations dropped from 52.5% to 0.0% with negligible runtime cost (+248 ms, +3.5%), confirmed by McNemar's test ($\chi^2_{\text{corr}} = 19.05, p = 1.27 \times 10^{-5}$).
### Follow-up Question
Which model was the most robust overall?
### Follow-up Answer
Qwen 2.5 Coder 1.5B achieved the highest baseline accuracy (84.0%) and lowest latency, though even Qwen collapsed at Difficulty 4 and 5 under multi-hop adversarial probes.

---

## 17. Limitations

### Question
What are the primary limitations and threats to validity?
### Short Answer
Evaluations were confined to quantized 1.3B–7B models on an 8-module Python repository due to local compute constraints; our parser is Python-specific; and we claim diagnostic weakness discovery, not model weight improvement.
### Detailed Answer
1. **Parameter Scale:** Frontier models (GPT-4o, Claude 3.5 Sonnet) may possess higher multi-hop reasoning.
2. **Repository Size:** Monolithic enterprise repositories may introduce deeper retrieval noise.
3. **Language Specialization:** AST mutations currently target Python grammars.
4. **Construct Validity:** We test targeted repository vulnerabilities, not all possible prompt injections.
### Follow-up Question
Could your evaluator itself make mistakes?
### Follow-up Answer
Yes, subtle semantic classifications may carry small noise, but we minimized this by relying on deterministic Python AST execution and automated claim verification.

---

## 18. Future Work

### Question
What are the natural next steps to extend this research?
### Short Answer
Extending the AST engine to multi-language polyglot codebases (TypeScript, Go, Rust), scaling to multi-million line enterprise repositories, and evaluating frontier closed-source models.
### Detailed Answer
1. **Multi-Language Support:** Integrating tree-sitter to support TypeScript, Java, and C++.
2. **Automated Prompt Repair:** Using diagnosed failure lineage to dynamically synthesize prompt patches that improve model generation at inference time.
3. **Automated PR Review Integration:** Embedding the adaptive evaluation loop directly into GitHub CI/CD pipelines to benchmark code LLMs on incoming pull requests.
### Follow-up Question
Can this adaptive approach be applied outside of code generation?
### Follow-up Answer
Yes. Any domain with verifiable structural relationships—such as legal document analysis, medical knowledge graphs, or database schema reasoning—can benefit from closed-loop adaptive adversarial evaluation.
