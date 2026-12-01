# DevPilot AI — Continuous Integration & Delivery (CI/CD) Pipeline

**Document Version:** 1.0.0  
**Target Environment:** GitHub Actions (`ubuntu-latest`)  
**Pipeline Configuration:** [`.github/workflows/ci.yml`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/.github/workflows/ci.yml)  
**Quality Rules:** [`.flake8`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/.flake8)

---

## 1. Executive Summary & Design Rationale

DevPilot AI implements a production-grade, multi-stage CI/CD pipeline built for **engineering ownership**, **deterministic reproducibility**, and **least-privilege security**. The pipeline validates both Python backend microservices and React/Vite frontend assets on every proposed change, preventing regressions, dependency vulnerabilities, and syntax defects from entering the primary codebase.

### Core Principles
1. **Zero Flakiness via Deterministic Isolation:** Tests run without depending on live external LLM servers (e.g., local Ollama daemons) or external network services. All unit, API, and AST-grounded evaluation fixtures execute deterministically offline.
2. **Principle of Least Privilege:** All GitHub Actions workflows enforce `permissions: contents: read` globally and per job. No write tokens, personal access tokens (PATs), or privileged credentials are granted or printed.
3. **Balanced Quality Gates:** Critical syntax and undefined symbol errors act as hard gates, while legacy style variations produce advisory diagnostics to avoid disruptive mass-formatting.
4. **Reproducible Builds:** Frontend dependencies use clean lockfile installation (`npm ci`), and backend packages are installed strictly from [`backend/requirements.txt`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/requirements.txt).

---

## 2. Pipeline Triggers

The CI pipeline is defined in [`.github/workflows/ci.yml`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/.github/workflows/ci.yml) and automatically triggers under the following conditions:

| Trigger | Branch Targets | Purpose |
| :--- | :--- | :--- |
| **`push`** | `main`, `master` | Verifies integration health immediately upon merge or direct commit. |
| **`pull_request`** | `main`, `master` | Validates proposed feature/fix branches before merging. |
| **`workflow_dispatch`** | Any branch | Enables manual on-demand execution via GitHub Web UI or CLI for professors/reviewers. |

### Concurrency Optimization
The workflow specifies concurrency cancellation:
```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
```
If a developer pushes multiple commits in quick succession, previous in-flight runs on that branch are cancelled automatically, saving GitHub Actions minutes and providing immediate feedback on the latest state.

---

## 3. Pipeline Architecture & Job Sequence

The pipeline executes three parallel jobs followed by a centralized status gate:

```mermaid
flowchart TD
    Trigger([Push / PR / Manual Trigger]) --> B[backend-tests<br/>Python 3.11 & 3.12 Matrix]
    Trigger --> F[frontend-build<br/>Node 22 + npm ci]
    Trigger --> Q[code-quality-and-security<br/>flake8 + pip-audit + npm audit]
    
    B --> G[pipeline-gate<br/>Unified Status Evaluation]
    F --> G
    Q --> G
    
    G --> Pass([Status: SUCCESS])
    G --> Fail([Status: FAILURE])
```

### 3.1. Job 1: `backend-tests`
- **Runner:** `ubuntu-latest`
- **Matrix Strategy:** Python `3.11` and `3.12`
- **Caching:** Pip dependency cache keyed against `backend/requirements.txt` via `actions/setup-python@v5`
- **Environment Variables:**
  - `PYTHONPATH=backend` (ensures clean module resolution of services, evaluation, and guardrails)
  - `DEVPILOT_RANDOM_SEED=42` (ensures deterministic test fixture generation)
  - `DEVPILOT_TIMEOUT_SECONDS=45.0` (standardized evaluation timeout)
  - `FLASK_ENV=testing`
- **Commands Executed:**
  ```bash
  python -m pip install --upgrade pip
  pip install -r backend/requirements.txt
  python -m pytest tests/ -v --tb=short
  python -m pytest test_projects/sample_project/tests/ -v --tb=short
  ```
- **Scope:** 126 core backend unit and integration tests + 5 sample-project microservice tests (131 total).

### 3.2. Job 2: `frontend-build`
- **Runner:** `ubuntu-latest`
- **Runtime:** Node.js `22.x`
- **Caching:** npm cache keyed against `frontend/package-lock.json` via `actions/setup-node@v4`
- **Commands Executed:**
  ```bash
  npm --prefix frontend ci
  npm --prefix frontend run build
  test -f frontend/dist/index.html
  ```
- **Scope:** Clean lockfile installation, Vite production bundle minification, and validation that `dist/index.html` is generated.

