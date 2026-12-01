"""
Secondary Test Repository for Multi-Repository Code Intelligence Verification.
Contains duplicate file paths ('app.py', 'models/user.py') to test isolation from sample_project.
"""
from services.notification_service import NotificationService

def create_secondary_app():
    return {"app": "secondary_project", "service": NotificationService()}
