import os
import json
import pytest
from app import app

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

def test_retrieval_comparison_endpoint(client):
    res = client.get("/api/evaluation/retrieval-comparison")
    assert res.status_code == 200
    data = res.get_json()

    assert "run_id" in data
    assert "timestamp_iso" in data
    assert "total_benchmark_questions" in data
    assert data["total_benchmark_questions"] == 25
    assert "embedding_backend" in data
    assert "approach_a_local" in data
    assert "approach_b_sourcegraph" in data

    # Verify Approach A
    app_a = data["approach_a_local"]
    assert app_a["status"] == "COMPLETED"
    assert "precision_at_1" in app_a
    assert "precision_at_3" in app_a
    assert "precision_at_5" in app_a
    assert "recall_at_5" in app_a
    assert "mrr" in app_a
    assert "hit_rate_at_5" in app_a

    # Verify Approach B
    app_b = data["approach_b_sourcegraph"]
    assert app_b["status"] == "PENDING_SOURCEGRAPH_INSTANCE"
    assert app_b["unavailable_rate"] == 1.0

def test_ground_truth_audit_endpoint(client):
    res = client.get("/api/evaluation/ground-truth-audit")
    assert res.status_code == 200
    data = res.get_json()

    assert data["total_questions"] == 25
    assert data["valid_questions_count"] == 25
    assert len(data["issues"]) == 0
    assert "warnings_for_human_review" in data
    assert "questions" in data
