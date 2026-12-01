# DevPilot AI — System Architecture Documentation

This document describes the end-to-end architecture of **DevPilot AI**, an adaptive adversarial evaluation framework and repository-level code assistant.

---

## 1. High-Level Pipeline

```text
Repository
    ↓
Ingestion
    ↓
AST Parsing
    ↓
Chunking
    ↓
Embeddings
    ↓
Vector Store
    ↓
Hybrid Retrieval
    ↓
LLM Generation
    ↓
Output Validation
    ↓
Evaluation
    ↓
Failure Analysis
    ↓
Adaptive Adversarial Testing
    ↓
Research Analysis & Verification
```

---

## 2. Core Components and Responsible Source Files

### 2.1 Repository Ingestion & AST Parsing
- **Responsible File:** [`backend/services/code_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_service.py)
- **Role:**
  - Traverses the target repository filesystem (filtering out git, venv, and binary assets).
  - Uses Python's native `ast` library to parse files into Abstract Syntax Trees.
  - Extracts symbols including class declarations, methods, top-level functions, module-level docstrings, and import dependency graphs.
  - Generates symbol metadata preserving hierarchical line numbers and qualified symbol paths.

### 2.2 Semantic Chunking
- **Responsible File:** [`backend/services/code_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_service.py)
- **Role:**
  - Instead of arbitrary fixed-token windows that break logic across function definitions, chunking aligns directly with AST symbol boundaries.
  - Formats chunks with structural header tags: `--- [Chunk X] File: <path> L<start>-L<end> (<symbol>) ---`.
  - Attaches semantic signatures and cross-reference identifiers.

### 2.3 Embeddings & Vector Storage
- **Responsible Files:**
  - [`backend/services/code_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/code_service.py)
  - [`backend/rag/retriever.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/rag/retriever.py)
- **Role:**
  - Ingests code chunks into dense vector representations using SentenceTransformers (`all-MiniLM-L6-v2`) or fallback TF-IDF vectorizers.
  - Stores vectors in ChromaDB vector store or in-memory cosine indices for fast similarity lookup.

### 2.4 Hybrid Retrieval (Dense Vector + BM25 + Symbol Filter)
- **Responsible File:** [`backend/rag/retriever.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/rag/retriever.py)
- **Role:**
  - Implements hybrid search combining cosine similarity scores from dense embeddings with BM25 lexical keyword matching.
  - Filters results by AST symbol names, file paths, and dependency hierarchies.
  - Assembles prompt context with deduplicated, high-relevance code segments and token budgets.

### 2.5 LLM Service & Model Interface
- **Responsible File:** [`backend/services/llm_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/llm_service.py)
- **Role:**
  - Interacts with local Ollama REST endpoints (`http://localhost:11434/api/generate` and `/api/tags`).
  - Manages prompt templating, system instructions, and category-aware prompting rules.
  - Standardizes parameter settings across models: temperature (0.2), context window, and timeout limits (45.0s).

### 2.6 Guardrail Defense System
- **Responsible File:** [`backend/services/guardrail_service.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/guardrail_service.py)
- **Role:**
  - **Scope Boundary Gate:** Verifies that user queries or evaluation prompts target symbols, files, and domains existing in the indexed repository. Blocks out-of-scope queries.
  - **Semantic Relevance Gate:** Evaluates whether model output semantically aligns with the prompt intent (e.g., rejecting Fibonacci code when asked for authentication logic).
  - **Context Grounding Verification:** Validates that code identifiers, module imports, and API references exist in retrieved chunks, preventing hallucinated library invocations.
  - **Repair Retries:** Provides feedback loops to regenerate invalid responses up to 2 times.

### 2.7 Output Validation & Syntactic Correctness
- **Responsible File:** [`backend/services/output_validator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/services/output_validator.py)
- **Role:**
  - Evaluates generated code blocks for Python syntax errors using `ast.parse`.
  - Detects hallucinations, circular logic, repetitive token loops, and ungrounded external SDKs.

