import os
import json
import time
import uuid
import numpy as np
from datetime import datetime, timezone
from typing import Dict, List, Set, Optional, Any, Tuple

class RetrievalMetricsCalculator:
    """
    Computes Information Retrieval (IR) metrics with standard IR denominator handling.
    
    Academic IR Standards Adhered To:
    - Precision@K: |Relevant ∩ Top-K| / K (denominator is strictly K; returning fewer files does not inflate score)
    - Recall@K: |Relevant ∩ Top-K| / |Expected| (0.0 if expected is empty)
    - F1@K: Harmonic mean of Precision@K and Recall@K
    - Reciprocal Rank (RR): 1 / rank of first relevant retrieved item (0.0 if none retrieved)
    - Mean Reciprocal Rank (MRR): Macro-averaged RR across all queries
    - Hit Rate@K (Success@K): 1.0 if at least one relevant document is in Top-K, else 0.0
    - Aggregation: Macro-averaged across queries (with micro-averages also computed for reference)
    """

    @staticmethod
    def normalize_filename(f: str) -> str:
        """Normalizes file path for fair cross-platform comparison."""
        if not f:
            return ""
        norm = str(f).replace("\\", "/").strip()
        while norm.startswith("./"):
            norm = norm[2:]
        if norm.startswith("/"):
            norm = norm[1:]
        return norm.lower()

    @classmethod
    def calculate_query_metrics(
        cls,
        expected_files: List[str],
        retrieved_files: List[str],
        k_values: Tuple[int, ...] = (1, 3, 5)
    ) -> Dict[str, Any]:
        """
        Computes retrieval metrics for a single query.
        
        Handles edge cases:
        - Empty retrieved list -> Precision=0, Recall=0, Hit=0, RR=0, status=FAILED_EMPTY_RETRIEVAL
        - Empty expected list -> Precision=0, Recall=0, Hit=0, RR=0, status=SKIPPED_EMPTY_GROUND_TRUTH
        - Duplicate citations -> Deduplicated while strictly preserving first-seen ranking order
        - Fewer retrieved than K -> Denominator is strictly K (standard IR cutoff)
        """
        # Deduplicate and normalize expected files
        norm_expected = set(cls.normalize_filename(ef) for ef in expected_files if ef)
        total_expected = len(norm_expected)

        # Deduplicate retrieved while preserving rank order
        seen = set()
        norm_retrieved = []
        for rf in retrieved_files:
            n = cls.normalize_filename(rf)
            if n and n not in seen:
                seen.add(n)
                norm_retrieved.append(n)

        results = {}

        # Calculate metrics for each K cutoff
        for k in k_values:
            top_k_retrieved = norm_retrieved[:k]
            relevant_retrieved = [f for f in top_k_retrieved if f in norm_expected]
            num_relevant = len(relevant_retrieved)

            # Precision@K: relevant retrieved in top K / K
            # Standard IR rule: Denominator is strictly the cutoff K
            precision = (num_relevant / k) if k > 0 else 0.0

            # Recall@K: relevant retrieved in top K / total expected
            if total_expected == 0:
                recall = 0.0
            else:
                recall = num_relevant / total_expected

            # F1@K: harmonic mean
            if precision + recall > 0:
                f1 = (2.0 * precision * recall) / (precision + recall)
            else:
                f1 = 0.0

            # Hit Rate@K: was at least one expected file found in top K?
            hit = 1.0 if num_relevant > 0 else 0.0

            results[f"precision_at_{k}"] = round(float(precision), 4)
            results[f"recall_at_{k}"] = round(float(recall), 4)
            results[f"f1_at_{k}"] = round(float(f1), 4)
            results[f"hit_rate_at_{k}"] = round(float(hit), 4)

        # Reciprocal Rank (RR): 1 / rank of first relevant item
        rr = 0.0
        first_hit_rank = None
        for rank, item in enumerate(norm_retrieved, 1):
            if item in norm_expected:
                rr = 1.0 / rank
                first_hit_rank = rank
                break

        results["reciprocal_rank"] = round(float(rr), 4)
        results["first_hit_rank"] = first_hit_rank
        results["num_expected"] = total_expected
        results["num_retrieved"] = len(norm_retrieved)

        # Detailed itemization for audit and explainability
        all_relevant = [f for f in norm_retrieved if f in norm_expected]
        results["relevant_retrieved_files"] = all_relevant
        results["retrieved_ranks"] = [
            {"rank": idx + 1, "file": f, "is_relevant": f in norm_expected}
            for idx, f in enumerate(norm_retrieved)
        ]

        # Execution status
        if total_expected == 0:
            results["status"] = "SKIPPED_EMPTY_GROUND_TRUTH"
        elif len(norm_retrieved) == 0:
            results["status"] = "FAILED_EMPTY_RETRIEVAL"
        elif first_hit_rank is not None:
            results["status"] = "PASSED"
        else:
            results["status"] = "FAILED_ZERO_HITS"

        return results

    @classmethod
    def aggregate_benchmark_metrics(
        cls,
        query_results: List[Dict[str, Any]],
        latencies_ms: List[float],
        service_errors: int = 0,
        unavailable_count: int = 0,
        k_values: Tuple[int, ...] = (1, 3, 5)
    ) -> Dict[str, Any]:
        """
        Aggregates metrics across the entire query set with latency distributions and micro-averages.
        Macro-averaging gives equal weight to each query.
        """
        total_queries = len(query_results)
        if total_queries == 0:
            empty_res = {
                "total_queries": 0,
                "aggregation_method": "macro_average_over_queries",
                "mrr": 0.0,
                "median_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "error_rate": 0.0,
                "unavailable_rate": 0.0
            }
            for k in k_values:
                empty_res[f"precision_at_{k}"] = 0.0
                empty_res[f"recall_at_{k}"] = 0.0
                empty_res[f"f1_at_{k}"] = 0.0
                empty_res[f"hit_rate_at_{k}"] = 0.0
            return empty_res

        agg = {
            "total_queries": total_queries,
            "aggregation_method": "macro_average_over_queries"
        }

        # 1. Macro averages
        for k in k_values:
            p_mean = sum(qr[f"precision_at_{k}"] for qr in query_results) / total_queries
            r_mean = sum(qr[f"recall_at_{k}"] for qr in query_results) / total_queries
            f_mean = sum(qr[f"f1_at_{k}"] for qr in query_results) / total_queries
            h_mean = sum(qr[f"hit_rate_at_{k}"] for qr in query_results) / total_queries

            agg[f"precision_at_{k}"] = round(float(p_mean), 4)
            agg[f"recall_at_{k}"] = round(float(r_mean), 4)
            agg[f"f1_at_{k}"] = round(float(f_mean), 4)
            agg[f"hit_rate_at_{k}"] = round(float(h_mean), 4)

        mrr = sum(qr["reciprocal_rank"] for qr in query_results) / total_queries
        agg["mrr"] = round(float(mrr), 4)

        # 2. Micro averages for cross-validation
        total_expected_sum = sum(qr.get("num_expected", 0) for qr in query_results)
        agg["micro_averages"] = {}
        for k in k_values:
            total_relevant_in_k = 0
            for qr in query_results:
                ranks = qr.get("retrieved_ranks", [])
                total_relevant_in_k += sum(1 for r in ranks[:k] if r.get("is_relevant"))

            micro_p = total_relevant_in_k / (total_queries * k) if (total_queries * k) > 0 else 0.0
            micro_r = total_relevant_in_k / total_expected_sum if total_expected_sum > 0 else 0.0
            agg["micro_averages"][f"micro_precision_at_{k}"] = round(float(micro_p), 4)
            agg["micro_averages"][f"micro_recall_at_{k}"] = round(float(micro_r), 4)

        # 3. Latencies
        valid_latencies = [float(lat) for lat in latencies_ms if lat >= 0]
        if valid_latencies:
            agg["median_latency_ms"] = round(float(np.median(valid_latencies)), 2)
            agg["p95_latency_ms"] = round(float(np.percentile(valid_latencies, 95)), 2)
        else:
            agg["median_latency_ms"] = 0.0
            agg["p95_latency_ms"] = 0.0

        # 4. Service rates
        agg["error_rate"] = round(float(service_errors / total_queries), 4)
        agg["unavailable_rate"] = round(float(unavailable_count / total_queries), 4)

        return agg


