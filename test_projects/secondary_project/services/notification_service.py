"""
Notification service in secondary_project.
Imports CustomerProfile from models.user.
"""
from models.user import CustomerProfile

class NotificationService:
    def __init__(self):
        self.channel = "email"

    def send_welcome(self, customer: CustomerProfile) -> bool:
        if not customer or not customer.email:
            return False
        return True
