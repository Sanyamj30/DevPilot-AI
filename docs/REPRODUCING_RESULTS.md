# DevPilot AI — Experiment Reproduction Guide

This guide provides step-by-step instructions to reproduce the experimental results and research artifacts reported in the DevPilot AI study.

---

## Prerequisites

- **Operating System:** Windows 10/11, macOS (Apple Silicon/Intel), or Linux (Ubuntu 22.04+).
- **Python:** Python 3.10 to 3.12 (Tested on Python 3.12.6).
- **Node.js & npm:** Node.js v18+ and npm v9+ (Tested on Node v20.x).
- **Ollama:** Version 0.1.30 or newer ([ollama.com](https://ollama.com)).
- **RAM / VRAM:** Minimum 16 GB system RAM (recommended: 8+ GB VRAM for accelerated inference).

---

## Step 1: Clone Repository & Create Virtual Environment

```bash
# Clone the repository
git clone https://github.com/your-username/DevPilot-AI.git
cd DevPilot-AI

# Create Python virtual environment
python -m venv venv

# Activate virtual environment
# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate
```

---

## Step 2: Install Dependencies

### Backend Dependencies
```bash
pip install --upgrade pip
pip install -r backend/requirements.txt
```

### Frontend Dependencies
```bash
cd frontend
npm install
cd ..
```

---

## Step 3: Install Ollama & Pull Evaluation Models

Install Ollama and ensure the background daemon is running (`ollama serve`).

Download the 4 exact models evaluated in the study:
```bash
# Model 1: Qwen 2.5 Coder 1.5B
ollama pull qwen2.5-coder:1.5b

# Model 2: StarCoder 2 3B
ollama pull starcoder2:3b

# Model 3: CodeLlama 7B
ollama pull codellama:latest

# Model 4: DeepSeek Coder 1.3B
ollama pull deepseek-coder:1.3b
```

Verify models are installed:
```bash
ollama list
```

---

## Step 4: Configure Environment

Copy the example environment configuration:
```bash
cp .env.example .env
```
Ensure `OLLAMA_BASE_URL` points to `http://localhost:11434`.

---

## Step 5: Start DevPilot Application

### Option A: Using the All-in-One Runner
```bash
python run.py
```
This starts both the Flask backend (port 5000) and the Vite frontend (port 5173).

### Option B: Starting Separately
Terminal 1 (Backend):
```bash
cd backend
python app.py
```
Terminal 2 (Frontend):
```bash
cd frontend
npm run dev
```

Open your browser at `http://localhost:5173`.

---

## Step 6: Load Target Repository

The target test repository is included at [`test_projects/sample_project`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/test_projects/sample_project).

The backend automatically indexes `sample_project` on launch. To manually re-index via API:
```bash
curl -X POST http://localhost:5000/api/codebase/index \
  -H "Content-Type: application/json" \
  -d "{\"path\": \"test_projects/sample_project\"}"
```

---

## Step 7: Run Static Baseline Evaluation

To execute the 25-task static benchmark across all 4 models:
```bash
curl -X POST http://localhost:5000/api/evaluate/run \
  -H "Content-Type: application/json" \
  -d "{\"model\": \"qwen2.5-coder:1.5b\", \"mode\": \"static\"}"
```
Or use the frontend **Evaluation Dashboard** tab and click **Run Evaluation**.

---

## Step 8: Run Controlled Adaptive Adversarial Evaluation

To execute the full multi-round adaptive loop across all models:
```bash
python backend/evaluation/run_phase6_experiment.py
```

This runs:
1. Round 0 (Static Baseline, 25 tasks × 4 models = 100 evaluations).
2. Failure Analysis & Weakness Discovery.
3. Round 1 (Adversarial Generation, Difficulty 2–3, A/B Guardrail Testing).
4. Round 2 (Deep Escalation, Difficulty 4–5, A/B Guardrail Testing).
5. Lineage Tracing & Metric Synthesis (140 total evaluations).

---

## Step 9: Generate Research Analysis, Tables & Figures

To compute descriptive statistics, Wilson score intervals, McNemar tests, and generate markdown tables and SVG/PNG figures:
```bash
python backend/evaluation/research_analysis.py
```

---

## Step 10: Validate Empirical Claims

Verify that all research claims match the raw experiment output:
```bash
python backend/evaluation/claim_checker.py
```
Expected output:
```text
Claim verification completed: 8/8 supported.
```

---

## Step 11: Run Test Suite

Verify all unit and integration tests:
```bash
pytest tests/ -v
```

Expected result: `83 passed`.

---

## Expected Output Locations

All generated artifacts are preserved in:
- **Raw Checkpoints & Results:** [`backend/evaluation/results/adaptive/final_experiment/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/adaptive/final_experiment/)
  - `checkpoint.json`: Granular evaluation logs for all 140 runs.
  - `summary.json`: Multi-model aggregated metrics.
  - `lineage.json`: Complete tree of mutated test cases and weakness lineages.
  - `research_metrics.json`: Research metrics including ADR, persistence, and efficiency.
- **CSV Data Tables:**
  - `model_metrics.csv`
  - `adversarial_metrics.csv`
  - `difficulty_metrics.csv`
  - `guardrail_comparison.csv`
  - `failure_distribution.csv`
  - `weakness_summary.csv`
- **Publication Tables:** [`research/tables/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/research/tables/)
- **Publication Figures:** [`research/figures/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/research/figures/)
- **Final Submission Package:** [`submission/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/)
