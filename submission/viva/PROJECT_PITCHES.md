# DevPilot AI — Project Elevator Pitches & Technical Explanations

This document provides four calibrated explanations of DevPilot AI for different audiences, interview situations, and time limits.

---

## 1. The 30-Second Version (Elevator Pitch)

> "DevPilot AI is not just another coding assistant—it's an evaluation framework designed to expose hidden weaknesses in repository-level code LLMs. While static benchmarks like HumanEval give models high scores by testing easy, happy-path questions, DevPilot runs a closed-loop system: it tests a model on a repository, analyzes its failures, identifies its exact weaknesses, generates targeted adversarial tests grounded in the codebase, and adaptively escalates difficulty to map where the model actually breaks. In our experiments across four open-source models, it uncovered 50% more weaknesses than fixed benchmarks with 2.6 times higher discovery efficiency."

---

## 2. The 1-Minute Version (Technical Summary)

> "Today's developer tools evaluate code LLMs using static, isolated benchmarks that recite code along predictable happy paths. But in real-world software engineering, models must reason across multi-file architectures, import graphs, and interface contracts.
> 
> DevPilot AI solves this with an adaptive, closed-loop evaluation framework. It starts with a 25-task repository benchmark. When a model fails, DevPilot's failure analyzer deterministically classifies the error into a 12-class taxonomy. Next, its adversarial generator uses the repository's Abstract Syntax Tree to synthesize targeted probes—such as shadowed dependency traps, ambiguous imports, and distractor context. It then re-evaluates the model, escalates task difficulty from Level 1 to 5, and traces test lineage.
> 
> Our empirical results across four local models showed that while models scored 76% on basic tasks, their accuracy collapsed to 0% on complex multi-hop dependencies. Furthermore, our built-in scoping guardrails eliminated hallucinations from 52% down to 0% with negligible latency."

---

## 3. The 2-Minute Version (Academic / Interview Walkthrough)

> "When building AI developer assistants, the industry has a major blind spot: we rely on static benchmarks that give us an illusion of model robustness. If an LLM scores 84% on a fixed set of questions, evaluation stops. But what about the failure cases? How fragile is the model when pushed slightly outside its comfort zone?
> 
> That question is the core of DevPilot AI: *Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code LLMs more effectively than a fixed benchmark?*
> 
> To answer this, we built a full-stack platform consisting of three layers:
> 1. **Repository Intelligence:** An AST-based ingestion and hybrid RAG engine combining dense vector embeddings with BM25 lexical search and symbol-level chunking.
> 2. **Adaptive Adversarial Engine:** A closed-loop orchestrator. It runs baseline evaluations, diagnoses failures into 12 deterministic classes, and uses the codebase's call graph to synthesize repository-grounded adversarial probes across five difficulty levels.
> 3. **Defensive Guardrails:** A dual A/B mechanism enforcing scope boundaries, semantic intent gating, and context grounding.
> 
> We conducted a controlled 3-round study with 140 evaluations across Qwen 2.5, StarCoder2, CodeLlama, and DeepSeek Coder. The findings were decisive:
> - Adaptive testing uncovered 21 additional failure points missed by the static baseline, achieving an Adaptive Discovery Rate of 50.0%.
> - It achieved 2.625 times higher discovery efficiency per test budget than static benchmark evaluation.
> - We uncovered a sharp 'Difficulty Cliff,' where accuracy collapsed from 76% at Difficulty 1 down to exactly 0% at Difficulty 4 and 5.
> - And our guardrails reduced observed prompt-induced hallucinations from 52.5% to 0.0% ($p < 0.0001$, McNemar test).
> 
> In short, DevPilot demonstrates that adaptive stress-testing is essential for building trustworthy AI for software engineering."

---

## 4. The 5-Minute Version (Comprehensive Technical Deep-Dive)

