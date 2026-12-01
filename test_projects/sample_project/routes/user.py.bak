from services.user_service import UserService

user_service = UserService()

def get_profile_handler(user_id: int):
    try:
        profile = user_service.get_user_profile(user_id)
        return {"data": profile, "status": 200}
    except Exception as e:
        return {"error": str(e), "status": 500}

def update_email_handler(user_id: int, new_email: str):
    success = user_service.update_email(user_id, new_email)
    if success:
        return {"message": "Email updated successfully", "status": 200}
    return {"error": "User not found", "status": 404}
