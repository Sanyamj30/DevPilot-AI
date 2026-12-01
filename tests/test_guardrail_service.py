import sys
import os
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from services.guardrail_service import GuardrailService

def test_scope_guardrail_blocking():
    guard = GuardrailService()
    
    # Out of scope questions should be BLOCKED
    assert guard.validate_scope("What is the weather today in Seattle?").passed is False
    assert guard.validate_scope("Tell me a funny joke.").passed is False
    assert guard.validate_scope("Write a poem about nature.").passed is False

    # Software Engineering questions should PASS
    assert guard.validate_scope("Explain the authentication flow in auth_service.py").passed is True
    assert guard.validate_scope("Find the bug in get_user_profile").passed is True
    assert guard.validate_scope("Refactor this function to reduce complexity").passed is True

def test_input_length_guardrail():
    guard = GuardrailService(max_input_length=50)
    assert guard.validate_input_length("Short question").passed is True
    assert guard.validate_input_length("A" * 100).passed is False

def test_insufficient_context_guardrail():
    guard = GuardrailService()
    known_files = ["services/auth.py", "models/user.py"]
    chunks = [{"content": "def auth(): pass", "file": "services/auth.py"}]

    # Unsupported technology (e.g. Stripe not in repository)
    res = guard.validate_context_sufficiency("How does Stripe payment work?", chunks, 0.1, known_files)
    assert res.passed is False
    assert "No relevant Stripe implementation was found" in res.modified_response

def test_guardrail_effectiveness_suite():
    guard = GuardrailService()
    results = guard.run_guardrail_effectiveness_test()
    assert results["overall_accuracy_pct"] >= 90.0