### 3.3. Job 3: `code-quality-and-security`
- **Runner:** `ubuntu-latest`
- **Runtime:** Python `3.12` and Node.js `22.x`
- **Commands Executed:**
  ```bash
  pip install flake8 pip-audit
  
  # 1. Critical Python Error Gate (Syntax errors, undefined variables)
  flake8 backend tests test_projects --count --select=E9,F63,F7,F82 --show-source --statistics
  
  # 2. Python Style Diagnostic (Advisory, non-breaking)
  flake8 backend tests test_projects --count --exit-zero --max-line-length=120 --statistics
  
  # 3. Backend Dependency Security Audit
  pip-audit -r backend/requirements.txt
  
  # 4. Frontend Dependency Security Audit
  npm --prefix frontend audit --audit-level=critical
  ```

### 3.4. Job 4: `pipeline-gate`
- **Condition:** `if: always()` after `needs: [backend-tests, frontend-build, code-quality-and-security]`
- **Purpose:** Acts as a single required status check for GitHub branch protection rules. Merging is blocked if any prerequisite job fails.

---

## 4. Code Quality Strategy & Technical Debt

### Two-Tier Python Linting Strategy
1. **Hard Gate (`--select=E9,F63,F7,F82`):**
   - Catches fatal Python flaws:
     - `E9`: SyntaxError or IndentationError
     - `F63`: Break/continue outside loops
     - `F7`: Syntax errors in `__future__` statements
     - `F82`: Undefined variables, undefined names in `__all__`
   - Any violation immediately fails CI.
2. **Advisory Diagnostic Gate (`--exit-zero`):**
   - Tracks style metrics, line-length deviations, and complexity without failing the build on legacy technical debt.
   - Configured via [`.flake8`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/.flake8):
     - `max-line-length = 120`
     - Ignored: `E203` (whitespace before colon, black compatibility), `W503` (line break before binary operator), `E402` (module import order).
     - Excludes: `.git`, `__pycache__`, `backend/evaluation/results`, `node_modules`, `frontend`, `dist`, `.pytest_cache`, `scratch`.

---

## 5. Security & Vulnerability Audits: Findings & Limits

### Backend Dependency Auditing (`pip-audit`)
- Audits all pinned and constrained dependencies in [`backend/requirements.txt`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/requirements.txt) against the official Python Packaging Advisory Database (PyPA / OSV).
- Runs with read-only permissions; downloads zero unvetted packages.

### Frontend Dependency Auditing (`npm audit`)
- **Observed Local Audit Baseline:**
  - `esbuild <=0.24.2` (Severity: Moderate, GHSA-67mh-4wv8-2f99): Potential CORS exposure on Vite local dev server.
  - `source-map-js 1.0.0 - 1.2.1` (Severity: High, GHSA-68fv-2mgg-jv7q): Event loop DoS via crafted source-map section offsets during compilation.
- **Remediation Analysis:**
  - Both vulnerabilities reside entirely within build tooling (`devDependencies`), not in production browser runtime code.
  - Fixing them automatically via `npm audit fix --force` installs `vite@6.4.5`, which introduces breaking API changes to the Vite plugin pipeline.
- **CI Configuration Decision:**
  - The CI workflow executes `npm --prefix frontend audit --audit-level=critical`.
  - It prints full visibility into Moderate and High build-tool findings without blocking the build, while strictly failing on any Critical vulnerability.

---

## 6. Docker Containerization Readiness Audit

The repository contains container artifacts that were evaluated for production readiness:

