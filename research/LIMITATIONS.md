# Limitations and Threats to Validity

**Project:** DevPilot AI  
**Scope:** Adaptive Adversarial Evaluation of Repository-Level Code LLMs  
**Status:** Academic Research Assessment

---

## 1. Internal Validity

1. **Failure Classifier Correctness:**  
   The Failure Analyzer relies on a deterministic rule-based taxonomy of 12 classes (e.g., checking AST validity, regex patterns for hallucinated imports, and semantic relevance gates). While deterministic and reproducible, rule-based heuristics may misclassify ambiguous responses where subtle code logic is broken without raising a syntax error.
2. **Adversarial Generator Heuristics:**  
   The Adversarial Test Generator uses AST templates to generate targeted tests. While all generated tests are verified against repository AST artifacts (guaranteeing that referenced files and symbols exist), the generator explores specific adversarial templates (e.g., distractor tokens, transitive import modifications) which may not capture all possible real-world coding errors.
3. **Deterministic Output Validation:**  
   The OutputValidator verifies grounding against retrieved chunks. In cases where a model writes valid code using standard library modules not explicitly present in the repository, the validator might trigger a context support failure if not tuned for standard library allowances.

---

## 2. External Validity

1. **Model Parameter Sizing:**  
   Our controlled experiment evaluated four open-source models ranging from 1.3B to 7B parameters (`deepseek-coder:1.3b`, `qwen2.5-coder:1.5b`, `starcoder2:3b`, `codellama:latest`). While these represent widely deployed local coding models, frontier commercial models (e.g., Claude 3.5 Sonnet, GPT-4o) or 34B+ parameter models may exhibit higher robustness thresholds before failing.
2. **Repository Diversity:**  
   Experiments were conducted on a single reference Python microservice repository (`test_projects/sample_project`). Although it contains authentic multi-service structures (JWT authentication, database models, route handlers, error handlers, and unit tests), it comprises ~1,500 lines of code across 12 files. Evaluating on multi-million line enterprise repositories may introduce additional retrieval scale challenges.
3. **Language Specialization:**  
   The current implementation specializes in Python AST parsing. Multi-language polyglot repositories (e.g., TypeScript, Rust, Go) were not evaluated in this phase.

---

## 3. Construct Validity

1. **Measurement of Repository-Level Reasoning:**  
   Does failure on an adversarial probe reflect a genuine weakness in repository reasoning, or merely prompt sensitivity? To mitigate this threat, every adversarial probe was grounded in concrete AST dependencies and interface contracts. A model that breaks an interface contract upon a function rename has failed a genuine software engineering requirement.
2. **Hallucination Definition:**  
   Hallucination in this benchmark is defined as asserting the existence of nonexistent repository files, symbols, or ungrounded external APIs. While strictly verifiable, this definition does not capture purely conceptual inaccuracies that do not mention specific code symbols.

---

## 4. Reproducibility

1. **Inference Non-Determinism:**  
   Although temperature was set to 0.2 to minimize variance, local Ollama execution on CPU/GPU can exhibit subtle floating-point variations across hardware architectures.
2. **Hardware Constraints:**  
   Evaluation was executed on a local Windows x86_64 machine. Absolute latencies will vary on dedicated server GPUs (e.g., NVIDIA A100 or H100), though relative latency ratios and overhead percentages remain robust.
3. **Model Versioning:**  
   Model weights are pinned to specific quantization tags (`qwen2.5-coder:1.5b-instruct-q4_K_M`, `deepseek-coder:1.3b-instruct-q4_K_M`, `starcoder2:3b-instruct-q4_K_M`, `codellama:7b-instruct-q4_0`). Upstream modifications to Ollama model manifests could alter baseline results if unpinned versions are pulled.

---

## 5. Adaptive Exploration Bias

A known theoretical limitation of adaptive testing algorithms is **confirmation bias in vulnerability exploration**:
- When the Failure Analyzer identifies a specific weakness (e.g., `refactoring_failure`), the Adaptive Engine preferentially allocates subsequent test budgets to probe that specific weakness.
- Consequently, the system will uncover more variations of that known weakness, while potentially leaving unexplored other latent weaknesses for which no initial trigger occurred in Round 0.
- We mitigated this bias by maintaining diverse category coverage across Round 1 and enforcing budget caps per weakness (`MAX_TESTS_PER_WEAKNESS = 3`). Nevertheless, adaptive discovery rates must be interpreted as *targeted deep-dives* rather than uniform random sampling of the vulnerability space.
