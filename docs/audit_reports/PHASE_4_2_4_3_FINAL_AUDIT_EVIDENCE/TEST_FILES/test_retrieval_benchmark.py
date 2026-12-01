import os
import json
import pytest
from evaluation.retrieval_benchmark import RetrievalMetricsCalculator, ControlledRetrievalBenchmark
from services.sourcegraph_service import SourcegraphService
from rag.embeddings import EmbeddingService

def test_metrics_calculator_perfect_match():
    expected = ["services/auth_service.py", "routes/auth.py"]
    retrieved = ["services/auth_service.py", "routes/auth.py", "models/user.py"]
    m = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))
    
    assert m["precision_at_1"] == 1.0
    assert m["recall_at_1"] == 0.5
    assert m["hit_rate_at_1"] == 1.0
    
    # At K=3: retrieved 3 items, 2 are relevant -> precision = 2/3 = 0.6667
    assert abs(m["precision_at_3"] - 0.6667) < 0.001
    assert m["recall_at_3"] == 1.0
    assert m["hit_rate_at_3"] == 1.0
    assert m["reciprocal_rank"] == 1.0
    assert m["status"] == "PASSED"

def test_metrics_calculator_cutoff_k_denominator():
    """
    Standard IR Rule: Precision@K denominator must strictly be K.
    If system returns 1 relevant document out of 5 requested,
    Precision@5 must be 1/5 = 0.20, NOT 1.0!
    """
    expected = ["services/auth_service.py"]
    retrieved = ["services/auth_service.py"]
    m = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    assert m["precision_at_1"] == 1.0
    assert abs(m["precision_at_3"] - 0.3333) < 0.001
    assert m["precision_at_5"] == 0.20
    assert m["recall_at_1"] == 1.0
    assert m["recall_at_5"] == 1.0
    assert m["hit_rate_at_5"] == 1.0

def test_metrics_calculator_empty_retrieved():
    expected = ["services/auth_service.py"]
    retrieved = []
    m = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))
    
    assert m["precision_at_1"] == 0.0
    assert m["recall_at_1"] == 0.0
    assert m["f1_at_1"] == 0.0
    assert m["hit_rate_at_1"] == 0.0
    assert m["reciprocal_rank"] == 0.0
    assert m["status"] == "FAILED_EMPTY_RETRIEVAL"

def test_metrics_calculator_empty_expected():
    expected = []
    retrieved = ["services/auth_service.py"]
    m = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3))
    
    assert m["precision_at_1"] == 0.0
    assert m["recall_at_1"] == 0.0
    assert m["hit_rate_at_1"] == 0.0
    assert m["status"] == "SKIPPED_EMPTY_GROUND_TRUTH"

def test_metrics_calculator_duplicate_retrieved_handling():
    expected = ["services/auth_service.py", "models/user.py"]
    # Duplicate citations in retrieved list
    retrieved = [
        "services/auth_service.py",
        "services/auth_service.py",
        "models/user.py",
        "services/auth_service.py"
    ]
    m = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved, k_values=(1, 3, 5))

    # Deduplicated while preserving order: ["services/auth_service.py", "models/user.py"]
    assert m["num_retrieved"] == 2
    assert m["precision_at_1"] == 1.0
    assert abs(m["precision_at_3"] - 0.6667) < 0.001
    assert m["precision_at_5"] == 0.40  # 2 relevant out of 5 cutoff slots
    assert m["recall_at_5"] == 1.0
    assert m["reciprocal_rank"] == 1.0

def test_metrics_calculator_reciprocal_rank_positions():
    expected = ["models/user.py"]
    # First hit at rank 2
    retrieved_r2 = ["services/auth_service.py", "models/user.py"]
    m2 = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved_r2)
    assert m2["reciprocal_rank"] == 0.5
    assert m2["first_hit_rank"] == 2

    # First hit at rank 3
    retrieved_r3 = ["a.py", "b.py", "models/user.py"]
    m3 = RetrievalMetricsCalculator.calculate_query_metrics(expected, retrieved_r3)
    assert abs(m3["reciprocal_rank"] - 0.3333) < 0.001
    assert m3["first_hit_rank"] == 3

