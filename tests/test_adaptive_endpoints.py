import sys
import os
import json
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from app import app, active_adaptive_runs

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

# ==============================================================================
# Adaptive Evaluation REST Endpoints
# ==============================================================================

def test_adaptive_generate_test_preview(client):
    """Validates /api/adaptive/generate-test synthesizes an assessable adaptive test."""
    payload = {
        "category": "Dependency Understanding",
        "difficulty": 4,
        "attack_type": "code_modification_impact"
    }
    res = client.post("/api/adaptive/generate-test", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert data["category"] == "Dependency Understanding"
    assert data["difficulty"] == 4
    assert data["adversarial_type"] == "code_modification_impact"
    assert "models/user.py" in data["expected_files"]
    assert data["is_adaptive"] is True


def test_adaptive_results_endpoint(client):
    """Validates /api/adaptive/results returns rounds data for a queried model."""
    res = client.get("/api/adaptive/results?model=qwen2.5-coder:1.5b")
    assert res.status_code == 200
    data = res.get_json()
    assert "model" in data
    assert "rounds" in data
    assert len(data["rounds"]) >= 1


def test_adaptive_report_endpoint(client):
    """Validates /api/adaptive/report returns structured report and markdown."""
    res = client.get("/api/adaptive/report?model=qwen2.5-coder:1.5b")
    assert res.status_code == 200
    data = res.get_json()
    assert "report" in data
    assert "markdown" in data
    assert "primary_research_question" in data["report"]["research_questions_evaluation"]
    assert "difficulty_progression" in data["report"]
    assert "adversarial_vulnerabilities" in data["report"]


def test_adaptive_weaknesses_endpoint(client):
    """Validates /api/adaptive/weaknesses returns analyzed model and general weaknesses."""
    res = client.get("/api/adaptive/weaknesses")
    assert res.status_code == 200
    data = res.get_json()
    assert "total_tasks_analyzed" in data
    assert "model_specific_weaknesses" in data
    assert "general_weaknesses" in data


def test_adaptive_start_endpoint_mocked(client, monkeypatch):
    """Validates /api/adaptive/start triggers the adaptive evaluation loop."""
    from app import adaptive_engine
    def mock_loop(model_name, max_rounds):
        return {
            "model": model_name,
            "total_rounds": max_rounds,
            "static_accuracy_pct": 84.0,
            "adaptive_final_accuracy_pct": 60.0,
            "rounds": []
        }
    monkeypatch.setattr(adaptive_engine, "run_adaptive_evaluation_loop", mock_loop)

    res = client.post("/api/adaptive/start", json={"model": "qwen2.5-coder:1.5b", "max_rounds": 2})
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "success"
    assert data["summary"]["total_rounds"] == 2


def test_adaptive_runs_list_endpoint(client):
    """Validates /api/adaptive/runs returns available runs for the dashboard selector."""
    res = client.get("/api/adaptive/runs")
    assert res.status_code == 200
    data = res.get_json()
    assert "runs" in data
    assert isinstance(data["runs"], list)
    if len(data["runs"]) > 0:
        run = data["runs"][0]
        assert "run_id" in run
        assert "model" in run
        assert "status" in run
        assert "total_rounds" in run


def test_adaptive_status_endpoint(client):
    """Validates /api/adaptive/status/<run_id> returns progress and current stage."""
    # Test existing run
    res = client.get("/api/adaptive/status/run_20261006_010841_153aba")
    assert res.status_code == 200
    data = res.get_json()
    assert data["run_id"] == "run_20261006_010841_153aba"
    assert data["status"] in ["completed", "running"]
    assert "current_stage" in data
    assert "completed_tests" in data
    assert "total_tests" in data

    # Test unknown run returns 404
    res_unknown = client.get("/api/adaptive/status/non_existent_run_999")
    assert res_unknown.status_code == 404


def test_adaptive_results_with_run_id(client):
    """Validates /api/adaptive/results/<run_id> returns summary and research metrics."""
    res = client.get("/api/adaptive/results/run_20261006_010841_153aba")
    assert res.status_code == 200
    data = res.get_json()
    assert "rounds" in data or "baseline" in data
    assert "model" in data


def test_adaptive_lineage_endpoint(client):
    """Validates /api/adaptive/lineage/<run_id> returns causal graph records."""
    res = client.get("/api/adaptive/lineage/run_20261006_010841_153aba")
    assert res.status_code == 200
    data = res.get_json()
    assert isinstance(data, list)
    if len(data) > 0:
        node = data[0]
        assert "test_id" in node
        assert "parent_id" in node
        assert "adversarial_type" in node


def test_adaptive_report_with_run_id(client):
    """Validates /api/adaptive/report/<run_id> returns markdown and metric dictionary."""
    res = client.get("/api/adaptive/report/run_20261006_010841_153aba")
    assert res.status_code == 200
    data = res.get_json()
    assert "markdown" in data
    assert "report" in data
    assert "# DevPilot Adaptive Adversarial Evaluation Report" in data["markdown"]


def test_adaptive_download_endpoints(client):
    """Validates /api/adaptive/download/<run_id>/<filename> for artifacts and security."""
    # Allowed artifact download
    res_md = client.get("/api/adaptive/download/run_20261006_010841_153aba/research_report.md")
    assert res_md.status_code == 200
    assert "text/markdown" in res_md.content_type

    res_csv = client.get("/api/adaptive/download/run_20261006_010841_153aba/model_metrics.csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.content_type

    # Disallowed file request rejected
    res_bad = client.get("/api/adaptive/download/run_20261006_010841_153aba/malicious.exe")
    assert res_bad.status_code == 400

    # Non-existent run download returns 404
    res_missing = client.get("/api/adaptive/download/non_existent_run/research_report.md")
    assert res_missing.status_code == 404


def test_active_run_in_memory_tracking(client, monkeypatch):
    """Validates live in-memory status tracking during a run."""
    from app import adaptive_engine
    def mock_loop(model_name, max_rounds):
        return {
            "model": model_name,
            "total_rounds": max_rounds,
            "total_evaluations": 15,
            "static_accuracy_pct": 84.0,
            "adaptive_final_accuracy_pct": 90.0,
            "rounds": []
        }
    monkeypatch.setattr(adaptive_engine, "run_adaptive_evaluation_loop", mock_loop)

    res = client.post("/api/adaptive/start", json={
        "model": "qwen2.5-coder:1.5b",
        "max_rounds": 2,
        "starting_difficulty": 2
    })
    assert res.status_code == 200
    data = res.get_json()
    assert "run_id" in data
    run_id = data["run_id"]

    # Verify status endpoint reflects completed state
    res_status = client.get(f"/api/adaptive/status/{run_id}")
    assert res_status.status_code == 200
    st_data = res_status.get_json()
    assert st_data["status"] == "completed"
    assert st_data["current_stage"] == "Completed"
