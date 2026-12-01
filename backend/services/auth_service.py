"""
DevPilot AI — Server-Side Authentication, Session Lifecycle & RBAC Service
Phase 4.2.5 (Stage 1): Trust Boundary Foundation

Security Contract:
- Zero default users, default roles, fallback identities, or hardcoded/default secrets.
- Fails closed whenever DEVPILOT_AUTH_SIGNING_SECRET (<32 bytes or low entropy),
  authoritative principal registry, or persistent token revocation store is missing,
  unreadable, or corrupted.
- Never trusts caller-supplied usernames, role strings, or principal types from request
  payloads or unverified headers for authentication or authorization.
- Strictly separates:
  1. Authentication (proving who the caller is via salted credentials or signed tokens),
  2. Authorization (server-side RBAC against the authoritative principal registry), and
  3. Human Approval (requiring an authenticated HUMAN principal with approver role
     plus explicit review confirmation bound to task_id, repo_id, canonical_repo_root,
     complete patch manifest, and exact patch fingerprint).
- Distinguishes HUMAN, SERVICE, and SYNTHETIC principals. SERVICE and SYNTHETIC
  principals can NEVER satisfy human approval or real-repository authorization gates.
- Protects secrets and raw tokens from logs, reprs, exception messages, and API responses.

Platform-Specific Limitations (Honest Disclosure):
- Cross-process locking for the persistent revocation store uses advisory OS file locks
  (msvcrt.locking on Windows, fcntl.flock on POSIX), which protect cooperating local
  DevPilot processes on local filesystems but do not guarantee mutual exclusion across
  non-cooperating external editors or remote NFS mounts.
- Local HMAC-SHA256 signing and local file-backed registries enforce a strong API and
  service trust boundary, but do not replace enterprise OIDC/SAML/mTLS or protect
  against a privileged root/administrator compromise of the host OS.
"""

import base64
import contextlib
import functools
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Optional, Tuple

try:
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore

try:
    from flask import g as flask_g, jsonify as flask_jsonify, request as flask_request
except ImportError:  # pragma: no cover - optional when used outside Flask
    flask_g = None
    flask_jsonify = None
    flask_request = None


# =============================================================================
# Security Constants & Policy Allowlists (No Default Secrets or Identities)
# =============================================================================

TOKEN_SCHEMA_VERSION = "devpilot.session.v1"
REVOCATION_STORE_SCHEMA_VERSION = "1.0"
SESSION_STORE_SCHEMA_VERSION = "1.0"
APPROVAL_SCHEMA_VERSION = "3.0"

PRINCIPAL_TYPE_HUMAN = "HUMAN"
PRINCIPAL_TYPE_SERVICE = "SERVICE"
PRINCIPAL_TYPE_SYNTHETIC = "SYNTHETIC"
VALID_PRINCIPAL_TYPES: FrozenSet[str] = frozenset({
    PRINCIPAL_TYPE_HUMAN,
    PRINCIPAL_TYPE_SERVICE,
    PRINCIPAL_TYPE_SYNTHETIC,
})

ROLE_VIEWER = "viewer"
ROLE_OPERATOR = "operator"
ROLE_APPROVER = "approver"
ROLE_DEPLOYER = "deployer"
ROLE_SECURITY_ADMIN = "security_admin"

VALID_ROLES: FrozenSet[str] = frozenset({
    ROLE_VIEWER,
    ROLE_OPERATOR,
    ROLE_APPROVER,
    ROLE_DEPLOYER,
    ROLE_SECURITY_ADMIN,
})

# Reserved synthetic/internal/legacy-default identities that may NEVER qualify as HUMAN
SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES: FrozenSet[str] = frozenset({
    "agent",
    "system",
    "sandbox_tester",
    "developer_sandbox_run",
    "auto",
    "automated",
    "bot",
    "ai",
    "devpilot",
    "evaluator",
    "autonomous_agent",
    "synthetic_evaluator",
    "developer",
    "security_lead",
    "developer_reviewer",
    "anonymous",
    "guest",
    "default",
    "system_bootstrap",
    "system_migration",
})

ACTOR_ID_REGEX = re.compile(r"^[a-zA-Z0-9_.\-@]{2,128}$")
SHA256_HEX_REGEX = re.compile(r"^[0-9a-fA-F]{64}$")
TOKEN_ID_REGEX = re.compile(r"^[a-zA-Z0-9_\-]{6,128}$")
EMPTY_CONTENT_SHA256 = hashlib.sha256(b"").hexdigest()

MIN_SIGNING_SECRET_BYTES = 32
MIN_SIGNING_SECRET_DISTINCT_BYTES = 12
DEFAULT_SESSION_TTL_SECONDS = 1800
MAX_SESSION_TTL_SECONDS = 3600
DEFAULT_APPROVAL_TTL_SECONDS = 3600
MAX_APPROVAL_TTL_SECONDS = 86400
MAX_CLOCK_SKEW_SECONDS = 5.0

PBKDF2_MIN_ITERATIONS = 600_000
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
MIN_PASSWORD_LENGTH = 8

WEAK_SECRET_SUBSTRINGS = (
    "changeme",
    "devpilot-super-secret",
    "default-secret",
    "test-secret-only",
    "password123",
    "0123456789abcdef0123456789abcdef",
)


@dataclass(frozen=True)
class OperationPolicy:
    """Authoritative server-side RBAC policy for a named protected operation."""
    operation: str
    allowed_roles: FrozenSet[str]
    require_human: bool = False
    require_review_confirmation: bool = False


