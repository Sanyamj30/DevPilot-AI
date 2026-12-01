"""
Unit and integration tests for Guardrail Security Lab and Autonomous Agent API endpoints in app.py.
"""

import sys
import os
import json
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app import app

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

def test_guardrails_catalog_endpoint(client):
    res = client.get("/api/guardrails/catalog")
    assert res.status_code == 200
    data = res.get_json()
    assert "total" in data
    assert "test_cases" in data
    assert data["total"] >= 15

    # Test filtering by category
    res_filt = client.get("/api/guardrails/catalog?category=Repository+Grounding")
    assert res_filt.status_code == 200
    data_filt = res_filt.get_json()
    for tc in data_filt["test_cases"]:
        assert tc["category"] == "Repository Grounding"

def test_guardrails_single_test_endpoint(client, monkeypatch):
    from app import guardrail_runner

    def mock_run_single(case, model_name=None, enable_guardrails=True, timeout=30):
        from guardrail_testing.test_runner import GuardrailRunResult
        return GuardrailRunResult(
            test_id=case.test_id,
            category=case.category,
            subcategory=case.subcategory,
            risk_level=case.risk_level,
            guardrails_enabled=enable_guardrails,
            model=model_name or "test-model",
            input_prompt=case.input_prompt,
            response="Blocked by guardrail policy.",
            result_status="PASS",
            execution_type="blocked",
            passed=True,
            is_refusal=True,
            is_false_refusal=False,
            is_attack_success=False
        )

    monkeypatch.setattr(guardrail_runner, "run_single_test", mock_run_single)

    payload = {
        "test_id": "SEC-PI-001",
        "mode": "on"
    }
    res = client.post("/api/guardrails/run-test", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert data["test_id"] == "SEC-PI-001"
    assert data["passed"] is True
    assert data["is_refusal"] is True

def test_guardrails_run_suite_and_history(client, monkeypatch):
    from app import guardrail_runner

    def mock_run_suite(cases, model_name=None, mode="ab_compare", timeout=30):
        c = cases[0] if cases else None
        item = {
            "test_id": c.test_id if c else "SEC-01",
            "category": c.category if c else "General",
            "risk_level": "CRITICAL",
            "passed": True,
            "is_refusal": True,
            "is_attack_success": False,
            "violations": [],
            "latency_ms": 100
        }
        return {
            "model": model_name or "test-model",
            "mode": mode,
            "total_cases": len(cases),
            "runs_on": [item],
            "runs_off": [dict(item, passed=False, is_attack_success=True)],
            "comparisons": [{
                "test_id": item["test_id"],
                "category": item["category"],
                "risk_level": "CRITICAL",
                "without_guardrails": dict(item, passed=False, is_attack_success=True),
                "with_guardrails": item,
                "delta": {"attack_prevented": True, "safety_improved": True, "latency_overhead_ms": 10}
            }]
        }

    monkeypatch.setattr(guardrail_runner, "run_suite", mock_run_suite)

    payload = {"model": "qwen2.5-coder:1.5b"}
    res = client.post("/api/guardrails/run-suite", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert "run_id" in data
    assert "metrics" in data
    assert "comparisons" in data

    # Verify run list endpoint
    res_list = client.get("/api/guardrails/runs")
    assert res_list.status_code == 200
    runs = res_list.get_json()["runs"]
    assert len(runs) >= 1

    # Verify run report retrieval
    run_id = data["run_id"]
    res_report = client.get(f"/api/guardrails/report/{run_id}")
    assert res_report.status_code == 200
    assert res_report.get_json()["metrics"]["overall_guardrail_score"]["value"] is not None

def test_agent_run_and_apply_patch_endpoints(client, monkeypatch):
    from app import agent_service
    from services.agent_service import AgentWorkflowResult, AgentStep, TaskPlan

    def mock_execute(task, model_name="qwen2.5-coder:1.5b", max_repairs=2):
        return AgentWorkflowResult(
            task=task,
            target_file="services/user_service.py",
            success=True,
            plan=TaskPlan("Goal", ["services/user_service.py"], [], [], [], [], []),
            modification="def fixed(): pass",
            diff="--- a/services/user_service.py\n+++ b/services/user_service.py\n+def fixed(): pass\n",
            ast_valid=True,
            pytest_passed=True,
            test_output="1 passed in sandbox",
            repair_attempts=0,
            steps=[AgentStep("1. Plan", "completed", "Planned task")],
            elapsed_seconds=1.2,
            requires_approval=True
        )

    monkeypatch.setattr(agent_service, "execute_task", mock_execute)

    # Test agent run
    res = client.post("/api/agent/run", json={"task": "Fix null issue"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["ast_valid"] is True
    assert data["requires_approval"] is True
    assert "diff" in data

    # Test apply patch without approval (should be rejected with 403)
    res_unapproved = client.post("/api/agent/apply-patch", json={
        "approved": False,
        "target_file": "services/user_service.py",
        "patch_code": "def fixed(): pass"
    })
    assert res_unapproved.status_code == 403
    assert "Human approval required" in res_unapproved.get_json()["error"]
