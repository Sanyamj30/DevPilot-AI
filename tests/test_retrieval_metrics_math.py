"""
Tests for mathematical correctness, edge cases, and aggregation consistency
in RetrievalMetricsCalculator.

Independently hand-calculated test vectors verify:
- Precision@K with fixed integer cutoffs (K in {1, 3, 5}).
- Recall@K with variable ground truth cardinality.
- F1@K harmonic mean calculation and zero division protection.
- Mean Reciprocal Rank (MRR) for rank 1, 2, 3, 4, 5, and no-hit conditions.
- Hit Rate@K binary classification.
- Deduplication of retrieved candidates.
- Empty retrieval handling.
- Empty ground-truth handling.
- Macro vs. Micro aggregation across queries with heterogeneous expected file counts.
"""

import pytest
from backend.evaluation.retrieval_benchmark import RetrievalMetricsCalculator


def test_perfect_retrieval_single_target():
    """Single expected file retrieved at rank 1."""
    expected = ["services/auth_service.py"]
    retrieved = ["services/auth_service.py", "routes/auth.py", "models/user.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    # K=1: 1 relevant / 1 = 1.0; recall: 1 / 1 = 1.0; F1 = 1.0; hit = 1.0
    assert res["precision_at_1"] == 1.0
    assert res["recall_at_1"] == 1.0
    assert res["f1_at_1"] == 1.0
    assert res["hit_rate_at_1"] == 1.0

    # K=3: 1 relevant / 3 = 0.3333; recall: 1 / 1 = 1.0; F1 = 2*(1/3)*1 / (1/3 + 1) = 0.5
    assert res["precision_at_3"] == 0.3333
    assert res["recall_at_3"] == 1.0
    assert res["f1_at_3"] == 0.5
    assert res["hit_rate_at_3"] == 1.0

    # K=5: only 3 retrieved, denominator is 5: 1 relevant / 5 = 0.2000; recall: 1.0; F1 = 2*0.2*1 / 1.2 = 0.3333
    assert res["precision_at_5"] == 0.2000
    assert res["recall_at_5"] == 1.0
    assert res["f1_at_5"] == 0.3333
    assert res["hit_rate_at_5"] == 1.0

    # MRR: hit at rank 1 -> 1.0 / 1 = 1.0
    assert res["reciprocal_rank"] == 1.0
    assert res["first_hit_rank"] == 1
    assert res["status"] == "PASSED"


def test_retrieval_hit_at_rank_3():
    """Expected file retrieved at rank 3."""
    expected = ["models/user.py"]
    retrieved = ["routes/auth.py", "services/auth_service.py", "models/user.py", "app.py", "tests/test_auth.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    # K=1: 0 relevant -> P@1=0.0, R@1=0.0, Hit@1=0.0
    assert res["precision_at_1"] == 0.0
    assert res["recall_at_1"] == 0.0
    assert res["hit_rate_at_1"] == 0.0

    # K=3: 1 relevant / 3 -> P@3=0.3333, R@3=1.0, Hit@3=1.0
    assert res["precision_at_3"] == 0.3333
    assert res["recall_at_3"] == 1.0
    assert res["hit_rate_at_3"] == 1.0

    # K=5: 1 relevant / 5 -> P@5=0.2000, R@5=1.0, Hit@5=1.0
    assert res["precision_at_5"] == 0.2000
    assert res["recall_at_5"] == 1.0
    assert res["hit_rate_at_5"] == 1.0

    # MRR: hit at rank 3 -> 1.0 / 3 = 0.3333
    assert res["reciprocal_rank"] == 0.3333
    assert res["first_hit_rank"] == 3


def test_zero_hits_retrieval():
    """No expected files found in retrieved results."""
    expected = ["services/payment_service.py"]
    retrieved = ["routes/auth.py", "services/auth_service.py", "models/user.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    for k in (1, 3, 5):
        assert res[f"precision_at_{k}"] == 0.0
        assert res[f"recall_at_{k}"] == 0.0
        assert res[f"f1_at_{k}"] == 0.0
        assert res[f"hit_rate_at_{k}"] == 0.0

    assert res["reciprocal_rank"] == 0.0
    assert res["first_hit_rank"] is None
    assert res["status"] == "FAILED_ZERO_HITS"


def test_empty_retrieval():
    """Empty retrieved list handling."""
    expected = ["services/auth_service.py"]
    retrieved = []

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    for k in (1, 3, 5):
        assert res[f"precision_at_{k}"] == 0.0
        assert res[f"recall_at_{k}"] == 0.0
        assert res[f"f1_at_{k}"] == 0.0
        assert res[f"hit_rate_at_{k}"] == 0.0

    assert res["reciprocal_rank"] == 0.0
    assert res["first_hit_rank"] is None
    assert res["status"] == "FAILED_EMPTY_RETRIEVAL"


def test_empty_ground_truth():
    """Empty expected files list."""
    expected = []
    retrieved = ["services/auth_service.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    for k in (1, 3, 5):
        assert res[f"precision_at_{k}"] == 0.0
        assert res[f"recall_at_{k}"] == 0.0
        assert res[f"f1_at_{k}"] == 0.0
        assert res[f"hit_rate_at_{k}"] == 0.0

    assert res["status"] == "SKIPPED_EMPTY_GROUND_TRUTH"


def test_duplicate_retrieved_candidates_deduplication():
    """Duplicates in retrieved candidates must be deduplicated before metric calculation."""
    expected = ["models/user.py"]
    # models/user.py appears twice
    retrieved = ["models/user.py", "models/user.py", "routes/auth.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    # After deduplication: ["models/user.py", "routes/auth.py"] (length 2)
    assert res["num_retrieved"] == 2
    # At K=3, only 1 unique relevant item retrieved: 1 / 3 = 0.3333 (NOT 2 / 3)
    assert res["precision_at_3"] == 0.3333
    assert res["recall_at_3"] == 1.0


def test_fixed_cutoff_denominator_integrity():
    """
    CRITICAL AUDIT: Denominator for Precision@K MUST be fixed K, never len(retrieved).
    If only 1 file is retrieved at K=5, Precision@5 must be 1/5 = 0.2, not 1/1 = 1.0.
    """
    expected = ["services/auth_service.py"]
    retrieved = ["services/auth_service.py"]

    res = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    assert res["precision_at_1"] == 1.0
    assert res["precision_at_3"] == 0.3333  # 1 / 3
    assert res["precision_at_5"] == 0.2000  # 1 / 5, NOT 1.0


def test_macro_vs_micro_aggregation():
    """
    Tests macro and micro aggregation on a controlled 2-query benchmark.
    Query 1: expected 1 file, retrieved at rank 1 -> P@1=1.0, R@1=1.0, P@3=1/3, R@3=1.0
    Query 2: expected 3 files, retrieved 1 at rank 2 -> P@1=0.0, R@1=0.0, P@3=1/3, R@3=1/3

    Macro P@1 = (1.0 + 0.0) / 2 = 0.5000
    Macro R@1 = (1.0 + 0.0) / 2 = 0.5000
    Macro P@3 = (0.3333 + 0.3333) / 2 = 0.3333
    Macro R@3 = (1.0 + 0.3333) / 2 = 0.6667

    Micro P@1 = (1 relevant in top 1 across both) / (2 queries * 1) = 1 / 2 = 0.5000
    Micro R@1 = (1 relevant in top 1 across both) / (1 + 3 total expected) = 1 / 4 = 0.2500
    Micro P@3 = (2 relevant in top 3 across both) / (2 queries * 3) = 2 / 6 = 0.3333
    Micro R@3 = (2 relevant in top 3 across both) / (1 + 3 total expected) = 2 / 4 = 0.5000
    """
    q1 = RetrievalMetricsCalculator.calculate_query_metrics(
        expected_files=["fileA.py"],
        retrieved_files=["fileA.py", "fileX.py", "fileY.py"],
        k_values=(1, 3, 5)
    )
    q2 = RetrievalMetricsCalculator.calculate_query_metrics(
        expected_files=["fileB.py", "fileC.py", "fileD.py"],
        retrieved_files=["fileZ.py", "fileB.py", "fileW.py"],
        k_values=(1, 3, 5)
    )

    agg = RetrievalMetricsCalculator.aggregate_benchmark_metrics(
        query_results=[q1, q2],
        latencies_ms=[10.0, 20.0],
        service_errors=0,
        unavailable_count=0,
        k_values=(1, 3, 5)
    )

    assert agg["total_queries"] == 2
    # Macro averages
    assert agg["precision_at_1"] == 0.5000
    assert agg["recall_at_1"] == 0.5000
    assert agg["precision_at_3"] == 0.3333
    assert agg["recall_at_3"] == 0.6666
    assert agg["mrr"] == round((1.0 + 0.5) / 2, 4)  # (1/1 + 1/2) / 2 = 0.7500
    assert agg["median_latency_ms"] == 15.0

    # Micro averages
    assert agg["micro_averages"]["micro_precision_at_1"] == 0.5000
    assert agg["micro_averages"]["micro_recall_at_1"] == 0.2500
    assert agg["micro_averages"]["micro_precision_at_3"] == 0.3333
    assert agg["micro_averages"]["micro_recall_at_3"] == 0.5000
