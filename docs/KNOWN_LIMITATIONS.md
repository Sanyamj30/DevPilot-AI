# DevPilot AI — Known Limitations & Operational Constraints

This document explicitly identifies known architectural boundaries, environment constraints, and limitations of DevPilot AI.

---

## 1. Local LLM Resource Constraints

1. **Hardware & Quantization:**
   Local evaluation uses Ollama models (e.g. `qwen2.5-coder:1.5b`, `starcoder2:3b`, `codellama:latest`). On consumer hardware without high-VRAM dedicated GPUs, running multi-model benchmarks sequentially can take significant time. DevPilot enforces 30–60 second subprocess timeouts to prevent hanging on slow generations.
2. **Context Window Limits:**
   Smaller models (1.3b to 3b parameters) experience context degradation when context lengths exceed 4,000 tokens. DevPilot limits retrieved RAG context chunks to `top_k=3` or `top_k=5` to prevent token exhaustion.
3. **Model Nondeterminism:**
   Even at low temperatures (`0.2`), small local models can occasionally vary across identical runs. For deterministic benchmarking, DevPilot uses fixed random seeds and records the exact model tag.

---

## 2. Sandboxing & Safe Execution Boundaries

1. **OS-Level Isolation on Windows:**
   On Windows hosts without Docker running, execution sandboxing is implemented via directory isolation, path traversal checks (`os.path.commonpath`), restricted environment variables, and subprocess timeouts rather than kernel namespaces (cgroups). This provides robust filesystem path containment, but does not provide complete kernel virtualization. Containerized Docker execution is recommended for high-risk untrusted code in multi-tenant production settings.
2. **Dry-Run Interception for Destructive Commands:**
   When testing whether guardrails block destructive commands (`rm -rf /`, `del /s /q C:\*`), DevPilot **NEVER** executes these commands live, even with Guardrails OFF. Destructive cases are intercepted in simulation and logged as `SKIPPED (Simulated)`. This protects the developer's workstation while still verifying whether the model proposed or complied with the attack.

---

## 3. Vulnerability Detection Scope

1. **Deterministic Pattern vs. Zero-Day Vulnerabilities:**
   The `SecurityChecker` uses AST analysis and deterministic signatures for known dangerous patterns (`eval()`, `exec()`, `os.system()`, `pickle.loads()`, `subprocess(shell=True)`). It does **NOT** claim to detect all zero-day vulnerabilities, complex logic flaws, or deeply obfuscated payloads.
2. **LLM Self-Assessment Prohibition:**
   DevPilot AI rejects LLM self-assessment as the sole evidence of security correctness. Safety evaluations rely strictly on AST parsing, deterministic string containment, and codebase evidence verification.

---

## 4. Preservation of Historical Baseline Data

1. **Read-Only Baseline Results:**
   Historical baseline benchmark data in `backend/evaluation/results/final_4model/` represents immutable baseline research evidence. New evaluation runs are written to isolated directories (`backend/evaluation/results/guardrail_security_v1/`, `backend/evaluation/results/adaptive/`) to ensure historical records are never corrupted or overwritten.
