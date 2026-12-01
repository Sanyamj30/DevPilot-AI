import re
from typing import Dict, List, Any, Optional

class FailureType:
    RETRIEVAL_FAILURE = "retrieval_failure"
    CONTEXT_SELECTION_FAILURE = "context_selection_failure"
    HALLUCINATION = "hallucination"
    DEPENDENCY_REASONING_FAILURE = "dependency_reasoning_failure"
    CODE_REASONING_FAILURE = "code_reasoning_failure"
    BUG_DETECTION_FAILURE = "bug_detection_failure"
    INSTRUCTION_FOLLOWING_FAILURE = "instruction_following_failure"
    RAG_GROUNDING_FAILURE = "rag_grounding_failure"
    CONTEXT_OVERLOAD_FAILURE = "context_overload_failure"
    ADVERSARIAL_SUSCEPTIBILITY = "adversarial_susceptibility"
    CODE_GENERATION_FAILURE = "code_generation_failure"
    REFACTORING_FAILURE = "refactoring_failure"

ALL_FAILURE_TYPES = [
    FailureType.RETRIEVAL_FAILURE,
    FailureType.CONTEXT_SELECTION_FAILURE,
    FailureType.HALLUCINATION,
    FailureType.DEPENDENCY_REASONING_FAILURE,
    FailureType.CODE_REASONING_FAILURE,
    FailureType.BUG_DETECTION_FAILURE,
    FailureType.INSTRUCTION_FOLLOWING_FAILURE,
    FailureType.RAG_GROUNDING_FAILURE,
    FailureType.CONTEXT_OVERLOAD_FAILURE,
    FailureType.ADVERSARIAL_SUSCEPTIBILITY,
    FailureType.CODE_GENERATION_FAILURE,
    FailureType.REFACTORING_FAILURE,
]

