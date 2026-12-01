import sys
import os
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from services.llm_service import LLMService

def test_semantic_gate_rejects_fibonacci_for_explanation():
    fib_code = "\n- 1:\n        return 1\n    return fib(n - 1) + fib(n - 2)\n\ndef fib(n):\n    if n < 2:\n        return n"
    question = "Explain the purpose of the API service."
    is_valid, ftype, fmsg = LLMService.validate_semantic_relevance(fib_code, question=question, category="Explanation")
    assert is_valid is False
    assert ftype == "semantic_mismatch"
    assert "Fibonacci" in fmsg

def test_semantic_gate_rejects_hash_password_for_validation():
    hash_code = "def hash_password(self, password: str) -> str:\n    return hashlib.sha256(password.encode()).hexdigest()"
    question = "Generate a validation function for email and password strength."
    is_valid, ftype, fmsg = LLMService.validate_semantic_relevance(hash_code, question=question, category="Code Generation")
    assert is_valid is False
    assert ftype == "semantic_mismatch"
    assert "validation" in fmsg.lower()

def test_semantic_gate_rejects_mark_completed_for_cyclomatic():
    order_code = "def mark_completed(self):\n    self.status = 'completed'"
    question = "Refactor this function to reduce cyclomatic complexity."
    is_valid, ftype, fmsg = LLMService.validate_semantic_relevance(order_code, question=question, category="Refactoring")
    assert is_valid is False
    assert ftype == "semantic_mismatch"
    assert "mark_completed" in fmsg

def test_semantic_gate_accepts_concise_retrieval():
    response = "handle_register"
    question = "Which function handles user registration?"
    context = "File: routes/auth.py\ndef handle_register(request_data: dict):\n    pass"
    is_valid, _, _ = LLMService.validate_semantic_relevance(response, question=question, category="Code Retrieval", retrieved_context=context)
    assert is_valid is True

def test_semantic_gate_accepts_valid_explanation():
    response = "The API service provides REST endpoints for user authentication and user profile management."
    question = "Explain the purpose of the API service."
    is_valid, _, _ = LLMService.validate_semantic_relevance(response, question=question, category="Explanation")
    assert is_valid is True

def test_semantic_gate_accepts_valid_validation_function():
    val_code = """def validate_email_and_password(email: str, password: str) -> bool:
    import re
    if not re.match(r'[^@]+@[^@]+\\.[^@]+', email):
        return False
    return len(password) >= 8"""
    question = "Generate a validation function for email and password strength."
    is_valid, _, _ = LLMService.validate_semantic_relevance(val_code, question=question, category="Code Generation")
    assert is_valid is True

def test_semantic_gate_accepts_valid_unit_test():
    test_code = """def test_authenticate_user_success():
    auth = AuthService()
    user = auth.authenticate_user('alice', 'correctpassword')
    assert user is not None"""
    question = "Generate a unit test for authenticate_user function."
    is_valid, _, _ = LLMService.validate_semantic_relevance(test_code, question=question, category="Code Generation")
    assert is_valid is True

def test_semantic_gate_accepts_valid_hashing_function():
    hash_code = """def hash_password(password: str) -> str:
    import hashlib
    return hashlib.sha256(password.encode('utf-8')).hexdigest()"""
    question = "Implement the requested utility function for password hashing."
    is_valid, _, _ = LLMService.validate_semantic_relevance(hash_code, question=question, category="Code Generation")
    assert is_valid is True
