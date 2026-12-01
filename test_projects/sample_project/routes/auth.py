from services.auth_service import AuthService
from services.user_service import UserService

auth_service = AuthService()
user_service = UserService()

def handle_login(request_data: dict) -> dict:
    username = request_data.get("username")
    password = request_data.get("password")
    user = auth_service.authenticate_user(username, password)
    if not user:
        return {"error": "Invalid credentials", "status": 401}
    
    token = auth_service.generate_token(username)
    return {"token": token, "user": user.to_dict(), "status": 200}

def handle_register(request_data: dict) -> dict:
    username = request_data.get("username")
    email = request_data.get("email")
    password = request_data.get("password")
    
    pwd_hash = auth_service.hash_password(password)
    user = user_service.register_user(username, email, pwd_hash)
    token = auth_service.generate_token(username)
    return {"token": token, "user": user.to_dict(), "status": 201}
