# DevPilot AI — Research Repository & Replication Guide

**Project:** Adaptive Adversarial Evaluation of Repository-Level Code Language Models  
**Framework:** DevPilot AI  
**Research Artifact Directory:** `research/`  
**License:** Apache 2.0 / Academic Research License

---

## 1. Project Overview

**DevPilot AI** is an advanced agentic evaluation system for repository-level code language models. Rather than relying solely on static benchmarks (which evaluate models on frozen, unperturbed tasks), DevPilot implements an active, closed-loop evaluation cycle:
1. **Ingests** codebases into AST dependency graphs and hybrid dense-lexical RAG indices.
2. **Evaluates** code models on a baseline software engineering suite.
3. **Diagnoses** failure modes using a deterministic 12-class failure taxonomy.
4. **Synthesizes** AST-grounded targeted adversarial probes.
5. **Orchestrates** multi-round adaptive evaluation across progressive difficulty levels (Levels 1–5).
6. **Validates** prompt safety and hallucination resistance via scoped input guardrails.
7. **Synthesizes** publication-ready tables, high-resolution figures, and statistical hypothesis tests.

---

## 2. Central Research Question

> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

**Verdict:** **SUPPORTED**  
- **Adaptive Discovery Rate:** **51.22%** (21 new unique weaknesses uncovered adaptively vs. 20 statically).
- **Efficiency Multiplier:** **2.625× higher weakness discovery yield per test execution** (0.525 vs. 0.200).
- **Catastrophic Difficulty Degradation:** Accuracy degrades from 76.0% at Level 1 to 0.0% at Levels 4 and 5.
- **Guardrail Hallucination Defense:** -52.5% reduction in hallucinations ($p < 0.0001$, McNemar test).

---

## 3. System Architecture

```text
Repository Codebase (Python AST)
       │
       ▼
[AST Parser & Dependency DAG Indexer]
       │
       ▼
[Dense Vector Embeddings (all-MiniLM-L6-v2) + BM25 Inverted Index]
       │
       ▼
[Hybrid RAG Retriever (Weighted Score Fusion)]
       │
       ▼
[Scoped Input Guardrails] (Scope Boundary & Grounding Assertion Gate)
       │
       ▼
[Ollama Code LLMs] (Qwen2.5-Coder, StarCoder2, CodeLlama, DeepSeek-Coder)
       │
       ▼
[Phase 1 Failure Analyzer] (Deterministic 12-Class Taxonomy Classification)
       │
       ▼
[Phase 2 Adversarial Generator] (AST-Grounded Targeted Probe Synthesis)
       │
       ▼
[Phase 3 Adaptive Engine] (Multi-Round Difficulty Escalation & Lineage DAG)
       │
       ▼
[Phases 4 & 7 Research Analytics] (Inferential Testing, 10 Tables, 12 Figures)
```

---

## 4. Installation & Environment Setup

### Prerequisites
- Python 3.12+ (Windows, macOS, or Linux)
- Node.js v18+ and npm
- Ollama (running locally with required models pulled)

### 1. Clone & Environment
```bash
git clone https://github.com/DevPilot-AI/DevPilot-AI.git
cd DevPilot-AI
python -m venv venv
source venv/bin/activate  # On Windows: .\venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Pull Required Models
```bash
ollama pull qwen2.5-coder:1.5b
ollama pull starcoder2:3b
ollama pull codellama:latest
ollama pull deepseek-coder:1.3b
```

### 3. Frontend Installation
```bash
cd frontend
npm install
npm run build
cd ..
```

---

## 5. Running DevPilot

### Start the Backend Server
```bash
python backend/app.py
```
Backend API will start on `http://127.0.0.1:8000`.

### Start the Frontend Dashboard (Development)
```bash
cd frontend
npm run dev
```
Open `http://localhost:5173` to explore the **Adaptive Evaluation Dashboard**, Codebase Explorer, Chat Assistant, and Guardrails Console.

---

## 6. Reproducing Experiments

### Step 1: Run the Controlled Multi-Model Experiment
To execute the multi-round adaptive evaluation across all 4 models:
```bash
python backend/evaluation/run_phase6_experiment.py
```
This runs Round 0 (Static Baseline, 100 evaluations), Round 1 (Targeted Probes), and Round 2 (Deep Escalation), saving all raw and checkpointed records to `backend/evaluation/results/adaptive/final_experiment/`.