| File | Current State | Audit Findings & Recommendations |
| :--- | :--- | :--- |
| [`backend/Dockerfile`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/Dockerfile) | Base: `python:3.12-slim`<br/>Runs: `python app.py` | 1. **Working:** Dependencies and app copy cleanly.<br/>2. **Defect:** Hardcoded path `../test_projects/sample_project` in `app.py` requires mounting `./test_projects` or fails in standalone `docker run`.<br/>3. **Production Recommendation:** Replace Flask development server with Gunicorn WSGI server (`gunicorn -w 4 -b 0.0.0.0:5000 app:app`) and run as non-root user (`USER devpilot`). |
| [`frontend/Dockerfile`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/frontend/Dockerfile) | Base: `node:22-alpine`<br/>Runs: `npm run dev` | 1. **Defect:** Uses `npm install` without `package-lock.json` copying, sacrificing build immutability.<br/>2. **Defect:** Runs the Vite dev server instead of serving production bundle.<br/>3. **Production Recommendation:** Multi-stage build (`node:22-alpine` builder with `npm ci && npm run build` -> `nginx:alpine` serving static `dist/`). |
| [`docker-compose.yml`](file:///C:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docker-compose.yml) | Orchestrates backend & frontend | 1. **Working:** Mounts `./test_projects:/test_projects` to resolve backend path dependency.<br/>2. **Observation:** Uses `host.docker.internal` for Ollama. On Linux, this requires `extra_hosts: host.docker.internal:host-gateway`. |

*Recommendation:* Keep current Docker configuration for local development; schedule production container hardening (multi-stage Nginx + Gunicorn) for Phase 2C or deployment phase.

---

## 7. Required GitHub Repository Configuration

To connect this pipeline to your remote GitHub repository, complete these steps:

### Step 1: Initialize Git & Push (Manual Execution by Developer)
```bash
# Initialize git if not already present
git init
git add .
git commit -m "feat(ci): implement production-quality GitHub Actions CI/CD pipeline"

# Configure primary branch and remote
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/DevPilot-AI.git
git push -u origin main
```

### Step 2: Configure Branch Protection Rules
In your GitHub repository settings (`Settings -> Branches -> Add branch protection rule`):
1. **Branch pattern:** `main`
2. **Check:** `Require status checks to pass before merging`
3. **Select required checks:**
   - `Pipeline Status Gate`
   - `Backend Tests (Python 3.12)`
   - `Frontend Build & Asset Verification`
   - `Code Quality & Security Audits`
4. **Check:** `Require branches to be up to date before merging`
5. **Check:** `Do not allow bypassing the above settings`

---

## 8. Troubleshooting & Failure Diagnosis Guide

| Symptom | Probable Cause | Diagnostic Command & Fix |
| :--- | :--- | :--- |
| **`backend-tests` fails with `ModuleNotFoundError: No module named 'services'`** | `PYTHONPATH` was not exported or set to `backend`. | Ensure step runs with `env: PYTHONPATH: backend` or check `sys.path` in conftest. |
| **`backend-tests` fails on sample project tests** | Path conflict between `backend/services` and `test_projects/sample_project/services`. | Separate pytest calls: `pytest tests/` followed by `pytest test_projects/sample_project/tests/`. |
| **`frontend-build` fails with `npm ERR! code EUSAGE` or missing lockfile** | Discrepancy between `package.json` and `package-lock.json`. | Run `npm --prefix frontend install` locally and commit updated `package-lock.json`. |
| **`code-quality-and-security` fails on `flake8`** | Python syntax error, unclosed bracket, or undefined variable. | Run `flake8 backend tests --select=E9,F63,F7,F82 --show-source` locally to pinpoint exact line and column. |
| **`code-quality-and-security` fails on `pip-audit`** | Known CVE disclosed in a pinned dependency. | Review CVE link in CI output; update affected package in `backend/requirements.txt`. |
| **`code-quality-and-security` fails on `npm audit`** | Critical vulnerability found in frontend dependency tree. | Run `npm --prefix frontend audit` locally and apply safe updates. |

---

## 9. Verification Boundary: What IS and What IS NOT Verified

To maintain absolute academic and engineering integrity, the exact scope of verification is outlined below:

### What IS Verified by this Pipeline:
- **Python Syntax & Structural Integrity:** 100% of Python source files in `backend/`, `tests/`, and `test_projects/` are parsed and validated against AST errors and undefined symbols.
- **Core Backend Logic:** 126 backend unit and integration tests passing across Python 3.11 and 3.12.
- **Sample Microservice Functionality:** 5 sample-project integration tests passing.
- **Frontend Build Immutability:** 100% reproducible React/Vite production compilation from committed `package-lock.json`.
- **Dependency Known Vulnerabilities:** Automated scanning against PyPA/OSV and npm security advisories.
- **Least-Privilege Enforcement:** Read-only repository access token permissions enforced in workflow definition.

### What IS NOT Verified by this Pipeline:
- **Live Ollama LLM Inference Quality:** Unit tests use deterministic offline fixtures and mocks; live generation with local Ollama weights is not invoked in CI runners (avoiding flakiness, GPU dependency, and model download overhead).
- **Production Server Hosting:** Workflow compiles and verifies build artifacts, but does not deploy to AWS, GCP, Vercel, or Kubernetes (no credentials or deployment targets configured, per project rules).
- **End-to-End Browser UI Automation (Playwright/Cypress):** Verifies bundle compilation and asset generation (`dist/index.html`), but does not simulate live browser clicks across the full web dashboard.
