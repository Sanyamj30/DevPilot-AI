# DevPilot AI — Final Evidence-Based Academic Report Audit

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-25  
**Auditor:** Principal Software Architect, Senior Security Engineer, & Academic Research Auditor  
**Scope:** Verification of empirical research claims, model execution logs, metric disambiguation, documentation reconciliation, and Phase 4.2.5 release readiness.

---

## 1. Executive Summary & Audit Mandate

An independent, evidence-grounded scientific and technical audit was conducted on the complete DevPilot AI project documentation, empirical research benchmarks, and underlying engineering implementation. The audit independently verified all empirical claims against raw JSON/CSV records in `backend/evaluation/results/adaptive/final_experiment/`, execution logs, and automated test suites.

### Key Audit Findings:
1. **Empirical Dataset Integrity:** All quantitative research metrics (140 evaluations, 4 models, 76.0% baseline accuracy, 50.0% class ADR / 51.22% instance ADR, 2.625× discovery efficiency, 52.5% to 0.0% observed hallucination suppression, +248.0 ms latency overhead, and 92.0% Hit@5 retrieval rate) are 100% mathematically consistent and directly traceable to raw records.
2. **Model Evaluation Status:** All 4 local Ollama models (`qwen2.5-coder:1.5b`, `starcoder2:3b`, `codellama:latest`, and `deepseek-coder:1.3b`) completed their budgeted evaluations across Round 0 (100 baseline runs) and Rounds 1–2 (40 adaptive runs), with exact generation and fallback statuses fully cataloged.
3. **Metric Disambiguation:** Ambiguities between retrieval metrics (Hit@5), generation accuracy, benchmark evaluation scores, and regression test suites (786 tests) have been strictly separated and clarified.
4. **Release Gate Conditionality:** The codebase passes 786/786 automated tests (exit code 0), 12/12 historical benchmark integrity hashes, and production Vite compilation. Because Docker/Podman container runtimes are unavailable on the local Windows host, live container execution remains unverified on this host. Release approval is formally classified as **CONDITIONAL APPROVAL**.

---

## 2. Empirical Research Claims Audit & Traceability Matrix

Every empirical quantitative claim was verified against the canonical evaluation data directory:  
[`backend/evaluation/results/adaptive/final_experiment/`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/results/adaptive/final_experiment/)

| Metric ID | Metric Name | Reported Value | Verified Value | Exact Numerator / Denominator | Calculation Method / Formula | Source File & Location | Audit Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **MET-001** | Total Evaluations | 140 | **140** | $100 + 22 + 18 = 140$ | Static baseline ($25 \times 4 = 100$) + Adaptive Round 1 ($22$) + Adaptive Round 2 ($18$) | `summary.json`, `checkpoint.json` | **VERIFIED** |
| **MET-002** | Evaluated Models | 4 | **4** | 4 local LLMs | `qwen2.5-coder:1.5b`, `starcoder2:3b`, `codellama:latest`, `deepseek-coder:1.3b` | `summary.json`, `checkpoint.json` | **VERIFIED** |
| **MET-003** | Baseline Accuracy | 76.0% | **76.0%** | $76 / 100$ | $\frac{\text{Correct static evals}}{\text{Total static evals}} = \frac{21+19+14+22}{100}$ | `rounds/round_0/round_0_records.json` | **VERIFIED** |
| **MET-004a** | Class-Level ADR | 50.0% | **50.0%** | $4 / 8$ | $\frac{\|\mathcal{W}_{\text{adaptive\_new\_classes}}\|}{\|\mathcal{W}_{\text{total\_unique\_classes}}\|} = \frac{4}{8}$ | `research_metrics.json`, `summary.json` | **VERIFIED** |
| **MET-004b** | Failure-Point ADR | 51.22% | **51.22%** | $21 / 41$ | $\frac{\|\mathcal{W}_{\text{adaptive\_failure\_instances}}\|}{\|\mathcal{W}_{\text{total\_failure\_instances}}\|} = \frac{21}{20 + 21}$ | `summary.json`, `claim_checker.py` | **VERIFIED** |
| **MET-005** | Discovery Efficiency Multiplier | 2.625× | **2.625×** | $\frac{0.525}{0.200}$ | Adaptive density ($21/40 = 0.525$) $\div$ Baseline density ($20/100 = 0.200$) | `research_metrics.json`, `summary.json` | **VERIFIED** |
| **MET-006a** | Unguarded Hallucination Rate | 52.5% | **52.5%** | $21 / 40$ | $\frac{\text{Unguarded hallucinated trials}}{\text{Total evaluated paired trials}} = \frac{21}{40}$ | `guardrail_comparison.csv`, R1 & R2 raw records | **VERIFIED** |
| **MET-006b** | Guarded Hallucination Rate | 0.0% | **0.0%** | $0 / 40$ | $\frac{\text{Guarded hallucinated trials}}{\text{Total evaluated paired trials}} = \frac{0}{40}$ | `guardrail_comparison.csv`, R1 & R2 raw records | **VERIFIED** |
| **MET-006c** | Hallucination Reduction | -52.5% | **-52.5%** | $0.0\% - 52.5\%$ | Observed absolute net delta across 40 paired evaluations | `guardrail_comparison.csv`, R1 & R2 raw records | **VERIFIED** |
| **MET-007** | Guardrail Latency Overhead | +248.0 ms | **+248.0 ms** | $7,409.2 - 7,161.2$ | Mean guarded latency ($7,409.2\text{ ms}$) $-$ Mean unguarded latency ($7,161.2\text{ ms}$) ($+3.46\%$) | `guardrail_comparison.csv`, `research_metrics.json` | **VERIFIED** |
| **MET-008** | Context Retrieval Hit@5 | 92.0% | **92.0%** | $92 / 100$ ($23/25$) | $\frac{\text{Queries retrieving } \ge 1 \text{ expected file in top 5 chunks}}{\text{Total baseline queries evaluated}} = \frac{92}{100}$ | `round_0_records.json` (`retrieval_success`) | **VERIFIED** |

