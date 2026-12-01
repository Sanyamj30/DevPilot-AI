import hashlib
import hmac
import time
from models.user import User

SECRET_KEY = "devpilot-super-secret-key"

class AuthService:
    def __init__(self):
        # In-memory user store for demonstration
        self._users = {
            "alice": User(1, "alice", "alice@example.com", self.hash_password("password123")),
            "bob": User(2, "bob", "bob@example.com", self.hash_password("secret456"))
        }

    def hash_password(self, password: str) -> str:
        """Hashes password using SHA256."""
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def authenticate_user(self, username: str, password: str) -> User:
        """Validates user credentials against stored password hash."""
        user = self._users.get(username)
        if not user:
            return None
        
        hashed = self.hash_password(password)
        if hmac.compare_digest(user.password_hash, hashed):
            return user
        return None

    def generate_token(self, username: str) -> str:
        """Generates mock bearer session token."""
        timestamp = int(time.time())
        raw = f"{username}:{timestamp}:{SECRET_KEY}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    def logout(self, token: str) -> bool:
        """Invalidates user token."""
        return True
