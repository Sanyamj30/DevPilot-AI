"""
Tests for Reproducibility Protocol, Snapshot Fingerprinting, and Summary Regeneration.
"""

import os
import json
import pytest

from backend.evaluation.reproducibility import (
    compute_file_sha256,
    compute_directory_snapshot,
    regenerate_summary_from_raw_records,
    verify_benchmark_integrity
)
from backend.services.code_service import CodeService
from backend.rag.retriever import CodeRetriever
from backend.rag.embeddings import EmbeddingService
from backend.rag.vector_store import VectorStore
from backend.services.sourcegraph_service import SourcegraphService


def test_dataset_sha256_computation():
    """Verifies cryptographic hash computation for benchmark datasets."""
    dataset_path = os.path.join("backend", "evaluation", "questions.json")
    assert os.path.exists(dataset_path)

    sha = compute_file_sha256(dataset_path)
    assert len(sha) == 64
    assert all(c in "0123456789abcdef" for c in sha)

    # Identical content yields identical hash
    sha2 = compute_file_sha256(dataset_path)
    assert sha == sha2


def test_directory_snapshot():
    """Verifies directory snapshot creation on sample_project."""
    repo_path = os.path.join("test_projects", "sample_project")
    assert os.path.exists(repo_path)

    snap = compute_directory_snapshot(repo_path)
    assert snap["exists"] is True
    assert snap["total_files"] >= 10
    assert len(snap["snapshot_digest"]) == 64
    # Ensure bytecode is excluded
    for f in snap["files"]:
        assert not f["path"].endswith(".pyc")
        assert "__pycache__" not in f["path"]


def test_historical_benchmark_regeneration_integrity():
    """
    Tests that the historical benchmark record (retrieval_run_1793509676_7c84ac.json)
    satisfies 100% numerical consistency when its aggregate metrics are recomputed
    from the raw per-query detailed_queries_local array.
    """
    run_file = os.path.join(
        "backend", "evaluation", "results", "retrieval_comparison",
        "retrieval_run_1793509676_7c84ac.json"
    )
    assert os.path.exists(run_file), "Historical benchmark file must exist."

    with open(run_file, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    is_valid, discrepancies = verify_benchmark_integrity(raw_data)
    assert is_valid, f"Historical benchmark integrity check failed: {discrepancies}"
    assert len(discrepancies) == 0


def test_live_benchmark_reproducibility_and_determinism():
    """
    Runs a live retrieval benchmark on sample_project, tests regeneration integrity,
    and asserts numerical stability.
    """
    sample_repo = os.path.abspath(os.path.join("test_projects", "sample_project"))
    code_service = CodeService()
    ingest_res = code_service.ingest_directory(sample_repo, repo_id="sample_project")
    assert ingest_res["total_files"] > 0

    embedding_service = code_service.embedding_service
    vector_store = code_service.vector_store
    sg_service = SourcegraphService()
    retriever = CodeRetriever(embedding_service, vector_store, sg_service)

    from backend.evaluation.reproducibility import ReproducibleBenchmarkRunner

    questions_path = os.path.join("backend", "evaluation", "questions.json")
    runner = ReproducibleBenchmarkRunner(
        retriever=retriever,
        sourcegraph_service=sg_service,
        repo_dir=sample_repo,
        questions_path=questions_path,
        repo_id="sample_project"
    )

    trial_res = runner.run_controlled_trials(num_trials=2, top_k=5)

    assert trial_res["num_trials"] == 2
    assert trial_res["is_deterministic"] is True
    assert trial_res["metric_variance"]["precision_at_5"] == 0.0
    assert trial_res["metric_variance"]["mrr"] == 0.0
    assert trial_res["primary_report"]["regeneration_verified"] is True
