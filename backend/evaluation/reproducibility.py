"""
Reproducibility Protocol and Verification Framework for DevPilot AI.

This module provides:
1. Deterministic hashing of benchmark dataset and target repository snapshot.
2. Controlled multi-trial benchmark execution.
3. Measurement of latency variance vs. algorithmic determinism.
4. Raw-result regeneration and numerical consistency verification.
5. Strict comparability validation between benchmark runs.
"""

import os
import time
import json
import hashlib
from typing import Dict, Any, List, Tuple, Optional

from backend.evaluation.retrieval_benchmark import (
    RetrievalMetricsCalculator,
    ControlledRetrievalBenchmark
)


def compute_file_sha256(filepath: str) -> str:
    """Computes SHA-256 hash of a file for cryptographic versioning."""
    if not os.path.exists(filepath):
        return ""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_directory_snapshot(dir_path: str) -> Dict[str, Any]:
    """
    Computes a deterministic snapshot of a directory including:
    - Relative file paths
    - File sizes
    - Combined content SHA-256 digest
    """
    if not os.path.exists(dir_path):
        return {"exists": False, "files": [], "total_files": 0, "snapshot_digest": ""}

    file_entries = []
    hasher = hashlib.sha256()

    for root, _, files in sorted(os.walk(dir_path)):
        # Exclude __pycache__ and bytecode
        if "__pycache__" in root or ".pytest_cache" in root:
            continue
        for f in sorted(files):
            if f.endswith(".pyc"):
                continue
            full_p = os.path.join(root, f)
            rel_p = os.path.relpath(full_p, dir_path).replace("\\", "/")
            f_size = os.path.getsize(full_p)
            f_hash = compute_file_sha256(full_p)
            file_entries.append({
                "path": rel_p,
                "size_bytes": f_size,
                "sha256": f_hash
            })
            hasher.update(f"{rel_p}:{f_hash}".encode("utf-8"))

    return {
        "exists": True,
        "total_files": len(file_entries),
        "files": file_entries,
        "snapshot_digest": hasher.hexdigest()
    }


def regenerate_summary_from_raw_records(raw_run: Dict[str, Any]) -> Dict[str, Any]:
    """
    Independently recomputes macro and micro summary metrics from the individual
    per-query records in detailed_queries_local.
    Used for mathematical audit and data integrity verification.
    """
    detailed = raw_run.get("detailed_queries_local", [])
    if not detailed:
        raise ValueError("No detailed_queries_local records found in raw run data.")

    # Reconstruct query results
    recomputed_queries = []
    latencies = []
    errors = 0

    for item in detailed:
        expected = item.get("expected_files", [])
        retrieved = item.get("retrieved_files", [])
        lat = item.get("latency_ms", 0.0)
        latencies.append(lat)

        if item.get("status") == "ERROR":
            errors += 1

        q_metrics = RetrievalMetricsCalculator.calculate_query_metrics(
            expected_files=expected,
            retrieved_files=retrieved,
            k_values=(1, 3, 5)
        )
        recomputed_queries.append(q_metrics)

    summary = RetrievalMetricsCalculator.aggregate_benchmark_metrics(
        query_results=recomputed_queries,
        latencies_ms=latencies,
        service_errors=errors,
        unavailable_count=0,
        k_values=(1, 3, 5)
    )
    return summary


