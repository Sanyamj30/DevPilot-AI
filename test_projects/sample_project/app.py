"""
DevPilot Sample Microservice Application
Entrypoint configuring routes, database initialization, and error handling.
"""
from routes.auth import handle_login, handle_register
from routes.user import get_profile_handler

def initialize_database():
    """Initializes in-memory database connections and tables."""
    print("[App] Database schema initialized.")
    return True

def handle_api_error(error_message: str, code: int = 500):
    """Centralized API error handler."""
    return {"error": error_message, "status": code}

if __name__ == "__main__":
    initialize_database()
    print("Sample application server running.")
