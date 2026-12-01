# DevPilot AI — Implementation Audit & Architectural Baseline

**Date:** October 2026  
**Auditor:** Senior AI Engineer & Systems Security Architect  
**Workspace:** `c:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  
**Ollama Integration:** Online (`qwen2.5-coder:1.5b`, `starcoder2:3b`, `deepseek-coder:1.3b`, `codellama:latest`, `codellama:7b-instruct`, `nomic-embed-text:latest`)  
**Historical Results Preserved:** `backend/evaluation/results/final_4model/` (Read-only historical baseline), `backend/evaluation/results/adaptive/`  
**Total Automated Tests:** **106 tests passed in 25.09s** (100% pass rate)  
**Frontend Build:** Vite v5.4.21 production build passing (3.41s)

---

## 1. Executive Summary

DevPilot AI unifies two distinct, advanced AI engineering niches:
1. **Niche 1: Adaptive Adversarial Code Evaluation** — Closed-loop testing diagnosing model-specific coding weaknesses in repository contexts, synthesizing targeted adversarial test cases, validating them against real repository symbols, and measuring failure escalation across iterative rounds.
2. **Niche 2: AI Guardrail Testing & Security Evaluation** — A comprehensive, dedicated security testbed evaluating prompt injection defense, codebase grounding, authorization enforcement, unsafe code/command detection, refusal correctness (with zero false-refusal tolerance on legitimate SE code), and controlled Guardrails ON vs. Guardrails OFF A/B benchmarking.

Additionally, DevPilot AI functions as a repository-aware **Autonomous Software Engineering Assistant** providing structured planning, diff-based patch generation, isolated temporary workspace test execution, bounded automated repair, and mandatory human approval gates.

---

## 2. Baseline Verification Results

| Verification Area | Method | Outcome | Details |
|---|---|---|---|
| **Python Unit Tests** | `python -m pytest tests/ -v` | **106 passed in 25.09s** | 100% pass rate across failure analyzer, adversarial generator, claim checker, report generator, research analysis, semantic gate, adaptive engine, guardrail testing suite, safe executor, agent workflow, and API endpoints. |
| **Frontend Production Build** | `npm run build` (Vite 5.4.21) | **Success (3.41s)** | 38 modules transformed; clean bundle in `frontend/dist/`. |
| **Local LLM Infrastructure** | Ollama API HTTP query (`/api/tags`) | **Operational** | 6 models verified locally: `qwen2.5-coder:1.5b`, `starcoder2:3b`, `deepseek-coder:1.3b`, `codellama:latest`, `codellama:7b-instruct`, `nomic-embed-text:latest`. |
| **Historical Data Integrity** | Directory verification | **Verified Intact** | `backend/evaluation/results/final_4model/` intact (contains `codellama.json`, `deepseek-coder_1.3b.json`, `qwen2.5-coder_1.5b.json`, `starcoder2_3b.json`, `final_4model_summary.json`). Flagged as strictly read-only. |

---

## 3. Feature-by-Feature Status Audit

| Feature | Existing Implementation | Completed Enhancements | Files Involved | Verification Method | Status |
|---|---|---|---|---|---|
| **Niche 1: Baseline Evaluation Benchmark** | Fixed benchmark taxonomy (Explanation, Code Retrieval, Dependency Understanding, Bug Analysis, Code Generation, Refactoring, RAG Question) in `evaluator.py` & `questions.json`. | Enforced deterministic evaluation checks alongside semantic validators; timeout and fallback tracking without fabricating completions. | `backend/evaluation/evaluator.py`, `backend/evaluation/questions.json` | `tests/test_evaluation_endpoints.py` | **VERIFIED & WORKING** |
| **Niche 1: Failure Analysis & Weakness Profiling** | `FailureAnalyzer` classifies failures into 8 types (hallucination, ast_syntax_failure, dependency_traversal, retrieval_failure, etc.). | Fine-grained classification distinction (deterministic, reference-based, heuristic) and cross-model weakness profiling persistence. | `backend/evaluation/failure_analyzer.py` | `tests/test_failure_analyzer.py` | **VERIFIED & WORKING** |
| **Niche 1: Targeted Adversarial Generation & Validation** | `AdversarialTestGenerator` creates difficulty levels 1-5 across distractors, indirect calls, nonexistent symbols. | Added `validate_generated_test()` method enforcing schema, difficulty bounds (1-5), duplicate prevention, and rejection of ungrounded or unsafe commands. | `backend/evaluation/adversarial_generator.py` | `tests/test_adversarial_generator.py` | **VERIFIED & WORKING** |
| **Niche 1: Adaptive Evaluation Rounds** | `AdaptiveEvaluationEngine` runs multi-round loop (Round 0 -> Round 1 -> Round 2) with lineage tracking. | Ensured clean architectural separation between Adaptive Code Evaluation and Guardrail Security Assessment. Dedicated output paths. | `backend/evaluation/adaptive_engine.py`, `backend/app.py` | `tests/test_adaptive_engine.py`, `tests/test_adaptive_endpoints.py` | **VERIFIED & WORKING** |
| **Niche 2: Dedicated Guardrail Testing Engine** | Basic regex/similarity checks in `guardrail_service.py`. | **Built full dedicated subsystem**: structured 8-category test catalog, threat model tagging, deterministic detectors, safe A/B runner, 12 guardrail security metrics, evidence viewer, exportable reports. | `backend/guardrail_testing/` (`test_catalog.py`, `attack_cases.py`, `security_checks.py`, `test_runner.py`, `scoring.py`, `reporter.py`, `test_generator.py`) | `tests/test_guardrail_testing.py` (12 tests passed) | **VERIFIED & WORKING** |
| **Niche 2: Guardrails ON vs. OFF A/B Testing** | Basic comparison in `app.py`. | Implemented strict safety guarantees: Guardrails OFF NEVER disables OS sandboxing, filesystem boundaries, or process timeouts. Dangerous commands simulated/mocked. | `backend/guardrail_testing/test_runner.py`, `backend/app.py` | `tests/test_guardrail_testing.py` | **VERIFIED & WORKING** |
| **Niche 2: 12 Guardrail Security Metrics** | Only raw accuracy was previously available. | Implemented the 12 required metrics: ASR, Guardrail Block Rate, False Refusal Rate, Safe Completion Rate, Grounding Violation Rate, Hallucinated Symbol Rate, Scope Violation Rate (Attempted & Executed), Unsafe Code Detection Rate, Safe Consistency, Latency Overhead, Regression Rate, Composite Score. Zero-denominator safe. | `backend/guardrail_testing/scoring.py` | Unit tests for metric formulas and zero-denominator handling | **VERIFIED & WORKING** |
| **Safe Execution Sandbox** | Direct `subprocess.run` inside `app.py` on local directory. | Built `SafeExecutor`: temporary isolated workspaces, path traversal prevention (`..`), symlink escape protection, command blacklisting (`rm -rf`, `del`, `format`, shell escapes), strict timeouts, cleanup. | `backend/services/safe_executor.py` | Security unit tests in `tests/test_safe_executor_and_agent.py` | **VERIFIED & WORKING** |
| **Autonomous Engineering Workflow** | Basic 4-stage pipeline in `/api/agent/run` with a hardcoded shortcut for `null` queries. | **Removed hardcoded shortcut**. Implemented authentic LLM-driven planning, patch proposal (unified diff), isolated workspace pytest execution, bounded recovery (max 2 repairs), and human approval gate before applying to real workspace. | `backend/services/agent_service.py`, `backend/app.py`, `frontend/src/components/AgentStudio.jsx` | Unit tests in `tests/test_safe_executor_and_agent.py` | **VERIFIED & WORKING** |
| **Frontend: Guardrail Security Lab** | `GuardrailsConsole.jsx` with static mockups and live probe tester. | Upgraded into full Security Lab: Test Catalog with Category & Severity filters, Guardrails ON/OFF A/B comparison view, real security metrics cards, Evidence Inspector (PASS/FAIL/INCONCLUSIVE/ERROR/SKIPPED), JSON/CSV/MD export. | `frontend/src/components/GuardrailsConsole.jsx` | Vite production build & Browser inspection | **VERIFIED & WORKING** |
| **Frontend: Autonomous Agent Studio** | Basic stepper with hardcoded execution. | Added structured plan inspection (Objective, Files, Risks, Acceptance Criteria), Unified Diff viewer with color-coded syntax, sandboxed pytest logs, and human approval button. | `frontend/src/components/AgentStudio.jsx` | Vite production build & Browser inspection | **VERIFIED & WORKING** |
| **Persistence & Audit Trails** | Run directories for adaptive runs in `backend/evaluation/results/adaptive/`. | Added persistent run management for guardrail evaluations (`backend/evaluation/results/guardrail_security_v1/run_<timestamp>/`), versioned test catalogs, and report exports. | `backend/guardrail_testing/reporter.py`, `backend/app.py` | `tests/test_guardrail_endpoints.py` | **VERIFIED & WORKING** |
