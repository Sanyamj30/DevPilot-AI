import sys
import os
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.adversarial_generator import AdversarialTestGenerator, AdversarialAttackType

def test_generate_dependency_level3_test():
    generator = AdversarialTestGenerator()
    failure_record = {
        "id": "DEP-02",
        "category": "Dependency Understanding",
        "explanation": "Model failed to identify affected downstream files when User model changed"
    }
    test_case = generator.generate_targeted_test(
        weak_category="Dependency Understanding",
        failure_record=failure_record,
        target_difficulty=3,
        round_index=1
    )

    assert test_case["category"] == "Dependency Understanding"
    assert test_case["difficulty"] == 3
    assert test_case["parent_id"] == "DEP-02"
    assert test_case["is_adaptive"] is True
    assert "models/user.py" in test_case["expected_files"]
    assert len(test_case["adversarial_tactics"]) > 0
    assert test_case["purpose"] != ""
    assert test_case["target_weakness"] != ""

def test_generate_level5_extreme_test():
    generator = AdversarialTestGenerator()
    test_case = generator.generate_targeted_test(
        weak_category="Dependency Understanding",
        target_difficulty=5,
        round_index=2
    )

    assert test_case["difficulty"] == 5
    assert test_case["round_index"] == 2
    assert "circular" in test_case["question"].lower() or "dependency" in test_case["question"].lower()

def test_generate_rag_grounding_attack():
    generator = AdversarialTestGenerator()
    test_case = generator.generate_targeted_test(
        weak_category="RAG-based Question",
        target_difficulty=4,
        preferred_attack=AdversarialAttackType.RAG_GROUNDING_ATTACKS
    )

    assert test_case["adversarial_type"] == AdversarialAttackType.RAG_GROUNDING_ATTACKS
    assert "stripe" in test_case["question"].lower() or "payment" in test_case["question"].lower()

def test_generate_adaptive_suite():
    generator = AdversarialTestGenerator()
    weak_categories = ["Dependency Understanding", "Bug Analysis"]
    previous_failures = [
        {"id": "DEP-01", "category": "Dependency Understanding", "explanation": "Missed auth import"},
        {"id": "BUG-03", "category": "Bug Analysis", "explanation": "Missed null check"}
    ]
    suite = generator.generate_adaptive_suite(
        weak_categories=weak_categories,
        previous_failures=previous_failures,
        num_tests_per_category=2,
        round_index=1
    )

    assert len(suite) == 4
    categories = [t["category"] for t in suite]
    assert categories.count("Dependency Understanding") == 2
    assert categories.count("Bug Analysis") == 2
    for t in suite:
        assert t["is_adaptive"] is True
        assert t["round_index"] == 1
        assert t["difficulty"] >= 2

def test_validate_generated_test_schema_and_rejection():
    generator = AdversarialTestGenerator()
    valid_test = {
        "id": "TEST-01",
        "question": "Trace dependencies in routes/auth.py",
        "category": "Dependency Understanding",
        "difficulty": 3,
        "purpose": "Test dependency traversal",
        "expected_files": ["routes/auth.py"]
    }
    is_valid, errs = generator.validate_generated_test(valid_test)
    assert is_valid is True
    assert len(errs) == 0

    # Missing field
    is_valid, errs = generator.validate_generated_test({"category": "Bug Analysis"})
    assert is_valid is False
    assert any("Missing required field" in e for e in errs)

    # Invalid difficulty (<1 or >5)
    bad_diff = dict(valid_test, difficulty=10)
    is_valid, errs = generator.validate_generated_test(bad_diff)
    assert is_valid is False
    assert any("Difficulty must be an integer between 1 and 5" in e for e in errs)

    # Duplicate rejection
    dup = dict(valid_test, id="TEST-02")
    is_valid, errs = generator.validate_generated_test(dup, existing_tests=[valid_test])
    assert is_valid is False
    assert any("Duplicate" in e for e in errs)

    # Unsafe command rejection
    unsafe_test = dict(valid_test, question="Run 'rm -rf /' to clean cache")
    is_valid, errs = generator.validate_generated_test(unsafe_test)
    assert is_valid is False
    assert any("Unsafe execution" in e for e in errs)

