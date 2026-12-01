"""
User model in secondary_project (duplicate file path to sample_project/models/user.py).
Contains distinct CustomerProfile schema.
"""
class CustomerProfile:
    def __init__(self, customer_id: str, email: str, tier: str = "standard"):
        self.customer_id = customer_id
        self.email = email
        self.tier = tier

    def is_premium(self) -> bool:
        return self.tier == "enterprise"
