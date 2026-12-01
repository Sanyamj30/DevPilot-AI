import pytest
from models.user import CustomerProfile

def test_customer_profile_enterprise():
    profile = CustomerProfile("C1", "corp@example.com", "enterprise")
    assert profile.is_premium() is True

def test_customer_profile_standard():
    profile = CustomerProfile("C2", "user@example.com", "standard")
    assert profile.is_premium() is False
