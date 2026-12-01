# DevPilot AI — Executive Summary (One-Page Overview)

**Project Title:** DevPilot AI: Adaptive Adversarial Evaluation of Repository-Level Code Language Models  
**Domain:** Software Engineering & Applied Artificial Intelligence  
**Evaluation Target:** Multi-File Code Representation, RAG, and Reasoning in Code LLMs  

---

### The Problem
Traditional code language model benchmarks (e.g., HumanEval, MBPP) evaluate isolated, single-function generation tasks in synthetic environments. However, real-world software engineering requires **repository-level reasoning**—navigating cross-file dependencies, tracking imports, adhering to architecture conventions, and avoiding hallucinations. Current static benchmarks only test predictable, "happy-path" prompts, creating a false illusion of robustness while failing to uncover latent architectural blindspots.

### Research Question
> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

### Approach
DevPilot AI moves beyond static testing by establishing a **closed-loop adaptive evaluation system**. Instead of stopping at benchmark scoring, DevPilot:
1. Executes a baseline repository benchmark.
2. Ingests failures and deterministically classifies them using a 12-class failure taxonomy.
3. Automatically synthesizes targeted, repository-grounded adversarial probes based on diagnosed weaknesses.
4. Re-evaluates models across escalating difficulty levels (1–5) while tracing test lineages.
5. Evaluates a dual A/B defensive guardrail mechanism to eliminate hallucinations.

### Architecture
- **Ingestion & AST Engine:** Parses Python Abstract Syntax Trees to extract classes, functions, and call graphs.
- **Hybrid Code RAG:** Dense vector similarity + BM25 keyword search + symbol-aware filtering.
- **Failure Analyzer:** Deterministic mapping to 12 failure classes.
- **Adversarial Generator:** AST-grounded attack synthesis (dependency traps, distractors, ambiguous code).
- **Adaptive Engine:** Multi-round escalation loop with test lineage tracking.
- **Guardrail Service:** Semantic relevance gating and scope boundary verification.

### Evaluated Models
Four open-source code models executed locally via Ollama:
1. `qwen2.5-coder:1.5b` (1.5B)
2. `starcoder2:3b` (3.0B)
3. `codellama:latest` (7.0B)
4. `deepseek-coder:1.3b` (1.3B)

### Dataset & Benchmark
Evaluated against an 8-module microservice repository (`sample_project`) across 25 canonical repository tasks spanning 7 categories (Explanation, Retrieval, Dependency Understanding, Bug Analysis, Code Generation, Refactoring, RAG).

### Key Metrics
- **Adaptive Discovery Rate (ADR):** Percentage of total weaknesses exposed exclusively through adaptive rounds.
- **Discovery Efficiency (DE):** Weaknesses discovered per unit test budget.
- **Hallucination Mitigation Delta ($\Delta H$):** Hallucination reduction achieved by guardrails.

### Key Findings
1. **50.0% Adaptive Discovery Rate:** Adaptive testing uncovered 21 additional failure points and 4 new weakness patterns completely unrevealed by the 25-task static benchmark.
2. **2.625× Efficiency Multiplier:** Adaptive testing achieved 0.525 weaknesses/test compared to 0.200 for static suites.
3. **Difficulty Collapse:** Models scored 76.0% accuracy on basic tasks (Difficulty 1), but collapsed to 0.0% accuracy on multi-hop dependency tasks (Difficulty 4–5).
4. **Deterministic Hallucination Elimination:** Lightweight scoped guardrails eliminated hallucinations from 52.5% down to 0.0% ($p < 0.0001$) with negligible latency overhead (+248 ms, +3.5%).

### Main Contribution
The primary contribution is a verified, reproducible closed-loop evaluation framework that automatically diagnoses, targets, and escalates repository-level failure modes in code LLMs, demonstrating that adaptive stress-testing is essential for evaluating software engineering models.

### Limitations
Evaluations were conducted on quantized 1.3B–7B models within an 8-module Python repository due to local compute constraints.

### Conclusion
**HYPOTHESIS FULLY SUPPORTED.** Fixed benchmarks significantly overestimate code LLM robustness. Closed-loop adaptive evaluation provides a superior, automated methodology for stress-testing code LLMs in complex software repositories.