### 2.8 Baseline Multi-Model Evaluator
- **Responsible File:** [`backend/evaluation/evaluator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/evaluator.py)
- **Role:**
  - Executes benchmark tasks (25 canonical repository-level tasks across Explanation, Code Retrieval, Dependency Understanding, Bug Analysis, Code Generation, and Refactoring).
  - Collects granular metrics per task: latency, input/output tokens, retrieval success, accuracy, and hallucination flags.

### 2.9 Deterministic Failure Analyzer
- **Responsible File:** [`backend/evaluation/failure_analyzer.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/failure_analyzer.py)
- **Role:**
  - Ingests failed evaluation records and deterministically classifies root causes into a 12-class taxonomy:
    1. `retrieval_failure`
    2. `context_selection_failure`
    3. `hallucination`
    4. `dependency_reasoning_failure`
    5. `code_reasoning_failure`
    6. `bug_detection_failure`
    7. `instruction_following_failure`
    8. `rag_grounding_failure`
    9. `context_overload_failure`
    10. `adversarial_susceptibility`
    11. `code_generation_failure`
    12. `refactoring_failure`
  - Synthesizes model weakness profiles (distinguishing general cross-model weaknesses from model-specific weaknesses).

### 2.10 Repository-Grounded Adversarial Test Generator
- **Responsible File:** [`backend/evaluation/adversarial_generator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/adversarial_generator.py)
- **Role:**
  - Uses the repository AST and dependency graph to generate targeted adversarial challenges based on diagnosed weaknesses.
  - Implements 6 distinct attack strategies:
    - `cross_file_reasoning`
    - `dependency_traps` (shadowed functions, circular imports)
    - `multi_hop_reasoning`
    - `distractor_information` (irrelevant context injection)
    - `ambiguous_code` (duplicate symbol names across packages)
    - `code_modification_impact` (breaking downstream API calls)
    - `rag_grounding_attacks` (prompting with fabricated file paths)
    - `hidden_bug_scenarios`
  - Scales task difficulty systematically from Level 1 (basic) to Level 5 (extreme multi-hop dependency traps).

### 2.11 Adaptive Closed-Loop Evaluation Engine
- **Responsible File:** [`backend/evaluation/adaptive_engine.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/adaptive_engine.py)
- **Role:**
  - Manages the closed-loop evaluation workflow:
    `Static Benchmark → Failure Analysis → Weakness Discovery → Adversarial Probe Generation → Re-evaluation → Failure Analysis → Escalated Probes`.
  - Maintains strict test lineage: parent test ID, target weakness ID, generation round, mutation strategy, and difficulty escalation.
  - Executes paired A/B evaluations (Without Guardrails vs. With Guardrails).
  - Enforces deterministic stopping conditions (maximum rounds, consecutive failure saturation, timeout limits).

### 2.12 Research Report Generator & Statistical Analysis
- **Responsible Files:**
  - [`backend/evaluation/report_generator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/report_generator.py)
  - [`backend/evaluation/research_analysis.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/research_analysis.py)
  - [`backend/evaluation/claim_checker.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/claim_checker.py)
- **Role:**
  - Calculates research-grade metrics: Adaptive Discovery Rate, Discovery Efficiency, Weakness Persistence Rate, and Wilson Score 95% Confidence Intervals.
  - Performs formal statistical hypothesis tests: McNemar's test for paired guardrail differences, Mann-Whitney U for latency distributions.
  - Validates empirical research claims deterministically against raw experiment data.
  - Automatically exports structured CSV tables, JSON metrics, and markdown research reports.

### 2.13 REST API & Frontend Application
- **Responsible Files:**
  - [`backend/app.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/app.py)
  - [`frontend/src/App.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/App.jsx)
  - [`frontend/src/components/ChatInterface.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/ChatInterface.jsx)
  - [`frontend/src/components/CodebaseExplorer.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/CodebaseExplorer.jsx)
  - [`frontend/src/components/EvaluationDashboard.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/EvaluationDashboard.jsx)
  - [`frontend/src/components/GuardrailsConsole.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/GuardrailsConsole.jsx)
  - [`frontend/src/components/ResearchDashboard.jsx`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/src/components/ResearchDashboard.jsx)
- **Role:**
  - Exposes RESTful endpoints for real-time chat, codebase indexing, static benchmarking, adaptive runs, lineage visualization, and report downloads.
  - Provides a unified web interface for researchers and developers to run benchmarks, inspect weaknesses, and visualize test lineages.
