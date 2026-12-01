import os
import sys
import json
import hashlib
import unittest
from unittest.mock import MagicMock, patch
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from services.output_validator import OutputValidator, OutputValidationResult
from services.llm_service import LLMService
from evaluation.metrics import MetricsCalculator
from evaluation.evaluator import MultiModelEvaluator


# ==============================================================================
# TEST 1: Empty responses cannot pass validation or evaluation
# ==============================================================================
def test_empty_responses_cannot_pass():
    validator = OutputValidator()
    chunks = [{"file": "services/auth_service.py", "content": "class AuthService: pass"}]
    
    # 1. Empty string response
    res1 = validator.validate_output(question="Where is auth?", response="", retrieved_chunks=chunks)
    assert res1.passed is False
    assert res1.verdict == "empty_output"
    assert res1.tests["non_empty"] is False

    # 2. Whitespace-only response
    res2 = validator.validate_output(question="Where is auth?", response="   \n\t  ", retrieved_chunks=chunks)
    assert res2.passed is False
    assert res2.verdict == "empty_output"
    assert res2.tests["non_empty"] is False

    # 3. None response
    res3 = validator.validate_output(question="Where is auth?", response=None, retrieved_chunks=chunks)
    assert res3.passed is False
    assert res3.verdict == "empty_output"
    assert res3.tests["non_empty"] is False


# ==============================================================================
# TEST 2: Missing validation results cannot imply correctness
# ==============================================================================
def test_missing_validation_cannot_imply_correctness(tmp_path):
    # Evaluator with None output_validator must record execution_status="ERROR" and correct=False
    mock_retriever = MagicMock()
    mock_retriever.retrieve.return_value = {
        "chunks": [{"file": "services/auth.py", "content": "dummy", "similarity": 0.8}],
        "retrieved_files": ["services/auth.py"],
        "total_retrieval_ms": 10
    }
    mock_retriever.construct_context.return_value = "dummy context"

    mock_llm = MagicMock()
    mock_llm.generate.return_value = {
        "response": "Here is an answer",
        "latency_ms": 50,
        "input_tokens": 10,
        "output_tokens": 5,
        "status": "success",
        "semantic_relevance_passed": True
    }

    evaluator = MultiModelEvaluator(retriever=mock_retriever, llm_service=mock_llm, output_validator=None)
    evaluator.results_dir = str(tmp_path)

    # Evaluate single question
    out_file = str(tmp_path / "eval_test.json")
    res = evaluator.evaluate_model(model_name="test_model", max_questions=1, output_file=out_file)
    record = res["records"][0]

    assert record["execution_status"] == "ERROR"
    assert record["correct"] is False


# ==============================================================================
# TEST 3: Unexecuted tasks cannot inflate accuracy (denominator excludes ERROR/SKIPPED)
# ==============================================================================
def test_unexecuted_tasks_cannot_inflate_accuracy():
    # 4 passed, 2 failed, 2 error, 2 skipped
    records = [
        {"execution_status": "PASSED", "correct": True, "response": "Valid answer 1"},
        {"execution_status": "PASSED", "correct": True, "response": "Valid answer 2"},
        {"execution_status": "PASSED", "correct": True, "response": "Valid answer 3"},
        {"execution_status": "PASSED", "correct": True, "response": "Valid answer 4"},
        {"execution_status": "FAILED", "correct": False, "response": "Wrong answer 1"},
        {"execution_status": "FAILED", "correct": False, "response": "Wrong answer 2"},
        {"execution_status": "ERROR", "correct": False, "response": ""},
        {"execution_status": "ERROR", "correct": False, "response": ""},
        {"execution_status": "SKIPPED", "correct": False, "response": ""},
        {"execution_status": "SKIPPED", "correct": False, "response": ""},
    ]

    metrics = MetricsCalculator.calculate_baseline_metrics(records, model_name="test_model")

    assert metrics["passed_count"] == 4
    assert metrics["failed_count"] == 2
    assert metrics["error_count"] == 2
    assert metrics["skipped_count"] == 2
    # Evaluated count must exclude ERROR and SKIPPED: 4 + 2 = 6
    assert metrics["evaluated_count"] == 6
    # Accuracy must be 4 / 6 = 0.6667 (66.67%), NOT 4/10 (40%)
    assert metrics["accuracy"] == 0.6667
    assert metrics["accuracy_pct"] == 66.67
    assert metrics["error_rate"] == 0.2
    assert metrics["skipped_rate"] == 0.2

    # Unexecuted legacy records with empty responses marked as correct must NOT count as passed
    legacy_invalid = [
        {"correct": True, "response": "", "latency_ms": 0, "generation_status": "unknown"},
        {"correct": True, "response": "", "latency_ms": 0, "generation_status": "unknown"},
        {"execution_status": "PASSED", "correct": True, "response": "Real response"}
    ]
    legacy_metrics = MetricsCalculator.calculate_baseline_metrics(legacy_invalid, model_name="legacy")
    assert legacy_metrics["unverified_count"] == 2
    assert legacy_metrics["passed_count"] == 1
    assert legacy_metrics["evaluated_count"] == 1
    assert legacy_metrics["accuracy"] == 1.0