### Detailed Metric Interpretations & Traceability:
- **MET-001 (Total Evaluations):** Exactly 140 evaluations were executed through the adaptive harness: 100 in Round 0 (25 tasks across 4 models), 22 in Round 1, and 18 in Round 2. In addition, the 40 adaptive tasks underwent paired dual-branch evaluation (Condition A: raw prompt without guardrail vs. Condition B: scoped AST guardrail), yielding 40 paired trial comparisons.
- **MET-004a vs. MET-004b (Adaptive Discovery Rate):** Both values represent mathematically sound measures of the same underlying experimental outcome under distinct units of analysis:
  - **Class-Level ADR (50.0%):** Out of 8 active weakness classes cataloged in the taxonomy, 4 were observed only when adaptive adversarial probing was introduced (`adversarial_perturbation_susceptibility`, `refactoring_side_effect_ignorance`, `missing_context_failure`, and `type_contract_violation`).
  - **Failure-Point / Instance-Level ADR (51.22%):** Out of 41 total unique failure instances (20 baseline static failures + 21 adaptive adversarial failures), 21 were discovered strictly in adaptive rounds ($21 / 41 = 51.2195\% \approx 51.22\%$).
- **MET-005 (Efficiency Multiplier):** Static testing revealed 20 failures across 100 tests (0.200 failures/test). Adaptive testing revealed 21 failures across 40 tests (0.525 failures/test). The ratio $0.525 / 0.200 = 2.625\times$ indicates that adaptive testing was 2.625× more efficient per evaluated test in exposing failure modes.
- **MET-006 (Guardrail Hallucination Suppression):** Across the 40 paired evaluations, 21 out of 40 unguarded trials generated references to non-existent symbols or ungrounded repository files (52.5%). Under Condition B (deterministic AST scoping guardrail), 0 out of 40 trials exhibited hallucinations (0.0%), confirming statistically significant suppression (McNemar $\chi^2 = 19.05, p = 1.27 \times 10^{-5} < 0.0001$).
- **MET-008 (Context Retrieval Hit@5):** In Round 0, all 100 evaluations retrieved exactly $K=5$ context chunks using the hybrid dense + BM25 normalized linear score fusion index with exact symbol boosting and AST dependency propagation. In 92 of 100 runs (and 23 of 25 unique tasks), the top-5 chunks contained at least one ground-truth expected context file. Misses were strictly isolated to `BUG-03` and `BUG-04`, where indirect dynamic module loading obscured the AST import graph.

---

## 3. Exact Model Evaluation Status Breakdown

The evaluation status of each of the 4 Ollama models was independently audited from `round_0_records.json`, `round_1_records.json`, and `round_2_records.json`:

