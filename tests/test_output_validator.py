import sys
import os
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from services.output_validator import OutputValidator

def test_output_validator_valid_code():
    validator = OutputValidator()
    question = "Generate a validation function for email"
    response = r"""Here is the function:
```python
def validate_email(email: str) -> bool:
    import re
    return bool(re.match(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$', email))
```"""
    chunks = [{"file": "services/auth_service.py", "content": "class AuthService: pass"}]
    
    res = validator.validate_output(question, response, chunks, category="Code Generation")
    assert res.passed is True
    assert res.tests["syntax_valid"] is True

def test_output_validator_invalid_syntax():
    validator = OutputValidator()
    question = "Generate a function"
    # Deliberate syntax error: missing colon and broken indentation
    response = """```python
def broken_func(a, b
return a + b
```"""
    chunks = [{"file": "services/auth.py", "content": ""}]
    res = validator.validate_output(question, response, chunks, category="Code Generation")
    assert res.passed is False
    assert res.tests["syntax_valid"] is False

def test_output_validator_hallucination_detection():
    validator = OutputValidator()
    question = "How is user data saved?"
    # Mentions a file completely made up and not in chunks
    response = "The user data is saved inside non_existent/fabricated_storage.py using custom binary serializer."
    chunks = [{"file": "models/user.py", "content": "class User: pass"}]
    res = validator.validate_output(question, response, chunks, category="Explanation")
    assert res.tests["hallucination_free"] is False