> "Good morning. I'd like to present DevPilot AI, our research framework for adaptive adversarial evaluation of repository-level code language models.
> 
> ### The Context & Problem
> Over the last two years, code generation has shifted from single-function autocompletion to full repository manipulation. Assistants now suggest multi-file refactorings and explain cross-module architectures. However, our evaluation methodologies haven't kept pace. We still evaluate models against static benchmarks. A static benchmark has three fatal flaws:
> 1. It only evaluates happy-path distributions.
> 2. It treats failures as passive numbers rather than diagnostic signals.
> 3. It cannot dynamically map a model's operational failure boundaries.
> 
> ### How DevPilot Works Under the Hood
> DevPilot transforms evaluation from an open-loop test into a closed-loop stress-testing system:
> 
> **Stage 1: Structural Repository Parsing & Hybrid RAG:**
> Rather than treating code as raw text, we parse Python codebases into Abstract Syntax Trees using the native `ast` library. We extract classes, functions, docstrings, and module import graphs. Chunks are bounded by syntactic symbols rather than arbitrary token counts. For retrieval, we combine dense embeddings (`all-MiniLM-L6-v2`) with BM25 keyword matching and symbol filtering, ensuring high semantic recall and identifier precision.
> 
> **Stage 2: Deterministic Failure Analysis:**
> When an LLM evaluates a task, its output is parsed for syntax validity via `ast.parse`, verified against retrieved symbols, and checked for hallucinations. Any failure is classified into our deterministic 12-class taxonomy—spanning retrieval failures, ungrounded hallucinations, dependency reasoning flaws, and adversarial susceptibility.
> 
> **Stage 3: Repository-Grounded Adversarial Synthesis:**
> This is our primary algorithmic contribution. Rather than asking an ungrounded LLM to hallucinate questions, our adversarial generator uses the repository's verified AST to synthesize concrete challenges. We implement six attack strategies:
> - *Dependency Traps:* exploiting circular imports or shadowed function names.
> - *Distractor Information:* injecting identically structured functions from other modules.
> - *Code Modification Impact:* testing whether the model understands downstream API breakages.
> - *Ambiguous Code:* querying homonymous methods across packages.
> 
> We parameterize task difficulty from Level 1—direct single-symbol queries—to Level 5—deep multi-hop dependency chains.
> 
> **Stage 4: Adaptive Closed Loop & Defensive Guardrails:**
> In Round 0, models run our 25-task baseline. In Round 1, the engine synthesizes targeted Level 2–3 probes addressing diagnosed weaknesses. In Round 2, it escalates to Level 4–5 probes while tracing full test lineage. Concurrently, we evaluate a defensive guardrail system that validates query scope and semantic relevance before generation, triggering automated repairs if grounding fails.
> 
> ### Empirical Results
> We executed 140 controlled evaluations across four open-source models: Qwen 2.5 Coder 1.5B, StarCoder 2 3B, CodeLlama 7B, and DeepSeek Coder 1.3B:
> 1. **Adaptive Discovery Rate:** The static baseline exposed 20 failures; the adaptive loop uncovered 21 additional, previously hidden weakness patterns—an Adaptive Discovery Rate of 50.0%.
> 2. **Discovery Efficiency:** Adaptive testing achieved 0.525 weaknesses discovered per test, compared to 0.200 for the static benchmark—a 2.625× efficiency gain per unit evaluation budget.
> 3. **The Difficulty Cliff:** Across all models, accuracy was 76.0% at Difficulty 1 and 100.0% on explicit 2-file calls at Difficulty 2, but collapsed to 72.7% at Difficulty 3, and 0.0% at Difficulty 4 and 5. This quantitatively demonstrates that current code models struggle with multi-hop compositional reasoning under adversarial depth.
> 4. **Guardrail Mitigation:** In paired A/B testing of 40 adversarial cases, guardrails reduced hallucinations from 52.5% down to 0.0% ($p < 0.0001$, McNemar test) with only 248 ms (+3.5%) latency overhead.
> 
> ### Conclusion
> DevPilot demonstrates that fixed benchmarks significantly overestimate code LLM robustness. By closing the loop between failure diagnosis and adversarial probe synthesis, we provide an automated, budget-efficient methodology to discover vulnerabilities before models are deployed to real-world software engineering environments."