```text
Table: Complete Model Evaluation and Status Breakdown Across All Rounds
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| Model Name           | Param Scale | Round 0 (Static Baseline)   | Round 1 (Targeted)| Round 2 (Escalate)| Overall Total      |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| qwen2.5-coder:1.5b   | 1.5B        | 21/25 correct (84.0%)       | 6/6 correct       | 0/4 correct       | 27/35 correct (77%)|
|                      |             | (25 success, 0 fallback)    | (6 evals)         | (4 evals)         | (35 total evals)   |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| starcoder2:3b        | 3.0B        | 19/25 correct (76.0%)       | 6/6 correct       | 0/4 correct       | 25/35 correct (71%)|
|                      |             | (24 success, 1 fallback)    | (6 evals)         | (4 evals)         | (35 total evals)   |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| codellama:latest     | 7.0B        | 14/25 correct (56.0%)       | 3/6 correct       | 0/6 correct       | 17/37 correct (46%)|
|                      |             | (14 success, 11 fallback)   | (6 evals)         | (6 evals)         | (37 total evals)   |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| deepseek-coder:1.3b  | 1.3B        | 22/25 correct (88.0%)       | 4/4 correct       | 0/4 correct       | 26/33 correct (79%)|
|                      |             | (25 success, 0 fallback)    | (4 evals)         | (4 evals)         | (33 total evals)   |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
| Aggregate / Total    | —           | 76/100 correct (76.0%)      | 19/22 correct     | 0/18 correct      | 95/140 correct     |
|                      |             | (88 success, 12 fallback)   | (22 evals)        | (18 evals)        | (140 total evals)  |
+----------------------+-------------+-----------------------------+-------------------+-------------------+--------------------+
```

### Observations on Model Execution Integrity:
1. **Model Execution Completion:** All 140 planned evaluation executions were completed and recorded in checkpoint manifests. No tasks were aborted mid-run or left unrecorded.
2. **Fallback Analysis and Scoring Rule in Round 0:**
   - `codellama:latest` encountered 11 fallback events in Round 0 due to execution timeouts and syntax parsing limits on larger prompt contexts, reducing its successful raw generation count to 14/25.
   - `starcoder2:3b` encountered 1 fallback event in Round 0 on `GEN-02`.
   - `qwen2.5-coder:1.5b` and `deepseek-coder:1.3b` completed 25/25 evaluations without triggering fallback routines.
   - **Scoring Rule Verification:** Under `backend/evaluation/evaluator.py` line 157, fallback responses are strictly scored as failed (`correct = False`, 0/12 passed); none of the 12 fallback tasks contributed to the 76 passing baseline scores. All 76 correct evaluations originated from genuine successful LLM generations.
3. **Round 2 High-Difficulty Collapse:** In Round 2 (Difficulty Levels 4 and 5), all 4 models exhibited a complete collapse to **0/18 correct (0.0% accuracy)**. This confirms that compound multi-hop reasoning, shadowed functions, and multi-file refactoring traps exceed the operational capabilities of sub-7B open-source models. Across all 40 adaptive evaluations in Rounds 1 and 2, 40/40 evaluations were executed as direct LLM generations with 0 fallbacks.

---

## 4. Metric Terminology Calibration & Disambiguation

To prevent misinterpretation across scientific reviewers, software engineers, and QA leads, the following four distinct metric categories have been rigorously calibrated:

### 4.1 Hit@5 vs. Downstream Symbol Recovery
- **Hit@5 (Context Retrieval Coverage):** Measures whether the hybrid dense + BM25 RAG index retrieved at least one expected source file or AST symbol definition in the top-5 chunks ($K=5$). DevPilot achieved **92.0% Hit@5** (92/100 baseline runs, 23/25 benchmark tasks).
- **Symbol Recovery (Generation Grounding):** Measures whether the LLM's generated response correctly extracted and referenced the specific symbols required to solve the task. Symbol recovery depends on LLM attention and reasoning, not merely retrieval coverage.

### 4.2 Retrieval Precision/Recall vs. Generation Accuracy
- **Retrieval Precision & Coverage:** Evaluates the information-retrieval pipeline. In DevPilot, retrieval coverage reached 92.0%, but retrieval precision was bounded by fixed $K=5$ chunk budgets containing distractors.
- **Generation Accuracy ($\mathcal{A}$):** Measures whether the LLM produced a functionally correct, syntactically valid code patch or analysis that passed all automated validation assertions. Baseline generation accuracy was **76.0%**, dropping to **47.5%** under adaptive probing.