### Step 2: Run Research Analysis, Statistical Tests, Tables & Figures
```bash
python backend/evaluation/research_analysis.py
```
This automatically computes:
- Data quality audits (`data_quality_report.json`, `data_quality_report.md`).
- Descriptive statistics and Wilson score confidence intervals.
- McNemar, Wilcoxon, and Fisher's exact tests with Benjamini-Hochberg FDR adjustments.
- 10 academic CSV tables in `final_research/tables/`.
- 12 publication-grade figures (PNG and vector SVG) in `final_research/figures/`.

### Step 3: Verify Claims Deterministically
```bash
python backend/evaluation/claim_checker.py
```
Validates all 8 core empirical claims against metrics, producing `claim_validation_report.md`.

### Step 4: Run the Complete Automated Test Suite
```bash
pytest -q
```
Runs all 83 backend, evaluation, and claim validation unit tests.

---

## 7. Repository Structure

```text
DevPilot-AI/
│
├── backend/
│   ├── app.py                         # REST API entrypoint
│   ├── services/                      # Code, LLM, Guardrail services
│   ├── rag/                           # AST chunking, embeddings, hybrid retrieval
│   └── evaluation/
│       ├── failure_analyzer.py        # Phase 1: 12-class failure classifier
│       ├── adversarial_generator.py   # Phase 2: AST-grounded adversarial generator
│       ├── adaptive_engine.py         # Phase 3: Adaptive multi-round engine
│       ├── report_generator.py        # Phase 4: Academic markdown report generator
│       ├── run_phase6_experiment.py   # Phase 6: Controlled experiment runner
│       ├── research_analysis.py       # Phase 7: Statistical validation & tables/figures
│       ├── claim_checker.py           # Phase 7: Deterministic claim validator
│       ├── questions.json             # Immutable static 25-task benchmark
│       └── results/                   # Evaluation results & final artifacts
│
├── frontend/                          # React + Vite Adaptive Research Dashboard
├── tests/                             # 83 comprehensive automated test cases
│
└── research/                          # Phase 8 Academic Package
    ├── DEV_PILOT_RESEARCH_PAPER.md    # 20-Section Academic Research Paper
    ├── PAPER_RESULTS.md               # Empirical results & tables
    ├── PAPER_DISCUSSION.md            # In-depth analytical discussion
    ├── LIMITATIONS.md                 # Threats to validity & limitations
    ├── REFERENCES.md                  # Comprehensive academic bibliography
    ├── DEV_PILOT_PRESENTATION.md      # 15-Slide Presentation Deck
    ├── VIVA_QUESTIONS.md              # 42 Comprehensive Defense Questions & Answers
    ├── README_RESEARCH.md             # This research & replication guide
    ├── tables/                        # 12 CSV Academic Tables
    ├── figures/                       # 12 PNG & 12 SVG Publication Figures
    └── supplementary/                 # Data quality, metadata, & manifests
```

---

## 8. Summary of Results

| Model Identifier | Static Acc (R0) | Adaptive Acc (R2) | Net Drop | Discovered Weaknesses | Robustness Score |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `deepseek-coder:1.3b` | **88.0%** | 50.0% | -38.0% | 7 (3 static, 4 new) | 79.2 / 100 |
| `qwen2.5-coder:1.5b` | **84.0%** | 60.0% | -24.0% | 8 (4 static, 4 new) | 76.5 / 100 |
| `starcoder2:3b` | **76.0%** | 60.0% | -16.0% | 10 (6 static, 4 new) | 68.4 / 100 |
| `codellama:latest` | **56.0%** | 25.0% | -31.0% | 20 (11 static, 9 new) | 54.1 / 100 |
| **Aggregate** | **76.0%** | **47.5%** | **-28.5%** | **41 Total Unique** | — |

- **Catastrophic Difficulty Collapse:** 76.0% accuracy at Difficulty 1 $\rightarrow$ **0.0% accuracy at Difficulty Levels 4 and 5** (multi-hop dependency traps).
- **Guardrail Efficacy:** -52.5% hallucination reduction ($p < 0.0001$, McNemar test) with +248 ms (+6.5%) latency overhead.

---

## 9. Limitations

1. **Model Scope:** Restricted to local open-source models up to 7B parameters.
2. **Language Specialization:** Specialized to Python AST.
3. **Repository Scope:** Reference repository comprises ~1,500 lines across 12 files.
4. **Adaptive Bias:** The adaptive search prioritizes known failure modes over uniform random sampling.

---

## 10. Citation

If you use DevPilot AI, its adaptive adversarial framework, or its failure taxonomy in your research, please cite:

```bibtex
@article{devpilot2026adaptive,
  title={Adaptive Adversarial Evaluation of Repository-Level Code Language Models},
  author={DevPilot Research Team},
  journal={arXiv preprint},
  year={2026},
  institution={DevPilot AI Research Laboratory}
}
```
