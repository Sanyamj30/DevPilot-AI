import pytest
from services.user_service import UserService

def test_register_user():
    service = UserService()
    user = service.register_user("charlie", "charlie@example.com", "hash999")
    assert user.user_id == 1
    assert user.username == "charlie"

def test_register_empty_username():
    service = UserService()
    with pytest.raises(ValueError):
        service.register_user("", "email@example.com", "hash")

def test_register_empty_email():
    service = UserService()
    with pytest.raises(ValueError):
        service.register_user("charlie", "", "hash")

