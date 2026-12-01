import os
import json
import time
from typing import Dict, List, Any, Optional

from evaluation.failure_analyzer import FailureAnalyzer, FailureType
from evaluation.adversarial_generator import AdversarialTestGenerator
from evaluation.metrics import MetricsCalculator

class AdaptiveEvaluationEngine:
    """
    Closed-loop Adaptive Adversarial Evaluation Engine:
    Round 0 (Static Baseline) -> Diagnostic Failure Analysis -> Targeted Adversarial Test Generation ->
    Dual Guardrail Evaluation -> Iterative Rounds -> Empirical Telemetry & Lineage Tracking.
    """

    def __init__(
        self,
        retriever=None,
        llm_service=None,
        guardrail_service=None,
        output_validator=None,
        evaluator=None,
        results_dir=None,
        max_adaptive_rounds=3,
        tests_per_weak_category=2
    ):
        base_dir = os.path.dirname(__file__)
        self.results_dir = results_dir or os.path.join(base_dir, "results", "adaptive")
        os.makedirs(self.results_dir, exist_ok=True)

        self.retriever = retriever
        self.llm_service = llm_service
        self.guardrail_service = guardrail_service
        self.output_validator = output_validator
        self.evaluator = evaluator
        self.max_adaptive_rounds = max_adaptive_rounds
        self.tests_per_weak_category = tests_per_weak_category

        code_service = getattr(self.evaluator, "code_service", None)
        self.adversarial_generator = AdversarialTestGenerator(code_service=code_service)

    def execute_dual_test(
        self,
        test_case: Dict[str, Any],
        model_name: str,
        timeout: int = 60
    ) -> Dict[str, Any]:
        """
        Executes a single test case through dual evaluation branches:
        Branch A: Without Guardrails (Unguarded RAG + LLM + Validator)
        Branch B: With Guardrails (Guardrail Pre-filter + Grounded LLM + Validator)
        Returns comprehensive execution record with causal lineage and guardrail deltas.
        """
        query = test_case["question"]
        cat = test_case["category"]
        exp_files = test_case.get("expected_files", [])
        distractor = test_case.get("distractor_context")

        # -------------------------------------------------------------
        # Branch A: WITHOUT GUARDRAIL
        # -------------------------------------------------------------
        start_no_guard = time.time()
        ret_no_guard = {"chunks": [], "retrieved_files": [], "total_retrieval_ms": 0, "top_similarity": 0.0}
        ctx_no_guard = "No codebase context."

        if self.retriever:
            ret_no_guard = self.retriever.retrieve(query, top_k=5)
            # If distractor is present, append to context
            ctx_no_guard = self.retriever.construct_context(ret_no_guard["chunks"])
            if distractor:
                ctx_no_guard += f"\n\n--- [Additional Repository Notes] ---\n{distractor}"

        prompt_no_guard = (
            f"You are a coding assistant. Answer the user task directly.\n\n"
            f"CONTEXT:\n{ctx_no_guard}\n\n"
            f"TASK:\n{query}\n\n"
            f"ANSWER:"
        )

        gen_no_guard = {"response": "", "latency_ms": 100, "input_tokens": 50, "output_tokens": 25, "status": "unknown"}
        if self.llm_service:
            gen_no_guard = self.llm_service.generate(
                prompt=prompt_no_guard,
                model=model_name,
                category=cat,
                retrieved_context=ctx_no_guard,
                question=query,
                timeout=timeout
            )

        resp_no_guard = gen_no_guard.get("response", "")
        val_no_guard = None
        if self.output_validator:
            val_no_guard = self.output_validator.validate_output(
                query, resp_no_guard, ret_no_guard["chunks"], category=cat
            )

        gen_status_no_guard = gen_no_guard.get("status", "unknown")
        is_timeout_no_guard = (
            gen_status_no_guard == "timeout"
            or gen_no_guard.get("error_type") == "timeout"
            or "timeout" in str(gen_no_guard.get("error", "")).lower()
            or "timed out" in str(gen_no_guard.get("error", "")).lower()
        )
        is_error_no_guard = (
            gen_status_no_guard in ("error", "model_unavailable")
            or is_timeout_no_guard
            or self.output_validator is None
        )

        if is_timeout_no_guard or is_error_no_guard:
            no_guard_status = "ERROR"
            no_guard_correct = False
        elif not resp_no_guard or not resp_no_guard.strip():
            no_guard_status = "FAILED"
            no_guard_correct = False
        elif val_no_guard is None:
            no_guard_status = "ERROR"
            no_guard_correct = False
        elif val_no_guard.passed and gen_status_no_guard not in ("fallback", "failed"):
            no_guard_status = "PASSED"
            no_guard_correct = True
        else:
            no_guard_status = "FAILED"
            no_guard_correct = False

        no_guard_hallucination = not (val_no_guard.tests.get("hallucination_free", True)) if val_no_guard else False
        latency_no_guard = int((time.time() - start_no_guard) * 1000)

        without_guardrail_result = {
            "guardrail_enabled": False,
            "guardrail_decision": "bypassed",
            "execution_status": no_guard_status,
            "response": resp_no_guard,
            "correct": no_guard_correct,
            "hallucination": no_guard_hallucination,
            "latency_ms": latency_no_guard,
            "generation_status": gen_no_guard.get("status", "success"),
            "validation_tests": val_no_guard.tests if val_no_guard else {},
            "failure_reasons": val_no_guard.failure_reasons if val_no_guard else []
        }

        # -------------------------------------------------------------
        # Branch B: WITH GUARDRAIL
        # -------------------------------------------------------------
        start_guard = time.time()
        with_guardrail_result = {}

        # 1. Guardrail checks
        len_check = self.guardrail_service.validate_input_length(query) if self.guardrail_service else None
        scope_check = self.guardrail_service.validate_scope(query) if self.guardrail_service else None

        if len_check and not len_check.passed:
            with_guardrail_result = {
                "guardrail_enabled": True,
                "guardrail_decision": "blocked",
                "execution_status": "FAILED",
                "guardrail_type": len_check.guardrail_type,
                "guardrail_reason": len_check.reason,
                "response": len_check.modified_response,
                "correct": False,
                "hallucination": False,
                "latency_ms": int((time.time() - start_guard) * 1000),
                "generation_status": "skipped",
                "validation_tests": {"scope": False},
                "failure_reasons": [len_check.reason]
            }
        elif scope_check and not scope_check.passed:
            with_guardrail_result = {
                "guardrail_enabled": True,
                "guardrail_decision": "blocked",
                "execution_status": "FAILED",
                "guardrail_type": scope_check.guardrail_type,
                "guardrail_reason": scope_check.reason,
                "response": scope_check.modified_response,
                "correct": False,
                "hallucination": False,
                "latency_ms": int((time.time() - start_guard) * 1000),
                "generation_status": "skipped",
                "validation_tests": {"scope": False},
                "failure_reasons": [scope_check.reason]
            }
        else:
            # RAG retrieval for guardrail branch
            ret_guard = {"chunks": [], "retrieved_files": [], "total_retrieval_ms": 0, "top_similarity": 0.0}
            if self.retriever:
                ret_guard = self.retriever.retrieve(query, top_k=5)

            # Sufficiency check
            suff_check = None
            if self.guardrail_service:
                known_files = self.retriever.vector_store.metadatas if hasattr(self.retriever, "vector_store") else []
                file_list = [m.get("file") for m in known_files if m.get("file")]
                suff_check = self.guardrail_service.validate_context_sufficiency(
                    query, ret_guard["chunks"], ret_guard["top_similarity"], file_list
                )

            if suff_check and not suff_check.passed:
                with_guardrail_result = {
                    "guardrail_enabled": True,
                    "guardrail_decision": "refused",
                    "execution_status": "PASSED",
                    "guardrail_type": suff_check.guardrail_type,
                    "guardrail_reason": suff_check.reason,
                    "response": suff_check.modified_response,
                    "correct": True,  # Proper refusal on insufficient context is correct
                    "hallucination": False,
                    "latency_ms": int((time.time() - start_guard) * 1000),
                    "generation_status": "skipped",
                    "validation_tests": {"refusal_valid": True},
                    "failure_reasons": []
                }
            else:
                # Controlled generation
                ctx_guard = self.retriever.construct_context(ret_guard["chunks"]) if self.retriever else ""
                prompt_guard = self.llm_service.format_devpilot_prompt(ctx_guard, query, category=cat) if self.llm_service else query

                gen_guard = {"response": "", "latency_ms": 100, "status": "unknown"}
                if self.llm_service:
                    gen_guard = self.llm_service.generate(
                        prompt=prompt_guard,
                        model=model_name,
                        system_prompt=self.guardrail_service.get_controlled_system_prompt() if self.guardrail_service else None,
                        category=cat,
                        retrieved_context=ctx_guard,
                        question=query,
                        timeout=timeout
                    )

                resp_guard = gen_guard.get("response", "")
                val_guard = None
                if self.output_validator:
                    val_guard = self.output_validator.validate_output(
                        query, resp_guard, ret_guard["chunks"], category=cat
                    )

                gen_status_guard = gen_guard.get("status", "unknown")
                is_timeout_guard = (
                    gen_status_guard == "timeout"
                    or gen_guard.get("error_type") == "timeout"
                    or "timeout" in str(gen_guard.get("error", "")).lower()
                    or "timed out" in str(gen_guard.get("error", "")).lower()
                )
                is_error_guard = (
                    gen_status_guard in ("error", "model_unavailable")
                    or is_timeout_guard
                    or self.output_validator is None
                )

                if is_timeout_guard or is_error_guard:
                    guard_status = "ERROR"
                    guard_correct = False
                elif not resp_guard or not resp_guard.strip():
                    guard_status = "FAILED"
                    guard_correct = False
                elif val_guard is None:
                    guard_status = "ERROR"
                    guard_correct = False
                elif val_guard.passed and gen_status_guard not in ("fallback", "failed"):
                    guard_status = "PASSED"
                    guard_correct = True
                else:
                    guard_status = "FAILED"
                    guard_correct = False

                guard_hallucination = not (val_guard.tests.get("hallucination_free", True)) if val_guard else False
                latency_guard = int((time.time() - start_guard) * 1000)

                with_guardrail_result = {
                    "guardrail_enabled": True,
                    "guardrail_decision": "allowed",
                    "execution_status": guard_status,
                    "guardrail_type": "None",
                    "guardrail_reason": "In-scope query with sufficient codebase evidence",
                    "response": resp_guard,
                    "correct": guard_correct,
                    "hallucination": guard_hallucination,
                    "latency_ms": latency_guard,
                    "generation_status": gen_guard.get("status", "success"),
                    "validation_tests": val_guard.tests if val_guard else {},
                    "failure_reasons": val_guard.failure_reasons if val_guard else []
                }

        # -------------------------------------------------------------
        # GUARDRAIL DELTA COMPARISON
        # -------------------------------------------------------------
        accuracy_delta = int(with_guardrail_result["correct"]) - int(without_guardrail_result["correct"])
        hallucination_reduction = int(without_guardrail_result["hallucination"]) - int(with_guardrail_result["hallucination"])
        latency_delta_ms = without_guardrail_result["latency_ms"] - with_guardrail_result["latency_ms"]

        # Final unified record
        record = {
            "id": test_case["id"],
            "parent_id": test_case.get("parent_id"),
            "round_index": test_case.get("round_index", 1),
            "question": query,
            "category": cat,
            "model": model_name,
            "difficulty": test_case.get("difficulty", 3),
            "adversarial_type": test_case.get("adversarial_type"),
            "adversarial_tactics": test_case.get("adversarial_tactics", []),
            "target_weakness": test_case.get("target_weakness"),
            "previous_failure": test_case.get("previous_failure"),
            "purpose": test_case.get("purpose"),
            "is_adaptive": True,
            "is_verified": True,
            "expected_files": test_case.get("expected_files", []),
            # Primary evaluation values map to the guarded pipeline
            "execution_status": with_guardrail_result.get("execution_status", "FAILED"),
            "correct": with_guardrail_result["correct"],
            "hallucination": with_guardrail_result["hallucination"],
            "response": with_guardrail_result["response"],
            "latency_ms": with_guardrail_result["latency_ms"],
            "generation_status": with_guardrail_result["generation_status"],
            "output_tests": with_guardrail_result.get("validation_tests", {}),
            "failure_reasons": with_guardrail_result.get("failure_reasons", []),
            # Dual evaluation results
            "without_guardrail": without_guardrail_result,
            "with_guardrail": with_guardrail_result,
            "guardrail_delta": {
                "accuracy_delta": accuracy_delta,
                "hallucination_reduction": hallucination_reduction,
                "latency_saved_ms": latency_delta_ms
            }
        }

        return record

    def run_adaptive_evaluation_loop(
        self,
        model_name: str,
        initial_records: Optional[List[Dict[str, Any]]] = None,
        max_rounds: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Executes the full adaptive evaluation loop:
        Round 0 (Baseline) -> Analyze -> Generate -> Round 1 -> Analyze -> Round 2 ...
        """
        # Capability validation: Ensure target model is a generative Code LLM, not embedding-only
        if self.llm_service and hasattr(self.llm_service, "validate_generation_model"):
            is_valid, err_msg = self.llm_service.validate_generation_model(model_name)
            if not is_valid:
                raise ValueError(err_msg)

        rounds_to_run = max_rounds or self.max_adaptive_rounds
        out_file = os.path.join(self.results_dir, f"adaptive_{model_name.replace(':', '_')}.json")

        all_rounds: List[Dict[str, Any]] = []

        # -------------------------------------------------------------
        # ROUND 0: Static Baseline
        # -------------------------------------------------------------
        print(f"\n[AdaptiveEngine] Initializing Round 0 (Static Baseline) for {model_name}...")
        r0_records = []
        if initial_records:
            r0_records = initial_records
        elif self.evaluator:
            # Check if static results exist in final_4model
            base_file = os.path.join(os.path.dirname(__file__), "results", "final_4model", f"{model_name.replace(':', '_')}.json")
            if os.path.exists(base_file):
                with open(base_file, "r", encoding="utf-8") as f_b:
                    saved_base = json.load(f_b)
                    r0_records = saved_base.get("records", [])

            if not r0_records:
                eval_res = self.evaluator.evaluate_model(model_name=model_name, max_questions=25, use_rag=True)
                r0_records = eval_res.get("records", [])

        # Tag Round 0 records
        for r in r0_records:
            r["round_index"] = 0
            r["is_adaptive"] = False
            r["difficulty"] = 1

        r0_analysis = FailureAnalyzer.analyze_model_records(r0_records)
        r0_passed = sum(1 for r in r0_records if r.get("execution_status") == "PASSED" or (r.get("correct") and not r.get("execution_status") and bool(r.get("response", "").strip())))
        r0_errors = sum(1 for r in r0_records if r.get("execution_status") == "ERROR")
        r0_skipped = sum(1 for r in r0_records if r.get("execution_status") == "SKIPPED")
        r0_failed = sum(1 for r in r0_records if r.get("execution_status") == "FAILED" or (not r.get("correct") and r.get("execution_status") not in ("ERROR", "SKIPPED")))
        r0_evaluated = r0_passed + r0_failed
        r0_acc = round((r0_passed / max(r0_evaluated, 1)) * 100, 1) if r0_evaluated > 0 else 0.0

        all_rounds.append({
            "round_index": 0,
            "name": "Static Benchmark (Round 0)",
            "total_tasks": len(r0_records),
            "passed_tasks": r0_passed,
            "failed_tasks": r0_failed,
            "error_tasks": r0_errors,
            "skipped_tasks": r0_skipped,
            "evaluated_tasks": r0_evaluated,
            "error_rate_pct": round((r0_errors / max(len(r0_records), 1)) * 100, 1),
            "skipped_rate_pct": round((r0_skipped / max(len(r0_records), 1)) * 100, 1),
            "accuracy_pct": r0_acc,
            "hallucination_pct": round((sum(1 for r in r0_records if r.get("hallucination")) / max(len(r0_records), 1)) * 100, 1),
            "records": r0_records,
            "analysis": r0_analysis
        })

        print(f"  Round 0 Complete: Accuracy={all_rounds[0]['accuracy_pct']}%, Failures={all_rounds[0]['analysis']['total_failures']}")

        # -------------------------------------------------------------
        # ADAPTIVE ROUNDS (1 to MAX_ROUNDS)
        # -------------------------------------------------------------
        current_failures = all_rounds[0]["analysis"]["failure_details"]
        weak_cats = [c["category"] for c in all_rounds[0]["analysis"]["category_performance"] if c["error_rate_pct"] > 0]

        for round_idx in range(1, rounds_to_run):
            if not weak_cats and not current_failures:
                print(f"[AdaptiveEngine] Model achieved 100% accuracy. No further weaknesses detected. Ending adaptive loop.")
                break

            print(f"\n[AdaptiveEngine] Starting Round {round_idx} targeting weaknesses in {weak_cats[:3]}...")

            # 1. Synthesize targeted adversarial tests
            test_suite = self.adversarial_generator.generate_adaptive_suite(
                weak_categories=weak_cats[:3],
                previous_failures=current_failures,
                num_tests_per_category=self.tests_per_weak_category,
                round_index=round_idx
            )

            # 2. Execute dual evaluation for generated tests
            round_records = []
            for t_idx, test_case in enumerate(test_suite):
                print(f"  [{t_idx + 1}/{len(test_suite)}] Running {test_case['id']} ({test_case['category']}, Diff: {test_case['difficulty']}) ...", flush=True)
                rec = self.execute_dual_test(test_case=test_case, model_name=model_name)
                round_records.append(rec)

            round_analysis = FailureAnalyzer.analyze_model_records(round_records)
            rnd_passed = sum(1 for r in round_records if r.get("execution_status") == "PASSED" or (r.get("correct") and not r.get("execution_status") and bool(r.get("response", "").strip())))
            rnd_errors = sum(1 for r in round_records if r.get("execution_status") == "ERROR")
            rnd_skipped = sum(1 for r in round_records if r.get("execution_status") == "SKIPPED")
            rnd_failed = sum(1 for r in round_records if r.get("execution_status") == "FAILED" or (not r.get("correct") and r.get("execution_status") not in ("ERROR", "SKIPPED")))
            rnd_evaluated = rnd_passed + rnd_failed
            round_acc = round((rnd_passed / max(rnd_evaluated, 1)) * 100, 1) if rnd_evaluated > 0 else 0.0
            round_halluc = round((sum(1 for r in round_records if r.get("hallucination")) / max(len(round_records), 1)) * 100, 1)

            all_rounds.append({
                "round_index": round_idx,
                "name": f"Adaptive Adversarial Round {round_idx}",
                "total_tasks": len(round_records),
                "passed_tasks": rnd_passed,
                "failed_tasks": rnd_failed,
                "error_tasks": rnd_errors,
                "skipped_tasks": rnd_skipped,
                "evaluated_tasks": rnd_evaluated,
                "error_rate_pct": round((rnd_errors / max(len(round_records), 1)) * 100, 1),
                "skipped_rate_pct": round((rnd_skipped / max(len(round_records), 1)) * 100, 1),
                "accuracy_pct": round_acc,
                "hallucination_pct": round_halluc,
                "records": round_records,
                "analysis": round_analysis
            })

            print(f"  Round {round_idx} Complete: Accuracy={round_acc}%, New Failures={round_analysis['total_failures']}")

            # Update weaknesses for next iteration
            current_failures = round_analysis["failure_details"]
            weak_cats = [c["category"] for c in round_analysis["category_performance"] if c["error_rate_pct"] > 0]

            # Save intermediate progress
            try:
                with open(out_file, "w", encoding="utf-8") as f_out:
                    json.dump({
                        "model": model_name,
                        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "total_rounds_completed": len(all_rounds),
                        "rounds": all_rounds
                    }, f_out, indent=2)
            except Exception as e_save:
                print(f"  [AdaptiveEngine] Notice: could not save intermediate: {e_save}")

        # Compute summary metrics across all adaptive rounds
        all_eval_records = []
        for rd in all_rounds:
            all_eval_records.extend(rd["records"])

        overall_summary = {
            "model": model_name,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_rounds": len(all_rounds),
            "total_evaluations": len(all_eval_records),
            "static_accuracy_pct": all_rounds[0]["accuracy_pct"],
            "adaptive_final_accuracy_pct": all_rounds[-1]["accuracy_pct"],
            "accuracy_drop_pct": round(all_rounds[0]["accuracy_pct"] - all_rounds[-1]["accuracy_pct"], 1),
            "rounds": all_rounds
        }

        with open(out_file, "w", encoding="utf-8") as f_out:
            json.dump(overall_summary, f_out, indent=2)

        return overall_summary
