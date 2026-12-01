# DevPilot AI — Resume & Portfolio Descriptions

This document provides tailored descriptions of DevPilot AI for resumes, CVs, portfolio sites, and technical interview discussions.

---

## 1. One-Line Resume Version

> **DevPilot AI:** Engineered an adaptive adversarial evaluation framework and AST-grounded RAG engine for repository-level code LLMs, discovering 50% more latent architectural weaknesses than fixed static benchmarks.

---

## 2. Two-Bullet Version (Concise)

- **DevPilot AI — Adaptive Adversarial Evaluation Framework for Code LLMs:** Built a full-stack Python/React system evaluating repository-level reasoning across 4 open-source code models using AST-based dependency graphs, hybrid RAG (dense vector + BM25), and deterministic failure analysis.
- **Empirical Research & Guardrail Defense:** Designed an automated closed-loop evaluation engine generating AST-grounded adversarial probes across 5 difficulty tiers, achieving a 2.625× discovery efficiency multiplier and eliminating hallucinations from 52.5% to 0.0% ($p < 0.0001$) via input guardrails.

---

## 3. Three-Bullet Technical Version (Software / ML Engineering)

- **Repository-Level RAG & AST Ingestion:** Developed a code intelligence pipeline utilizing Python Abstract Syntax Tree (AST) parsing for semantic symbol chunking, call-graph extraction, and hybrid retrieval (SentenceTransformers + BM25 + symbol filtering) to ground LLMs in multi-file repository contexts.
- **Closed-Loop Adaptive Adversarial Engine:** Architected an automated stress-testing loop that classifies model failures into a 12-class taxonomy, synthesizes repository-grounded adversarial probes (shadowed imports, distractor code, multi-hop dependency chains), and traces test lineage across 5 escalating difficulty levels.
- **Controlled Multi-Model Benchmarking & Defense:** Executed 140 controlled evaluations across 4 local models (Qwen 2.5 Coder, StarCoder2, CodeLlama, DeepSeek Coder) using Ollama; proved that adaptive testing achieves an Adaptive Discovery Rate of 50.0% while lightweight semantic guardrails eliminate hallucinations with negligible latency overhead (+248 ms, +3.5%).

---

## 4. Interview Version (Talking Points for ML / SWE Interviews)

When asked: *"Tell me about a complex project you worked on recently."*

### Key Narrative Beats:
1. **The Hook (The Problem):**
   "Most AI evaluation benchmarks like HumanEval test whether an LLM can write single functions along happy paths. But in production software engineering, models fail on multi-file dependencies, shadowed imports, and cross-module contracts. I wanted to build an automated system that stress-tests code LLMs adaptively to see where they actually break."
2. **The Engineering (The System):**
   "I built DevPilot AI using Python, Flask, React, and Ollama. On the ingestion side, I used Python's native AST parser to extract classes, functions, and import trees, enabling symbol-bounded chunking and hybrid RAG combining dense embeddings with BM25. On the evaluation side, I created a closed-loop engine: when a model fails a baseline task, my failure analyzer classifies the root cause deterministically across 12 failure classes. Then, an adversarial generator synthesizes targeted code challenges grounded in the repository's AST—like injecting distractor functions or circular imports—and re-evaluates the model across five difficulty tiers."
3. **The Research Results (The Impact):**
   "I ran a controlled 140-evaluation study across four open-source models (Qwen, StarCoder2, CodeLlama, DeepSeek). The adaptive engine uncovered 50% more weakness patterns than the static baseline and had 2.6 times higher discovery efficiency per test. We discovered a steep 'difficulty cliff' where models dropped from 76% accuracy on basic tasks to 0% on multi-hop dependencies. Finally, I built a lightweight guardrail layer that reduced prompt-induced hallucinations from 52.5% down to 0% with statistically significant verification ($p < 0.0001$, McNemar test) and just 248 ms latency overhead."
4. **Key Skills Highlighted:**
   - Full-stack system design (Python, Flask, React, Vite).
   - Compiler & AST techniques (`ast` parsing, symbol tables, dependency DAGs).
   - Advanced RAG architectures (hybrid retrieval, normalized weighted score fusion, context filtering).
   - LLM evaluation & robustness (adversarial testing, taxonomy classification, Wilson score CIs, McNemar hypothesis testing).