OPERATION_POLICIES: Dict[str, OperationPolicy] = {
    "read_task": OperationPolicy(
        operation="read_task",
        allowed_roles=frozenset({ROLE_VIEWER, ROLE_OPERATOR, ROLE_APPROVER, ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "create_plan_task": OperationPolicy(
        operation="create_plan_task",
        allowed_roles=frozenset({ROLE_OPERATOR, ROLE_APPROVER, ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "synthesize_patch": OperationPolicy(
        operation="synthesize_patch",
        allowed_roles=frozenset({ROLE_OPERATOR, ROLE_APPROVER, ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "execute_sandbox": OperationPolicy(
        operation="execute_sandbox",
        allowed_roles=frozenset({ROLE_OPERATOR, ROLE_APPROVER, ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "approve_patch": OperationPolicy(
        operation="approve_patch",
        allowed_roles=frozenset({ROLE_APPROVER, ROLE_SECURITY_ADMIN}),
        require_human=True,
        require_review_confirmation=True,
    ),
    "approve_repair": OperationPolicy(
        operation="approve_repair",
        allowed_roles=frozenset({ROLE_APPROVER, ROLE_SECURITY_ADMIN}),
        require_human=True,
        require_review_confirmation=True,
    ),
    "revoke_approval": OperationPolicy(
        operation="revoke_approval",
        allowed_roles=frozenset({ROLE_APPROVER, ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "apply_real_codebase": OperationPolicy(
        operation="apply_real_codebase",
        allowed_roles=frozenset({ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "rollback_real_codebase": OperationPolicy(
        operation="rollback_real_codebase",
        allowed_roles=frozenset({ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "save_codebase_file": OperationPolicy(
        operation="save_codebase_file",
        allowed_roles=frozenset({ROLE_DEPLOYER, ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "upload_repository": OperationPolicy(
        operation="upload_repository",
        allowed_roles=frozenset({ROLE_OPERATOR, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "run_evaluation": OperationPolicy(
        operation="run_evaluation",
        allowed_roles=frozenset({ROLE_OPERATOR, ROLE_SECURITY_ADMIN}),
        require_human=False,
    ),
    "revoke_token": OperationPolicy(
        operation="revoke_token",
        allowed_roles=frozenset({ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "migrate_task_schema": OperationPolicy(
        operation="migrate_task_schema",
        allowed_roles=frozenset({ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "schema_migration": OperationPolicy(
        operation="schema_migration",
        allowed_roles=frozenset({ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "audit_diagnostics": OperationPolicy(
        operation="audit_diagnostics",
        allowed_roles=frozenset({ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "read_task_diagnostics": OperationPolicy(
        operation="read_task_diagnostics",
        allowed_roles=frozenset({ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
    "grant_human_approval": OperationPolicy(
        operation="grant_human_approval",
        allowed_roles=frozenset({ROLE_APPROVER, ROLE_SECURITY_ADMIN}),
        require_human=True,
    ),
}


# =============================================================================
# Sanitized Security Exception Hierarchy (Never Expose Secrets)
# =============================================================================

class AuthError(Exception):
    """Base authentication/authorization exception with sanitized client-facing payload."""

    def __init__(self, public_message: str, code: str = "AUTH_ERROR", status_code: int = 401):
        super().__init__(public_message)
        self.public_message = public_message
        self.code = code
        self.status_code = status_code

    def to_response_dict(self) -> Dict[str, Any]:
        return {
            "success": False,
            "error": self.public_message,
            "error_code": self.code,
        }


class AuthNotConfiguredError(AuthError):
    def __init__(self, public_message: str = "Authentication is not configured on the server."):
        super().__init__(public_message, code="AUTH_NOT_CONFIGURED", status_code=503)


class AuthStateCorruptedError(AuthError):
    def __init__(self, public_message: str = "Authentication security state is corrupted or unverifiable."):
        super().__init__(public_message, code="AUTH_STATE_CORRUPTED", status_code=503)


class AuthenticationFailedError(AuthError):
    def __init__(self, public_message: str = "Authentication required.", code: str = "AUTHENTICATION_REQUIRED"):
        super().__init__(public_message, code=code, status_code=401)


class AuthorizationDeniedError(AuthError):
    def __init__(self, public_message: str = "Authorization denied.", code: str = "AUTHORIZATION_DENIED"):
        super().__init__(public_message, code=code, status_code=403)


# =============================================================================
# Cryptographic & Helper Utilities
# =============================================================================

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Empty base64url segment.")
    try:
        encoded.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("Non-ASCII base64url segment.") from exc
    pad_len = (-len(encoded)) % 4
    try:
        return base64.urlsafe_b64decode(encoded + ("=" * pad_len))
    except Exception as exc:
        raise ValueError("Malformed base64url segment.") from exc


def _is_valid_sha256_hex(val: Any) -> bool:
    return isinstance(val, str) and bool(SHA256_HEX_REGEX.match(val))


def _canonicalize_path(path_str: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.realpath(path_str)))


def _normalize_rel_path(rel_path: str) -> str:
    p = str(rel_path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p


def validate_signing_secret(secret: Any) -> bytes:
    """
    Validates DEVPILOT_AUTH_SIGNING_SECRET strictly (fail-closed):
    - Must be a non-empty string with >= 32 UTF-8 bytes.
    - Must contain >= 12 distinct byte values (rejects degenerate low-entropy strings).
    - Must not contain known placeholder/weak substrings.
    Never includes the secret value in any raised error message.
    """
    if not isinstance(secret, str) or not secret:
        raise AuthNotConfiguredError(
            "DEVPILOT_AUTH_SIGNING_SECRET is required and must be configured with at least 32 bytes of entropy."
        )
    secret_bytes = secret.encode("utf-8")
    if len(secret_bytes) < MIN_SIGNING_SECRET_BYTES:
        raise AuthNotConfiguredError(
            f"DEVPILOT_AUTH_SIGNING_SECRET must be at least {MIN_SIGNING_SECRET_BYTES} bytes."
        )
    if len(set(secret_bytes)) < MIN_SIGNING_SECRET_DISTINCT_BYTES:
        raise AuthNotConfiguredError(
            "DEVPILOT_AUTH_SIGNING_SECRET has insufficient entropy."
        )
    lower_secret = secret.lower()
    for weak in WEAK_SECRET_SUBSTRINGS:
        if weak in lower_secret:
            raise AuthNotConfiguredError(
                "DEVPILOT_AUTH_SIGNING_SECRET uses a prohibited weak or placeholder value."
            )
    return secret_bytes


def hash_password(password: str, algorithm: str = "scrypt") -> str:
    """
    Hashes a password using a cryptographically random 16-byte salt and either
    scrypt (default) or PBKDF2-HMAC-SHA256 (>= 600,000 iterations).
    """
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be a string of at least {MIN_PASSWORD_LENGTH} characters.")
    salt = secrets.token_bytes(16)
    pwd_bytes = password.encode("utf-8")

    if algorithm == "scrypt":
        dk = hashlib.scrypt(
            pwd_bytes,
            salt=salt,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            dklen=SCRYPT_DKLEN,
        )
        return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64url_encode(salt)}${_b64url_encode(dk)}"
    if algorithm == "pbkdf2_sha256":
        dk = hashlib.pbkdf2_hmac("sha256", pwd_bytes, salt, PBKDF2_MIN_ITERATIONS, dklen=32)
        return f"pbkdf2_sha256${PBKDF2_MIN_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(dk)}"
    raise ValueError("Unsupported password hashing algorithm.")


def is_valid_password_hash_format(stored_hash: Any) -> bool:
    """Validates password hash format without evaluating a password."""
    if not isinstance(stored_hash, str) or not stored_hash:
        return False
    parts = stored_hash.split("$")
    try:
        if parts[0] == "scrypt" and len(parts) == 6:
            n_val, r_val, p_val = int(parts[1]), int(parts[2]), int(parts[3])
            if n_val < 16384 or (n_val & (n_val - 1)) != 0 or r_val < 8 or p_val < 1:
                return False
            salt = _b64url_decode(parts[4])
            dk = _b64url_decode(parts[5])
            return len(salt) >= 16 and len(dk) >= 32
        if parts[0] == "pbkdf2_sha256" and len(parts) == 4:
            iterations = int(parts[1])
            if iterations < PBKDF2_MIN_ITERATIONS:
                return False
            salt = _b64url_decode(parts[2])
            dk = _b64url_decode(parts[3])
            return len(salt) >= 16 and len(dk) >= 32
    except Exception:
        return False
    return False


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifies password against salted scrypt or pbkdf2_sha256 hash in constant time."""
    if not isinstance(password, str) or not password or not is_valid_password_hash_format(stored_hash):
        return False
    parts = stored_hash.split("$")
    pwd_bytes = password.encode("utf-8")
    try:
        if parts[0] == "scrypt":
            n_val, r_val, p_val = int(parts[1]), int(parts[2]), int(parts[3])
            salt = _b64url_decode(parts[4])
            expected_dk = _b64url_decode(parts[5])
            derived = hashlib.scrypt(
                pwd_bytes,
                salt=salt,
                n=n_val,
                r=r_val,
                p=p_val,
                dklen=len(expected_dk),
            )
            return hmac.compare_digest(derived, expected_dk)
        if parts[0] == "pbkdf2_sha256":
            iterations = int(parts[1])
            salt = _b64url_decode(parts[2])
            expected_dk = _b64url_decode(parts[3])
            derived = hashlib.pbkdf2_hmac("sha256", pwd_bytes, salt, iterations, dklen=len(expected_dk))
            return hmac.compare_digest(derived, expected_dk)
    except Exception:
        return False
    return False


# =============================================================================
# Cross-Process File Locking & Atomic JSON Persistence
# =============================================================================

@contextlib.contextmanager
def _cross_process_file_lock(lock_path: str, thread_lock: threading.Lock, timeout_seconds: float = 5.0):
    """
    Acquires both an in-process thread lock and an advisory OS file lock
    (msvcrt.locking on Windows, fcntl.flock on POSIX).
    """
    parent = os.path.dirname(os.path.abspath(lock_path))
    os.makedirs(parent, exist_ok=True)
    with thread_lock:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        locked = False
        deadline = time.monotonic() + timeout_seconds
        try:
            # Ensure lock file has at least 1 byte for msvcrt byte-range locking
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
                os.fsync(fd)

            while True:
                try:
                    if msvcrt is not None and os.name == "nt":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    elif fcntl is not None:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise AuthStateCorruptedError("Timed out acquiring authentication state lock.")
                    time.sleep(0.01)
            yield
        finally:
            if locked:
                try:
                    if msvcrt is not None and os.name == "nt":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    elif fcntl is not None:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass


def _atomic_write_json(target_path: str, payload: Dict[str, Any]) -> None:
    """Atomically writes JSON using same-directory temp file + flush + fsync + os.replace."""
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = os.path.join(parent, f".tmp_auth_{uuid.uuid4().hex[:12]}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        fd = os.open(tmp_path, flags, 0o600)
        with os.fdopen(fd, "wb") as f_out:
            raw = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
            f_out.write(raw)
            f_out.flush()
            os.fsync(f_out.fileno())
        os.replace(tmp_path, target_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# =============================================================================
# Principal Models (Safe Repr, No Secret Leakage)
# =============================================================================

@dataclass(frozen=True)
class RegisteredPrincipal:
    """Authoritative server-side principal entry."""
    actor_id: str
    principal_type: str
    roles: Tuple[str, ...]
    password_hash: Optional[str] = None
    disabled: bool = False
    display_name: Optional[str] = None

    def __repr__(self) -> str:
        return (
            f"RegisteredPrincipal(actor_id={self.actor_id!r}, "
            f"principal_type={self.principal_type!r}, roles={self.roles!r}, "
            f"disabled={self.disabled!r})"
        )


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """
    Verified server-side authenticated identity derived strictly from a validated
    credential or signed token + authoritative server registry lookup.
    """
    actor_id: str
    principal_type: str
    roles: Tuple[str, ...]
    auth_method: str
    token_id: str
    issued_at: float
    expires_at: float
    actor_label: Optional[str] = None
    session_signature: Optional[str] = None

    @property
    def is_human(self) -> bool:
        if self.principal_type != PRINCIPAL_TYPE_HUMAN:
            return False
        if not isinstance(self.actor_id, str) or not self.actor_id.strip():
            return False
        return self.actor_id.strip().lower() not in SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES

    def has_any_role(self, allowed_roles: Iterable[str]) -> bool:
        allowed_set = set(allowed_roles)
        return any(r in allowed_set for r in self.roles)

    def to_audit_dict(self) -> Dict[str, Any]:
        return {
            "authenticated_actor": self.actor_id,
            "principal_type": self.principal_type,
            "actor_roles": sorted(list(self.roles)),
            "auth_method": self.auth_method,
            "session_id": self.token_id,
            "actor_label": self.actor_label,
        }


# =============================================================================
# Persistent Cross-Process Token Revocation Store (Fail-Closed)
# =============================================================================

class TokenRevocationStore:
    """
    Durable, cross-process locked, integrity-checked token revocation store.
    Fails closed (AuthStateCorruptedError) if the backing file is missing after
    initialization, unreadable, malformed, or has an invalid integrity digest.
    """

    def __init__(self, store_path: str):
        if not isinstance(store_path, str) or not store_path.strip():
            raise AuthNotConfiguredError("Revocation store path must be configured.")
        self.store_path = os.path.abspath(store_path)
        self.lock_path = self.store_path + ".lock"
        self._thread_lock = threading.Lock()
        self._ensure_initialized()

    @staticmethod
    def _compute_store_digest(revoked_tokens: Dict[str, Dict[str, Any]]) -> str:
        canonical = json.dumps(
            {
                "schema_version": REVOCATION_STORE_SCHEMA_VERSION,
                "revoked_tokens": revoked_tokens,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _ensure_initialized(self) -> None:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            if not os.path.exists(self.store_path):
                empty_revoked: Dict[str, Dict[str, Any]] = {}
                payload = {
                    "schema_version": REVOCATION_STORE_SCHEMA_VERSION,
                    "revoked_tokens": empty_revoked,
                    "store_digest": self._compute_store_digest(empty_revoked),
                }
                _atomic_write_json(self.store_path, payload)
            else:
                # Validate existing file immediately (fail closed if corrupted)
                self._read_and_validate_unlocked()

    def _read_and_validate_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.isfile(self.store_path):
            raise AuthStateCorruptedError("Token revocation store file is missing.")
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            raise AuthStateCorruptedError("Token revocation store contains invalid JSON.") from exc

        if not isinstance(data, dict):
            raise AuthStateCorruptedError("Token revocation store root must be a JSON object.")
        if data.get("schema_version") != REVOCATION_STORE_SCHEMA_VERSION:
            raise AuthStateCorruptedError("Token revocation store schema version is invalid.")
        revoked = data.get("revoked_tokens")
        if not isinstance(revoked, dict):
            raise AuthStateCorruptedError("Token revocation store 'revoked_tokens' must be a JSON object.")
        for jti, meta in revoked.items():
            if not isinstance(jti, str) or not jti.strip() or not isinstance(meta, dict):
                raise AuthStateCorruptedError("Token revocation store contains malformed entry.")
        stored_digest = data.get("store_digest")
        if not _is_valid_sha256_hex(stored_digest):
            raise AuthStateCorruptedError("Token revocation store is missing a valid integrity digest.")
        expected_digest = self._compute_store_digest(revoked)
        if not hmac.compare_digest(stored_digest.lower(), expected_digest.lower()):
            raise AuthStateCorruptedError("Token revocation store integrity digest mismatch.")
        return revoked

    def is_revoked(self, token_id: str) -> bool:
        if not isinstance(token_id, str) or not token_id.strip():
            raise AuthenticationFailedError("Invalid token identifier.", code="TOKEN_INVALID")
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            revoked = self._read_and_validate_unlocked()
            return token_id in revoked

    def revoke(
        self,
        token_id: str,
        *,
        revoked_by: str,
        reason: str,
        expires_at: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not isinstance(token_id, str) or not TOKEN_ID_REGEX.match(token_id):
            raise ValueError("Invalid token_id format for revocation.")
        if not isinstance(revoked_by, str) or not revoked_by.strip():
            raise ValueError("revoked_by must be a non-empty authenticated actor ID.")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Revocation reason must be a non-empty string.")

        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            revoked = self._read_and_validate_unlocked()
            now = time.time()
            entry = {
                "token_id": token_id,
                "revoked_at": now,
                "revoked_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                "revoked_by": revoked_by.strip(),
                "reason": reason.strip(),
                "expires_at": expires_at,
            }
            revoked[token_id] = entry
            payload = {
                "schema_version": REVOCATION_STORE_SCHEMA_VERSION,
                "revoked_tokens": revoked,
                "store_digest": self._compute_store_digest(revoked),
            }
            _atomic_write_json(self.store_path, payload)
            return entry


class IssuedSessionStore:
    """
    Durable, cross-process locked store of server-issued authentication sessions.
    Guarantees that AuthenticatedPrincipal instances cannot be fabricated in-memory
    or replayed after revocation/expiry.
    """

    def __init__(self, store_path: str):
        if not isinstance(store_path, str) or not store_path.strip():
            raise AuthNotConfiguredError("Issued session store path must be configured.")
        self.store_path = os.path.abspath(store_path)
        self.lock_path = self.store_path + ".lock"
        self._thread_lock = threading.Lock()
        self._ensure_initialized()

    @staticmethod
    def _compute_store_digest(sessions: Dict[str, Dict[str, Any]]) -> str:
        canonical = json.dumps(
            {
                "schema_version": SESSION_STORE_SCHEMA_VERSION,
                "sessions": sessions,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _ensure_initialized(self) -> None:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            if not os.path.exists(self.store_path):
                empty: Dict[str, Dict[str, Any]] = {}
                payload = {
                    "schema_version": SESSION_STORE_SCHEMA_VERSION,
                    "sessions": empty,
                    "store_digest": self._compute_store_digest(empty),
                }
                _atomic_write_json(self.store_path, payload)
            else:
                self._read_and_validate_unlocked()

    def _read_and_validate_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.isfile(self.store_path):
            raise AuthStateCorruptedError("Issued session store file is missing.")
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            raise AuthStateCorruptedError("Issued session store contains invalid JSON.") from exc

        if not isinstance(data, dict):
            raise AuthStateCorruptedError("Issued session store root must be a JSON object.")
        if data.get("schema_version") != SESSION_STORE_SCHEMA_VERSION:
            raise AuthStateCorruptedError("Issued session store schema version is invalid.")
        sessions = data.get("sessions")
        if not isinstance(sessions, dict):
            raise AuthStateCorruptedError("Issued session store 'sessions' must be a JSON object.")
        for jti, meta in sessions.items():
            if not isinstance(jti, str) or not jti.strip() or not isinstance(meta, dict):
                raise AuthStateCorruptedError("Issued session store contains malformed entry.")
        stored_digest = data.get("store_digest")
        if not _is_valid_sha256_hex(stored_digest):
            raise AuthStateCorruptedError("Issued session store is missing a valid integrity digest.")
        expected_digest = self._compute_store_digest(sessions)
        if not hmac.compare_digest(stored_digest.lower(), expected_digest.lower()):
            raise AuthStateCorruptedError("Issued session store integrity digest mismatch.")
        return sessions

    def record_session(self, session_meta: Dict[str, Any]) -> None:
        token_id = session_meta["token_id"]
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            sessions = self._read_and_validate_unlocked()
            now = time.time()
            active = {k: v for k, v in sessions.items() if float(v.get("expires_at", 0.0)) > now}
            active[token_id] = session_meta
            payload = {
                "schema_version": SESSION_STORE_SCHEMA_VERSION,
                "sessions": active,
                "store_digest": self._compute_store_digest(active),
            }
            _atomic_write_json(self.store_path, payload)

    def get_session(self, token_id: str) -> Optional[Dict[str, Any]]:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            sessions = self._read_and_validate_unlocked()
            return sessions.get(token_id)

    def revoke_session(self, token_id: str) -> None:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            sessions = self._read_and_validate_unlocked()
            if token_id in sessions:
                sessions.pop(token_id, None)
                payload = {
                    "schema_version": SESSION_STORE_SCHEMA_VERSION,
                    "sessions": sessions,
                    "store_digest": self._compute_store_digest(sessions),
                }
                _atomic_write_json(self.store_path, payload)

    def revoke_sessions_for_actor(self, actor_id: str) -> None:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            sessions = self._read_and_validate_unlocked()
            remaining = {k: v for k, v in sessions.items() if v.get("actor_id") != actor_id}
            payload = {
                "schema_version": SESSION_STORE_SCHEMA_VERSION,
                "sessions": remaining,
                "store_digest": self._compute_store_digest(remaining),
            }
            _atomic_write_json(self.store_path, payload)

    def get_all_active_sessions(self) -> Dict[str, Dict[str, Any]]:
        with _cross_process_file_lock(self.lock_path, self._thread_lock):
            sessions = self._read_and_validate_unlocked()
            now = time.time()
            return {k: v for k, v in sessions.items() if float(v.get("expires_at", 0.0)) > now}


# =============================================================================
# Core Server-Side AuthService & RBAC Engine
# =============================================================================

class AuthService:
    """
    Fail-closed server-side authentication, session management, token revocation,
    RBAC authorization, and human-approval binding engine.
    """

    def __init__(
        self,
        *,
        signing_secret: Optional[str] = None,
        users_config: Optional[List[Dict[str, Any]]] = None,
        users_file: Optional[str] = None,
        tokens_config: Optional[List[Dict[str, Any]]] = None,
        tokens_file: Optional[str] = None,
        revocation_store_path: Optional[str] = None,
        session_store_path: Optional[str] = None,
        default_session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
        default_approval_ttl_seconds: int = DEFAULT_APPROVAL_TTL_SECONDS,
        load_from_env: bool = False,
    ):
        self._config_lock = threading.RLock()
        self._signing_secret_bytes: Optional[bytes] = None
        self._principals: Dict[str, RegisteredPrincipal] = {}
        self._static_tokens: Dict[str, Dict[str, Any]] = {}
        self._revocation_store: Optional[TokenRevocationStore] = None
        self._session_store: Optional[IssuedSessionStore] = None
        self._issued_sessions: Dict[str, Dict[str, Any]] = {}
        self._session_lock = threading.Lock()
        self._config_error: Optional[AuthError] = None

        if not isinstance(default_session_ttl_seconds, int) or isinstance(default_session_ttl_seconds, bool):
            raise AuthNotConfiguredError("default_session_ttl_seconds must be an integer.")
        if default_session_ttl_seconds <= 0 or default_session_ttl_seconds > MAX_SESSION_TTL_SECONDS:
            raise AuthNotConfiguredError(
                f"default_session_ttl_seconds must be between 1 and {MAX_SESSION_TTL_SECONDS}."
            )
        if not isinstance(default_approval_ttl_seconds, int) or isinstance(default_approval_ttl_seconds, bool):
            raise AuthNotConfiguredError("default_approval_ttl_seconds must be an integer.")
        if default_approval_ttl_seconds <= 0 or default_approval_ttl_seconds > MAX_APPROVAL_TTL_SECONDS:
            raise AuthNotConfiguredError(
                f"default_approval_ttl_seconds must be between 1 and {MAX_APPROVAL_TTL_SECONDS}."
            )

        self.default_session_ttl_seconds = default_session_ttl_seconds
        self.default_approval_ttl_seconds = default_approval_ttl_seconds

        try:
            self._configure(
                signing_secret=signing_secret,
                users_config=users_config,
                users_file=users_file,
                tokens_config=tokens_config,
                tokens_file=tokens_file,
                revocation_store_path=revocation_store_path,
                session_store_path=session_store_path,
                load_from_env=load_from_env,
            )
        except AuthError as err:
            # Retain fail-closed error so caller can inspect is_configured or fail closed on every request
            self._config_error = err

    @classmethod
    def from_environment(cls) -> "AuthService":
        """Constructs an AuthService strictly from environment configuration (fail-closed if unset)."""
        return cls(load_from_env=True)

    def __repr__(self) -> str:
        return (
            f"AuthService(is_configured={self.is_configured!r}, "
            f"principals_count={len(self._principals)}, "
            f"static_tokens_count={len(self._static_tokens)}, "
            f"active_sessions_count={len(self._issued_sessions)})"
        )

    @property
    def is_configured(self) -> bool:
        return (
            self._config_error is None
            and self._signing_secret_bytes is not None
            and len(self._principals) > 0
            and self._revocation_store is not None
            and self._session_store is not None
        )

    def _ensure_ready(self) -> None:
        if self._config_error is not None:
            raise self._config_error
        if (
            self._signing_secret_bytes is None
            or not self._principals
            or self._revocation_store is None
            or self._session_store is None
        ):
            raise AuthNotConfiguredError("Authentication service is not configured.")

    def _configure(
        self,
        *,
        signing_secret: Optional[str],
        users_config: Optional[List[Dict[str, Any]]],
        users_file: Optional[str],
        tokens_config: Optional[List[Dict[str, Any]]],
        tokens_file: Optional[str],
        revocation_store_path: Optional[str],
        session_store_path: Optional[str] = None,
        load_from_env: bool,
    ) -> None:
        raw_secret = signing_secret
        if raw_secret is None and load_from_env:
            raw_secret = os.environ.get("DEVPILOT_AUTH_SIGNING_SECRET") or os.environ.get("DEVPILOT_SIGNING_SECRET")
        self._signing_secret_bytes = validate_signing_secret(raw_secret)

        # Load authoritative principal registry (never default users!)
        raw_users = users_config
        effective_users_file = users_file or (os.environ.get("DEVPILOT_AUTH_USERS_FILE") if load_from_env else None)
        if raw_users is None and effective_users_file:
            raw_users = self._load_json_list_file(effective_users_file, "principal registry")
        if raw_users is None and load_from_env:
            env_users_json = os.environ.get("DEVPILOT_AUTH_USERS_JSON")
            if env_users_json:
                raw_users = self._parse_json_list_str(env_users_json, "principal registry")

        if raw_users is None:
            raise AuthNotConfiguredError(
                "Authoritative principal registry is not configured (DEVPILOT_AUTH_USERS_FILE or DEVPILOT_AUTH_USERS_JSON required)."
            )
        self._principals = self._validate_principals_registry(raw_users)

        # Optional pre-provisioned hashed API tokens (strictly bound to authoritative registry)
        raw_tokens = tokens_config
        effective_tokens_file = tokens_file or (os.environ.get("DEVPILOT_AUTH_TOKENS_FILE") if load_from_env else None)
        if raw_tokens is None and effective_tokens_file:
            raw_tokens = self._load_json_list_file(effective_tokens_file, "configured tokens")
        if raw_tokens is None and load_from_env:
            env_tokens_json = os.environ.get("DEVPILOT_AUTH_TOKENS_JSON")
            if env_tokens_json:
                raw_tokens = self._parse_json_list_str(env_tokens_json, "configured tokens")

        if raw_tokens is not None:
            self._static_tokens = self._validate_static_tokens(raw_tokens, self._principals)

        # Revocation store path
        rev_path = revocation_store_path
        if rev_path is None and load_from_env:
            rev_path = os.environ.get("DEVPILOT_AUTH_REVOCATION_STORE")
        if not rev_path:
            raise AuthNotConfiguredError(
                "Persistent token revocation store path is not configured (DEVPILOT_AUTH_REVOCATION_STORE required)."
            )
        self._revocation_store = TokenRevocationStore(rev_path)

        # Issued sessions store path (defaults alongside revocation store)
        sess_path = session_store_path
        if sess_path is None and load_from_env:
            sess_path = os.environ.get("DEVPILOT_AUTH_SESSION_STORE")
        if not sess_path:
            sess_path = rev_path + ".sessions.json"
        self._session_store = IssuedSessionStore(sess_path)
        self._issued_sessions = self._session_store.get_all_active_sessions()

    @staticmethod
    def _load_json_list_file(path: str, label: str) -> List[Dict[str, Any]]:
        if not isinstance(path, str) or not os.path.isfile(path):
            raise AuthNotConfiguredError(f"Configured {label} file is missing or unreadable.")
        try:
            with open(path, "r", encoding="utf-8") as f:
                parsed = json.load(f)
        except Exception as exc:
            raise AuthStateCorruptedError(f"Configured {label} file contains invalid JSON.") from exc
        if isinstance(parsed, dict) and isinstance(parsed.get("principals"), list):
            return parsed["principals"]
        if isinstance(parsed, dict) and isinstance(parsed.get("tokens"), list):
            return parsed["tokens"]
        if not isinstance(parsed, list):
            raise AuthStateCorruptedError(f"Configured {label} file must contain a JSON list.")
        return parsed

    @staticmethod
    def _parse_json_list_str(raw: str, label: str) -> List[Dict[str, Any]]:
        try:
            parsed = json.loads(raw)
        except Exception as exc:
            raise AuthStateCorruptedError(f"Configured {label} JSON is malformed.") from exc
        if not isinstance(parsed, list):
            raise AuthStateCorruptedError(f"Configured {label} JSON must be a list.")
        return parsed

    @staticmethod
    def _validate_principals_registry(raw_users: Any) -> Dict[str, RegisteredPrincipal]:
        if not isinstance(raw_users, list) or len(raw_users) == 0:
            raise AuthStateCorruptedError("Authoritative principal registry must be a non-empty list.")

        registry: Dict[str, RegisteredPrincipal] = {}
        for idx, entry in enumerate(raw_users):
            if not isinstance(entry, dict):
                raise AuthStateCorruptedError(f"Principal registry entry {idx} is malformed.")

            actor_id = entry.get("actor_id")
            if not isinstance(actor_id, str) or not ACTOR_ID_REGEX.match(actor_id):
                raise AuthStateCorruptedError(f"Principal registry entry {idx} has invalid actor_id.")
            if actor_id in registry:
                raise AuthStateCorruptedError(f"Duplicate actor_id detected in principal registry at index {idx}.")

            ptype = entry.get("principal_type")
            if not isinstance(ptype, str) or ptype not in VALID_PRINCIPAL_TYPES:
                raise AuthStateCorruptedError(f"Principal registry entry {idx} has invalid principal_type.")

            if ptype == PRINCIPAL_TYPE_HUMAN and actor_id.strip().lower() in SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES:
                raise AuthStateCorruptedError(
                    f"Principal registry entry {idx} uses a forbidden reserved/default identity for a HUMAN principal."
                )

            roles_raw = entry.get("roles")
            if not isinstance(roles_raw, list) or len(roles_raw) == 0:
                raise AuthStateCorruptedError(f"Principal registry entry {idx} must declare at least one valid role.")
            cleaned_roles: List[str] = []
            for role in roles_raw:
                if not isinstance(role, str) or role not in VALID_ROLES:
                    raise AuthStateCorruptedError(f"Principal registry entry {idx} contains unknown role.")
                if role not in cleaned_roles:
                    cleaned_roles.append(role)

            pwd_hash = entry.get("password_hash")
            if "password" in entry:
                raise AuthStateCorruptedError(
                    f"Principal registry entry {idx} contains plaintext 'password'; only salted 'password_hash' is permitted."
                )
            if pwd_hash is not None and not is_valid_password_hash_format(pwd_hash):
                raise AuthStateCorruptedError(f"Principal registry entry {idx} has invalid or weak password_hash format.")

            disabled = entry.get("disabled", False)
            if not isinstance(disabled, bool):
                raise AuthStateCorruptedError(f"Principal registry entry {idx} 'disabled' must be boolean.")

            display_name = entry.get("display_name")
            if display_name is not None and not isinstance(display_name, str):
                raise AuthStateCorruptedError(f"Principal registry entry {idx} 'display_name' must be string.")

            registry[actor_id] = RegisteredPrincipal(
                actor_id=actor_id,
                principal_type=ptype,
                roles=tuple(sorted(cleaned_roles)),
                password_hash=pwd_hash,
                disabled=disabled,
                display_name=display_name,
            )

        return registry

    @staticmethod
    def _validate_static_tokens(
        raw_tokens: Any,
        principals: Dict[str, RegisteredPrincipal],
    ) -> Dict[str, Dict[str, Any]]:
        if not isinstance(raw_tokens, list):
            raise AuthStateCorruptedError("Configured API token store must be a JSON list.")
        validated: Dict[str, Dict[str, Any]] = {}
        seen_ids = set()
        for idx, entry in enumerate(raw_tokens):
            if not isinstance(entry, dict):
                raise AuthStateCorruptedError(f"Configured token entry {idx} is malformed.")
            if "token" in entry or "raw_token" in entry:
                raise AuthStateCorruptedError(
                    f"Configured token entry {idx} must store 'token_sha256', never a plaintext token."
                )
            tok_sha = entry.get("token_sha256")
            if not _is_valid_sha256_hex(tok_sha):
                raise AuthStateCorruptedError(f"Configured token entry {idx} missing valid 64-hex token_sha256.")
            tok_id = entry.get("token_id")
            if not isinstance(tok_id, str) or not TOKEN_ID_REGEX.match(tok_id):
                raise AuthStateCorruptedError(f"Configured token entry {idx} has invalid token_id.")
            if tok_id in seen_ids:
                raise AuthStateCorruptedError(f"Duplicate token_id at configured token entry {idx}.")
            seen_ids.add(tok_id)

            actor_id = entry.get("actor_id")
            if not isinstance(actor_id, str) or actor_id not in principals:
                raise AuthStateCorruptedError(
                    f"Configured token entry {idx} references unknown actor_id not in authoritative registry."
                )

            exp = entry.get("expires_at")
            if type(exp) not in (int, float) or isinstance(exp, bool) or exp <= 0:
                raise AuthStateCorruptedError(f"Configured token entry {idx} missing valid positive expires_at.")

            disabled = entry.get("disabled", False)
            if not isinstance(disabled, bool):
                raise AuthStateCorruptedError(f"Configured token entry {idx} 'disabled' must be boolean.")

            tok_sha_norm = tok_sha.lower()
            if tok_sha_norm in validated:
                raise AuthStateCorruptedError(f"Duplicate token_sha256 at configured token entry {idx}.")

            validated[tok_sha_norm] = {
                "token_id": tok_id,
                "actor_id": actor_id,
                "expires_at": float(exp),
                "disabled": disabled,
            }
        return validated

    # -------------------------------------------------------------------------
    # 1. Credential Authentication & Signed Expiring Token Issuance
    # -------------------------------------------------------------------------

    def _sign_segment(self, signing_input: bytes) -> bytes:
        assert self._signing_secret_bytes is not None
        return hmac.new(self._signing_secret_bytes, signing_input, hashlib.sha256).digest()

    def _compute_principal_session_proof(
        self,
        actor_id: str,
        principal_type: str,
        token_id: str,
        issued_at: float,
        expires_at: float,
    ) -> str:
        payload = f"DEVPILOT_SESSION_PROOF:{actor_id}:{principal_type}:{token_id}:{issued_at:.6f}:{expires_at:.6f}".encode("utf-8")
        return _b64url_encode(self._sign_segment(payload))

    def _verify_principal_session_proof(self, principal: AuthenticatedPrincipal) -> bool:
        if not isinstance(principal, AuthenticatedPrincipal):
            return False
        sig = getattr(principal, "session_signature", None)
        if not sig or not isinstance(sig, str):
            return False
        expected_sig = self._compute_principal_session_proof(
            actor_id=principal.actor_id,
            principal_type=principal.principal_type,
            token_id=principal.token_id,
            issued_at=principal.issued_at,
            expires_at=principal.expires_at,
        )
        return hmac.compare_digest(sig, expected_sig)

    def issue_session_token(
        self,
        principal: RegisteredPrincipal,
        *,
        ttl_seconds: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Tuple[AuthenticatedPrincipal, str]:
        """Issues an HMAC-SHA256 signed, expiring session token for a verified registered principal."""
        self._ensure_ready()
        if principal.disabled:
            raise AuthenticationFailedError("Principal account is disabled.", code="PRINCIPAL_DISABLED")

        eff_ttl = self.default_session_ttl_seconds if ttl_seconds is None else ttl_seconds
        if not isinstance(eff_ttl, int) or isinstance(eff_ttl, bool) or eff_ttl <= 0 or eff_ttl > MAX_SESSION_TTL_SECONDS:
            raise AuthenticationFailedError(
                f"Requested session TTL must be between 1 and {MAX_SESSION_TTL_SECONDS} seconds.",
                code="INVALID_SESSION_TTL",
            )

        issued_at = float(time.time() if now is None else now)
        expires_at = issued_at + float(eff_ttl)
        jti = f"tok_{secrets.token_hex(16)}"

        header = {
            "alg": "HS256",
            "typ": "DEVPILOT_AUTH",
            "ver": TOKEN_SCHEMA_VERSION,
        }
        payload = {
            "schema": TOKEN_SCHEMA_VERSION,
            "jti": jti,
            "sub": principal.actor_id,
            "ptype": principal.principal_type,
            "roles": list(principal.roles),
            "iat": issued_at,
            "exp": expires_at,
        }
        h_b64 = _b64url_encode(json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        p_b64 = _b64url_encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        sig_b64 = _b64url_encode(self._sign_segment(signing_input))
        token = f"{h_b64}.{p_b64}.{sig_b64}"

        session_proof = self._compute_principal_session_proof(
            actor_id=principal.actor_id,
            principal_type=principal.principal_type,
            token_id=jti,
            issued_at=issued_at,
            expires_at=expires_at,
        )
        session_meta = {
            "token_id": jti,
            "actor_id": principal.actor_id,
            "principal_type": principal.principal_type,
            "roles": list(principal.roles),
            "issued_at": issued_at,
            "expires_at": expires_at,
            "auth_method": "SESSION_HMAC",
        }
        with self._session_lock:
            self._issued_sessions[jti] = session_meta
        if self._session_store is not None:
            self._session_store.record_session(session_meta)

        auth_principal = AuthenticatedPrincipal(
            actor_id=principal.actor_id,
            principal_type=principal.principal_type,
            roles=principal.roles,
            auth_method="SESSION_HMAC",
            token_id=jti,
            issued_at=issued_at,
            expires_at=expires_at,
            session_signature=session_proof,
        )
        return auth_principal, token

    def authenticate_credentials(
        self,
        actor_id: Any,
        password: Any,
        *,
        ttl_seconds: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Tuple[AuthenticatedPrincipal, str]:
        """
        Verifies caller credentials against the authoritative server-side registry
        using salted scrypt/pbkdf2_hmac password hashing in constant time.
        """
        self._ensure_ready()
        if not isinstance(actor_id, str) or not isinstance(password, str) or not actor_id.strip() or not password:
            raise AuthenticationFailedError("Invalid credentials.", code="INVALID_CREDENTIALS")

        with self._config_lock:
            reg = self._principals.get(actor_id.strip())

        if reg is None or not reg.password_hash:
            # Run dummy scrypt work to reduce timing side-channel between unknown user and bad password
            hashlib.scrypt(
                password.encode("utf-8"),
                salt=b"devpilot_dummy_s",
                n=SCRYPT_N,
                r=SCRYPT_R,
                p=SCRYPT_P,
                dklen=SCRYPT_DKLEN,
            )
            raise AuthenticationFailedError("Invalid credentials.", code="INVALID_CREDENTIALS")

        if not verify_password(password, reg.password_hash):
            raise AuthenticationFailedError("Invalid credentials.", code="INVALID_CREDENTIALS")

        if reg.disabled:
            raise AuthenticationFailedError("Principal account is disabled.", code="PRINCIPAL_DISABLED")

        return self.issue_session_token(reg, ttl_seconds=ttl_seconds, now=now)

    # -------------------------------------------------------------------------
    # 2. Token Verification & Persistent Revocation Checking
    # -------------------------------------------------------------------------

    def authenticate_token(
        self,
        raw_token: Any,
        *,
        now: Optional[float] = None,
        actor_label: Optional[str] = None,
    ) -> AuthenticatedPrincipal:
        """
        Authenticates a bearer token (signed HMAC-SHA256 session token or configured
        hashed API token), validates expiry and persistent revocation store, and
        resolves identity/roles strictly from the authoritative server registry.
        """
        self._ensure_ready()
        if not isinstance(raw_token, str) or not raw_token.strip():
            raise AuthenticationFailedError("Authentication token is required.", code="AUTHENTICATION_REQUIRED")

        token_str = raw_token.strip()
        cur_now = float(time.time() if now is None else now)

        # Path A: Compact 3-segment HMAC-SHA256 session token
        if token_str.count(".") == 2:
            return self._verify_signed_session_token(token_str, now=cur_now, actor_label=actor_label)

        # Path B: Pre-provisioned hashed API token (optional explicit server config)
        if self._static_tokens:
            return self._verify_static_api_token(token_str, now=cur_now, actor_label=actor_label)

        raise AuthenticationFailedError("Invalid authentication token.", code="TOKEN_INVALID")

    def _verify_signed_session_token(
        self,
        token_str: str,
        *,
        now: float,
        actor_label: Optional[str],
    ) -> AuthenticatedPrincipal:
        parts = token_str.split(".")
        if len(parts) != 3 or any(not p for p in parts):
            raise AuthenticationFailedError("Malformed authentication token.", code="TOKEN_INVALID")

        h_b64, p_b64, sig_b64 = parts
        try:
            provided_sig = _b64url_decode(sig_b64)
            signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        except Exception as exc:
            raise AuthenticationFailedError("Malformed authentication token.", code="TOKEN_INVALID") from exc

        expected_sig = self._sign_segment(signing_input)
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise AuthenticationFailedError("Invalid token signature.", code="TOKEN_INVALID")

        try:
            header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
            payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        except Exception as exc:
            raise AuthenticationFailedError("Malformed authentication token payload.", code="TOKEN_INVALID") from exc

        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise AuthenticationFailedError("Malformed authentication token structure.", code="TOKEN_INVALID")

        if (
            header.get("alg") != "HS256"
            or header.get("typ") != "DEVPILOT_AUTH"
            or header.get("ver") != TOKEN_SCHEMA_VERSION
            or payload.get("schema") != TOKEN_SCHEMA_VERSION
        ):
            raise AuthenticationFailedError("Unsupported or invalid token schema.", code="TOKEN_INVALID")

        jti = payload.get("jti")
        sub = payload.get("sub")
        ptype = payload.get("ptype")
        claimed_roles = payload.get("roles")
        iat = payload.get("iat")
        exp = payload.get("exp")

        if not isinstance(jti, str) or not TOKEN_ID_REGEX.match(jti):
            raise AuthenticationFailedError("Invalid token jti claim.", code="TOKEN_INVALID")
        if not isinstance(sub, str) or not ACTOR_ID_REGEX.match(sub):
            raise AuthenticationFailedError("Invalid token sub claim.", code="TOKEN_INVALID")
        if not isinstance(ptype, str) or ptype not in VALID_PRINCIPAL_TYPES:
            raise AuthenticationFailedError("Invalid token ptype claim.", code="TOKEN_INVALID")
        if not isinstance(claimed_roles, list) or len(claimed_roles) == 0 or not all(isinstance(r, str) and r in VALID_ROLES for r in claimed_roles):
            raise AuthenticationFailedError("Invalid token roles claim.", code="TOKEN_INVALID")
        if type(iat) not in (int, float) or isinstance(iat, bool) or iat <= 0:
            raise AuthenticationFailedError("Invalid token iat claim.", code="TOKEN_INVALID")
        if type(exp) not in (int, float) or isinstance(exp, bool) or exp <= iat:
            raise AuthenticationFailedError("Invalid token exp claim.", code="TOKEN_INVALID")
        if (exp - iat) > MAX_SESSION_TTL_SECONDS:
            raise AuthenticationFailedError("Token TTL exceeds maximum allowed duration.", code="TOKEN_INVALID")
        if iat > now + MAX_CLOCK_SKEW_SECONDS:
            raise AuthenticationFailedError("Token issued-at timestamp is in the future.", code="TOKEN_INVALID")
        if now >= exp:
            raise AuthenticationFailedError("Authentication token has expired.", code="TOKEN_EXPIRED")

        # Validate persistent revocation store on EVERY request
        assert self._revocation_store is not None
        if self._revocation_store.is_revoked(jti):
            raise AuthenticationFailedError("Authentication token has been revoked.", code="TOKEN_REVOKED")

        # Authoritative server-side principal & role resolution (never trust token claims alone!)
        with self._config_lock:
            reg = self._principals.get(sub)
        if reg is None:
            raise AuthenticationFailedError("Unknown authenticated principal.", code="TOKEN_INVALID")
        if reg.disabled:
            raise AuthenticationFailedError("Principal account is disabled.", code="PRINCIPAL_DISABLED")
        if reg.principal_type != ptype:
            raise AuthenticationFailedError("Token principal type does not match authoritative registry.", code="TOKEN_INVALID")

        # Reject any forged/stale escalated role claim not present in authoritative registry
        reg_role_set = set(reg.roles)
        if not set(claimed_roles).issubset(reg_role_set):
            raise AuthorizationDeniedError(
                "Token claims roles not granted by the authoritative server registry.",
                code="ROLE_CLAIM_MISMATCH",
            )

        safe_label = actor_label.strip()[:128] if isinstance(actor_label, str) and actor_label.strip() else None
        session_proof = self._compute_principal_session_proof(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            token_id=jti,
            issued_at=float(iat),
            expires_at=float(exp),
        )

        # Register validated active session in authoritative server session store
        session_meta = {
            "token_id": jti,
            "actor_id": reg.actor_id,
            "principal_type": reg.principal_type,
            "roles": list(reg.roles),
            "issued_at": float(iat),
            "expires_at": float(exp),
            "auth_method": "SESSION_HMAC",
        }
        with self._session_lock:
            self._issued_sessions[jti] = session_meta
        if self._session_store is not None:
            self._session_store.record_session(session_meta)

        return AuthenticatedPrincipal(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            roles=reg.roles,
            auth_method="SESSION_HMAC",
            token_id=jti,
            issued_at=float(iat),
            expires_at=float(exp),
            actor_label=safe_label,
            session_signature=session_proof,
        )

    def _verify_static_api_token(
        self,
        token_str: str,
        *,
        now: float,
        actor_label: Optional[str],
    ) -> AuthenticatedPrincipal:
        cand_sha = hashlib.sha256(token_str.encode("utf-8")).hexdigest().lower()
        matched_entry: Optional[Dict[str, Any]] = None
        for stored_sha, entry in self._static_tokens.items():
            if hmac.compare_digest(cand_sha, stored_sha):
                matched_entry = entry
        if matched_entry is None:
            raise AuthenticationFailedError("Invalid authentication token.", code="TOKEN_INVALID")
        if matched_entry.get("disabled") is True:
            raise AuthenticationFailedError("Authentication token is disabled.", code="TOKEN_REVOKED")
        if now >= float(matched_entry["expires_at"]):
            raise AuthenticationFailedError("Authentication token has expired.", code="TOKEN_EXPIRED")

        tok_id = matched_entry["token_id"]
        assert self._revocation_store is not None
        if self._revocation_store.is_revoked(tok_id):
            raise AuthenticationFailedError("Authentication token has been revoked.", code="TOKEN_REVOKED")

        with self._config_lock:
            reg = self._principals.get(matched_entry["actor_id"])
        if reg is None or reg.disabled:
            raise AuthenticationFailedError("Principal account is unavailable or disabled.", code="PRINCIPAL_DISABLED")

        safe_label = actor_label.strip()[:128] if isinstance(actor_label, str) and actor_label.strip() else None
        session_proof = self._compute_principal_session_proof(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            token_id=tok_id,
            issued_at=0.0,
            expires_at=float(matched_entry["expires_at"]),
        )
        return AuthenticatedPrincipal(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            roles=reg.roles,
            auth_method="CONFIGURED_TOKEN",
            token_id=tok_id,
            issued_at=0.0,
            expires_at=float(matched_entry["expires_at"]),
            actor_label=safe_label,
            session_signature=session_proof,
        )

    def revoke_token(
        self,
        caller_principal: AuthenticatedPrincipal,
        target_token_id: str,
        *,
        reason: str = "Explicit token revocation",
        expires_at: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Revokes a token persistently. Callers may always revoke their own active token
        (logout); revoking another token requires security_admin human authorization.
        """
        self._ensure_ready()
        if not isinstance(caller_principal, AuthenticatedPrincipal):
            raise AuthenticationFailedError("Authenticated principal is required.")
        if caller_principal.token_id != target_token_id:
            self.authorize_operation(caller_principal, "revoke_token")
        with self._session_lock:
            self._issued_sessions.pop(target_token_id, None)
        if self._session_store is not None:
            self._session_store.revoke_session(target_token_id)
        assert self._revocation_store is not None
        return self._revocation_store.revoke(
            target_token_id,
            revoked_by=caller_principal.actor_id,
            reason=reason,
            expires_at=expires_at,
        )

    def disable_principal(self, admin_principal: AuthenticatedPrincipal, target_actor_id: str) -> None:
        """Disables a principal in the authoritative registry (requires security_admin human)."""
        self._ensure_ready()
        self.authorize_operation(admin_principal, "revoke_token")
        with self._session_lock:
            to_remove = [tid for tid, s in self._issued_sessions.items() if s.get("actor_id") == target_actor_id]
            for tid in to_remove:
                self._issued_sessions.pop(tid, None)
        if self._session_store is not None:
            self._session_store.revoke_sessions_for_actor(target_actor_id)
        with self._config_lock:
            reg = self._principals.get(target_actor_id)
            if reg is None:
                raise ValueError("Target principal not found.")
            self._principals[target_actor_id] = RegisteredPrincipal(
                actor_id=reg.actor_id,
                principal_type=reg.principal_type,
                roles=reg.roles,
                password_hash=reg.password_hash,
                disabled=True,
                display_name=reg.display_name,
            )

    def update_principal_roles(
        self,
        admin_principal: AuthenticatedPrincipal,
        target_actor_id: str,
        new_roles: Iterable[str],
    ) -> None:
        """Updates roles in the authoritative registry (immediately affects existing tokens)."""
        self._ensure_ready()
        self.authorize_operation(admin_principal, "revoke_token")
        role_list = sorted(set(new_roles))
        if not role_list or not all(isinstance(r, str) and r in VALID_ROLES for r in role_list):
            raise ValueError("new_roles must be a non-empty collection of valid roles.")
        with self._config_lock:
            reg = self._principals.get(target_actor_id)
            if reg is None:
                raise ValueError("Target principal not found.")
            self._principals[target_actor_id] = RegisteredPrincipal(
                actor_id=reg.actor_id,
                principal_type=reg.principal_type,
                roles=tuple(role_list),
                password_hash=reg.password_hash,
                disabled=reg.disabled,
                display_name=reg.display_name,
            )

    # -------------------------------------------------------------------------
    # 3. Server-Side RBAC Authorization (Separate from Authentication)
    # -------------------------------------------------------------------------

    def authorize_operation(
        self,
        principal: Any,
        operation: Optional[str] = None,
        *,
        required_roles: Optional[Iterable[str]] = None,
        require_human: Optional[bool] = None,
        now: Optional[float] = None,
    ) -> AuthenticatedPrincipal:
        """
        Enforces server-side RBAC and principal-type constraints against the
        authoritative principal registry, session store, and revocation store.
        """
        self._ensure_ready()
        if not isinstance(principal, AuthenticatedPrincipal):
            raise AuthenticationFailedError("Verified AuthenticatedPrincipal is required.", code="AUTHENTICATION_REQUIRED")

        cur_now = float(time.time() if now is None else now)
        if cur_now >= principal.expires_at:
            raise AuthenticationFailedError("Authentication session has expired.", code="TOKEN_EXPIRED")

        assert self._revocation_store is not None
        if self._revocation_store.is_revoked(principal.token_id):
            raise AuthenticationFailedError("Authentication session has been revoked.", code="TOKEN_REVOKED")

        # 1. Authoritative server-side issued session verification
        with self._session_lock:
            active_session = self._issued_sessions.get(principal.token_id)
        if active_session is None and self._session_store is not None:
            active_session = self._session_store.get_session(principal.token_id)
            if active_session is not None:
                with self._session_lock:
                    self._issued_sessions[principal.token_id] = active_session

        is_valid_static = False
        if active_session is None and principal.auth_method == "CONFIGURED_TOKEN":
            for stored_sha, entry in self._static_tokens.items():
                if (
                    entry.get("token_id") == principal.token_id
                    and entry.get("actor_id") == principal.actor_id
                    and not entry.get("disabled")
                    and cur_now < float(entry["expires_at"])
                ):
                    is_valid_static = True
                    break

        if active_session is None and not is_valid_static:
            raise AuthenticationFailedError(
                "Security violation: Fabricated, unverified, or tampered AuthenticatedPrincipal context (session not issued by authoritative server).",
                code="AUTHENTICATION_REQUIRED",
            )

        if active_session is not None:
            if (
                active_session.get("actor_id") != principal.actor_id
                or active_session.get("principal_type") != principal.principal_type
                or abs(float(active_session.get("issued_at", 0.0)) - principal.issued_at) > 1e-4
                or abs(float(active_session.get("expires_at", 0.0)) - principal.expires_at) > 1e-4
            ):
                raise AuthenticationFailedError(
                    "Security violation: Fabricated, unverified, or tampered AuthenticatedPrincipal context (metadata mismatch).",
                    code="AUTHENTICATION_REQUIRED",
                )

        if not self._verify_principal_session_proof(principal):
            raise AuthenticationFailedError(
                "Security violation: Fabricated, unverified, or tampered AuthenticatedPrincipal context (invalid session signature).",
                code="AUTHENTICATION_REQUIRED",
            )

        # Re-resolve authoritative registry entry so disablement/role downgrades apply immediately
        with self._config_lock:
            reg = self._principals.get(principal.actor_id)
        if reg is None or reg.disabled:
            raise AuthenticationFailedError("Authenticated principal is unknown or disabled.", code="PRINCIPAL_DISABLED")
        if reg.principal_type != principal.principal_type:
            raise AuthenticationFailedError("Principal type mismatch with authoritative registry.", code="TOKEN_INVALID")

        allowed_roles: Optional[FrozenSet[str]] = None
        enforce_human = False

        if operation is not None:
            policy = OPERATION_POLICIES.get(operation)
            if policy is None:
                raise AuthorizationDeniedError(f"Unknown protected operation '{operation}'.", code="UNKNOWN_OPERATION")
            allowed_roles = policy.allowed_roles
            enforce_human = policy.require_human

        if required_roles is not None:
            req_set = frozenset(required_roles)
            if not req_set or not req_set.issubset(VALID_ROLES):
                raise AuthorizationDeniedError("Invalid required role policy.", code="INVALID_ROLE_POLICY")
            allowed_roles = req_set if allowed_roles is None else (allowed_roles & req_set)
            if not allowed_roles:
                raise AuthorizationDeniedError("Unsatisfiable role policy.", code="AUTHORIZATION_DENIED")

        if require_human is True:
            enforce_human = True
        elif require_human is False and enforce_human:
            raise AuthorizationDeniedError(
                "Cannot weaken human-principal requirement on a protected operation policy.",
                code="INVALID_ROLE_POLICY",
            )

        # Reconstruct authoritative principal view with verified session proof
        auth_proof = self._compute_principal_session_proof(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            token_id=principal.token_id,
            issued_at=principal.issued_at,
            expires_at=principal.expires_at,
        )
        authoritative_principal = AuthenticatedPrincipal(
            actor_id=reg.actor_id,
            principal_type=reg.principal_type,
            roles=reg.roles,
            auth_method=principal.auth_method,
            token_id=principal.token_id,
            issued_at=principal.issued_at,
            expires_at=principal.expires_at,
            actor_label=principal.actor_label,
            session_signature=auth_proof,
        )

        if enforce_human and not authoritative_principal.is_human:
            raise AuthorizationDeniedError(
                "This operation requires an authenticated HUMAN principal; SERVICE and SYNTHETIC principals are prohibited.",
                code="HUMAN_PRINCIPAL_REQUIRED",
            )

        if allowed_roles is not None and not authoritative_principal.has_any_role(allowed_roles):
            raise AuthorizationDeniedError(
                "Authenticated principal lacks the required role for this operation.",
                code="INSUFFICIENT_ROLE",
            )

        return authoritative_principal

    # -------------------------------------------------------------------------
    # 4. Human Approval Binding (Separate from Bare Authentication)
    # -------------------------------------------------------------------------

    def create_human_approval_record(
        self,
        principal: AuthenticatedPrincipal,
        *,
        task_id: str,
        repo_id: str,
        canonical_repo_root: str,
        target_files: List[str],
        patch_manifest: Dict[str, Any],
        expected_patch_fingerprint: str,
        provided_review_fingerprint: Optional[str],
        operation: str = "approve_patch",
        approval_ttl_seconds: Optional[int] = None,
        now: Optional[float] = None,
        extra_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Builds a cryptographically bound human approval record after verifying:
        1. Caller is an authenticated HUMAN principal with approver/security_admin role.
        2. Caller explicitly provided the exact reviewed patch fingerprint (proving
           deliberate review rather than bare token possession).
        3. Complete patch manifest is valid and consistent with task/repo/root/files.
        """
        if operation not in ("approve_patch", "approve_repair"):
            raise AuthorizationDeniedError("Invalid approval operation type.", code="INVALID_APPROVAL_OPERATION")

        cur_now = float(time.time() if now is None else now)
        auth_principal = self.authorize_operation(principal, operation, now=cur_now)

        if not isinstance(task_id, str) or not task_id.strip():
            raise AuthorizationDeniedError("Approval requires a valid task_id.", code="APPROVAL_BINDING_INVALID")
        if not isinstance(repo_id, str) or not repo_id.strip():
            raise AuthorizationDeniedError("Approval requires a valid repo_id.", code="APPROVAL_BINDING_INVALID")
        if not isinstance(canonical_repo_root, str) or not canonical_repo_root.strip():
            raise AuthorizationDeniedError("Approval requires a valid canonical_repo_root.", code="APPROVAL_BINDING_INVALID")
        if not isinstance(target_files, list) or len(target_files) == 0:
            raise AuthorizationDeniedError("Approval requires a non-empty target_files list.", code="APPROVAL_BINDING_INVALID")
        if not _is_valid_sha256_hex(expected_patch_fingerprint):
            raise AuthorizationDeniedError("Approval requires a valid 64-hex expected patch fingerprint.", code="APPROVAL_BINDING_INVALID")
        if not _is_valid_sha256_hex(provided_review_fingerprint):
            raise AuthorizationDeniedError(
                "Explicit human review confirmation requires a valid 64-hex approved_fingerprint.",
                code="REVIEW_CONFIRMATION_REQUIRED",
            )
        if not hmac.compare_digest(provided_review_fingerprint.lower(), expected_patch_fingerprint.lower()):
            raise AuthorizationDeniedError(
                "APPROVAL_FINGERPRINT_MISMATCH: Provided review fingerprint does not match the current patch fingerprint.",
                code="APPROVAL_FINGERPRINT_MISMATCH",
            )

        manifest_ok, manifest_err, manifest_fp = self.validate_patch_manifest_completeness(
            patch_manifest=patch_manifest,
            expected_task_id=task_id,
            expected_repo_id=repo_id,
            expected_canonical_repo_root=canonical_repo_root,
            expected_target_files=target_files,
        )
        if not manifest_ok:
            raise AuthorizationDeniedError(
                f"Incomplete or mismatched patch manifest: {manifest_err}",
                code="INCOMPLETE_PATCH_MANIFEST",
            )

        eff_ttl = self.default_approval_ttl_seconds if approval_ttl_seconds is None else approval_ttl_seconds
        if not isinstance(eff_ttl, int) or isinstance(eff_ttl, bool) or eff_ttl <= 0 or eff_ttl > MAX_APPROVAL_TTL_SECONDS:
            raise AuthorizationDeniedError("Invalid approval TTL.", code="APPROVAL_BINDING_INVALID")

        norm_files = sorted({_normalize_rel_path(f) for f in target_files if isinstance(f, str) and f.strip()})
        canon_root = _canonicalize_path(canonical_repo_root)
        expires_at = cur_now + float(eff_ttl)

        record: Dict[str, Any] = {
            "approval_schema_version": APPROVAL_SCHEMA_VERSION,
            "approval_id": f"appr_{task_id}_{secrets.token_hex(8)}",
            "status": "APPROVED",
            "timestamp": cur_now,
            "timestamp_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(cur_now)),
            "expires_at": expires_at,
            "expires_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires_at)),
            "user": auth_principal.actor_id,
            "authenticated_actor": auth_principal.actor_id,
            "principal_type": auth_principal.principal_type,
            "actor_roles": sorted(list(auth_principal.roles)),
            "auth_method": auth_principal.auth_method,
            "session_id": auth_principal.token_id,
            "actor_label": auth_principal.actor_label,
            "approval_source": "HUMAN",
            "is_synthetic": False,
            "task_id": task_id,
            "repo_id": repo_id,
            "canonical_repo_root": canon_root,
            "target_files": norm_files,
            "patch_fingerprint": expected_patch_fingerprint.lower(),
            "manifest_fingerprint": manifest_fp,
            "patch_version": int(patch_manifest.get("patch_version", 1)),
            "patch_operation": str(patch_manifest.get("patch_operation", "MODIFY")),
            "revoked": False,
            "superseded": False,
            "invalidated": False,
        }
        if len(norm_files) == 1:
            record["target_file"] = norm_files[0]
        else:
            record["multi_patch_fingerprint"] = expected_patch_fingerprint.lower()

        if extra_metadata:
            for k, v in extra_metadata.items():
                if k not in record:
                    record[k] = v

        return record

    @staticmethod
    def validate_patch_manifest_completeness(
        *,
        patch_manifest: Any,
        expected_task_id: str,
        expected_repo_id: str,
        expected_canonical_repo_root: str,
        expected_target_files: List[str],
    ) -> Tuple[bool, str, str]:
        """Validates complete canonical patch manifest structure, consistency, and digest."""
        if not isinstance(patch_manifest, dict):
            return False, "Patch manifest is missing or not a dictionary.", ""

        required_keys = (
            "manifest_schema_version",
            "task_id",
            "repo_id",
            "canonical_repo_root",
            "target_files",
            "original_hashes",
            "proposed_hashes",
            "patch_version",
            "patch_operation",
            "manifest_fingerprint",
        )
        for key in required_keys:
            if key not in patch_manifest or patch_manifest[key] is None:
                return False, f"Patch manifest missing mandatory field '{key}'.", ""

        if patch_manifest["task_id"] != expected_task_id:
            return False, "Patch manifest task_id mismatch.", ""
        if patch_manifest["repo_id"] != expected_repo_id:
            return False, "Patch manifest repo_id mismatch.", ""

        exp_canon_root = _canonicalize_path(expected_canonical_repo_root)
        man_root = patch_manifest["canonical_repo_root"]
        if not isinstance(man_root, str) or not man_root.strip():
            return False, "Patch manifest canonical_repo_root is empty.", ""
        if os.path.normcase(man_root) != exp_canon_root:
            return False, "Patch manifest canonical_repo_root mismatch.", ""

        man_files = patch_manifest["target_files"]
        if not isinstance(man_files, list) or len(man_files) == 0:
            return False, "Patch manifest target_files is empty.", ""
        norm_man_files = [_normalize_rel_path(f) for f in man_files if isinstance(f, str) and f.strip()]
        norm_exp_files = sorted({_normalize_rel_path(f) for f in expected_target_files if isinstance(f, str) and f.strip()})
        if sorted(set(norm_man_files)) != norm_exp_files or len(norm_man_files) != len(norm_exp_files):
            return False, "Patch manifest target_files mismatch.", ""

        proposed_hashes = patch_manifest["proposed_hashes"]
        orig_hashes = patch_manifest["original_hashes"]
        if not isinstance(proposed_hashes, dict) or not isinstance(orig_hashes, dict):
            return False, "Patch manifest hashes must be dictionaries.", ""
        for fpath in norm_exp_files:
            prop_h = proposed_hashes.get(fpath)
            if not _is_valid_sha256_hex(prop_h):
                return False, f"Patch manifest missing valid proposed_hash for '{fpath}'.", ""
            if prop_h.lower() == EMPTY_CONTENT_SHA256:
                return False, f"Patch manifest proposed_hash for '{fpath}' represents an empty patch.", ""
            if fpath not in orig_hashes or not isinstance(orig_hashes.get(fpath), str):
                return False, f"Patch manifest missing original_hash entry for '{fpath}'.", ""

        man_fp = patch_manifest["manifest_fingerprint"]
        if not _is_valid_sha256_hex(man_fp):
            return False, "Patch manifest has invalid manifest_fingerprint.", ""

        body = {k: v for k, v in patch_manifest.items() if k != "manifest_fingerprint"}
        recomputed = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if not hmac.compare_digest(man_fp.lower(), recomputed.lower()):
            return False, "Patch manifest fingerprint verification failed (tampered manifest).", ""

        return True, "Manifest valid.", man_fp.lower()

    @classmethod
    def validate_bound_approval_record(
        cls,
        approval_record: Any,
        *,
        expected_task_id: str,
        expected_repo_id: str,
        expected_canonical_repo_root: str,
        expected_target_files: List[str],
        expected_patch_fingerprint: str,
        patch_manifest: Any,
        now: Optional[float] = None,
        is_multi_file: bool = False,
    ) -> Tuple[bool, str]:
        """
        Fail-closed verification of a bound human approval record across all
        mandatory trust-boundary fields (principal, role, expiry, revocation,
        task_id, repo_id, canonical_repo_root, manifest, target_files, fingerprint).
        """
        if not isinstance(approval_record, dict):
            return False, "Approval record is missing or not a dictionary."

        if approval_record.get("revoked") is not False:
            return False, "Approval has been revoked or has invalid revocation flag."
        if approval_record.get("superseded") is True or approval_record.get("invalidated") is True:
            return False, "Approval has been superseded or invalidated."
        if approval_record.get("status") != "APPROVED":
            return False, f"Approval status is '{approval_record.get('status')}', not APPROVED."

        appr_id = approval_record.get("approval_id")
        if not isinstance(appr_id, str) or not appr_id.strip():
            return False, "Approval missing valid approval_id."

        # Principal identity & HUMAN enforcement
        actor = approval_record.get("authenticated_actor")
        if not isinstance(actor, str) or not ACTOR_ID_REGEX.match(actor):
            return False, "Approval missing verified authenticated_actor."
        if actor.strip().lower() in SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES:
            return False, "Approval actor is a forbidden synthetic or default identity."
        if "user" in approval_record and approval_record.get("user") != actor:
            return False, "Approval user field does not match authenticated_actor."
        if approval_record.get("principal_type") != PRINCIPAL_TYPE_HUMAN:
            return False, "Approval principal_type must be HUMAN."
        if approval_record.get("is_synthetic") is True or str(approval_record.get("approval_source", "")).upper() != "HUMAN":
            return False, "Synthetic or non-human approval cannot satisfy verification."

        roles = approval_record.get("actor_roles")
        if (
            not isinstance(roles, list)
            or not roles
            or not all(isinstance(r, str) and r in VALID_ROLES for r in roles)
            or not set(roles).intersection({ROLE_APPROVER, ROLE_SECURITY_ADMIN})
        ):
            return False, "Approving principal lacks required approver or security_admin role."

        # Timestamps & expiry TTL
        cur_now = float(time.time() if now is None else now)
        ts = approval_record.get("timestamp")
        exp = approval_record.get("expires_at")
        if type(ts) not in (int, float) or isinstance(ts, bool) or ts <= 0:
            return False, "Approval missing valid timestamp."
        if type(exp) not in (int, float) or isinstance(exp, bool) or exp <= ts:
            return False, "Approval missing valid expires_at."
        if cur_now >= exp:
            return False, "Approval has expired."

        # Task, repository, canonical root, target files, manifest, fingerprint
        if approval_record.get("task_id") != expected_task_id:
            return False, "Approval task_id mismatch."
        if approval_record.get("repo_id") != expected_repo_id:
            return False, "Approval repo_id mismatch."

        exp_canon_root = _canonicalize_path(expected_canonical_repo_root)
        appr_root = approval_record.get("canonical_repo_root")
        if not isinstance(appr_root, str) or os.path.normcase(appr_root) != exp_canon_root:
            return False, "Approval canonical_repo_root mismatch."

        appr_files = approval_record.get("target_files")
        norm_exp_files = sorted({_normalize_rel_path(f) for f in expected_target_files if isinstance(f, str) and f.strip()})
        if not isinstance(appr_files, list) or sorted({_normalize_rel_path(f) for f in appr_files if isinstance(f, str) and f.strip()}) != norm_exp_files:
            return False, "Approval target_files mismatch."

        man_ok, man_err, man_fp = cls.validate_patch_manifest_completeness(
            patch_manifest=patch_manifest,
            expected_task_id=expected_task_id,
            expected_repo_id=expected_repo_id,
            expected_canonical_repo_root=expected_canonical_repo_root,
            expected_target_files=expected_target_files,
        )
        if not man_ok:
            return False, f"Approval manifest check failed: {man_err}"
        appr_man_fp = approval_record.get("manifest_fingerprint")
        if not _is_valid_sha256_hex(appr_man_fp) or not hmac.compare_digest(appr_man_fp.lower(), man_fp.lower()):
            return False, "Approval manifest_fingerprint mismatch."

        fp_key = "multi_patch_fingerprint" if is_multi_file else "patch_fingerprint"
        appr_fp = approval_record.get(fp_key)
        if not _is_valid_sha256_hex(appr_fp) or not _is_valid_sha256_hex(expected_patch_fingerprint):
            return False, "Approval missing valid 64-hex patch fingerprint."
        if not hmac.compare_digest(appr_fp.lower(), expected_patch_fingerprint.lower()):
            return False, "APPROVAL_FINGERPRINT_MISMATCH: Approval fingerprint does not match patch."

        return True, f"Valid human approval '{appr_id}' by '{actor}'."

    # -------------------------------------------------------------------------
    # 5. Reusable Flask Middleware / Decorators
    # -------------------------------------------------------------------------

    @staticmethod
    def extract_bearer_token(req: Any = None) -> str:
        """
        Extracts bearer token strictly from the HTTP Authorization header.
        Never reads credentials from query parameters or JSON body fields.
        """
        active_req = req if req is not None else flask_request
        if active_req is None:
            raise AuthNotConfiguredError("Flask request context unavailable.")
        auth_header = active_req.headers.get("Authorization", "")
        if not isinstance(auth_header, str) or not auth_header.strip():
            raise AuthenticationFailedError("Missing Authorization Bearer token.", code="AUTHENTICATION_REQUIRED")
        parts = auth_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0] != "Bearer" or not parts[1].strip():
            raise AuthenticationFailedError("Malformed Authorization header; expected 'Bearer <token>'.", code="AUTHENTICATION_REQUIRED")
        token = parts[1].strip()
        if any(ch.isspace() for ch in token):
            raise AuthenticationFailedError("Malformed bearer token.", code="TOKEN_INVALID")
        return token

    def authenticate_flask_request(self, req: Any = None) -> AuthenticatedPrincipal:
        """Authenticates the current Flask request strictly from its Bearer token."""
        self._ensure_ready()
        active_req = req if req is not None else flask_request
        token = self.extract_bearer_token(active_req)
        # Optional untrusted display label only; NEVER used for authn/authz
        actor_label = None
        if active_req is not None:
            try:
                body = active_req.get_json(silent=True)
                if isinstance(body, dict) and isinstance(body.get("actor_label"), str):
                    actor_label = body["actor_label"]
            except Exception:
                pass
        return self.authenticate_token(token, actor_label=actor_label)

    def require_auth(
        self,
        operation: Optional[str] = None,
        *,
        required_roles: Optional[Iterable[str]] = None,
        require_human: Optional[bool] = None,
    ) -> Callable:
        """
        Reusable Flask route decorator enforcing fail-closed server-side authentication
        and RBAC authorization. Attaches verified principal to flask.g.authenticated_principal.
        """
        return create_auth_decorator(
            self,
            operation=operation,
            required_roles=required_roles,
            require_human=require_human,
        )


def create_auth_decorator(
    auth_service_or_getter: Any,
    *,
    operation: Optional[str] = None,
    required_roles: Optional[Iterable[str]] = None,
    require_human: Optional[bool] = None,
) -> Callable:
    """
    Factory for reusable Flask authentication & RBAC decorators supporting either
    a direct AuthService instance or a zero-arg callable returning the active AuthService.
    """
    def decorator(view_func: Callable) -> Callable:
        @functools.wraps(view_func)
        def wrapped(*args, **kwargs):
            if flask_jsonify is None or flask_g is None:
                raise RuntimeError("Flask is required to use the Flask auth decorator.")
            try:
                svc = auth_service_or_getter() if callable(auth_service_or_getter) else auth_service_or_getter
                if not isinstance(svc, AuthService):
                    raise AuthNotConfiguredError("Authentication service is not configured.")
                principal = svc.authenticate_flask_request()
                authorized = svc.authorize_operation(
                    principal,
                    operation=operation,
                    required_roles=required_roles,
                    require_human=require_human,
                )
                flask_g.authenticated_principal = authorized
            except AuthError as err:
                return flask_jsonify(err.to_response_dict()), err.status_code
            except Exception:
                return flask_jsonify({
                    "success": False,
                    "error": "Authentication verification failed.",
                    "error_code": "AUTH_INTERNAL_ERROR",
                }), 503
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


def get_current_authenticated_principal() -> Optional[AuthenticatedPrincipal]:
    """Returns the verified AuthenticatedPrincipal attached to the active Flask request, if any."""
    if flask_g is None:
        return None
    val = getattr(flask_g, "authenticated_principal", None)
    return val if isinstance(val, AuthenticatedPrincipal) else None
