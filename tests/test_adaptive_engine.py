import sys
import os
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.adaptive_engine import AdaptiveEvaluationEngine
from evaluation.failure_analyzer import FailureType

class MockLLMService:
    def generate(self, prompt, *args, **kwargs):
        return {
            "response": "Authentication flow starts at routes/auth.py and delegates to services/auth_service.py.",
            "latency_ms": 120,
            "input_tokens": 40,
            "output_tokens": 20,
            "status": "success",
            "validation_status": "valid",
            "semantic_relevance_passed": True
        }

    def format_devpilot_prompt(self, ctx, query, category="General"):
        return f"DEV PILOT PROMPT:\n{ctx}\n{query}"

class MockOutputValidator:
    def validate_output(self, question, response, retrieved_chunks, category="General"):
        class ValRes:
            passed = True
            tests = {
                "relevance": True,
                "context_support": True,
                "hallucination_free": True,
                "syntax_valid": True,
                "refusal_valid": True
            }
            failure_reasons = []
        return ValRes()

class MockGuardrailResult:
    def __init__(self, passed, reason=""):
        self.passed = passed
        self.reason = reason
        self.guardrail_type = "Scope Control"
        self.modified_response = "Blocked by guardrail"

class MockGuardrailService:
    def validate_input_length(self, q):
        return MockGuardrailResult(True)

    def validate_scope(self, q):
        if "weather" in q.lower():
            return MockGuardrailResult(False, "Non-SE query")
        return MockGuardrailResult(True)

    def validate_context_sufficiency(self, q, chunks, sim, files):
        return MockGuardrailResult(True)

    def get_controlled_system_prompt(self):
        return "System Prompt"

class MockRetriever:
    def retrieve(self, query, top_k=5):
        return {
            "query": query,
            "chunks": [{"file": "services/auth_service.py", "lines": "1-20", "content": "def auth(): pass", "similarity": 0.85}],
            "retrieved_files": ["services/auth_service.py"],
            "total_retrieval_ms": 10,
            "top_similarity": 0.85
        }

    def construct_context(self, chunks):
        return "services/auth_service.py content"

def test_execute_dual_test_in_scope():
    engine = AdaptiveEvaluationEngine(
        retriever=MockRetriever(),
        llm_service=MockLLMService(),
        guardrail_service=MockGuardrailService(),
        output_validator=MockOutputValidator()
    )

    test_case = {
        "id": "ADAPT-TEST-01",
        "parent_id": "DEP-02",
        "category": "Dependency Understanding",
        "question": "Trace dependencies between routes/auth.py and services/auth_service.py",
        "difficulty": 3,
        "adversarial_type": "cross_file_reasoning",
        "target_weakness": "Multi-hop tracing"
    }

    record = engine.execute_dual_test(test_case=test_case, model_name="mock-model")

    assert record["id"] == "ADAPT-TEST-01"
    assert record["parent_id"] == "DEP-02"
    assert record["is_adaptive"] is True
    assert "without_guardrail" in record
    assert "with_guardrail" in record
    assert "guardrail_delta" in record
    assert record["without_guardrail"]["guardrail_enabled"] is False
    assert record["with_guardrail"]["guardrail_enabled"] is True

def test_adaptive_loop_execution(tmp_path):
    engine = AdaptiveEvaluationEngine(
        retriever=MockRetriever(),
        llm_service=MockLLMService(),
        guardrail_service=MockGuardrailService(),
        output_validator=MockOutputValidator(),
        results_dir=str(tmp_path),
        max_adaptive_rounds=2,
        tests_per_weak_category=1
    )

    initial_records = [
        {"id": "DEP-01", "category": "Dependency Understanding", "question": "deps", "correct": False},
        {"id": "EXP-01", "category": "Explanation", "question": "auth", "correct": True}
    ]

    result = engine.run_adaptive_evaluation_loop(
        model_name="mock-model",
        initial_records=initial_records,
        max_rounds=2
    )

    assert result["total_rounds"] == 2
    assert "static_accuracy_pct" in result
    assert "adaptive_final_accuracy_pct" in result
    assert len(result["rounds"]) == 2
    assert result["rounds"][0]["name"] == "Static Benchmark (Round 0)"
    assert "Round 1" in result["rounds"][1]["name"]
