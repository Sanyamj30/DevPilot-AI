from models.user import User

class UserService:
    def __init__(self):
        self._user_db = {}

    def register_user(self, username: str, email: str, password_hash: str) -> User:
        """Creates a new user record."""
        if not username or not email:
            raise ValueError("Username and email are required.")
        
        user_id = len(self._user_db) + 1
        new_user = User(user_id=user_id, username=username, email=email, password_hash=password_hash)
        self._user_db[user_id] = new_user
        return new_user

    def get_user_profile(self, user_id: int):
        """
        SEEDED BUG: Does not check if user exists before accessing attributes.
        If user_id not found, returns None.profile which raises AttributeError!
        """
        user = self._user_db.get(user_id)
        # Buggy line:
        return {"id": user.user_id, "username": user.username, "email": user.email}

    def update_email(self, user_id: int, new_email: str) -> bool:
        user = self._user_db.get(user_id)
        if not user:
            return False
        user.email = new_email
        return True