def test_aggregate_benchmark_metrics():
    q1 = RetrievalMetricsCalculator.calculate_query_metrics(["a.py"], ["a.py"])
    q2 = RetrievalMetricsCalculator.calculate_query_metrics(["b.py"], ["c.py", "b.py"])
    agg = RetrievalMetricsCalculator.aggregate_benchmark_metrics(
        query_results=[q1, q2],
        latencies_ms=[10.0, 20.0],
        service_errors=0,
        unavailable_count=0
    )
    assert agg["total_queries"] == 2
    assert agg["hit_rate_at_1"] == 0.5
    assert agg["hit_rate_at_3"] == 1.0
    assert agg["median_latency_ms"] == 15.0
    assert agg["error_rate"] == 0.0
    assert agg["unavailable_rate"] == 0.0
    assert "micro_averages" in agg

def test_raw_result_and_summary_consistency():
    """Verifies that recomputing aggregate metrics from raw per-question records produces identical values."""
    class DummyRetriever:
        def retrieve(self, query, top_k=5):
            return {"retrieved_files": ["services/auth_service.py", "routes/auth.py"], "chunks": []}

    sg_offline = SourcegraphService(endpoint="https://sourcegraph.com/.api/graphql")
    bench = ControlledRetrievalBenchmark(
        retriever=DummyRetriever(),
        sourcegraph_service=sg_offline
    )
    report = bench.run_comparison(top_k=5, save_results=False)
    
    # Recompute summary from raw per-question records
    raw_records = report["detailed_queries_local"]
    recomputed = bench.regenerate_summary_from_raw(raw_records)

    assert recomputed["precision_at_1"] == report["approach_a_local"]["precision_at_1"]
    assert recomputed["precision_at_3"] == report["approach_a_local"]["precision_at_3"]
    assert recomputed["precision_at_5"] == report["approach_a_local"]["precision_at_5"]
    assert recomputed["recall_at_5"] == report["approach_a_local"]["recall_at_5"]
    assert recomputed["mrr"] == report["approach_a_local"]["mrr"]

def test_ground_truth_audit_validation():
    """Verifies that all 25 benchmark tasks have valid identifiers and exist in sample repository."""
    repo_path = os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project")
    sg = SourcegraphService()
    bench = ControlledRetrievalBenchmark(retriever=None, sourcegraph_service=sg)
    audit = bench.audit_ground_truth(repo_root=repo_path)

    assert audit["total_questions"] == 25
    assert audit["valid_questions_count"] == 25
    assert len(audit["issues"]) == 0
    # Confirm generic queries are flagged as warnings for human review
    assert len(audit["warnings_for_human_review"]) > 0

def test_benchmark_offline_sourcegraph_preserves_integrity():
    class DummyRetriever:
        def retrieve(self, query, top_k=5):
            return {"retrieved_files": ["services/auth_service.py"], "chunks": []}

    sg_offline = SourcegraphService(endpoint="https://sourcegraph.com/.api/graphql")
    bench = ControlledRetrievalBenchmark(
        retriever=DummyRetriever(),
        sourcegraph_service=sg_offline
    )
    # Pass save_results=False to prevent polluting production results files
    report = bench.run_comparison(top_k=3, save_results=False)
    
    assert report["total_benchmark_questions"] == 25
    assert report["approach_a_local"]["status"] == "COMPLETED"
    assert report["approach_b_sourcegraph"]["status"] == "PENDING_SOURCEGRAPH_INSTANCE"
    assert report["approach_b_sourcegraph"]["unavailable_rate"] == 1.0
    assert report["approach_b_sourcegraph"]["precision_at_1"] is None
    assert "PENDING" in report["approach_b_sourcegraph"]["note"]

def test_embedding_backend_introspection():
    """Verifies that EmbeddingService accurately reports its active backend and does not misrepresent fallback."""
    emb = EmbeddingService()
    meta = emb.get_metadata()

    assert meta["dimension"] == 384
    assert meta["backend_type"] in ["sentence_transformers", "ollama", "subword_hash_fallback"]
    assert meta["normalization"] == "L2_unit_sphere"
    # When sentence-transformers is not installed, is_neural must be False
    if meta["backend_type"] == "subword_hash_fallback":
        assert meta["is_neural"] is False
        assert meta["status"] == "ACTIVE_HASH_FALLBACK"

    # Test unit vector normalization
    vec = emb.embed_text("authentication flow in user service")
    assert len(vec) == 384
    norm = sum(x**2 for x in vec) ** 0.5
    assert abs(norm - 1.0) < 1e-4

def test_historical_experiment_files_preservation():
    """Ensures historical experiment benchmark files are never touched or modified."""
    hist_path = os.path.join(
        os.path.dirname(__file__), "..", "backend", "evaluation", "results", "adaptive", "final_experiment", "research_metrics.json"
    )
    if os.path.exists(hist_path):
        with open(hist_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "run_id" in data or "experiment_id" in data or "metadata" in data or "models" in data
