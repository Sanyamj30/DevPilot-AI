# DevPilot AI — Final Research Summary

**Project:** DevPilot AI  
**Research Niche:** Adaptive Adversarial Evaluation of Repository-Level Code LLMs  
**Experiment ID:** `phase6_controlled_20261006_225714`  
**Date:** 2026-10-06  
**Final Status:** RESEARCH COMPLETE — HYPOTHESIS SUPPORTED

---

## 1. Central Research Question

> **Can an adaptive adversarial evaluation framework automatically discover and characterize weaknesses in repository-level code-focused LLMs more effectively than a fixed benchmark?**

---

## 2. Hypothesis

We hypothesized that:
1. Static benchmarks overestimate repository-level LLM robustness by evaluating isolated "happy-path" tasks.
2. A closed-loop adaptive evaluation system that translates observed model failures into AST-grounded adversarial probes will expose latent architectural failure modes that fixed suites cannot detect.
3. Increasing adversarial task difficulty across multi-hop dependency chains will reveal sharp performance degradation boundaries.
4. Scoped input guardrails can deterministically mitigate prompt-induced hallucinations with negligible latency overhead.

---

## 3. Experimental Design

Our evaluation pipeline executed a rigorous 3-round controlled study across 4 open-source code LLMs:

```text
Static Benchmark (Round 0, 25 tasks × 4 models = 100 evals)
      ↓
Failure Analysis (12-class deterministic taxonomy classification)
      ↓
Weakness Identification (Model-specific vs. general failure signatures)
      ↓
Targeted Adversarial Synthesis (Round 1, Difficulty 2-3 AST-grounded probes)
      ↓
Evaluation & Lineage Tracing (Paired Without vs. With Guardrails)
      ↓
Deep Escalation (Round 2, Difficulty 4-5 multi-hop dependency traps)
      ↓
Statistical Validation & Paper-Ready Synthesis (140 total evaluations)
```

---

## 4. Main Findings

1. **Weakness Exposure Beyond the Baseline:** While the static benchmark exposed 20 failure points, adaptive adversarial rounds uncovered **21 additional, previously hidden weakness patterns**, achieving an **Adaptive Discovery Rate of 51.22%**.
2. **Superior Discovery Efficiency:** Adaptive testing achieved a discovery efficiency of **0.525 weaknesses per test**, compared to **0.200 weaknesses per test** for the static benchmark—a **2.625× efficiency multiplier** per unit evaluation budget.
3. **Catastrophic Difficulty Sensitivity:** While models achieved **76.0% accuracy at Difficulty 1**, accuracy deteriorated sharply at higher adversarial difficulty levels, reaching **0.0% at Difficulty 4 and Difficulty 5**, uncovering sharp operational boundaries that fixed benchmarks fail to probe.
4. **Decisive Guardrail Protection:** Input guardrails reduced hallucinations from **52.5% down to 0.0%** (-52.5% reduction, $p < 0.0001$, McNemar test) while adding only +248 ms (+6.5%) average latency overhead.
5. **Model-Specific Heterogeneity:** Heterogeneous model architectures exhibited distinct failure modes (CodeLlama: syntax truncation; StarCoder2: token repetition; Qwen: context overload; DeepSeek: shadowed import confusion) alongside 4 shared cross-model failure patterns (`adversarial_susceptibility`, `refactoring_failure`, `instruction_following_failure`, `rag_grounding_failure`).

---

## 5. Strongest Evidence

- **Paired Guardrail Hallucination Reduction:** McNemar's test on 40 paired evaluations yielded $\chi^2 = 19.05$, $p < 0.0001$, with 21 prevented hallucinations and 0 induced hallucinations.
- **Fisher's Exact Test on Failure Inducement:** Comparing failure rates between static (24/100) and adaptive (21/40) rounds yielded Odds Ratio = 3.51, $p = 0.0011$, confirming that adaptive generation significantly elevates failure exposure.
- **Steep Difficulty Breakdown:** 100% of tested models collapsed to 0% accuracy under Difficulty Level 4–5 compound dependency traps.
- **Causal Lineage Verification:** Zero broken parent-child links across 40 recorded lineage edges.

---

## 6. Weakest Evidence / Tentative Findings

- **Mitigated Weakness Classification:** 5 weaknesses were classified as "mitigated" because models passed Difficulty 2 re-probes. Further testing at intermediate difficulties (e.g., Difficulty 2.5) is required to establish whether mitigation is permanent or fragile.
- **Statistical Power on Individual Models:** While aggregate metrics (N=140) provide strong statistical power, per-model adaptive sample sizes (N=10–12 per model) are modest and serve primarily as descriptive evidence.

---

## 7. Limitations

- Scope bounded to 4 local models (1.3B to 7B parameters) on a single Python microservice repository.
- Evaluator uses deterministic rule-based checks rather than human code review.
- Adaptive search exhibits targeted exploration bias toward known failure modes.

---

## 8. Final Research Conclusion

### Classification: **SUPPORTED**

**Evidence-Based Summary:**  
The empirical evidence decisively supports the central research question. DevPilot's Adaptive Adversarial Evaluation framework automatically uncovered 21 additional weakness patterns (51.22% discovery rate), achieved a 2.625× higher weakness discovery yield per test than the fixed benchmark, demonstrated steep performance degradation under progressive multi-hop difficulty, and verified that input guardrails provide statistically significant hallucination suppression (-52.5%, $p < 0.0001$). Fixed benchmarks measure only surface-level competence; closed-loop adaptive evaluation is essential for characterizing true repository-level code LLM boundaries.
