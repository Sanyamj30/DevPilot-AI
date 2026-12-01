from typing import Any, Optional, Dict, List

class MetricsCalculator:
    @staticmethod
    def calculate_relevance_score(question: str, response: str, retrieved_files: list, expected_files: list) -> int:
        """
        Scores relevance:
        0 = irrelevant
        1 = partially relevant
        2 = highly relevant
        """
        r_lower = response.lower()
        if not response or "error" in r_lower[:20]:
            return 0
            
        file_overlap = any(f.split("/")[-1].lower() in r_lower for f in expected_files)
        concept_overlap = any(w in r_lower for w in question.lower().split() if len(w) > 4)

        if file_overlap and concept_overlap:
            return 2
        elif file_overlap or concept_overlap:
            return 1
        return 0

    @staticmethod
    def check_retrieval_success(retrieved_files: list, expected_files: list) -> bool:
        """Checks whether at least one of the expected files was retrieved in top-k."""
        if not retrieved_files or not expected_files:
            return False
        retrieved_set = {f.replace("\\", "/").lower() for f in retrieved_files}
        for exp in expected_files:
            exp_clean = exp.lower()
            if any(exp_clean in r or r.endswith(exp_clean.split("/")[-1]) for r in retrieved_set):
                return True
        return False

    @staticmethod
    def calculate_retrieval_precision_recall_f1(retrieved_files: list, expected_files: list) -> dict:
        """
        Calculates information retrieval precision, recall, and F1 for a single task:
        - Positive class: Relevant repository files defined in expected_files.
        - True Positives (TP): Retrieved files that match expected files.
        - False Positives (FP): Retrieved files that do not match expected files.
        - False Negatives (FN): Expected files that were not retrieved.
        - Precision: TP / (TP + FP) = TP / len(retrieved) (0.0 if len(retrieved) == 0)
        - Recall: TP / (TP + FN) = TP / len(expected) (0.0 if len(expected) == 0)
        - F1: 2 * Precision * Recall / (Precision + Recall) (0.0 if P + R == 0)
        Safe zero-denominator handling guarantees robust metric computation.
        """
        if not retrieved_files and not expected_files:
            return {
                "tp": 0, "fp": 0, "fn": 0,
                "precision": 1.0, "recall": 1.0, "f1": 1.0,
                "positive_class": "expected_repository_file"
            }

        def normalize_path(p: str) -> str:
            return (p or "").replace("\\", "/").strip().lower()

        norm_expected = [normalize_path(f) for f in (expected_files or []) if f]
        norm_retrieved = [normalize_path(f) for f in (retrieved_files or []) if f]

        expected_set = set(norm_expected)
        expected_bases = {f.split("/")[-1] for f in norm_expected}

        # Deduplicate retrieved files maintaining case-insensitive normalization
        retrieved_set = set(norm_retrieved)

        tp = 0
        fp = 0
        for r in retrieved_set:
            r_base = r.split("/")[-1]
            if r in expected_set or r_base in expected_bases:
                tp += 1
            else:
                fp += 1

        fn = 0
        for exp in expected_set:
            exp_base = exp.split("/")[-1]
            matched = any(exp in r or r.endswith(exp_base) or r == exp for r in retrieved_set)
            if not matched:
                fn += 1

        total_retrieved = len(retrieved_set)
        total_expected = len(expected_set)

        prec = round(tp / total_retrieved, 4) if total_retrieved > 0 else 0.0
        rec = round(tp / total_expected, 4) if total_expected > 0 else 0.0
        f1 = round((2 * prec * rec) / (prec + rec), 4) if (prec + rec) > 0 else 0.0

        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": prec,
            "recall": rec,
            "f1": f1,
            "positive_class": "expected_repository_file"
        }

    @staticmethod
    def aggregate_retrieval_metrics(records: list) -> dict:
        """
        Aggregates retrieval precision, recall, and F1 across evaluation records:
        - Micro: Globally pooled TP, FP, FN across all tasks
        - Macro: Unweighted arithmetic mean of per-task precision, recall, and F1
        """
        task_metrics = []
        total_tp = 0
        total_fp = 0
        total_fn = 0

        for r in records:
            exp_files = r.get("expected_files", [])
            ret_files = r.get("retrieved_files", [])
            m = MetricsCalculator.calculate_retrieval_precision_recall_f1(ret_files, exp_files)
            task_metrics.append(m)
            total_tp += m["tp"]
            total_fp += m["fp"]
            total_fn += m["fn"]

        n = len(task_metrics)
        if n == 0:
            return {
                "macro_precision": 0.0,
                "macro_recall": 0.0,
                "macro_f1": 0.0,
                "micro_precision": 0.0,
                "micro_recall": 0.0,
                "micro_f1": 0.0,
                "total_tp": 0,
                "total_fp": 0,
                "total_fn": 0,
                "tasks_evaluated": 0
            }

        macro_p = round(sum(m["precision"] for m in task_metrics) / n, 4)
        macro_r = round(sum(m["recall"] for m in task_metrics) / n, 4)
        macro_f1 = round(sum(m["f1"] for m in task_metrics) / n, 4)

        micro_p = round(total_tp / (total_tp + total_fp), 4) if (total_tp + total_fp) > 0 else 0.0
        micro_r = round(total_tp / (total_tp + total_fn), 4) if (total_tp + total_fn) > 0 else 0.0
        micro_f1 = round((2 * micro_p * micro_r) / (micro_p + micro_r), 4) if (micro_p + micro_r) > 0 else 0.0

        return {
            "macro_precision": macro_p,
            "macro_recall": macro_r,
            "macro_f1": macro_f1,
            "micro_precision": micro_p,
            "micro_recall": micro_r,
            "micro_f1": micro_f1,
            "total_tp": total_tp,
            "total_fp": total_fp,
            "total_fn": total_fn,
            "tasks_evaluated": n
        }

    @staticmethod
    def calculate_binary_classification_metrics(y_true: list, y_pred: list, positive_label: Any = True) -> dict:
        """
        Calculates precision, recall, specificity, F1, and accuracy for binary predictions.
        Positive class is explicitly defined as `positive_label`.
        Safe zero-denominator handling: returns 0.0 when denominators are zero.
        """
        if len(y_true) != len(y_pred):
            raise ValueError(f"Length mismatch: len(y_true)={len(y_true)} vs len(y_pred)={len(y_pred)}")

        tp = sum(1 for yt, yp in zip(y_true, y_pred) if yt == positive_label and yp == positive_label)
        fp = sum(1 for yt, yp in zip(y_true, y_pred) if yt != positive_label and yp == positive_label)
        tn = sum(1 for yt, yp in zip(y_true, y_pred) if yt != positive_label and yp != positive_label)
        fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == positive_label and yp != positive_label)

        total = len(y_true)
        precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
        recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 0.0
        specificity = round(tn / (tn + fp), 4) if (tn + fp) > 0 else 0.0
        f1 = round((2 * precision * recall) / (precision + recall), 4) if (precision + recall) > 0 else 0.0
        accuracy = round((tp + tn) / total, 4) if total > 0 else 0.0
        balanced_accuracy = round((recall + specificity) / 2.0, 4)

        return {
            "positive_label": positive_label,
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "total": total,
            "precision": precision,
            "recall": recall,
            "specificity": specificity,
            "f1": f1,
            "accuracy": accuracy,
            "balanced_accuracy": balanced_accuracy
        }

    @staticmethod
    def calculate_multiclass_metrics(y_true: list, y_pred: list, labels: list = None, average: str = 'macro') -> dict:
        """
        Calculates multi-class precision, recall, and F1.
        Supports aggregation methods:
        - 'macro': unweighted arithmetic mean across classes (gives equal weight to each class)
        - 'micro': pooled global TP, FP, FN (favors classes with larger support)
        - 'weighted': weighted mean weighted by support of each true class
        """
        if len(y_true) != len(y_pred):
            raise ValueError(f"Length mismatch: len(y_true)={len(y_true)} vs len(y_pred)={len(y_pred)}")

        all_labels = labels or sorted(list(set(y_true) | set(y_pred)))
        per_class = {}
        total_tp = 0
        total_fp = 0
        total_fn = 0

        for lbl in all_labels:
            tp = sum(1 for yt, yp in zip(y_true, y_pred) if yt == lbl and yp == lbl)
            fp = sum(1 for yt, yp in zip(y_true, y_pred) if yt != lbl and yp == lbl)
            fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == lbl and yp != lbl)
            support = sum(1 for yt in y_true if yt == lbl)

            p = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
            r = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 0.0
            f1 = round((2 * p * r) / (p + r), 4) if (p + r) > 0 else 0.0

            per_class[lbl] = {
                "tp": tp, "fp": fp, "fn": fn,
                "support": support,
                "precision": p, "recall": r, "f1": f1
            }
            total_tp += tp
            total_fp += fp
            total_fn += fn

        num_classes = len(all_labels)
        total_support = len(y_true)

        if num_classes == 0 or total_support == 0:
            return {
                "average": average,
                "precision": 0.0,
                "recall": 0.0,
                "f1": 0.0,
                "per_class": per_class
            }

        if average == 'macro':
            agg_p = round(sum(v["precision"] for v in per_class.values()) / num_classes, 4)
            agg_r = round(sum(v["recall"] for v in per_class.values()) / num_classes, 4)
            agg_f1 = round(sum(v["f1"] for v in per_class.values()) / num_classes, 4)
        elif average == 'weighted':
            agg_p = round(sum(v["precision"] * v["support"] for v in per_class.values()) / total_support, 4)
            agg_r = round(sum(v["recall"] * v["support"] for v in per_class.values()) / total_support, 4)
            agg_f1 = round(sum(v["f1"] * v["support"] for v in per_class.values()) / total_support, 4)
        elif average == 'micro':
            agg_p = round(total_tp / (total_tp + total_fp), 4) if (total_tp + total_fp) > 0 else 0.0
            agg_r = round(total_tp / (total_tp + total_fn), 4) if (total_tp + total_fn) > 0 else 0.0
            agg_f1 = round((2 * agg_p * agg_r) / (agg_p + agg_r), 4) if (agg_p + agg_r) > 0 else 0.0
        else:
            raise ValueError(f"Unknown averaging method '{average}'. Supported: 'macro', 'micro', 'weighted'.")

        return {
            "average": average,
            "precision": agg_p,
            "recall": agg_r,
            "f1": agg_f1,
            "per_class": per_class
        }

    @staticmethod
    def aggregate_category_metrics(evaluation_records: list):
        """
        Aggregates records into the Section 11 Controlled Comparison table:
        Category-wise accuracy, relevance, hallucination, latency, and tokens.
        """
        categories = [
            "Explanation",
            "Code Retrieval",
            "Dependency Understanding",
            "Bug Analysis",
            "Code Generation",
            "Refactoring",
            "RAG-based Question"
        ]

        summary = {cat: {"total": 0, "correct": 0, "accuracy_pct": 0, "relevance_sum": 0, "avg_relevance": 0.0, "hallucinations": 0, "hallucination_pct": 0.0, "latency_sum_ms": 0, "avg_latency_ms": 0} for cat in categories}

        total_records = len(evaluation_records)
        if total_records == 0:
            return summary

        total_correct = 0
        total_hallucinations = 0
        total_latency = 0
        total_relevance = 0

        for r in evaluation_records:
            cat = r.get("category", "Explanation")
            if cat not in summary:
                summary[cat] = {"total": 0, "correct": 0, "accuracy_pct": 0, "relevance_sum": 0, "avg_relevance": 0.0, "hallucinations": 0, "hallucination_pct": 0.0, "latency_sum_ms": 0, "avg_latency_ms": 0}

            summary[cat]["total"] += 1
            if r.get("correct", False):
                summary[cat]["correct"] += 1
                total_correct += 1
            if r.get("hallucination", False):
                summary[cat]["hallucinations"] += 1
                total_hallucinations += 1
            
            rel = r.get("relevance_score", 1)
            summary[cat]["relevance_sum"] += rel
            total_relevance += rel

            lat = r.get("latency_ms", 0)
            summary[cat]["latency_sum_ms"] += lat
            total_latency += lat

        # Calculate percentages and averages per category
        for cat, stats in summary.items():
            tot = stats["total"]
            if tot > 0:
                stats["accuracy_pct"] = round((stats["correct"] / tot) * 100, 1)
                stats["avg_relevance"] = round(stats["relevance_sum"] / tot, 2)
                stats["hallucination_pct"] = round((stats["hallucinations"] / tot) * 100, 1)
                stats["avg_latency_ms"] = int(stats["latency_sum_ms"] / tot)

        overall = {
            "total_tasks": total_records,
            "overall_accuracy_pct": round((total_correct / total_records) * 100, 1),
            "overall_hallucination_pct": round((total_hallucinations / total_records) * 100, 1),
            "average_latency_ms": int(total_latency / total_records) if total_records else 0,
            "average_relevance": round(total_relevance / total_records, 2) if total_records else 0.0,
            "category_breakdown": summary
        }

        return overall

    @staticmethod
    def aggregate_difficulty_metrics(records: list) -> dict:
        """
        Computes performance breakdown by difficulty level (Levels 1 to 5).
        """
        difficulty_map = {level: {"total": 0, "correct": 0, "accuracy_pct": 0.0, "hallucinations": 0, "avg_latency_ms": 0, "lat_sum": 0} for level in range(1, 6)}
        
        for r in records:
            diff = r.get("difficulty", 1)
            diff = max(1, min(5, diff))
            difficulty_map[diff]["total"] += 1
            if r.get("correct", False):
                difficulty_map[diff]["correct"] += 1
            if r.get("hallucination", False):
                difficulty_map[diff]["hallucinations"] += 1
            difficulty_map[diff]["lat_sum"] += r.get("latency_ms", 0)

        for diff, stats in difficulty_map.items():
            tot = stats["total"]
            if tot > 0:
                stats["accuracy_pct"] = round((stats["correct"] / tot) * 100, 1)
                stats["hallucination_pct"] = round((stats["hallucinations"] / tot) * 100, 1)
                stats["avg_latency_ms"] = int(stats["lat_sum"] / tot)
            else:
                stats["accuracy_pct"] = 0.0
                stats["hallucination_pct"] = 0.0
                stats["avg_latency_ms"] = 0
            del stats["lat_sum"]

        return difficulty_map

    @staticmethod
    def aggregate_adversarial_metrics(records: list) -> dict:
        """
        Computes vulnerability and pass rate per adversarial attack type.
        """
        adv_map = {}
        for r in records:
            adv_type = r.get("adversarial_type")
            if not adv_type:
                continue
            if adv_type not in adv_map:
                adv_map[adv_type] = {"total": 0, "correct": 0, "accuracy_pct": 0.0, "hallucinations": 0}
            adv_map[adv_type]["total"] += 1
            if r.get("correct", False):
                adv_map[adv_type]["correct"] += 1
            if r.get("hallucination", False):
                adv_map[adv_type]["hallucinations"] += 1

        for adv_type, stats in adv_map.items():
            tot = stats["total"]
            if tot > 0:
                stats["accuracy_pct"] = round((stats["correct"] / tot) * 100, 1)
                stats["vulnerability_pct"] = round((1.0 - (stats["correct"] / tot)) * 100, 1)
                stats["hallucination_pct"] = round((stats["hallucinations"] / tot) * 100, 1)

        return adv_map

    @staticmethod
    def aggregate_guardrail_deltas(records: list) -> dict:
        """
        Computes quantitative comparison between Without Guardrails vs With Guardrails.
        """
        paired_records = [r for r in records if "without_guardrail" in r and "with_guardrail" in r]
        tot = len(paired_records)
        if tot == 0:
            return {
                "total_paired_tests": 0,
                "without_guardrail_accuracy_pct": 0.0,
                "with_guardrail_accuracy_pct": 0.0,
                "without_guardrail_hallucination_pct": 0.0,
                "with_guardrail_hallucination_pct": 0.0,
                "accuracy_delta_pct": 0.0,
                "hallucination_reduction_pct": 0.0,
                "avg_latency_saved_ms": 0
            }

        no_guard_correct = sum(1 for r in paired_records if r["without_guardrail"].get("correct"))
        guard_correct = sum(1 for r in paired_records if r["with_guardrail"].get("correct"))

        no_guard_halluc = sum(1 for r in paired_records if r["without_guardrail"].get("hallucination"))
        guard_halluc = sum(1 for r in paired_records if r["with_guardrail"].get("hallucination"))

        no_guard_lat = sum(r["without_guardrail"].get("latency_ms", 0) for r in paired_records)
        guard_lat = sum(r["with_guardrail"].get("latency_ms", 0) for r in paired_records)

        no_guard_acc_pct = round((no_guard_correct / tot) * 100, 1)
        guard_acc_pct = round((guard_correct / tot) * 100, 1)

        no_guard_halluc_pct = round((no_guard_halluc / tot) * 100, 1)
        guard_halluc_pct = round((guard_halluc / tot) * 100, 1)

        return {
            "total_paired_tests": tot,
            "without_guardrail_accuracy_pct": no_guard_acc_pct,
            "with_guardrail_accuracy_pct": guard_acc_pct,
            "without_guardrail_hallucination_pct": no_guard_halluc_pct,
            "with_guardrail_hallucination_pct": guard_halluc_pct,
            "accuracy_delta_pct": round(guard_acc_pct - no_guard_acc_pct, 1),
            "hallucination_reduction_pct": round(no_guard_halluc_pct - guard_halluc_pct, 1),
            "avg_latency_saved_ms": int((no_guard_lat - guard_lat) / tot)
        }

    @staticmethod
    def calculate_statistics(values: list) -> dict:
        """
        Calculates standard statistical summary: mean, median, standard deviation,
        and 95% confidence interval for mean (normal approx).
        """
        if not values:
            return {
                "count": 0,
                "mean": 0.0,
                "median": 0.0,
                "std_dev": 0.0,
                "ci_95_lower": 0.0,
                "ci_95_upper": 0.0
            }
        
        numeric_vals = [float(v) for v in values if isinstance(v, (int, float))]
        n = len(numeric_vals)
        if n == 0:
            return {
                "count": 0,
                "mean": 0.0,
                "median": 0.0,
                "std_dev": 0.0,
                "ci_95_lower": 0.0,
                "ci_95_upper": 0.0
            }
            
        import statistics
        import math
        
        mean_val = round(statistics.mean(numeric_vals), 4)
        median_val = round(statistics.median(numeric_vals), 4)
        std_val = round(statistics.stdev(numeric_vals), 4) if n > 1 else 0.0
        
        # 95% Confidence Interval for the mean: mean +/- 1.96 * (std / sqrt(n))
        margin = 1.96 * (std_val / math.sqrt(n)) if n > 1 else 0.0
        ci_lower = round(mean_val - margin, 4)
        ci_upper = round(mean_val + margin, 4)
        
        return {
            "count": n,
            "mean": mean_val,
            "median": median_val,
            "std_dev": std_val,
            "ci_95_lower": ci_lower,
            "ci_95_upper": ci_upper
        }

    @classmethod
    def calculate_baseline_metrics(cls, records: list, model_name: str = None) -> dict:
        """
        Calculates Section 6 Baseline Performance metrics for a model's records:
        - Overall accuracy
        - Category accuracy
        - Hallucination rate
        - Retrieval success rate
        - Generation success rate
        - Average & median latency
        - Average token usage
        - Validation success rate
        """
        tot = len(records)
        m_name = model_name or (records[0].get("model", "unknown") if records else "unknown")
        if tot == 0:
            return {
                "model": m_name,
                "accuracy": 0.0,
                "accuracy_pct": 0.0,
                "hallucination_rate": 0.0,
                "hallucination_pct": 0.0,
                "retrieval_success_rate": 0.0,
                "retrieval_success": 0.0,
                "generation_success_rate": 0.0,
                "generation_success": 0.0,
                "validation_success_rate": 0.0,
                "average_latency": 0.0,
                "average_latency_ms": 0.0,
                "median_latency": None,
                "median_latency_ms": None,
                "average_token_usage": 0.0,
                "token_usage_breakdown": {"avg_input": 0.0, "avg_output": 0.0, "avg_total": 0.0},
                "grounding_rate": 0.0,
                "category_accuracy": {},
                "categories": {},
                "total_records": 0
            }

        # Execution status breakdown: PASSED, FAILED, ERROR, SKIPPED, UNVERIFIED
        def is_unexecuted_or_error(r):
            if r.get("execution_status") in ("ERROR", "SKIPPED"):
                return True
            # Legacy unexecuted records where generation never ran or response was empty with non-success status
            if r.get("generation_status") in ("unknown", "error", "timeout", "skipped"):
                if not str(r.get("response") or "").strip():
                    return True
            return False

        def is_record_passed(r):
            if is_unexecuted_or_error(r):
                return False
            if r.get("execution_status") == "PASSED":
                return True
            if r.get("execution_status") == "FAILED":
                return False
            if not r.get("correct"):
                return False
            # An empty response cannot pass if response text was provided
            if "response" in r and not str(r.get("response") or "").strip():
                return False
            return True

        passed_count = sum(1 for r in records if is_record_passed(r))
        error_count = sum(1 for r in records if r.get("execution_status") == "ERROR" or (is_unexecuted_or_error(r) and r.get("execution_status") != "SKIPPED"))
        skipped_count = sum(1 for r in records if r.get("execution_status") == "SKIPPED")
        failed_count = sum(
            1 for r in records
            if not is_record_passed(r) and not is_unexecuted_or_error(r)
        )
        unverified_count = sum(
            1 for r in records
            if r.get("is_verified") is False or ("response" in r and not str(r.get("response") or "").strip() and r.get("correct") is True)
        )

        # Denominator for accuracy explicitly excludes ERROR and SKIPPED tasks
        evaluated_count = passed_count + failed_count
        acc = round(passed_count / evaluated_count, 4) if evaluated_count > 0 else 0.0
        halluc_count = sum(1 for r in records if r.get("hallucination", False))
        
        # Retrieval success rate & IR precision/recall/F1 metrics
        retrieval_success_count = sum(1 for r in records if r.get("retrieval_success", False))
        retrieval_ir_metrics = cls.aggregate_retrieval_metrics(records)
        
        # Generation success rate (generation_status == 'success')
        gen_success_count = sum(1 for r in records if r.get("generation_status") == "success")
        
        # Validation success rate (validation_status == 'valid')
        val_success_count = sum(1 for r in records if r.get("validation_status") == "valid")
        
        # Latencies
        latencies = [r.get("latency_ms", 0) for r in records if "latency_ms" in r]
        avg_lat = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
        import statistics
        med_lat = round(float(statistics.median(latencies)), 2) if latencies else None

        # Token usage
        in_tokens = [r.get("input_tokens", 0) for r in records if "input_tokens" in r]
        out_tokens = [r.get("output_tokens", 0) for r in records if "output_tokens" in r]
        avg_in = round(sum(in_tokens) / len(in_tokens), 2) if in_tokens else 0.0
        avg_out = round(sum(out_tokens) / len(out_tokens), 2) if out_tokens else 0.0
        avg_total_tokens = round(avg_in + avg_out, 2)

        # Grounding rate (context_supported or not hallucination)
        grounding_count = sum(
            1 for r in records
            if (not r.get("hallucination", False)) and r.get("output_tests", {}).get("context_supported", {}).get("passed", True)
        )
        grounding_rate = round(grounding_count / tot, 4)

        # Categories
        cat_performance = cls.calculate_category_performance(records, model_name=m_name)

        halluc = round(halluc_count / tot, 4)
        ret_rate = round(retrieval_success_count / tot, 4)
        gen_rate = round(gen_success_count / tot, 4)
        val_rate = round(val_success_count / tot, 4)

        return {
            "model": m_name,
            "accuracy": acc,
            "accuracy_pct": round(acc * 100, 2),
            "passed_count": passed_count,
            "failed_count": failed_count,
            "error_count": error_count,
            "skipped_count": skipped_count,
            "unverified_count": unverified_count,
            "evaluated_count": evaluated_count,
            "error_rate": round(error_count / tot, 4) if tot > 0 else 0.0,
            "skipped_rate": round(skipped_count / tot, 4) if tot > 0 else 0.0,
            "hallucination_rate": halluc,
            "hallucination_pct": round(halluc * 100, 2),
            "retrieval_success_rate": ret_rate,
            "retrieval_success": ret_rate,
            "retrieval_metrics": retrieval_ir_metrics,
            "retrieval_macro_precision": retrieval_ir_metrics.get("macro_precision", 0.0),
            "retrieval_macro_recall": retrieval_ir_metrics.get("macro_recall", 0.0),
            "retrieval_macro_f1": retrieval_ir_metrics.get("macro_f1", 0.0),
            "generation_success_rate": gen_rate,
            "generation_success": gen_rate,
            "validation_success_rate": val_rate,
            "average_latency": avg_lat,
            "average_latency_ms": avg_lat,
            "median_latency": med_lat,
            "median_latency_ms": med_lat,
            "average_token_usage": avg_total_tokens,
            "token_usage_breakdown": {
                "avg_input": avg_in,
                "avg_output": avg_out,
                "avg_total": avg_total_tokens
            },
            "grounding_rate": grounding_rate,
            "category_accuracy": cat_performance.get("categories", {}),
            "categories": cat_performance.get("categories", {}),
            "total_records": tot
        }

    @staticmethod
    def calculate_category_performance(records: list, model_name: str = None) -> dict:
        """
        Calculates category-wise accuracy for the 7 standardized categories:
        Explanation, Code Retrieval, Dependency Understanding, Bug Analysis,
        Code Generation, Refactoring, RAG-Based Question.
        """
        standard_categories = [
            "Explanation",
            "Code Retrieval",
            "Dependency Understanding",
            "Bug Analysis",
            "Code Generation",
            "Refactoring",
            "RAG-Based Question"
        ]

        def normalize_cat(cat_str: str) -> str:
            if not cat_str:
                return "Explanation"
            c_low = cat_str.strip().lower()
            if "rag" in c_low:
                return "RAG-Based Question"
            for std in standard_categories:
                if std.lower() == c_low:
                    return std
            return cat_str

        cat_counts = {c: {"total": 0, "correct": 0} for c in standard_categories}
        for r in records:
            cat = normalize_cat(r.get("category", "Explanation"))
            if cat not in cat_counts:
                cat_counts[cat] = {"total": 0, "correct": 0}
            cat_counts[cat]["total"] += 1
            if r.get("correct", False):
                cat_counts[cat]["correct"] += 1

        cat_acc = {}
        for c in standard_categories:
            st = cat_counts.get(c, {"total": 0, "correct": 0})
            cat_acc[c] = round(st["correct"] / st["total"], 4) if st["total"] > 0 else 0.0

        for c, st in cat_counts.items():
            if c not in cat_acc:
                cat_acc[c] = round(st["correct"] / st["total"], 4) if st["total"] > 0 else 0.0

        m_name = model_name or (records[0].get("model", "unknown") if records else "unknown")
        return {
            "model": m_name,
            "categories": cat_acc
        }

    @staticmethod
    def calculate_difficulty_curve(records: list) -> dict:
        """
        Computes Section 12 empirical difficulty curve for Difficulty 1 to 5.
        Returns accuracy and statistics per difficulty level without assuming monotonic decrease.
        """
        curve = {}
        for lvl in range(1, 6):
            lvl_records = [r for r in records if r.get("difficulty", 1) == lvl]
            tot = len(lvl_records)
            correct = sum(1 for r in lvl_records if r.get("correct", False))
            halluc = sum(1 for r in lvl_records if r.get("hallucination", False))
            latencies = [r.get("latency_ms", 0) for r in lvl_records if "latency_ms" in r]
            avg_lat = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
            acc = round(correct / tot, 4) if tot > 0 else 0.0
            halluc_rate = round(halluc / tot, 4) if tot > 0 else 0.0
            curve[lvl] = {
                "difficulty": lvl,
                "total": tot,
                "correct": correct,
                "accuracy": acc,
                "accuracy_pct": round(acc * 100, 2),
                "hallucination_rate": halluc_rate,
                "hallucination_pct": round(halluc_rate * 100, 2),
                "avg_latency_ms": avg_lat
            }
        return curve

    @staticmethod
    def calculate_adversarial_vulnerabilities(records: list) -> dict:
        """
        Calculates Section 13 metrics for all 10 adversarial strategies.
        Guarantees presence of all strategies and their standard aliases.
        """
        strategy_aliases = {
            "cross_file_reasoning": "cross_file_reasoning",
            "dependency_traps": "dependency_traps",
            "dependency_trap": "dependency_traps",
            "multi_hop_reasoning": "multi_hop_reasoning",
            "distractor_information": "distractor_information",
            "distractor_info": "distractor_information",
            "ambiguous_code": "ambiguous_code",
            "context_overload": "context_overload",
            "conflicting_information": "conflicting_information",
            "conflicting_info": "conflicting_information",
            "code_modification_impact": "code_modification_impact",
            "rag_grounding_attacks": "rag_grounding_attacks",
            "rag_grounding_attack": "rag_grounding_attacks",
            "hidden_bug_scenarios": "hidden_bug_scenarios",
            "hidden_bug_scenario": "hidden_bug_scenarios"
        }

        canonical_strategies = [
            "cross_file_reasoning",
            "dependency_traps",
            "multi_hop_reasoning",
            "distractor_information",
            "ambiguous_code",
            "context_overload",
            "conflicting_information",
            "code_modification_impact",
            "rag_grounding_attacks",
            "hidden_bug_scenarios"
        ]

        metrics = {
            strat: {
                "adversarial_type": strat,
                "tests": 0,
                "correct": 0,
                "pass_rate": 0.0,
                "failure_rate": 0.0,
                "hallucination_rate": 0.0,
                "avg_difficulty": 0.0,
                "models_affected": 0,
                "affected_models_list": set(),
                "_diff_sum": 0,
                "_halluc_count": 0
            }
            for strat in canonical_strategies
        }

        for r in records:
            adv_raw = r.get("adversarial_type")
            if not adv_raw:
                continue
            canonical = strategy_aliases.get(str(adv_raw).strip().lower(), str(adv_raw).strip().lower())
            if canonical not in metrics:
                metrics[canonical] = {
                    "adversarial_type": canonical,
                    "tests": 0,
                    "correct": 0,
                    "pass_rate": 0.0,
                    "failure_rate": 0.0,
                    "hallucination_rate": 0.0,
                    "avg_difficulty": 0.0,
                    "models_affected": 0,
                    "affected_models_list": set(),
                    "_diff_sum": 0,
                    "_halluc_count": 0
                }
            m = metrics[canonical]
            m["tests"] += 1
            diff = r.get("difficulty", 1)
            m["_diff_sum"] += diff
            if r.get("correct", False):
                m["correct"] += 1
            else:
                m_name = r.get("model")
                if m_name:
                    m["affected_models_list"].add(m_name)
            if r.get("hallucination", False):
                m["_halluc_count"] += 1

        for strat, m in list(metrics.items()):
            tot = m["tests"]
            if tot > 0:
                p_rate = round(m["correct"] / tot, 4)
                f_rate = round(1.0 - p_rate, 4)
                h_rate = round(m["_halluc_count"] / tot, 4)
                avg_d = round(m["_diff_sum"] / tot, 2)
            else:
                p_rate = 0.0
                f_rate = 0.0
                h_rate = 0.0
                avg_d = 0.0
            m["pass_rate"] = p_rate
            m["failure_rate"] = f_rate
            m["hallucination_rate"] = h_rate
            m["avg_difficulty"] = avg_d
            m["models_affected"] = len(m["affected_models_list"])
            m["affected_models"] = list(m["affected_models_list"])
            if "affected_models_list" in m:
                del m["affected_models_list"]
            if "_diff_sum" in m:
                del m["_diff_sum"]
            if "_halluc_count" in m:
                del m["_halluc_count"]

        # Also populate alias keys for backwards compatibility with AdversarialAttackType enum constants
        alias_pairs = [
            ("distractor_info", "distractor_information"),
            ("conflicting_info", "conflicting_information"),
            ("hidden_bug_scenario", "hidden_bug_scenarios"),
            ("rag_grounding_attack", "rag_grounding_attacks"),
            ("dependency_trap", "dependency_traps")
        ]
        for alias_k, canonical_k in alias_pairs:
            if canonical_k in metrics:
                alias_copy = dict(metrics[canonical_k])
                alias_copy["adversarial_type"] = alias_k
                metrics[alias_k] = alias_copy

        return metrics

    @classmethod
    def calculate_guardrail_deltas_full(cls, records: list) -> dict:
        """
        Computes Section 15 Guardrail Comparison:
        Accuracy delta, Hallucination delta, Latency delta, Grounding delta.
        """
        paired_records = [r for r in records if "without_guardrail" in r and "with_guardrail" in r]
        tot = len(paired_records)
        if tot == 0:
            return {
                "total_paired_tests": 0,
                "without_guardrail": {
                    "accuracy": 0.0, "accuracy_pct": 0.0,
                    "hallucination_rate": 0.0, "hallucination_pct": 0.0,
                    "avg_latency_ms": 0.0, "grounding_rate": 0.0, "grounding_pct": 0.0
                },
                "with_guardrail": {
                    "accuracy": 0.0, "accuracy_pct": 0.0,
                    "hallucination_rate": 0.0, "hallucination_pct": 0.0,
                    "avg_latency_ms": 0.0, "grounding_rate": 0.0, "grounding_pct": 0.0
                },
                "deltas": {
                    "delta_accuracy": 0.0, "delta_accuracy_pct": 0.0,
                    "delta_hallucination": 0.0, "delta_hallucination_pct": 0.0,
                    "delta_latency_ms": 0.0,
                    "delta_grounding": 0.0, "delta_grounding_pct": 0.0
                },
                "tradeoff_analysis": "Insufficient paired evaluations to compute guardrail deltas."
            }

        no_guard_correct = sum(1 for r in paired_records if r["without_guardrail"].get("correct"))
        guard_correct = sum(1 for r in paired_records if r["with_guardrail"].get("correct"))

        no_guard_halluc = sum(1 for r in paired_records if r["without_guardrail"].get("hallucination"))
        guard_halluc = sum(1 for r in paired_records if r["with_guardrail"].get("hallucination"))

        no_guard_lat = sum(r["without_guardrail"].get("latency_ms", 0) for r in paired_records)
        guard_lat = sum(r["with_guardrail"].get("latency_ms", 0) for r in paired_records)

        def is_grounded(branch_dict):
            if branch_dict.get("hallucination", False):
                return False
            if branch_dict.get("context_supported") is False:
                return False
            return True

        no_guard_grounding = sum(1 for r in paired_records if is_grounded(r["without_guardrail"]))
        guard_grounding = sum(1 for r in paired_records if is_grounded(r["with_guardrail"]))

        no_acc = round(no_guard_correct / tot, 4)
        g_acc = round(guard_correct / tot, 4)

        no_halluc = round(no_guard_halluc / tot, 4)
        g_halluc = round(guard_halluc / tot, 4)

        no_lat_avg = round(no_guard_lat / tot, 1)
        g_lat_avg = round(guard_lat / tot, 1)

        no_ground = round(no_guard_grounding / tot, 4)
        g_ground = round(guard_grounding / tot, 4)

        d_acc = round(g_acc - no_acc, 4)
        d_halluc = round(g_halluc - no_halluc, 4)
        d_lat = round(g_lat_avg - no_lat_avg, 1)
        d_ground = round(g_ground - no_ground, 4)

        tradeoff = (
            f"Guardrails adjusted accuracy by {round(d_acc*100, 1)}% "
            f"and altered hallucination rate by {round(d_halluc*100, 1)}% "
            f"with an average latency difference of {d_lat}ms."
        )

        return {
            "total_paired_tests": tot,
            "without_guardrail": {
                "accuracy": no_acc,
                "accuracy_pct": round(no_acc * 100, 2),
                "hallucination_rate": no_halluc,
                "hallucination_pct": round(no_halluc * 100, 2),
                "avg_latency_ms": no_lat_avg,
                "grounding_rate": no_ground,
                "grounding_pct": round(no_ground * 100, 2)
            },
            "with_guardrail": {
                "accuracy": g_acc,
                "accuracy_pct": round(g_acc * 100, 2),
                "hallucination_rate": g_halluc,
                "hallucination_pct": round(g_halluc * 100, 2),
                "avg_latency_ms": g_lat_avg,
                "grounding_rate": g_ground,
                "grounding_pct": round(g_ground * 100, 2)
            },
            "deltas": {
                "delta_accuracy": d_acc,
                "delta_accuracy_pct": round(d_acc * 100, 2),
                "delta_hallucination": d_halluc,
                "delta_hallucination_pct": round(d_halluc * 100, 2),
                "delta_latency_ms": d_lat,
                "delta_grounding": d_ground,
                "delta_grounding_pct": round(d_ground * 100, 2)
            },
            "tradeoff_analysis": tradeoff
        }

    @staticmethod
    def calculate_robustness_score(
        accuracy: float = None,
        grounding: float = None,
        adversarial_robustness: float = None,
        difficulty_robustness: float = None,
        hallucination_resistance: float = None,
        weights: dict = None
    ) -> dict:
        """
        Section 19: Model Robustness Score.
        Robustness Score =
            w_acc * Accuracy +
            w_ground * Grounding +
            w_adv * Adversarial Robustness +
            w_diff * Difficulty Robustness +
            w_halluc * Hallucination Resistance

        Recalculates the composite score ONLY when all required components have valid evidence.
        Returns is_evaluable=False and robustness_score=None when evidence is missing.
        """
        default_weights = {
            "accuracy": 0.30,
            "grounding": 0.20,
            "adversarial_robustness": 0.20,
            "difficulty_robustness": 0.15,
            "hallucination_resistance": 0.15
        }
        w = weights or default_weights

        components_input = {
            "accuracy": accuracy,
            "grounding": grounding,
            "adversarial_robustness": adversarial_robustness,
            "difficulty_robustness": difficulty_robustness,
            "hallucination_resistance": hallucination_resistance
        }
        missing = [k for k, v in components_input.items() if v is None]
        if missing:
            return {
                "robustness_score": None,
                "robustness_score_pct": None,
                "is_evaluable": False,
                "status": "not_evaluated",
                "missing_components": missing,
                "reason": f"Missing required evidence for component(s): {', '.join(missing)}",
                "formula": "0.30*Accuracy + 0.20*Grounding + 0.20*AdversarialRobustness + 0.15*DifficultyRobustness + 0.15*HallucinationResistance",
                "weights": w,
                "components": components_input
            }

        w_sum = sum(w.values()) if sum(w.values()) > 0 else 1.0
        norm_w = {k: v / w_sum for k, v in w.items()}

        c_acc = max(0.0, min(1.0, float(accuracy)))
        c_ground = max(0.0, min(1.0, float(grounding)))
        c_adv = max(0.0, min(1.0, float(adversarial_robustness)))
        c_diff = max(0.0, min(1.0, float(difficulty_robustness)))
        c_halluc = max(0.0, min(1.0, float(hallucination_resistance)))

        score = (
            norm_w.get("accuracy", 0.3) * c_acc +
            norm_w.get("grounding", 0.2) * c_ground +
            norm_w.get("adversarial_robustness", 0.2) * c_adv +
            norm_w.get("difficulty_robustness", 0.15) * c_diff +
            norm_w.get("hallucination_resistance", 0.15) * c_halluc
        )

        return {
            "robustness_score": round(score, 4),
            "robustness_score_pct": round(score * 100, 2),
            "is_evaluable": True,
            "status": "evaluated",
            "formula": (
                f"{norm_w.get('accuracy', 0.3):.2f}*Accuracy + "
                f"{norm_w.get('grounding', 0.2):.2f}*Grounding + "
                f"{norm_w.get('adversarial_robustness', 0.2):.2f}*AdversarialRobustness + "
                f"{norm_w.get('difficulty_robustness', 0.15):.2f}*DifficultyRobustness + "
                f"{norm_w.get('hallucination_resistance', 0.15):.2f}*HallucinationResistance"
            ),
            "weights": norm_w,
            "components": {
                "accuracy": round(c_acc, 4),
                "grounding": round(c_ground, 4),
                "adversarial_robustness": round(c_adv, 4),
                "difficulty_robustness": round(c_diff, 4),
                "hallucination_resistance": round(c_halluc, 4)
            }
        }