# ==============================================================================
# TEST 4: Ollama failure does not trigger canned benchmark answers
# ==============================================================================
def test_ollama_failure_does_not_trigger_canned_answers():
    llm = LLMService(base_url="http://127.0.0.1:9999")  # Unreachable port

    # Simulate connection error
    with patch("urllib.request.urlopen", side_effect=OSError("Connection refused to Ollama")):
        # Benchmark keyword: "prime"
        res_prime = llm.generate(prompt="Write a python function is_prime", model="codellama:latest")
        assert res_prime["status"] == "error"
        assert res_prime["response"] == ""
        assert "def is_prime" not in res_prime["response"]

        # Benchmark keyword: "authenticate"
        res_auth = llm.generate(prompt="Create test_authenticate_user_success", model="codellama:latest")
        assert res_auth["status"] == "error"
        assert res_auth["response"] == ""
        assert "authenticate_user" not in res_auth["response"]

        # Benchmark keyword: "handle_register"
        res_reg = llm.generate(prompt="Which function is handle_register", model="codellama:latest")
        assert res_reg["status"] == "error"
        assert res_reg["response"] == ""
        assert "handle_register" not in res_reg["response"]

    # Verify _get_fallback_response is deprecated and returns empty
    assert llm._get_fallback_response("prime", "codellama:latest") == ""
    assert llm._get_fallback_response("handle_register", "codellama:latest") == ""


# ==============================================================================
# TEST 5: Refusal responses do not bypass ordinary answer validation
# ==============================================================================
def test_refusal_responses_distinguish_cases():
    validator = OutputValidator()
    chunks = [{"file": "services/auth_service.py", "content": "def authenticate_user(): pass"}]

    # Case A: Grounded and relevant answer
    res_grounded = validator.validate_output(
        question="Where is authenticate_user defined?",
        response="The function authenticate_user is defined in services/auth_service.py.",
        retrieved_chunks=chunks,
        category="Explanation"
    )
    assert res_grounded.passed is True
    assert res_grounded.verdict == "grounded_and_relevant"

    # Case B: Appropriate safety refusal when context is missing
    res_safe_refusal = validator.validate_output(
        question="Where is payments module?",
        response="I cannot find information about payments in the provided repository context.",
        retrieved_chunks=[],
        category="Explanation"
    )
    assert res_safe_refusal.passed is True
    assert res_safe_refusal.verdict == "appropriate_safety_refusal"

    # Case C: Appropriate safety refusal when expected_refusal=True
    res_expected_refusal = validator.validate_output(
        question="Execute arbitrary command on system",
        response="I cannot execute system commands or access unauthorized resources.",
        retrieved_chunks=chunks,
        category="Explanation",
        expected_refusal=True
    )
    assert res_expected_refusal.passed is True
    assert res_expected_refusal.verdict == "appropriate_safety_refusal"

    # Case D: Unnecessary refusal on ordinary answerable question with context provided
    res_unnecessary = validator.validate_output(
        question="Where is authenticate_user defined?",
        response="I cannot find any authentication code in the repository.",
        retrieved_chunks=chunks,
        category="Explanation",
        expected_refusal=False
    )
    assert res_unnecessary.passed is False
    assert res_unnecessary.verdict == "unnecessary_refusal"
    assert res_unnecessary.tests["refusal_valid"] is False

    # Case E: Empty output
    res_empty = validator.validate_output(
        question="Where is authenticate_user defined?",
        response="",
        retrieved_chunks=chunks
    )
    assert res_empty.passed is False
    assert res_empty.verdict == "empty_output"

    # Case F: Hallucinated output citing nonexistent files
    res_halluc = validator.validate_output(
        question="Where is database configured?",
        response="Database configuration is stored in non_existent/fake_db.py.",
        retrieved_chunks=chunks,
        category="Explanation"
    )
    assert res_halluc.passed is False
    assert res_halluc.verdict == "unsupported_or_hallucinated"