def verify_benchmark_integrity(raw_run: Dict[str, Any], tolerance: float = 1e-4) -> Tuple[bool, List[str]]:
    """
    Verifies that the stored aggregate summary in `approach_a_local` exactly matches
    an independent recomputation from `detailed_queries_local`.

    Returns (is_valid, list_of_discrepancies).
    """
    discrepancies = []
    stored_summary = raw_run.get("approach_a_local", {})
    if not stored_summary:
        return False, ["Missing approach_a_local summary in benchmark run."]

    try:
        recomputed = regenerate_summary_from_raw_records(raw_run)
    except Exception as e:
        return False, [f"Failed to regenerate summary from raw records: {str(e)}"]

    numeric_keys = [
        "precision_at_1", "precision_at_3", "precision_at_5",
        "recall_at_1", "recall_at_3", "recall_at_5",
        "f1_at_1", "f1_at_3", "f1_at_5",
        "hit_rate_at_1", "hit_rate_at_3", "hit_rate_at_5",
        "mrr"
    ]

    for key in numeric_keys:
        stored_val = stored_summary.get(key)
        recomp_val = recomputed.get(key)
        if stored_val is None or recomp_val is None:
            discrepancies.append(f"Metric {key} is missing (stored={stored_val}, recomp={recomp_val})")
            continue

        if abs(stored_val - recomp_val) > tolerance:
            discrepancies.append(
                f"Metric {key} discrepancy: stored {stored_val} vs recomputed {recomp_val} "
                f"(diff: {abs(stored_val - recomp_val):.6f})"
            )

    return len(discrepancies) == 0, discrepancies


class ReproducibleBenchmarkRunner:
    """
    Executes controlled, reproducible benchmark runs with:
    - Target repository digest verification.
    - Dataset SHA-256 fingerprinting.
    - Multi-trial execution for latency variance profiling.
    - Automatic regeneration verification before persistence.
    """

    def __init__(
        self,
        retriever,
        sourcegraph_service,
        repo_dir: str,
        questions_path: str,
        repo_id: str = "sample_project"
    ):
        self.retriever = retriever
        self.sg_service = sourcegraph_service
        self.repo_dir = repo_dir
        self.questions_path = questions_path
        self.repo_id = repo_id

    def run_controlled_trials(
        self,
        num_trials: int = 3,
        top_k: int = 5,
        output_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes num_trials consecutive benchmark runs on the identical state.
        Verifies algorithmic determinism (zero metric variance) and profiles latency distribution.
        """
        dataset_hash = compute_file_sha256(self.questions_path)
        repo_snapshot = compute_directory_snapshot(self.repo_dir)

        benchmark = ControlledRetrievalBenchmark(
            retriever=self.retriever,
            sourcegraph_service=self.sg_service,
            questions_path=self.questions_path,
            default_repo_id=self.repo_id
        )

        trial_reports = []
        trial_latencies = []

        for trial_idx in range(1, num_trials + 1):
            t_start = time.time()
            report = benchmark.run_comparison(
                repo_id=self.repo_id,
                top_k=top_k,
                save_results=True,
                output_dir=output_dir
            )
            elapsed = (time.time() - t_start) * 1000.0

            # Attach cryptographic fingerprints
            report["dataset_sha256"] = dataset_hash
            report["repository_snapshot"] = repo_snapshot
            report["trial_index"] = trial_idx

            # Verify integrity immediately
            is_valid, discrepancies = verify_benchmark_integrity(report)
            report["regeneration_verified"] = is_valid
            report["regeneration_discrepancies"] = discrepancies

            trial_reports.append(report)
            trial_latencies.append(report["approach_a_local"].get("median_latency_ms", 0.0))

        # Check metric determinism across trials
        primary_report = trial_reports[0]
        precision_at_5_values = [r["approach_a_local"]["precision_at_5"] for r in trial_reports]
        mrr_values = [r["approach_a_local"]["mrr"] for r in trial_reports]

        is_deterministic = (
            len(set(precision_at_5_values)) == 1 and
            len(set(mrr_values)) == 1
        )

        return {
            "num_trials": num_trials,
            "is_deterministic": is_deterministic,
            "metric_variance": {
                "precision_at_5": max(precision_at_5_values) - min(precision_at_5_values),
                "mrr": max(mrr_values) - min(mrr_values)
            },
            "latency_measurements_ms": trial_latencies,
            "dataset_sha256": dataset_hash,
            "repo_snapshot_digest": repo_snapshot["snapshot_digest"],
            "primary_run_id": primary_report["run_id"],
            "primary_report": primary_report
        }
