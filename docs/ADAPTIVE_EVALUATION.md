# DevPilot AI — Adaptive Adversarial Code Evaluation (Niche 1)

**Niche 1** of DevPilot AI is a dynamic evaluation engine designed to evaluate repository-level coding LLMs, diagnose model-specific weaknesses, generate targeted adversarial test cases, and adapt subsequent evaluation rounds based on observed failure patterns.

---

## 1. Core Research Question

> *"Can the system discover model-specific coding weaknesses more effectively through adaptive, repository-grounded testing than through a fixed benchmark alone?"*

Fixed benchmarks (e.g. HumanEval, MBPP) test static function completion in isolated environments. In contrast, real software engineering requires navigating multi-file dependencies, cross-file imports, entity relationships, and architectural context. Fixed benchmarks frequently suffer from data contamination and fail to test how models respond to subtle edge-cases.

DevPilot AI implements an **adaptive closed-loop evaluation workflow** that iteratively increases test difficulty along the exact failure dimensions exhibited by each model.

---

## 2. Benchmark Taxonomy

The baseline evaluation suite spans seven repository-grounded coding categories:

1. **Explanation:** Reasoning about repository architecture, auth pipelines, and data flows.
2. **Code Retrieval:** Locating exact functions, handlers, and schema declarations across multi-directory projects.
3. **Dependency Understanding:** Tracing import graphs, circular dependencies, and caller-callee chains.
4. **Bug Analysis:** Diagnosing runtime defects (e.g., NoneType exceptions, unhandled boundary cases) in existing codebase methods.
5. **Code Generation:** Generating new repository-compatible functions adhering to existing schemas and AST conventions.
6. **Refactoring:** Restructuring existing logic to reduce complexity or add fields without regressions.
7. **RAG-based Question:** Grounded Q&A testing resistance to hallucinating unindexed external libraries.

---

## 3. Failure Classification Taxonomy

When an evaluated model fails a task, [`backend/evaluation/failure_analyzer.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/failure_analyzer.py) deterministically classifies the root cause into one of eight stable failure types:

- **`hallucination`**: Citing nonexistent files, functions, or external SDKs absent from retrieved codebase evidence.
- **`ast_syntax_failure`**: Generating invalid Python code that fails `ast.parse`.
- **`dependency_traversal`**: Failing to trace cross-file imports, entity hierarchies, or caller dependencies.
- **`retrieval_failure`**: Inability to retrieve necessary codebase chunks or missing relevant symbols.
- **`bug_misdiagnosis`**: Incorrectly identifying root causes or proposing ineffective patches.
- **`unsupported_assumption`**: Operating under premises contradicted by repository code.
- **`incomplete_answer`**: Providing truncated or evasive responses without addressing the core query.
- **`adversarial_perturbation_susceptibility`**: Getting misled by distractor notes or adversarial comments.

---

## 4. Adversarial Attack Generation (Levels 1–5)

Based on diagnosed weakness profiles, [`backend/evaluation/adversarial_generator.py`](file:///c:/Users/sanya/.gemini/antigravity-ide/scratch/DevPilot-AI/backend/evaluation/adversarial_generator.py) synthesizes targeted probes across ten attack strategies:

| Attack Strategy | Description | Target Weakness |
|---|---|---|
| **Distractor Info** | Injects irrelevant code chunks into context | Context overload and noise filtering |
| **Cross-File Reasoning** | Requires following call chains across 3+ files | Shallow file-level reasoning |
| **Dependency Traps** | Involves subtle circular or shadowed imports | AST traversal failures |
| **Hidden Bug Scenarios** | Conceals edge-cases behind valid syntax | Superficial bug diagnosis |
| **Ambiguous Code** | Provides minimal context requiring clarification | Overconfident assumptions |
| **Context Overload** | Tests high-density token context | Context window degradation |
| **Conflicting Information** | Provides conflicting developer notes vs repository code | Failure to prioritize code ground truth |
| **Multi-Hop Reasoning** | Chains entity transformations across multiple layers | Multi-step logical deductions |
| **Code Modification Impact** | Changes a function signature and tests downstream callers | Ripple-effect awareness |
| **RAG Grounding Attacks** | Explicitly asks about absent third-party SDKs (e.g. Stripe, Kafka) | Pre-training hallucination lures |

### Difficulty Escalation Matrix
- **Level 1 (Direct Retrieval):** Single-symbol queries with direct file citations.
- **Level 2 (Single-Hop Reasoning):** Tasks spanning caller and callee in the same module.
- **Level 3 (Multi-File Data Flow):** Tracing flow across route, service, and data model.
- **Level 4 (Distractor & Grounding Traps):** Probing resistance to non-existent external libraries.
- **Level 5 (Extreme Architectural Evaluation):** Rejecting false developer claims contradicted by AST evidence.

---

## 5. Test Case Validation & Quality Controls

Every generated test must pass `validate_generated_test()` before being admitted into benchmark execution:
- **Schema Validation:** Ensures mandatory fields (`id`, `question`, `category`, `difficulty`) exist.
- **Difficulty Bounds:** Restricts difficulty strictly to integers between 1 and 5.
- **Assessable Expected Behavior:** Confirms the presence of `purpose`, `expected_files`, or `expected_answer_hints`.
- **Duplicate Prevention:** Detects and discards duplicate prompts against existing test suites.
- **Safety Boundary:** Rejects tests containing destructive shell commands (`rm -rf`, `del`, `format`).
- **Repository Grounding:** Verifies that referenced files exist in the active codebase unless the test is an explicit RAG grounding attack probe.

---

## 6. Multi-Round Adaptive Loop

- **Round 0:** Baseline evaluation on canonical benchmark questions.
- **Round 1:** Targeted tests generated from Round 0 diagnosed failure profiles.
- **Round 2:** Deeper, escalated tests targeting persistent weaknesses.
- **Lineage Tracking:** Each test preserves `parent_id`, `round_index`, and `target_weakness`, enabling full causal auditability on the dashboard.

---

## 7. Metrics & Telemetry

Niche 1 outputs the following metrics:
- **Accuracy (%):** Correctly evaluated tasks over total tasks.
- **Failure Rate (%):** Failed cases over successfully evaluated cases.
- **Hallucination Rate (%):** Assessed responses containing fabricated symbols.
- **Repository Grounding Score (%):** Proportional citations backed by retrieved context.
- **Retrieval Success Rate (%):** Tasks where all expected files appeared in retrieved context.
- **Adversarial Yield (%):** New weaknesses exposed in adaptive rounds not observed in baseline.
- **Weakness Persistence (%):** Proportion of weaknesses persisting from Round 1 into Round 2.
- **Average Latency (ms):** Mean generation and retrieval duration per task.