class ControlledRetrievalBenchmark:
    """
    Executes an academically defensible, reproducible controlled benchmark comparing:
    - Approach A: DevPilot Local Hybrid Retriever (BM25 + Dense Hashed/Neural + AST Dependencies).
    - Approach B: Sourcegraph-enhanced Code Search (when live indexed repository is available).

    Features:
    - Zero fabrication: Approach B is explicitly marked PENDING_SOURCEGRAPH_INSTANCE with 100% unavailable rate.
    - Full reproducibility: Saves raw per-question JSON records alongside aggregate summaries.
    - Regeneration consistency: Aggregates can be recomputed from per-question raw records.
    - Non-destructive: Historical evaluation benchmarks are never overwritten.
    """

    def __init__(
        self,
        retriever,
        sourcegraph_service,
        questions_path: Optional[str] = None,
        default_repo_id: str = "sample_project"
    ):
        self.retriever = retriever
        self.sg_service = sourcegraph_service
        self.default_repo_id = default_repo_id
        self.questions_path = questions_path or os.path.join(
            os.path.dirname(__file__), "questions.json"
        )

    def load_benchmark_questions(self) -> List[Dict[str, Any]]:
        """Loads fixed evaluation questions."""
        if not os.path.exists(self.questions_path):
            raise FileNotFoundError(f"Questions benchmark not found at: {self.questions_path}")
        with open(self.questions_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def audit_ground_truth(self, repo_root: Optional[str] = None) -> Dict[str, Any]:
        """
        Validates all 25 benchmark questions and expected_files labels.
        Checks:
        - Stable identifiers
        - Existence of expected files in target repository
        - Missing or duplicate labels
        - Flags questionable or generic queries for human review
        """
        questions = self.load_benchmark_questions()
        total_questions = len(questions)

        repo_files = set()
        if repo_root and os.path.exists(repo_root):
            for r, d, files in os.walk(repo_root):
                for fl in files:
                    rel = os.path.relpath(os.path.join(r, fl), repo_root)
                    repo_files.add(RetrievalMetricsCalculator.normalize_filename(rel))

        seen_ids = set()
        audit_issues = []
        audit_warnings = []
        verified_questions = []

        for idx, q in enumerate(questions):
            qid = q.get("id")
            cat = q.get("category", "Uncategorized")
            qtext = q.get("question", "")
            efs = q.get("expected_files", [])

            # Check ID
            if not qid:
                audit_issues.append({"index": idx, "error": "Missing question ID"})
            elif qid in seen_ids:
                audit_issues.append({"question_id": qid, "error": "Duplicate question ID"})
            seen_ids.add(qid)

            # Check expected files
            if not efs:
                audit_issues.append({"question_id": qid, "error": "Empty expected_files list"})

            missing_files = []
            duplicate_files = []
            seen_ef = set()
            for ef in efs:
                norm_ef = RetrievalMetricsCalculator.normalize_filename(ef)
                if norm_ef in seen_ef:
                    duplicate_files.append(ef)
                seen_ef.add(norm_ef)

                if repo_files and norm_ef not in repo_files:
                    missing_files.append(ef)

            if missing_files:
                audit_issues.append({"question_id": qid, "error": f"Missing repo files: {missing_files}"})
            if duplicate_files:
                audit_issues.append({"question_id": qid, "error": f"Duplicate expected labels: {duplicate_files}"})

            # Check for generic question phrasing (limitation review)
            lower_q = qtext.lower()
            if any(generic_phrase in lower_q for generic_phrase in ["in this function", "this module", "this api endpoint"]):
                audit_warnings.append({
                    "question_id": qid,
                    "question": qtext,
                    "expected_files": efs,
                    "limitation": "Question lacks specific function/module identifier; relies heavily on general context matching."
                })

            verified_questions.append({
                "id": qid,
                "category": cat,
                "question": qtext,
                "expected_files": efs,
                "expected_count": len(efs),
                "is_valid": len(missing_files) == 0 and len(duplicate_files) == 0 and len(efs) > 0
            })

        return {
            "dataset_path": self.questions_path,
            "total_questions": total_questions,
            "valid_questions_count": sum(1 for v in verified_questions if v["is_valid"]),
            "issues": audit_issues,
            "warnings_for_human_review": audit_warnings,
            "questions": verified_questions
        }

    def regenerate_summary_from_raw(
        self,
        raw_results: List[Dict[str, Any]],
        latencies_ms: Optional[List[float]] = None
    ) -> Dict[str, Any]:
        """
        Regenerates aggregate benchmark metrics directly from raw per-question records.
        Ensures mathematical consistency between raw data and summary report.
        """
        if latencies_ms is None:
            latencies_ms = [float(r.get("latency_ms", 0.0)) for r in raw_results]

        service_errors = sum(1 for r in raw_results if r.get("status") == "ERROR")
        unavailable_count = sum(1 for r in raw_results if r.get("status") == "UNAVAILABLE")

        return RetrievalMetricsCalculator.aggregate_benchmark_metrics(
            query_results=raw_results,
            latencies_ms=latencies_ms,
            service_errors=service_errors,
            unavailable_count=unavailable_count,
            k_values=(1, 3, 5)
        )

    def run_comparison(
        self,
        top_k: int = 5,
        repo_id: Optional[str] = None,
        save_results: bool = True,
        output_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes controlled comparison across all benchmark questions.
        Supports repository-scoped evaluation (repo_id).
        
        Strict Academic Evaluation Rules:
        1. Retrieval metrics are evaluated against ground truth expected_files.
        2. Precision@K uses standard cutoff K in denominator.
        3. If Sourcegraph is not accessible/indexed, marks Approach B as PENDING_SOURCEGRAPH_INSTANCE
           with explicit unavailable rate 1.0 (100%), with zero fabricated values.
        4. Saves reproducible per-question records without overwriting historical evaluations.
        """
        questions = self.load_benchmark_questions()
        total_questions = len(questions)
        target_repo_id = repo_id or self.default_repo_id
        run_timestamp = time.time()
        run_dt = datetime.now(timezone.utc).isoformat()
        run_id = f"retrieval_run_{int(run_timestamp)}_{uuid.uuid4().hex[:6]}"

        # Introspect embedding service
        emb_service = getattr(self.retriever, "embedding_service", None)
        if emb_service and hasattr(emb_service, "get_metadata"):
            embedding_metadata = emb_service.get_metadata()
        else:
            embedding_metadata = {
                "backend_type": "unknown",
                "is_neural": False,
                "status": "UNAVAILABLE",
                "model_name": "unknown",
                "dimension": 384
            }

        # -------------------------------------------------------------
        # 1. Evaluate Approach A: DevPilot Local Retriever
        # -------------------------------------------------------------
        results_a = []
        latencies_a = []
        errors_a = 0

        for q in questions:
            qid = q.get("id")
            cat = q.get("category", "General")
            q_text = q["question"]
            expected = q.get("expected_files", [])

            t0 = time.perf_counter()
            error_details = None
            try:
                retrieval_res = self.retriever.retrieve(q_text, repo_id=target_repo_id, top_k=top_k)
                retrieved = retrieval_res.get("retrieved_files", [])
            except Exception as e:
                errors_a += 1
                error_details = str(e)
                retrieved = []

            t_ms = (time.perf_counter() - t0) * 1000.0
            latencies_a.append(t_ms)

            q_metrics = RetrievalMetricsCalculator.calculate_query_metrics(
                expected_files=expected,
                retrieved_files=retrieved,
                k_values=(1, 3, 5)
            )
            q_metrics["question_id"] = qid
            q_metrics["category"] = cat
            q_metrics["question"] = q_text
            q_metrics["expected_files"] = expected
            q_metrics["retrieved_files"] = retrieved
            q_metrics["repository"] = target_repo_id
            q_metrics["latency_ms"] = round(t_ms, 2)
            if error_details:
                q_metrics["status"] = "ERROR"
                q_metrics["error_details"] = error_details
            else:
                q_metrics["error_details"] = None

            results_a.append(q_metrics)

        summary_a = RetrievalMetricsCalculator.aggregate_benchmark_metrics(
            query_results=results_a,
            latencies_ms=latencies_a,
            service_errors=errors_a,
            unavailable_count=0,
            k_values=(1, 3, 5)
        )
        summary_a["approach_name"] = "DevPilot Local Hybrid Retriever (BM25 + Dense + AST Dependencies)"
        summary_a["status"] = "COMPLETED"
        summary_a["repository_identifier"] = target_repo_id
        summary_a["embedding_backend"] = embedding_metadata.get("backend_type")

        # -------------------------------------------------------------
        # 2. Check Sourcegraph Connectivity for Approach B
        # -------------------------------------------------------------
        sg_status = self.sg_service.check_connectivity()
        is_sg_ready = bool(sg_status.get("status") == "READY" and sg_status.get("repo_accessible"))

        results_b = []
        latencies_b = []
        errors_b = 0

        if is_sg_ready:
            # Live Sourcegraph is configured and repo is indexed
            for q in questions:
                qid = q.get("id")
                cat = q.get("category", "General")
                q_text = q["question"]
                expected = q.get("expected_files", [])

                t0 = time.perf_counter()
                error_details = None
                try:
                    sg_res = self.sg_service.search_code(query=q_text, repo=target_repo_id, max_results=top_k)
                    if not sg_res.get("success"):
                        errors_b += 1
                        error_details = sg_res.get("error", "Sourcegraph search failed")
                        retrieved_b = []
                    else:
                        retrieved_b = [r["file"] for r in sg_res.get("results", [])]
                except Exception as e:
                    errors_b += 1
                    error_details = str(e)
                    retrieved_b = []

                t_ms = (time.perf_counter() - t0) * 1000.0
                latencies_b.append(t_ms)

                q_metrics = RetrievalMetricsCalculator.calculate_query_metrics(
                    expected_files=expected,
                    retrieved_files=retrieved_b,
                    k_values=(1, 3, 5)
                )
                q_metrics["question_id"] = qid
                q_metrics["category"] = cat
                q_metrics["question"] = q_text
                q_metrics["expected_files"] = expected
                q_metrics["retrieved_files"] = retrieved_b
                q_metrics["latency_ms"] = round(t_ms, 2)
                if error_details:
                    q_metrics["status"] = "ERROR"
                    q_metrics["error_details"] = error_details
                else:
                    q_metrics["error_details"] = None

                results_b.append(q_metrics)

            summary_b = RetrievalMetricsCalculator.aggregate_benchmark_metrics(
                query_results=results_b,
                latencies_ms=latencies_b,
                service_errors=errors_b,
                unavailable_count=0,
                k_values=(1, 3, 5)
            )
            summary_b["approach_name"] = "Sourcegraph-Enhanced Code Search"
            summary_b["status"] = "COMPLETED"
            summary_b["note"] = "Evaluated on live indexed Sourcegraph repository."
        else:
            # Sourcegraph is not configured or repo is not indexed
            summary_b = {
                "approach_name": "Sourcegraph-Enhanced Code Search",
                "status": "PENDING_SOURCEGRAPH_INSTANCE",
                "total_queries": total_questions,
                "precision_at_1": None,
                "precision_at_3": None,
                "precision_at_5": None,
                "recall_at_1": None,
                "recall_at_3": None,
                "recall_at_5": None,
                "f1_at_1": None,
                "f1_at_3": None,
                "f1_at_5": None,
                "mrr": None,
                "hit_rate_at_1": None,
                "hit_rate_at_3": None,
                "hit_rate_at_5": None,
                "median_latency_ms": None,
                "p95_latency_ms": None,
                "error_rate": 0.0,
                "unavailable_rate": 1.0,
                "note": (
                    f"Sourcegraph status: {sg_status.get('status')}. "
                    f"{sg_status.get('message')} "
                    "Target repository sample_project is not indexed on a remote Sourcegraph server. "
                    "Per academic evaluation integrity rules, metrics are marked PENDING rather than fabricated."
                )
            }

        comparison_report = {
            "run_id": run_id,
            "timestamp": run_timestamp,
            "timestamp_iso": run_dt,
            "benchmark_dataset": "backend/evaluation/questions.json",
            "dataset_version": "1.0.0",
            "total_benchmark_questions": total_questions,
            "embedding_backend": embedding_metadata,
            "retriever_configuration": {
                "top_k": top_k,
                "components": [
                    "vector_similarity",
                    "bm25_lexical_tokenization",
                    "symbol_exact_boost",
                    "dependency_graph_propagation"
                ]
            },
            "sourcegraph_environment": self.sg_service.to_dict(),
            "sourcegraph_connectivity": sg_status,
            "approach_a_local": summary_a,
            "approach_b_sourcegraph": summary_b,
            "detailed_queries_local": results_a,
            "detailed_queries_sourcegraph": results_b,
            "comparability_warning": (
                "Historical Phase 2C baseline contained preliminary test artifacts where len(retrieved) was used "
                "in place of standard IR cutoff K. Phase 2D enforces strict standard IR denominators (K=1, 3, 5). "
                "Direct percentage comparisons with Phase 2C preliminary files are labeled non-comparable."
            ),
            "evaluation_integrity_statement": (
                "Retrieval metrics are strictly calculated against ground-truth expected_files. "
                "Retrieval metrics are measured separately from generation accuracy. "
                "No values are fabricated when remote services are offline."
            )
        }

        # -------------------------------------------------------------
        # 3. Persist Reproducible Raw Results & Latest Pointer
        # -------------------------------------------------------------
        if save_results:
            target_dir = output_dir or os.path.join(
                os.path.dirname(__file__), "results", "retrieval_comparison"
            )
            os.makedirs(target_dir, exist_ok=True)

            # 1. Unique immutable historical run file
            run_file = os.path.join(target_dir, f"{run_id}.json")
            with open(run_file, "w", encoding="utf-8") as f:
                json.dump(comparison_report, f, indent=2)

            # 2. Latest pointer file
            latest_file = os.path.join(target_dir, "retrieval_comparison_latest.json")
            with open(latest_file, "w", encoding="utf-8") as f:
                json.dump(comparison_report, f, indent=2)

        return comparison_report