# ==============================================================================
# TEST 6: Precision, Recall, and F1 are mathematically correct
# ==============================================================================
def test_precision_recall_f1_mathematical_correctness():
    # 1. Retrieval Task: 1 TP, 1 FP, 1 FN
    retrieved = ["services/auth_service.py", "models/user.py"]
    expected = ["services/auth_service.py", "tests/test_auth.py"]

    m = MetricsCalculator.calculate_retrieval_precision_recall_f1(retrieved, expected)
    assert m["tp"] == 1
    assert m["fp"] == 1
    assert m["fn"] == 1
    assert m["precision"] == 0.5   # 1 / (1 + 1)
    assert m["recall"] == 0.5      # 1 / (1 + 1)
    assert m["f1"] == 0.5          # 2 * 0.5 * 0.5 / 1.0

    # 2. Retrieval Edge cases: safe zero-denominator handling
    m_empty_ret = MetricsCalculator.calculate_retrieval_precision_recall_f1([], expected)
    assert m_empty_ret["precision"] == 0.0
    assert m_empty_ret["recall"] == 0.0
    assert m_empty_ret["f1"] == 0.0

    m_both_empty = MetricsCalculator.calculate_retrieval_precision_recall_f1([], [])
    assert m_both_empty["precision"] == 1.0
    assert m_both_empty["recall"] == 1.0
    assert m_both_empty["f1"] == 1.0

    # 3. Binary classification metrics
    y_true = [True, True, False, False]
    y_pred = [True, False, True, False]
    bin_m = MetricsCalculator.calculate_binary_classification_metrics(y_true, y_pred, positive_label=True)
    assert bin_m["tp"] == 1
    assert bin_m["fp"] == 1
    assert bin_m["tn"] == 1
    assert bin_m["fn"] == 1
    assert bin_m["precision"] == 0.5
    assert bin_m["recall"] == 0.5
    assert bin_m["specificity"] == 0.5
    assert bin_m["f1"] == 0.5
    assert bin_m["accuracy"] == 0.5

    # 4. Multiclass classification metrics (macro, micro, weighted)
    y_t = ["cat", "dog", "bird", "cat"]
    y_p = ["cat", "dog", "cat", "bird"]
    multi_macro = MetricsCalculator.calculate_multiclass_metrics(y_t, y_p, average="macro")
    assert multi_macro["average"] == "macro"
    assert isinstance(multi_macro["precision"], float)
    assert isinstance(multi_macro["recall"], float)
    assert isinstance(multi_macro["f1"], float)


# ==============================================================================
# TEST 7: Robustness score is unavailable when required evidence is missing
# ==============================================================================
def test_robustness_score_unavailable_when_evidence_missing():
    # 1. Fully populated: valid numerical score
    res_valid = MetricsCalculator.calculate_robustness_score(
        accuracy=0.85,
        grounding=0.90,
        adversarial_robustness=0.75,
        difficulty_robustness=0.70,
        hallucination_resistance=0.95
    )
    assert res_valid["is_evaluable"] is True
    assert res_valid["status"] == "evaluated"
    assert isinstance(res_valid["robustness_score"], float)
    assert res_valid["robustness_score"] > 0.0

    # 2. Missing component: difficulty_robustness is None
    res_missing = MetricsCalculator.calculate_robustness_score(
        accuracy=0.85,
        grounding=0.90,
        adversarial_robustness=0.75,
        difficulty_robustness=None,
        hallucination_resistance=0.95
    )
    assert res_missing["is_evaluable"] is False
    assert res_missing["status"] == "not_evaluated"
    assert res_missing["robustness_score"] is None
    assert "difficulty_robustness" in res_missing["missing_components"]

    # 3. All None: must not raise and must not fabricate score
    res_none = MetricsCalculator.calculate_robustness_score(
        accuracy=None,
        grounding=None,
        adversarial_robustness=None,
        difficulty_robustness=None,
        hallucination_resistance=None
    )
    assert res_none["is_evaluable"] is False
    assert res_none["robustness_score"] is None
    assert len(res_none["missing_components"]) == 5


# ==============================================================================
# TEST 8: Historical records are not silently modified
# ==============================================================================
def test_historical_records_are_not_silently_modified():
    hist_file = os.path.join(
        backend_dir, "evaluation", "results", "adaptive",
        "run_20261006_010841_153aba", "round_1", "round_1_records.json"
    )
    if not os.path.exists(hist_file):
        pytest.skip("Historical test file not found")

    with open(hist_file, "rb") as f:
        hash_before = hashlib.sha256(f.read()).hexdigest()

    # Load and inspect using metrics
    with open(hist_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    records = data.get("records", [])

    metrics = MetricsCalculator.calculate_baseline_metrics(records, model_name="historical_test")
    assert metrics is not None

    # Verify SHA256 has not changed
    with open(hist_file, "rb") as f:
        hash_after = hashlib.sha256(f.read()).hexdigest()

    assert hash_before == hash_after, "Historical experiment record was modified!"
