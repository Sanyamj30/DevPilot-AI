import sys
import os
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.failure_analyzer import FailureAnalyzer, FailureType

def test_classify_passing_record():
    record = {
        "id": "EXP-01",
        "question": "Explain authentication",
        "category": "Explanation",
        "correct": True,
        "generation_status": "success",
        "hallucination": False,
        "retrieval_success": True
    }
    result = FailureAnalyzer.classify_failure(record)
    assert not result["failed"]
    assert result["failure_type"] is None

def test_classify_hallucination():
    record = {
        "id": "RAG-03",
        "question": "Which modules are involved in payment processing?",
        "category": "RAG-based Question",
        "correct": False,
        "hallucination": True,
        "failure_reasons": ["Hallucination detected: response invents external dependency 'stripe sdk'."],
        "output_tests": {"no_unsupported_claims": {"passed": False}}
    }
    result = FailureAnalyzer.classify_failure(record)
    assert result["failed"]
    assert result["failure_type"] == FailureType.HALLUCINATION

def test_classify_ast_syntax_failure():
    record = {
        "id": "GEN-01",
        "question": "Generate a validation function",
        "category": "Code Generation",
        "correct": False,
        "repair_trigger": "invalid_python_syntax",
        "output_tests": {"ast_syntax_valid": {"passed": False}}
    }
    result = FailureAnalyzer.classify_failure(record)
    assert result["failed"]
    assert result["failure_type"] == FailureType.CODE_GENERATION_FAILURE
    assert "syntax" in result["explanation"].lower()

def test_classify_dependency_failure():
    record = {
        "id": "DEP-02",
        "question": "What files may be affected if the User model changes?",
        "category": "Dependency Understanding",
        "correct": False,
        "retrieval_success": True,
        "output_tests": {"relevant": {"passed": False}}
    }
    result = FailureAnalyzer.classify_failure(record)
    assert result["failed"]
    assert result["failure_type"] == FailureType.DEPENDENCY_REASONING_FAILURE

def test_classify_retrieval_failure():
    record = {
        "id": "RET-01",
        "question": "Where is authentication implemented?",
        "category": "Code Retrieval",
        "correct": False,
        "retrieval_success": False,
        "retrieval_coverage_pct": 25.0
    }
    result = FailureAnalyzer.classify_failure(record)
    assert result["failed"]
    assert result["failure_type"] == FailureType.RETRIEVAL_FAILURE

def test_compare_multi_model_weaknesses():
    model_data = {
        "qwen": [
            {"id": "DEP-01", "question": "Deps", "category": "Dependency Understanding", "correct": False},
            {"id": "GEN-01", "question": "Gen", "category": "Code Generation", "correct": True}
        ],
        "starcoder": [
            {"id": "DEP-01", "question": "Deps", "category": "Dependency Understanding", "correct": False},
            {"id": "GEN-01", "question": "Gen", "category": "Code Generation", "correct": False, "repair_trigger": "invalid_python_syntax", "output_tests": {"ast_syntax_valid": {"passed": False}}}
        ]
    }
    comparison = FailureAnalyzer.compare_multi_model_weaknesses(model_data)
    assert comparison["general_weakness_count"] == 1
    assert comparison["general_weaknesses"][0]["id"] == "DEP-01"
    assert comparison["model_specific_count"] == 1
    assert comparison["model_specific_weaknesses"][0]["id"] == "GEN-01"
    assert comparison["model_specific_weaknesses"][0]["model"] == "starcoder"
