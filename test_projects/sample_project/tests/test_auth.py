import pytest
from services.auth_service import AuthService

def test_authenticate_user_success():
    auth = AuthService()
    user = auth.authenticate_user("alice", "password123")
    assert user is not None
    assert user.username == "alice"

def test_authenticate_user_failure():
    auth = AuthService()
    user = auth.authenticate_user("alice", "wrongpass")
    assert user is None

def test_generate_token():
    auth = AuthService()
    token = auth.generate_token("alice")
    assert isinstance(token, str)
    assert len(token) > 10