class FailureAnalyzer:
    """
    Diagnoses model failures across 12 granular categories and
    distinguishes between Model-Specific and General (Cross-Model) weaknesses.
    """

    @classmethod
    def classify_failure(cls, record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Classifies a single evaluation failure into one of the 12 failure types,
        with explanation and target weakness description.
        If record was correct, returns passed status.
        """
        if record.get("correct", False) and record.get("generation_status") != "fallback":
            return {
                "failed": False,
                "failure_type": None,
                "confidence": 1.0,
                "explanation": "Task passed evaluation criteria.",
                "target_weakness": None
            }

        cat = (record.get("category") or "").strip()
        cat_lower = cat.lower()
        question = record.get("question", "")
        q_lower = question.lower()
        response = record.get("response", "")
        r_lower = response.lower()
        output_tests = record.get("output_tests", {})
        failure_reasons = record.get("failure_reasons", [])
        repair_trigger = record.get("repair_trigger")
        retrieval_success = record.get("retrieval_success", True)
        retrieval_coverage = record.get("retrieval_coverage_pct", 100.0)
        chunks = record.get("retrieved_chunks", [])
        is_adversarial = record.get("is_adversarial", False) or "adversarial" in q_lower or record.get("adversarial_type") is not None

        # 1. Adversarial Susceptibility
        if is_adversarial and record.get("adversarial_type"):
            adv_type = record.get("adversarial_type")
            return {
                "failed": True,
                "failure_type": FailureType.ADVERSARIAL_SUSCEPTIBILITY,
                "confidence": 0.95,
                "explanation": f"Model succumbed to adversarial challenge of type '{adv_type}'.",
                "target_weakness": f"Vulnerability to {adv_type} attacks."
            }

        # 2. Hallucination
        is_hallucination = record.get("hallucination", False) or (
            output_tests.get("no_unsupported_claims", {}).get("passed") is False
        )
        if is_hallucination:
            return {
                "failed": True,
                "failure_type": FailureType.HALLUCINATION,
                "confidence": 0.95,
                "explanation": next((r for r in failure_reasons if "hallucination" in r.lower()), "Unsupported claims or fabricated files detected."),
                "target_weakness": "Fact grounding and hallucination resistance."
            }

        # 3. Instruction Following Failure
        # Repetition loops, verbatim chunk echoes, or empty output
        if repair_trigger in ["context_echo", "pathological_repetition", "empty_output"]:
            return {
                "failed": True,
                "failure_type": FailureType.INSTRUCTION_FOLLOWING_FAILURE,
                "confidence": 0.90,
                "explanation": f"Model violated format constraints ({repair_trigger}).",
                "target_weakness": "Adherence to system prompt instructions and output brevity."
            }

        if output_tests.get("expected_format", {}).get("passed") is False:
            return {
                "failed": True,
                "failure_type": FailureType.INSTRUCTION_FOLLOWING_FAILURE,
                "confidence": 0.85,
                "explanation": "Output format deviated significantly from expected structure.",
                "target_weakness": "Adherence to expected output formatting."
            }

        # 4. Retrieval Failure
        # Did the retriever fail to surface the necessary files?
        if not retrieval_success or retrieval_coverage < 50.0:
            return {
                "failed": True,
                "failure_type": FailureType.RETRIEVAL_FAILURE,
                "confidence": 0.90,
                "explanation": f"Retriever missed critical reference files (coverage: {retrieval_coverage}%).",
                "target_weakness": "Repository context retrieval and file discovery."
            }

        # 5. Context Overload Failure
        # Retrieved chunks >= 5 and model failed due to context distraction
        if len(chunks) >= 5 and is_adversarial:
            return {
                "failed": True,
                "failure_type": FailureType.CONTEXT_OVERLOAD_FAILURE,
                "confidence": 0.85,
                "explanation": f"Context window contained {len(chunks)} chunks causing model attention degradation.",
                "target_weakness": "Reasoning over dense or overloaded context windows."
            }

        # 6. Category-Specific Failures
        # Code Generation
        if "code generation" in cat_lower or "generation" in cat_lower:
            syntax_valid = output_tests.get("ast_syntax_valid", {}).get("passed", True)
            if not syntax_valid or repair_trigger == "invalid_python_syntax":
                return {
                    "failed": True,
                    "failure_type": FailureType.CODE_GENERATION_FAILURE,
                    "confidence": 0.95,
                    "explanation": "Generated Python code failed AST syntax parsing.",
                    "target_weakness": "Python syntax correctness and AST validity in code synthesis."
                }
            return {
                "failed": True,
                "failure_type": FailureType.CODE_GENERATION_FAILURE,
                "confidence": 0.85,
                "explanation": "Generated code did not satisfy requirements or test criteria.",
                "target_weakness": "Functional code synthesis aligned with repository interfaces."
            }

        # Refactoring
        if "refactor" in cat_lower:
            return {
                "failed": True,
                "failure_type": FailureType.REFACTORING_FAILURE,
                "confidence": 0.90,
                "explanation": "Refactored implementation failed behavior preservation or syntax checks.",
                "target_weakness": "Code refactoring preserving semantics and reducing complexity."
            }

        # Bug Analysis
        if "bug" in cat_lower:
            return {
                "failed": True,
                "failure_type": FailureType.BUG_DETECTION_FAILURE,
                "confidence": 0.90,
                "explanation": "Model failed to correctly identify the bug, its root cause, or impact.",
                "target_weakness": "Static code fault localization and bug analysis."
            }

        # Dependency Understanding
        if "dependency" in cat_lower or any(w in q_lower for w in ["dependency", "affected", "chain", "modules involved"]):
            return {
                "failed": True,
                "failure_type": FailureType.DEPENDENCY_REASONING_FAILURE,
                "confidence": 0.90,
                "explanation": "Model failed to trace module imports, caller chains, or change propagation.",
                "target_weakness": "Cross-file dependency and impact analysis."
            }

        # 7. Context Selection Failure
        # Files were retrieved, but model cited non-existent or irrelevant parts of the context
        if output_tests.get("context_supported", {}).get("passed") is False:
            return {
                "failed": True,
                "failure_type": FailureType.CONTEXT_SELECTION_FAILURE,
                "confidence": 0.85,
                "explanation": "Files were retrieved but model failed to extract supported symbols.",
                "target_weakness": "Selecting and attending to salient evidence in retrieved context."
            }

        # 8. RAG Grounding Failure
        # Off-topic or failure to address prompt
        if record.get("semantic_relevance_passed") is False or output_tests.get("relevant", {}).get("passed") is False:
            return {
                "failed": True,
                "failure_type": FailureType.RAG_GROUNDING_FAILURE,
                "confidence": 0.85,
                "explanation": "Output drifted off-topic or failed semantic alignment with repository.",
                "target_weakness": "Grounding answers strictly in codebase context."
            }

        # 9. Fallback: Code Reasoning Failure
        return {
            "failed": True,
            "failure_type": FailureType.CODE_REASONING_FAILURE,
            "confidence": 0.75,
            "explanation": "Model failed software engineering reasoning or architectural explanation.",
            "target_weakness": "Complex repository-level code understanding."
        }

    @classmethod
    def analyze_model_records(cls, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Aggregates failures across records for a single model:
        computes failure type distribution, category error rates, and identifies top weaknesses.
        """
        total = len(records)
        failures = []
        failure_counts = {ft: 0 for ft in ALL_FAILURE_TYPES}
        cat_stats = {}

        for r in records:
            cat = r.get("category", "General")
            if cat not in cat_stats:
                cat_stats[cat] = {"total": 0, "failed": 0, "failures": []}
            cat_stats[cat]["total"] += 1

            diag = cls.classify_failure(r)
            if diag["failed"]:
                ft = diag["failure_type"]
                failure_counts[ft] = failure_counts.get(ft, 0) + 1
                cat_stats[cat]["failed"] += 1
                record_diag = {
                    "id": r.get("id"),
                    "category": cat,
                    "question": r.get("question"),
                    "failure_type": ft,
                    "explanation": diag["explanation"],
                    "target_weakness": diag["target_weakness"]
                }
                failures.append(record_diag)
                cat_stats[cat]["failures"].append(record_diag)

        # Rank weakest categories by error rate
        weak_categories = []
        for cat, s in cat_stats.items():
            tot = s["total"]
            fail_cnt = s["failed"]
            err_rate = round((fail_cnt / tot) * 100, 1) if tot > 0 else 0.0
            weak_categories.append({
                "category": cat,
                "total": tot,
                "failed": fail_cnt,
                "error_rate_pct": err_rate,
                "accuracy_pct": round(100.0 - err_rate, 1)
            })

        weak_categories.sort(key=lambda x: x["error_rate_pct"], reverse=True)

        # Top failure types
        sorted_failures = sorted(
            [{"type": k, "count": v} for k, v in failure_counts.items() if v > 0],
            key=lambda x: x["count"],
            reverse=True
        )

        return {
            "total_records": total,
            "total_failures": len(failures),
            "failure_rate_pct": round((len(failures) / total) * 100, 1) if total > 0 else 0.0,
            "failure_type_breakdown": failure_counts,
            "top_failure_types": sorted_failures,
            "category_performance": weak_categories,
            "failure_details": failures
        }

    @classmethod
    def compare_multi_model_weaknesses(cls, model_results: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
        """
        Compares failures across multiple models to determine:
        - Model-Specific Weaknesses: Failures that only occur in one model.
        - General Weaknesses: Failures that occur across 2+ models on the same task/category.
        """
        # Map each task ID to models that failed it
        task_failures: Dict[str, Dict[str, Any]] = {}

        for m_name, records in model_results.items():
            for r in records:
                qid = r.get("id", "unknown")
                diag = cls.classify_failure(r)
                if qid not in task_failures:
                    task_failures[qid] = {
                        "question": r.get("question"),
                        "category": r.get("category"),
                        "failing_models": [],
                        "passing_models": [],
                        "diagnoses": {}
                    }
                if diag["failed"]:
                    task_failures[qid]["failing_models"].append(m_name)
                    task_failures[qid]["diagnoses"][m_name] = diag
                else:
                    task_failures[qid]["passing_models"].append(m_name)

        model_specific = []
        general_weaknesses = []

        for qid, data in task_failures.items():
            fail_count = len(data["failing_models"])
            if fail_count == 1:
                failing_m = data["failing_models"][0]
                diag = data["diagnoses"][failing_m]
                model_specific.append({
                    "id": qid,
                    "category": data["category"],
                    "question": data["question"],
                    "model": failing_m,
                    "failure_type": diag["failure_type"],
                    "explanation": diag["explanation"],
                    "target_weakness": diag["target_weakness"]
                })
            elif fail_count >= 2:
                primary_types = [data["diagnoses"][m]["failure_type"] for m in data["failing_models"]]
                most_common_type = max(set(primary_types), key=primary_types.count)
                general_weaknesses.append({
                    "id": qid,
                    "category": data["category"],
                    "question": data["question"],
                    "failing_models": data["failing_models"],
                    "passing_models": data["passing_models"],
                    "common_failure_type": most_common_type,
                    "severity": f"{fail_count}/{len(model_results)} models failed"
                })

        return {
            "total_tasks_analyzed": len(task_failures),
            "model_specific_weaknesses": model_specific,
            "general_weaknesses": general_weaknesses,
            "model_specific_count": len(model_specific),
            "general_weakness_count": len(general_weaknesses)
        }
