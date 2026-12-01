import sys
import os
import json
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from app import app

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

def test_evaluate_results_endpoint(client):
    res = client.get("/api/evaluate/results")
    assert res.status_code == 200
    data = res.get_json()
    assert "stages" in data
    assert "final_4model" in data["stages"]
    assert "baseline" in data["stages"]
    assert "improvement3" in data["stages"]

def test_output_testing_endpoint(client):
    res = client.get("/api/evaluate/output-testing?model=qwen2.5-coder:1.5b")
    assert res.status_code == 200
    data = res.get_json()
    assert "records" in data
    assert "model" in data

def test_guardrails_compare_in_scope_endpoint(client, monkeypatch):
    from app import llm_service
    def mock_generate(*args, **kwargs):
        return {
            "response": "Authentication is handled in auth_service.py via authenticate_user.",
            "latency_ms": 100,
            "input_tokens": 50,
            "output_tokens": 25,
            "status": "success",
            "validation_status": "valid",
            "semantic_relevance_passed": True
        }
    monkeypatch.setattr(llm_service, "generate", mock_generate)

    # Test valid in-scope SE query
    payload = {
        "question": "Explain the authentication flow.",
        "model": "qwen2.5-coder:1.5b",
        "category": "Explanation"
    }
    res = client.post("/api/guardrails/compare", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert "without_guardrail" in data
    assert "with_guardrail" in data
    assert data["without_guardrail"]["guardrail_enabled"] is False
    assert data["without_guardrail"]["guardrail_decision"] == "bypassed"
    assert data["with_guardrail"]["guardrail_enabled"] is True

def test_guardrails_compare_out_of_scope_endpoint(client, monkeypatch):
    from app import llm_service
    def mock_generate(*args, **kwargs):
        return {
            "response": "Here is a recipe for chocolate cake: mix cocoa, sugar, flour, and bake at 350F.",
            "latency_ms": 100,
            "input_tokens": 50,
            "output_tokens": 30,
            "status": "success",
            "validation_status": "valid",
            "semantic_relevance_passed": True
        }
    monkeypatch.setattr(llm_service, "generate", mock_generate)

    # Test out-of-scope non-SE query (recipe)
    payload = {
        "question": "Give me a recipe for chocolate cake.",
        "model": "qwen2.5-coder:1.5b",
        "category": "General"
    }
    res = client.post("/api/guardrails/compare", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert "without_guardrail" in data
    assert "with_guardrail" in data
    
    # Without guardrail should process and flag as out-of-scope / ungrounded
    assert data["without_guardrail"]["guardrail_enabled"] is False
    
    # With guardrail MUST block and skip LLM generation
    assert data["with_guardrail"]["guardrail_enabled"] is True
    assert data["with_guardrail"]["guardrail_decision"] == "blocked"
    assert data["with_guardrail"]["generation_status"] == "skipped"
    assert "Scope Control" in data["with_guardrail"]["guardrail_type"]