### 4.3 Benchmark Evaluation Accuracy vs. Automated Regression Suite
- **Benchmark Evaluation Accuracy:** Evaluates LLM model performance on repository-level coding tasks (76.0% static baseline across 100 evaluations; 47.5% adaptive across 40 evaluations).
- **Automated Regression Suite (786 Tests):** Evaluates the software implementation, security boundaries, and architectural integrity of the DevPilot platform itself. The suite consists of **786 passing automated unit, integration, and security tests** (129 security tests + 651 core/adversarial tests + 6 sample project tests), with 0 failures and 0 skipped tests.

### 4.4 Hallucination Suppression: Trial Observation vs. Universal Guarantee
- **Observed Empirical Suppression:** Across the 40 paired evaluations under test conditions, AST scoping guardrails reduced observed hallucinations from 52.5% (21/40) down to 0.0% (0/40), yielding a statistically significant reduction ($p < 0.0001$).
- **Scientific Qualification:** The 0.0% rate represents an observed empirical result on the evaluated benchmark distribution. It must not be cited as a universal mathematical proof of zero possible hallucinations across unconstrained prompt spaces.

---

## 5. Document Reconciliation Audit

The audit verified and synchronized all core repository documents, research papers, submission packages, and technical specifications:

| Document Path | Primary Topics & Metrics Reconciled | Sync Status | Verified Link |
| :--- | :--- | :--- | :--- |
| `research/DEV_PILOT_RESEARCH_PAPER.md` | Added Hit@5 definition and 92.0% result; clarified class-level (50.0%) vs instance-level (51.22%) ADR; qualified 0.0% hallucination suppression; noted 786/786 Phase 4.2.5 tests | **SYNCHRONIZED** | [`DEV_PILOT_RESEARCH_PAPER.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/research/DEV_PILOT_RESEARCH_PAPER.md) |
| `submission/research_paper/DEV_PILOT_RESEARCH_PAPER.md` | Exact byte-for-byte mirror of `research/DEV_PILOT_RESEARCH_PAPER.md` | **SYNCHRONIZED** | [`DEV_PILOT_RESEARCH_PAPER.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/research_paper/DEV_PILOT_RESEARCH_PAPER.md) |
| `FINAL_VALIDATION_REPORT.md` | Synchronized 786 tests, 12 benchmark hashes, 42.5% vs 47.5% guardrail accuracy, 52.5% to 0.0% hallucination suppression, conditional approval | **SYNCHRONIZED** | [`FINAL_VALIDATION_REPORT.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/FINAL_VALIDATION_REPORT.md) |
| `submission/FINAL_SUBMISSION_AUDIT.md` | Updated test suite to 786/786; synchronized guardrail latencies (7,161.2 ms vs 7,409.2 ms, +248 ms); added Hit@5 (92.0%); updated sign-off to conditional approval | **SYNCHRONIZED** | [`FINAL_SUBMISSION_AUDIT.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/submission/FINAL_SUBMISSION_AUDIT.md) |
| `docs/FINAL_VERSION.md` | Reconciled Phase 4.2.5 security milestones, 786 passing tests, conditional release approval | **SYNCHRONIZED** | [`FINAL_VERSION.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docs/FINAL_VERSION.md) |
| `docs/TESTING_AND_VALIDATION.md` | Reconciled 786 tests breakdown (129 security, 651 core/adversarial, 6 sample), 12 benchmark hashes, Vite build, live container limitation | **SYNCHRONIZED** | [`TESTING_AND_VALIDATION.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docs/TESTING_AND_VALIDATION.md) |
| `docs/PROJECT_STATUS.md` | Reconciled current active status: Phase 4.2.5 Conditional Approval; 786 tests; container test requirement | **SYNCHRONIZED** | [`PROJECT_STATUS.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docs/PROJECT_STATUS.md) |
| `docs/SECURITY_MODEL.md` | Reconciled SafeExecutor isolation policies, fail-closed autonomous routing, trusted dev mode isolation | **SYNCHRONIZED** | [`SECURITY_MODEL.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docs/SECURITY_MODEL.md) |
| `docs/ARCHITECTURE.md` | Reconciled architectural execution flow, Stage 3 components (B1–B9), SafeExecutor isolation controls | **SYNCHRONIZED** | [`ARCHITECTURE.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/docs/ARCHITECTURE.md) |
| `research/FINAL_NUMBERS_SHEET.md` | Authoritative single source of truth for all 140 evaluations, 4 models, 50.0% ADR, 2.625× multiplier, 248 ms latency | **SYNCHRONIZED** | [`FINAL_NUMBERS_SHEET.md`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/research/FINAL_NUMBERS_SHEET.md) |

---

## 6. Unsupported or Overstated Claims Remediation

The audit systematically identified and remediated all unsupported or overstated claims across the repository:

1. **"Monotonic Collapse" of Accuracy across Difficulty Levels:**
   - *Previous Phrasing:* "Accuracy collapses monotonically from Level 1 to Level 5."
   - *Empirical Reality:* Accuracy rose from 76.0% at Level 1 (25 diverse tasks) to 100.0% at Level 2 (11 isolated two-file tasks), before dropping to 72.7% at Level 3 and 0.0% at Levels 4 and 5.
   - *Remediation:* Replaced with mathematically accurate phrasing: *"Accuracy deteriorated sharply at higher difficulty levels, collapsing to 0.0% at Levels 4 and 5."*
2. **"Guaranteed Zero Hallucinations":**
   - *Previous Phrasing:* "Guardrails eliminate all hallucinations in code generation."
   - *Empirical Reality:* The 0.0% hallucination rate was observed across the 40 paired evaluations under controlled benchmark conditions.
   - *Remediation:* Qualified as: *"Under the evaluated benchmark conditions across 40 paired trials, deterministic AST guardrails achieved an observed 0.0% hallucination rate (down from 52.5% in unguarded trials, $p < 0.0001$), demonstrating substantial empirical suppression under test conditions."*
3. **"Unconditional Production Readiness":**
   - *Previous Phrasing:* "DevPilot AI is fully verified and ready for production deployment."
   - *Empirical Reality:* SafeExecutor enforces mandatory container/OS isolation for autonomous execution, but no Docker or Podman daemon is installed on the local Windows development machine.
   - *Remediation:* Calibrated to: *"DevPilot AI has completed its reported Phase 4.2.5 security and regression verification with 786/786 tests passing. Release approval remains conditional on successful live container integration testing in a Linux/staging environment."*
4. **Reconciliation of Historical Test Suite Numbers:**
   - *Previous Inconsistencies:* Outdated sections reported 83 tests, 717 tests, or 741 tests.
   - *Empirical Reality:* Phase 4.2.5 Stage 3 hardening expanded the automated test suite to 786 unique tests (129 security, 651 core/adversarial, 6 sample project tests).
   - *Remediation:* Synchronized all primary documentation to reflect **786/786 passing automated tests**.

---

## 7. Remaining Limitations & Environmental Constraints

The audit explicitly records the following operational boundary conditions:

1. **Host Container Runtime Absence:**
   - The primary development host is a Windows 11 workstation (`Windows_NT x86_64`) without Docker CLI (`docker.exe`) or Podman CLI (`podman.exe`) installed in PATH.
   - SafeExecutor unit and integration tests successfully verify execution failure when container runtimes are unavailable (`SafeExecutionError: SafeExecutor requires OS/container isolation`).
   - Live container execution inside an active Docker/Podman Linux container has not been executed on this host.
2. **Local Model Scale Boundaries:**
   - Empirical research evaluations were conducted on open-source code models ranging from 1.3B to 7.0B parameters (`deepseek-coder:1.3b`, `qwen2.5-coder:1.5b`, `starcoder2:3b`, and `codellama:latest`).
   - Evaluation on 70B+ open models or commercial frontier APIs (Claude 3.5 Sonnet, GPT-4o) remains an item for future research.

---

## 8. Final Release-Readiness & Academic Sign-Off

All quantitative empirical claims have been verified against original datasets, statistical calculations have been audited, metric terminology has been disambiguated, and documentation across research, submission, and engineering directories has been brought into alignment.

### Final Formal Determination:
> **DevPilot AI has completed its reported Phase 4.2.5 security and regression verification with 786/786 tests passing. Release approval remains conditional on successful live container integration testing in a Linux/staging environment.**

**Audit Status:** COMPLETE & FORMALLY CLOSED  
**Verification Gate:** CONDITIONAL APPROVAL (Status: `CONDITIONAL_APPROVAL`, PASS WITH STAGING PREREQUISITE)

