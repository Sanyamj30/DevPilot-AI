# DevPilot AI — Final Academic Submission Package

Welcome to the official, final academic submission package for **DevPilot AI: Adaptive Adversarial Evaluation of Repository-Level Code Language Models**.

---

## 1. What is DevPilot AI?

DevPilot AI is a research evaluation framework and developer assistant that diagnoses, stress-tests, and evaluates code language models at the multi-file repository scale. Rather than relying on frozen benchmarks that test isolated single functions along happy paths, DevPilot runs an automated **closed-loop adaptive evaluation engine**:
1. Evaluates models against a 25-task repository baseline.
2. Diagnoses root failure causes using a deterministic 12-class failure taxonomy.
3. Synthesizes Abstract Syntax Tree (AST)-grounded adversarial challenges targeting identified weaknesses.
4. Adaptively escalates task difficulty from Level 1 to Level 5 while tracking test lineage.
5. Employs defensive scoping guardrails to eliminate prompt-induced hallucinations.

---

## 2. Central Research Question

> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

**Verdict: FULLY SUPPORTED.**
- Adaptive testing uncovered **21 additional, previously hidden weakness patterns** (50.0% Adaptive Discovery Rate) unrevealed by the 25-task static baseline.
- It achieved a **2.625× discovery efficiency multiplier** per unit evaluation budget.
- It revealed a catastrophic **difficulty cliff**, where model accuracy collapsed from 76.0% at Difficulty 1 down to 0.0% at Difficulty 4 and 5.
- It proved that input guardrails eliminate hallucinations (**52.5% down to 0.0%**, $p < 0.0001$, McNemar test) with only +248 ms (+3.5%) latency overhead.

---

## 3. What is Included in this Package?

```text
submission/
├── README.md                          # This directory guide
├── research_paper/
│   └── DEV_PILOT_RESEARCH_PAPER.md    # Full academic research paper (publication-ready)
├── presentation/
│   └── DEV_PILOT_PRESENTATION.md      # 15-slide defense presentation deck
├── documentation/
│   ├── ARCHITECTURE.md                # System architecture & component breakdowns
│   ├── METHODOLOGY.md                 # Formal experimental design, metrics & stats
│   ├── REPRODUCING_RESULTS.md         # Step-by-step experiment reproduction guide
│   └── RESULTS_SUMMARY.md             # Canonical numerical results & comparative metrics
├── research_results/
│   ├── tables/                        # Publication tables (CSVs: model, diff, adv, fail, etc.)
│   ├── figures/                       # Publication figures (High-res PNG & SVG charts)
│   └── statistics/
│       └── research_metrics.json      # Complete statistical metrics & Wilson score CIs
├── viva/
│   ├── VIVA_MASTER.md                 # 18-discipline comprehensive viva preparation guide
│   ├── PROJECT_PITCHES.md             # 30-sec, 1-min, 2-min & 5-min technical pitches
│   └── PRESENTATION_SPEAKER_NOTES.md  # Conversational slide-by-slide speaker notes
└── reproducibility/
    ├── reproducibility_manifest.json  # Environment, model tags & run metadata
    └── FINAL_DATA_INTEGRITY_REPORT.md # Cross-artifact checksum & claim verification audit
```

---

## 4. Where is Everything Located?

- **Research Paper:** [`submission/research_paper/DEV_PILOT_RESEARCH_PAPER.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/research_paper/DEV_PILOT_RESEARCH_PAPER.md)
- **Presentation Deck:** [`submission/presentation/DEV_PILOT_PRESENTATION.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/presentation/DEV_PILOT_PRESENTATION.md)
- **Speaker Notes:** [`submission/viva/PRESENTATION_SPEAKER_NOTES.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/viva/PRESENTATION_SPEAKER_NOTES.md)
- **Viva Defense Master:** [`submission/viva/VIVA_MASTER.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/viva/VIVA_MASTER.md)
- **Project Pitches:** [`submission/viva/PROJECT_PITCHES.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/viva/PROJECT_PITCHES.md)
- **Architecture Documentation:** [`submission/documentation/ARCHITECTURE.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/documentation/ARCHITECTURE.md)
- **Methodology Documentation:** [`submission/documentation/METHODOLOGY.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/documentation/METHODOLOGY.md)
- **Results Summary:** [`submission/documentation/RESULTS_SUMMARY.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/documentation/RESULTS_SUMMARY.md)
- **Research Tables:** [`submission/research_results/tables/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/research_results/tables/)
- **Research Figures:** [`submission/research_results/figures/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/research_results/figures/)
- **Canonical Raw Dataset:** [`backend/evaluation/results/adaptive/final_experiment/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/adaptive/final_experiment/)

---

## 5. How to Reproduce the Experiments

1. **Install dependencies:**
   ```bash
   pip install -r backend/requirements.txt
   cd frontend && npm install && cd ..
   ```
2. **Pull local models via Ollama:**
   ```bash
   ollama pull qwen2.5-coder:1.5b
   ollama pull starcoder2:3b
   ollama pull codellama:latest
   ollama pull deepseek-coder:1.3b
   ```
3. **Execute the controlled study:**
   ```bash
   python backend/evaluation/run_phase6_experiment.py
   ```
4. **Generate metrics and publication tables/figures:**
   ```bash
   python backend/evaluation/research_analysis.py
   ```
5. **Verify empirical research claims:**
   ```bash
   python backend/evaluation/claim_checker.py
   # Expected output: Claim verification completed: 8/8 supported.
   ```
6. **Execute test suite:**
   ```bash
   pytest tests/ -v
   # Expected output: 83 passed.
   ```

*For complete reproduction instructions, see [`submission/documentation/REPRODUCING_RESULTS.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/documentation/REPRODUCING_RESULTS.md).*
