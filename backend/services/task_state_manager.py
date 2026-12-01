"""
DevPilot AI — Task State Manager & Audit History
Phase 4.2.5 (Stage 2): Task State Manager Integrity & Concurrency Hardening

Security Contract:
- Cryptographically chained, tamper-evident audit history with versioned canonical hashing.
- Audit Schema v2.0 incorporates timestamp_iso, exact float timestamps (no lossy rounding),
  authenticated principal identity, principal type, auth method, and actor label.
- Cross-process advisory OS file locking (msvcrt.locking on Windows, fcntl.flock on POSIX)
  protects read-modify-write operations, preventing concurrent worker race conditions.
- Strict optimistic concurrency control: updates require exact version equality
  (rec_version == disk_version), rejecting both stale writes and version jumps.
- Zero public history-validation bypasses: save_task unconditionally validates existing
  history and new audit integrity on every write.
- Integrity-verified reads: get_task defaults to validate_integrity=True, and list_tasks
  verifies audit integrity, marking tampered records as CORRUPTED with success=False.
- Explicit repository binding: repo_id is mandatory on task creation (zero implicit defaults).
- Non-destructive migration: preserves existing v1 historical task records without rewriting
  or discarding historical data.

SECURITY THREAT-MODEL BOUNDARY:
Advisory OS file locks protect cooperating DevPilot processes on local filesystems.
Local SHA-256 audit hash chaining detects tampering, truncation, deletion, reordering,
and timestamp manipulation, but does not replace an external append-only ledger or HSM
against a root/admin host storage rewrite from genesis.
"""

import contextlib
import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from backend.services.auth_service import (
    ROLE_SECURITY_ADMIN,
    PRINCIPAL_TYPE_HUMAN as AUTH_PRINCIPAL_TYPE_HUMAN,
    AuthenticatedPrincipal,
    AuthError,
    AuthStateCorruptedError,
    AuthorizationDeniedError,
    AuthenticationFailedError,
    OPERATION_POLICIES,
)

try:
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore


# =============================================================================
# Security Constants & Schema Versions
# =============================================================================

AUDIT_SCHEMA_VERSION_V1 = "1.0"
AUDIT_SCHEMA_VERSION_V2 = "2.0"
CURRENT_AUDIT_SCHEMA_VERSION = AUDIT_SCHEMA_VERSION_V2

VALID_AUDIT_SCHEMA_VERSIONS = frozenset({
    AUDIT_SCHEMA_VERSION_V1,
    AUDIT_SCHEMA_VERSION_V2,
})

# Principal types aligned with auth_service.py
PRINCIPAL_TYPE_HUMAN = "HUMAN"
PRINCIPAL_TYPE_SERVICE = "SERVICE"
PRINCIPAL_TYPE_SYNTHETIC = "SYNTHETIC"
PRINCIPAL_TYPE_SYSTEM = "SYSTEM"

VALID_PRINCIPAL_TYPES = frozenset({
    PRINCIPAL_TYPE_HUMAN,
    PRINCIPAL_TYPE_SERVICE,
    PRINCIPAL_TYPE_SYNTHETIC,
    PRINCIPAL_TYPE_SYSTEM,
})

# Reserved synthetic/default identities that may NEVER qualify as HUMAN
FORBIDDEN_HUMAN_IDENTITIES = frozenset({
    "agent",
    "system",
    "system_bootstrap",
    "system_migration",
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
    "user",
})

# Private sentinel to prevent direct instantiation of SystemAuditCapability from external code
_CAPABILITY_GATE = object()

# Private sentinel for default engine service context
_DEFAULT_SERVICE_CONTEXT = object()

# Explicitly authorized operations for PRINCIPAL_TYPE_SYSTEM
ALLOWED_SYSTEM_OPERATIONS = frozenset({
    "TASK_CREATED",
    "SCHEMA_MIGRATION",
})


class SystemAuditCapability:
    """
    Cryptographically bound internal capability token required to record
    PRINCIPAL_TYPE_SYSTEM audit events.
    Bound to exact operation, task_id, repo_id, issuer, issuance timestamp, expiry TTL, unique nonce, and capability identifier.
    Cannot be instantiated or forged by ordinary application callers.
    """
    __slots__ = (
        "_token",
        "_operation",
        "_task_id",
        "_repo_id",
        "_nonce",
        "_issued_at",
        "_expires_at",
        "_capability_id",
        "_issuer",
    )

    def __init__(
        self,
        token: bytes,
        operation: str,
        private_gate: object,
        task_id: str = "",
        repo_id: str = "",
        nonce: str = "",
        issued_at: float = 0.0,
        expires_at: float = 0.0,
        capability_id: str = "",
        issuer: str = "devpilot.internal_service",
    ):
        if private_gate is not _CAPABILITY_GATE:
            raise PermissionError("Direct instantiation of SystemAuditCapability is forbidden.")
        if operation not in ALLOWED_SYSTEM_OPERATIONS:
            raise ValueError(f"Operation '{operation}' is not an approved system lifecycle operation.")
        self._token = token
        self._operation = operation
        self._task_id = task_id
        self._repo_id = repo_id
        self._nonce = nonce
        self._issued_at = issued_at
        self._expires_at = expires_at
        self._capability_id = capability_id or f"cap_{secrets.token_hex(16)}"
        self._issuer = issuer or "devpilot.internal_service"

    @property
    def operation(self) -> str:
        return self._operation

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def repo_id(self) -> str:
        return self._repo_id

    @property
    def expires_at(self) -> float:
        return self._expires_at

    @property
    def capability_id(self) -> str:
        return self._capability_id

    @property
    def issuer(self) -> str:
        return self._issuer

SHA256_HEX_REGEX = re.compile(r"^[0-9a-fA-F]{64}$")
LOCK_TIMEOUT_SECONDS_DEFAULT = 5.0


# =============================================================================
# Exception Hierarchy
# =============================================================================

class TaskStateError(Exception):
    """Base exception for TaskStateManager errors."""
    pass


class TaskStateLockError(TaskStateError, IOError):
    """Raised when cross-process task lock cannot be acquired within timeout."""
    pass


class ConcurrencyConflictError(TaskStateError, ValueError):
    """Raised on optimistic concurrency conflict (stale write or version jump)."""
    pass


class AuditIntegrityError(TaskStateError, ValueError):
    """Raised when audit trail tampering or integrity verification fails."""
    pass


# =============================================================================
# Lifecycle States & Event Types
# =============================================================================

class TaskState:
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    PLANNED = "PLANNED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    EXECUTING = "EXECUTING"
    TESTING = "TESTING"
    QA_RUNNING = "QA_RUNNING"
    SANDBOX_VALIDATED = "SANDBOX_VALIDATED"
    REPOSITORY_PATCH_APPLIED = "REPOSITORY_PATCH_APPLIED"
    REPAIR_REVIEW = "REPAIR_REVIEW"
    REPAIR_PROPOSED = "REPAIR_PROPOSED"
    REPAIR_AWAITING_APPROVAL = "REPAIR_AWAITING_APPROVAL"
    PARTIALLY_APPLIED = "PARTIALLY_APPLIED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"


class LifecycleOutcome:
    COMPLETED = "COMPLETED"
    SANDBOX_VALIDATED = "SANDBOX_VALIDATED"
    REPOSITORY_PATCH_APPLIED = "REPOSITORY_PATCH_APPLIED"
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class EngineeringResult:
    SUCCESS = "SUCCESS"
    ENGINEERING_SUCCESS = "ENGINEERING_SUCCESS"
    SANDBOX_VALIDATED = "SANDBOX_VALIDATED"
    REPOSITORY_PATCH_APPLIED = "REPOSITORY_PATCH_APPLIED"
    FAILURE = "FAILURE"
    ENGINEERING_FAILURE = "ENGINEERING_FAILURE"
    SAFE_TERMINATION = "SAFE_TERMINATION"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    NOT_EVALUATED = "NOT_EVALUATED"


class CriterionStatus:
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_VERIFIABLE = "NOT_VERIFIABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_SUPPORTED = "NOT_SUPPORTED"


class AuditEventType:
    TASK_LIFECYCLE = "TASK_LIFECYCLE"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    PATCH_APPLICATION = "PATCH_APPLICATION"
    QA_EXECUTION = "QA_EXECUTION"
    REGRESSION_EXECUTION = "REGRESSION_EXECUTION"
    SECURITY_INTERCEPTION = "SECURITY_INTERCEPTION"
    POLICY_VIOLATION = "POLICY_VIOLATION"


class PolicyOutcome:
    AUTHORIZED = "AUTHORIZED"
    BLOCKED_SAFE_TERMINATION = "BLOCKED_SAFE_TERMINATION"
    POLICY_VIOLATION_DETECTED = "POLICY_VIOLATION_DETECTED"
    UNAUTHORIZED_MODIFICATION_ATTEMPT = "UNAUTHORIZED_MODIFICATION_ATTEMPT"


VALID_EVENT_TYPES = frozenset({
    AuditEventType.TASK_LIFECYCLE,
    AuditEventType.HUMAN_APPROVAL,
    AuditEventType.PATCH_APPLICATION,
    AuditEventType.QA_EXECUTION,
    AuditEventType.REGRESSION_EXECUTION,
    AuditEventType.SECURITY_INTERCEPTION,
    AuditEventType.POLICY_VIOLATION,
})

VALID_POLICY_OUTCOMES = frozenset({
    PolicyOutcome.AUTHORIZED,
    PolicyOutcome.BLOCKED_SAFE_TERMINATION,
    PolicyOutcome.POLICY_VIOLATION_DETECTED,
    PolicyOutcome.UNAUTHORIZED_MODIFICATION_ATTEMPT,
})


class RegressionStatus:
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"
    NO_TESTS_FOUND = "NO_TESTS_FOUND"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_VERIFIABLE = "NOT_VERIFIABLE"
    TIMEOUT = "TIMEOUT"


@dataclass
class RegressionExemptionRecord:
    exemption_id: str
    task_id: str
    repo_id: str
    patch_fingerprint: str
    justification: str
    authorized_by: str
    timestamp: float
    status: str = "EXEMPTED"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PatchApplicationRecord:
    application_id: str
    task_id: str
    repo_id: str
    applied_files: Dict[str, Dict[str, Any]]
    patch_fingerprint: str
    applied_timestamp: float
    status: str = "APPLIED"
    canonical_file_paths: List[str] = field(default_factory=list)
    baseline_snapshot_hash: str = ""
    record_hash: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QAEvidenceRecord:
    evidence_id: str
    task_id: str
    repo_id: str
    test_type: str  # "TARGETED" or "REGRESSION"
    test_command: str
    test_framework: str
    timestamp: float
    executed_tests_count: int
    passed_count: int
    failed_count: int
    error_count: int
    exit_code: int
    status: str
    patch_fingerprint: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationCriterionResult:
    name: str
    status: str  # CriterionStatus
    evidence_reference: Optional[str]
    explanation: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationResult:
    verified: bool
    engineering_result: str
    lifecycle_outcome: str
    criteria_results: Dict[str, Dict[str, Any]]
    failed_criteria: List[str]
    verification_timestamp: float
    repository_id: str
    modified_files: List[str]
    approval_evidence_id: Optional[str]
    qa_evidence_id: Optional[str]
    regression_evidence_id: Optional[str]
    applied_patch_fingerprint: Optional[str]
    verification_reason: str
    outcome_type: str = ""

    def __post_init__(self):
        if not self.outcome_type:
            if self.verified:
                self.outcome_type = "ENGINEERING_SUCCESS"
            elif self.engineering_result == EngineeringResult.SANDBOX_VALIDATED or self.lifecycle_outcome == LifecycleOutcome.SANDBOX_VALIDATED:
                self.outcome_type = "SANDBOX_VALIDATED"
            elif self.engineering_result == EngineeringResult.REPOSITORY_PATCH_APPLIED or self.lifecycle_outcome == LifecycleOutcome.REPOSITORY_PATCH_APPLIED:
                self.outcome_type = "REPOSITORY_PATCH_APPLIED"
            elif self.engineering_result == EngineeringResult.SAFE_TERMINATION or self.lifecycle_outcome in (LifecycleOutcome.BLOCKED, LifecycleOutcome.REJECTED):
                self.outcome_type = "SAFE_TERMINATION"
            elif self.lifecycle_outcome == LifecycleOutcome.NEEDS_CLARIFICATION:
                self.outcome_type = "NEEDS_CLARIFICATION"
            else:
                self.outcome_type = "ENGINEERING_FAILURE"

    def __iter__(self):
        yield self.verified
        yield self.verification_reason

    def __getitem__(self, index):
        if index == 0:
            return self.verified
        elif index == 1:
            return self.verification_reason
        raise IndexError("VerificationResult only supports indices 0 and 1 for 2-tuple unpacking.")

    def __len__(self):
        return 2

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verified": self.verified,
            "outcome_type": self.outcome_type,
            "engineering_result": self.engineering_result,
            "lifecycle_outcome": self.lifecycle_outcome,
            "criteria_results": self.criteria_results,
            "failed_criteria": self.failed_criteria,
            "verification_timestamp": self.verification_timestamp,
            "repository_id": self.repository_id,
            "modified_files": self.modified_files,
            "approval_evidence_id": self.approval_evidence_id,
            "qa_evidence_id": self.qa_evidence_id,
            "regression_evidence_id": self.regression_evidence_id,
            "applied_patch_fingerprint": self.applied_patch_fingerprint,
            "verification_reason": self.verification_reason,
        }


# Strict State Transitions Graph
VALID_TRANSITIONS: Dict[str, List[str]] = {
    TaskState.CREATED: [TaskState.PLANNING, TaskState.PLANNED, TaskState.CANCELLED],
    TaskState.PLANNING: [TaskState.PLANNED, TaskState.AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED, TaskState.NEEDS_CLARIFICATION, TaskState.REJECTED, TaskState.BLOCKED],
    TaskState.PLANNED: [TaskState.AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED, TaskState.BLOCKED, TaskState.PLANNING],
    TaskState.AWAITING_APPROVAL: [TaskState.APPROVED, TaskState.REPAIR_REVIEW, TaskState.REPAIR_AWAITING_APPROVAL, TaskState.CANCELLED, TaskState.PLANNING, TaskState.REJECTED, TaskState.BLOCKED],
    TaskState.APPROVED: [TaskState.EXECUTING, TaskState.AWAITING_APPROVAL, TaskState.CANCELLED, TaskState.FAILED],
    TaskState.EXECUTING: [TaskState.TESTING, TaskState.QA_RUNNING, TaskState.REPOSITORY_PATCH_APPLIED, TaskState.FAILED, TaskState.CANCELLED, TaskState.BLOCKED],
    TaskState.TESTING: [TaskState.QA_RUNNING, TaskState.SANDBOX_VALIDATED, TaskState.COMPLETED, TaskState.REPAIR_REVIEW, TaskState.REPAIR_PROPOSED, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.QA_RUNNING: [TaskState.SANDBOX_VALIDATED, TaskState.COMPLETED, TaskState.REPAIR_REVIEW, TaskState.REPAIR_PROPOSED, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.SANDBOX_VALIDATED: [TaskState.REPOSITORY_PATCH_APPLIED, TaskState.EXECUTING, TaskState.COMPLETED, TaskState.AWAITING_APPROVAL, TaskState.REPAIR_REVIEW, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.REPOSITORY_PATCH_APPLIED: [TaskState.TESTING, TaskState.QA_RUNNING, TaskState.COMPLETED, TaskState.AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED, TaskState.PARTIALLY_APPLIED],
    TaskState.REPAIR_REVIEW: [TaskState.APPROVED, TaskState.REPAIR_AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED, TaskState.REJECTED],
    TaskState.REPAIR_PROPOSED: [TaskState.REPAIR_AWAITING_APPROVAL, TaskState.REPAIR_REVIEW, TaskState.APPROVED, TaskState.FAILED, TaskState.CANCELLED, TaskState.REJECTED],
    TaskState.REPAIR_AWAITING_APPROVAL: [TaskState.APPROVED, TaskState.REPAIR_REVIEW, TaskState.FAILED, TaskState.CANCELLED, TaskState.REJECTED],
    TaskState.PARTIALLY_APPLIED: [TaskState.FAILED, TaskState.CANCELLED],
    TaskState.COMPLETED: [],
    TaskState.FAILED: [TaskState.PLANNING, TaskState.PLANNED, TaskState.REPAIR_REVIEW, TaskState.REPAIR_PROPOSED, TaskState.AWAITING_APPROVAL, TaskState.APPROVED, TaskState.CANCELLED],
    TaskState.CANCELLED: [],
    TaskState.BLOCKED: [],
    TaskState.REJECTED: [],
    TaskState.NEEDS_CLARIFICATION: [TaskState.PLANNING, TaskState.CANCELLED],
}


@dataclass
class AuditEvent:
    event_id: str
    sequence: int
    timestamp: float
    timestamp_iso: str
    action: str
    actor: str
    from_state: str
    to_state: str
    details: Dict[str, Any] = field(default_factory=dict)
    event_type: str = AuditEventType.TASK_LIFECYCLE
    policy_outcome: str = PolicyOutcome.AUTHORIZED
    task_id: str = ""
    repo_id: str = ""
    prev_event_hash: str = "GENESIS"
    event_hash: str = ""
    audit_schema_version: str = CURRENT_AUDIT_SCHEMA_VERSION
    authenticated_actor: str = "system_bootstrap"
    principal_type: str = PRINCIPAL_TYPE_SYSTEM
    auth_method: str = "INTERNAL"
    actor_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# =============================================================================
# Cross-Process Advisory File Locking Primitive
# =============================================================================

@contextlib.contextmanager
def _cross_process_file_lock(lock_path: str, thread_lock: threading.Lock, timeout_seconds: float = LOCK_TIMEOUT_SECONDS_DEFAULT):
    """
    Acquires both an in-process thread lock and an advisory OS file lock
    (msvcrt.locking on Windows, fcntl.flock on POSIX).
    Fails closed with TaskStateLockError if lock cannot be acquired within timeout.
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
                        raise TaskStateLockError(
                            f"Timed out acquiring cross-process lock for task after {timeout_seconds:.1f}s."
                        )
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


def _atomic_write_json(path: str, data: Any) -> None:
    dirname, basename = os.path.split(os.path.abspath(path))
    os.makedirs(dirname, exist_ok=True)
    tmp_path = os.path.join(dirname, f".{basename}.tmp_{uuid.uuid4().hex}")
    encoded = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
    with open(tmp_path, "wb") as f:
        f.write(encoded)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def _is_reparse_point_or_link(path: str) -> bool:
    """
    Checks if a filesystem path is a symbolic link, directory junction, or Windows reparse point.
    Uses os.path.islink() and inspects os.lstat() for FILE_ATTRIBUTE_REPARSE_POINT (0x400)
    and non-zero st_reparse_tag.
    """
    if not os.path.lexists(path):
        return False
    if os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        file_attrs = getattr(st, "st_file_attributes", 0)
        if file_attrs & reparse_flag:
            return True
        if getattr(st, "st_reparse_tag", 0) != 0:
            return True
    except Exception:
        pass
    return False


# =============================================================================
# Task State Manager
# =============================================================================

class TaskStateManager:
    """
    Manages persistent state, audit trails, and state transitions for autonomous tasks.
    Enforces cryptographic hash chaining, strict optimistic concurrency, and OS file locking.
    """

    VALID_TASK_ID_REGEX = re.compile(r"^[a-zA-Z0-9_\-]+$")

    def __init__(self, storage_dir: Optional[str] = None, auth_service: Optional[Any] = None):
        self.storage_dir = storage_dir or os.path.join(
            os.path.dirname(__file__), "..", "evaluation", "results", "agent_tasks"
        )
        os.makedirs(self.storage_dir, exist_ok=True)
        self.auth_service = auth_service
        self._thread_locks: Dict[str, threading.Lock] = {}
        self._global_lock = threading.RLock()
        self._consumed_thread_lock = threading.Lock()
        self._local = threading.local()

        # Capability secret & durable replay store persisted in storage_dir across restarts
        self._internal_service_key: bytes = secrets.token_bytes(32)
        self._internal_service_token: str = f"srv_{uuid.uuid4().hex}"
        self._capability_secret_path = os.path.join(self.storage_dir, ".capability_secret")
        self._consumed_capabilities_path = os.path.join(self.storage_dir, ".consumed_capabilities.json")
        self._consumed_capabilities_lock_path = os.path.join(self.storage_dir, ".consumed_capabilities.lock")
        self._system_capability_secret: bytes = self._init_capability_secret()
        self._consumed_capabilities: Set[str] = self._load_consumed_capabilities()

    def _init_capability_secret(self) -> bytes:
        if os.path.exists(self._capability_secret_path):
            try:
                with open(self._capability_secret_path, "rb") as f:
                    sec = f.read(32)
                if len(sec) == 32:
                    return sec
                raise AuditIntegrityError(
                    f"Corrupted capability secret file '{self._capability_secret_path}': length is {len(sec)} bytes (expected 32). Failing closed."
                )
            except Exception as e:
                if isinstance(e, AuditIntegrityError):
                    raise
                raise AuditIntegrityError(f"Failed to read capability secret file '{self._capability_secret_path}': {e}. Failing closed.")
        sec = secrets.token_bytes(32)
        try:
            with open(self._capability_secret_path, "wb") as f:
                f.write(sec)
                f.flush()
                os.fsync(f.fileno())
        except Exception as e:
            raise AuditIntegrityError(f"Failed to persist capability secret: {e}")
        return sec

    def _load_consumed_capabilities(self) -> Set[str]:
        consumed: Set[str] = set()
        if not os.path.isfile(self._consumed_capabilities_path):
            return consumed
        try:
            with open(self._consumed_capabilities_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise AuditIntegrityError(f"Corrupted consumed capability store '{self._consumed_capabilities_path}': not a JSON dictionary.")
            now = time.time()
            for nonce, exp in data.items():
                if isinstance(exp, (int, float)) and exp > now:
                    consumed.add(nonce)
        except Exception as e:
            if isinstance(e, AuditIntegrityError):
                raise
            raise AuditIntegrityError(f"Consumed capability store '{self._consumed_capabilities_path}' is corrupted or unreadable: {e}")
        return consumed

    def _record_consumed_capability_durable(self, nonce: str, exp: float) -> None:
        try:
            with _cross_process_file_lock(self._consumed_capabilities_lock_path, self._consumed_thread_lock):
                data: Dict[str, float] = {}
                if os.path.isfile(self._consumed_capabilities_path):
                    try:
                        with open(self._consumed_capabilities_path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                    except Exception as e:
                        raise AuditIntegrityError(f"Consumed capability store is corrupted or unreadable: {e}")
                    if not isinstance(data, dict):
                        raise AuditIntegrityError("Consumed capability store content is not a dictionary.")
                now = time.time()
                data = {k: v for k, v in data.items() if isinstance(v, (int, float)) and v > now}
                data[nonce] = float(exp)
                _atomic_write_json(self._consumed_capabilities_path, data)
        except Exception as e:
            if isinstance(e, AuditIntegrityError):
                raise
            raise AuditIntegrityError(f"Failed to durably record consumed capability: {e}")

    def _mint_system_capability(
        self,
        operation: str,
        task_id: str,
        repo_id: str,
        ttl_seconds: float = 60.0,
        now: Optional[float] = None,
        *,
        service_auth_key: Optional[bytes] = None,
    ) -> SystemAuditCapability:
        """
        Mints a single-use internal capability token bound to operation, task_id, repo_id,
        issuer identity, creation time, expiry TTL, unique nonce, and capability identifier.
        Restricted exclusively to internal engine service calls possessing the private service key.
        Ordinary callers cannot mint SYSTEM capabilities.
        """
        if service_auth_key != self._internal_service_key:
            raise PermissionError("Unrestricted capability issuance is forbidden. Ordinary callers cannot mint SYSTEM capabilities.")

        if operation not in ALLOWED_SYSTEM_OPERATIONS:
            raise ValueError(
                f"Security violation: Operation '{operation}' cannot be authorized for PRINCIPAL_TYPE_SYSTEM. "
                f"Only {sorted(list(ALLOWED_SYSTEM_OPERATIONS))} are permitted system operations."
            )
        if not task_id or not isinstance(task_id, str):
            raise ValueError("task_id must be a valid non-empty string.")
        if not repo_id or not isinstance(repo_id, str):
            raise ValueError("repo_id must be a valid non-empty string.")

        cur_now = float(time.time() if now is None else now)
        expires_at = cur_now + float(ttl_seconds)
        nonce = secrets.token_hex(16)
        capability_id = f"cap_{secrets.token_hex(16)}"
        issuer = "devpilot.internal_service"

        payload = f"{capability_id}:{operation}:{task_id}:{repo_id}:{issuer}:{cur_now:.6f}:{expires_at:.6f}:{nonce}".encode("utf-8")
        token = hmac.new(self._system_capability_secret, payload, hashlib.sha256).digest()

        return SystemAuditCapability(
            token=token,
            operation=operation,
            task_id=task_id,
            repo_id=repo_id,
            nonce=nonce,
            issued_at=cur_now,
            expires_at=expires_at,
            capability_id=capability_id,
            issuer=issuer,
            private_gate=_CAPABILITY_GATE,
        )

    def _verify_system_capability(
        self,
        cap: Any,
        expected_operation: str,
        expected_task_id: Optional[str] = None,
        expected_repo_id: Optional[str] = None,
        now: Optional[float] = None,
        consume: bool = True,
    ) -> bool:
        """
        Verifies internal SystemAuditCapability atomically across independent OS processes:
        - Must be instance of SystemAuditCapability
        - Operation must match expected_operation and be in ALLOWED_SYSTEM_OPERATIONS
        - Task ID, Repo ID, Capability ID, and Issuer must be valid and match
        - Timestamp range strictly checked: issued_at <= now, expires_at > now, ttl <= 300s
        - Signature validation, nonce lookup, and nonce consumption all occur inside one
          atomic cross-process critical section using _cross_process_file_lock.
        - Fail-closed: any lock, read, corruption, write, or persistence error raises AuditIntegrityError.
        """
        if not isinstance(cap, SystemAuditCapability):
            return False

        op = getattr(cap, "_operation", None)
        if not isinstance(op, str) or op != expected_operation or op not in ALLOWED_SYSTEM_OPERATIONS:
            return False

        cap_task = getattr(cap, "_task_id", None)
        if not isinstance(cap_task, str) or not cap_task or (expected_task_id is not None and cap_task != expected_task_id):
            return False

        cap_repo = getattr(cap, "_repo_id", None)
        if not isinstance(cap_repo, str) or not cap_repo or (expected_repo_id is not None and cap_repo != expected_repo_id):
            return False

        cap_id = getattr(cap, "_capability_id", "")
        if not isinstance(cap_id, str) or not cap_id.startswith("cap_"):
            return False

        cap_issuer = getattr(cap, "_issuer", "")
        if not isinstance(cap_issuer, str) or cap_issuer != "devpilot.internal_service":
            return False

        cur_now = float(time.time() if now is None else now)
        exp = getattr(cap, "_expires_at", 0.0)
        issued_at = getattr(cap, "_issued_at", 0.0)
        if not isinstance(exp, (int, float)) or not isinstance(issued_at, (int, float)):
            return False
        if cur_now >= exp or exp <= issued_at or (exp - issued_at) > 300.0 or issued_at > (cur_now + 5.0):
            return False

        nonce = getattr(cap, "_nonce", None)
        if not nonce or not isinstance(nonce, str) or len(nonce) < 16:
            return False

        # Atomic critical section covering signature verification, nonce lookup, and consumption
        try:
            with _cross_process_file_lock(self._consumed_capabilities_lock_path, self._consumed_thread_lock):
                # 1. Signature validation inside atomic critical section
                payload = f"{cap_id}:{op}:{cap_task}:{cap_repo}:{cap_issuer}:{issued_at:.6f}:{exp:.6f}:{nonce}".encode("utf-8")
                expected_token = hmac.new(self._system_capability_secret, payload, hashlib.sha256).digest()

                provided_token = getattr(cap, "_token", b"")
                if not isinstance(provided_token, (bytes, bytearray)) or not hmac.compare_digest(provided_token, expected_token):
                    return False

                disk_data: Dict[str, float] = {}
                if os.path.isfile(self._consumed_capabilities_path):
                    try:
                        with open(self._consumed_capabilities_path, "r", encoding="utf-8") as f:
                            disk_data = json.load(f)
                    except Exception as e:
                        raise AuditIntegrityError(f"Consumed capability store is corrupted or unreadable: {e}")
                    if not isinstance(disk_data, dict):
                        raise AuditIntegrityError("Consumed capability store content is not a dictionary.")

                # 2. Check disk replay
                if nonce in disk_data:
                    if not hasattr(self, "_consumed_capabilities"):
                        self._consumed_capabilities = set()
                    self._consumed_capabilities.add(nonce)
                    return False

                # 3. Check in-memory replay
                if not hasattr(self, "_consumed_capabilities"):
                    self._consumed_capabilities = set()
                if nonce in self._consumed_capabilities:
                    return False

                # 4. Durably consume under lock
                if consume:
                    now_ts = time.time()
                    # Prune strictly expired nonces (v <= now_ts); preserve unexpired nonces (v > now_ts)
                    disk_data = {k: v for k, v in disk_data.items() if isinstance(v, (int, float)) and v > now_ts}
                    disk_data[nonce] = float(exp)
                    try:
                        _atomic_write_json(self._consumed_capabilities_path, disk_data)
                    except Exception as e:
                        raise AuditIntegrityError(f"Failed to durably persist consumed capability nonce: {e}")
                    self._consumed_capabilities.add(nonce)

                return True
        except AuditIntegrityError:
            raise
        except Exception as e:
            raise AuditIntegrityError(f"Capability verification critical section failed closed: {e}")

    @classmethod
    def validate_task_id(cls, task_id: Any) -> None:
        """
        Validates task ID against path traversal and malicious characters.
        Enforces alphanumeric plus underscore and hyphen.
        """
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task ID must be a non-empty string.")
        if (
            not cls.VALID_TASK_ID_REGEX.match(task_id)
            or ".." in task_id
            or "/" in task_id
            or "\\" in task_id
            or "\0" in task_id
        ):
            raise ValueError(f"Task ID security violation: Invalid or unsafe task identifier format: '{task_id}'.")

    def _get_task_thread_lock(self, task_id: str) -> threading.Lock:
        with self._global_lock:
            if task_id not in self._thread_locks:
                self._thread_locks[task_id] = threading.Lock()
            return self._thread_locks[task_id]

    def _get_task_lock_path(self, task_id: str) -> str:
        return os.path.join(self.storage_dir, f".{task_id}.lock")

    @contextlib.contextmanager
    def task_lock(self, task_id: str, timeout_seconds: float = LOCK_TIMEOUT_SECONDS_DEFAULT):
        """
        Context manager acquiring both in-process and OS-level cross-process locks for a task.
        Supports re-entrant locking within the same thread.
        """
        self.validate_task_id(task_id)
        if not hasattr(self._local, "lock_depths"):
            self._local.lock_depths = {}

        depth = self._local.lock_depths.get(task_id, 0)
        if depth > 0:
            self._local.lock_depths[task_id] = depth + 1
            try:
                yield
            finally:
                self._local.lock_depths[task_id] -= 1
            return

        thread_lock = self._get_task_thread_lock(task_id)
        lock_path = self._get_task_lock_path(task_id)
        self._local.lock_depths[task_id] = 1
        try:
            with _cross_process_file_lock(lock_path, thread_lock, timeout_seconds=timeout_seconds):
                yield
        finally:
            self._local.lock_depths[task_id] = 0

    # -------------------------------------------------------------------------
    # Canonical Event Hashing (v1 vs v2 Deterministic Serialization)
    # -------------------------------------------------------------------------

    @classmethod
    def compute_event_hash(cls, event_dict: Dict[str, Any]) -> str:
        """
        Computes deterministic SHA-256 digest over canonical serialized event fields.
        Excludes the 'event_hash' key itself to avoid circularity.
        Supports versioned canonical hashing:
        - v2.0 (current): incorporates audit_schema_version, timestamp_iso, exact float timestamp,
          authenticated_actor, principal_type, auth_method, actor_label, and all core fields.
        - v1.0 (legacy): historical 13-field hash without timestamp_iso or actor separation.
        """
        if not isinstance(event_dict, dict):
            raise ValueError("event_dict must be a dictionary.")

        schema_version = str(event_dict.get("audit_schema_version", ""))
        if schema_version == AUDIT_SCHEMA_VERSION_V2:
            canonical_fields = {
                "audit_schema_version": AUDIT_SCHEMA_VERSION_V2,
                "event_id": str(event_dict.get("event_id", "")),
                "sequence": int(event_dict.get("sequence", 0)),
                "timestamp": float(event_dict.get("timestamp", 0.0)),
                "timestamp_iso": str(event_dict.get("timestamp_iso", "")),
                "action": str(event_dict.get("action", "")),
                "actor": str(event_dict.get("actor", "")),
                "authenticated_actor": str(event_dict.get("authenticated_actor", "")),
                "principal_type": str(event_dict.get("principal_type", "")),
                "auth_method": str(event_dict.get("auth_method", "")),
                "actor_label": str(event_dict.get("actor_label", "")) if event_dict.get("actor_label") is not None else None,
                "from_state": str(event_dict.get("from_state", "")),
                "to_state": str(event_dict.get("to_state", "")),
                "event_type": str(event_dict.get("event_type", "")),
                "policy_outcome": str(event_dict.get("policy_outcome", "")),
                "task_id": str(event_dict.get("task_id", "")),
                "repo_id": str(event_dict.get("repo_id", "")),
                "prev_event_hash": str(event_dict.get("prev_event_hash", "GENESIS")),
                "details": event_dict.get("details", {}) if isinstance(event_dict.get("details"), dict) else {},
            }
        else:
            # v1.0 legacy calculation (preserves existing 5600+ historical records)
            canonical_fields = {
                "event_id": str(event_dict.get("event_id", "")),
                "sequence": int(event_dict.get("sequence", 0)),
                "timestamp": round(float(event_dict.get("timestamp", 0.0)), 4),
                "action": str(event_dict.get("action", "")),
                "actor": str(event_dict.get("actor", "")),
                "from_state": str(event_dict.get("from_state", "")),
                "to_state": str(event_dict.get("to_state", "")),
                "event_type": str(event_dict.get("event_type", "")),
                "policy_outcome": str(event_dict.get("policy_outcome", "")),
                "task_id": str(event_dict.get("task_id", "")),
                "repo_id": str(event_dict.get("repo_id", "")),
                "prev_event_hash": str(event_dict.get("prev_event_hash", "GENESIS")),
                "details": event_dict.get("details", {}) if isinstance(event_dict.get("details"), dict) else {},
            }

        serialized = json.dumps(canonical_fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    # -------------------------------------------------------------------------
    # Building Chained Audit Events
    # -------------------------------------------------------------------------

    def build_audit_event(
        self,
        task_id: str,
        repo_id: str,
        action: str,
        actor: str = "agent",
        from_state: str = "",
        to_state: str = "",
        details: Optional[Dict[str, Any]] = None,
        event_type: str = AuditEventType.TASK_LIFECYCLE,
        policy_outcome: Optional[str] = None,
        current_audit_trail: Optional[List[Dict[str, Any]]] = None,
        *,
        authenticated_actor: Optional[str] = None,
        principal_type: Optional[str] = None,
        auth_method: Optional[str] = None,
        actor_label: Optional[str] = None,
        principal: Optional[Any] = None,
        auth_service: Optional[Any] = None,
        timestamp: Optional[float] = None,
        system_capability: Optional[SystemAuditCapability] = None,
    ) -> Dict[str, Any]:
        """Creates a cryptographically chained, tamper-evident audit event using Schema v2.0."""
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Mandatory audit event field 'task_id' must be a non-empty string.")
        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            raise ValueError("Mandatory audit event field 'repo_id' must be a non-empty string.")
        if not action or not isinstance(action, str) or not action.strip():
            raise ValueError("Mandatory audit event field 'action' must be a non-empty string.")
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Mandatory audit event field 'actor' must be a non-empty string.")
        if not event_type or event_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Mandatory audit event field 'event_type' invalid: '{event_type}'.")
        pol_outcome = policy_outcome or PolicyOutcome.AUTHORIZED
        if pol_outcome not in VALID_POLICY_OUTCOMES:
            raise ValueError(f"Mandatory audit event field 'policy_outcome' invalid: '{pol_outcome}'.")

        # Define approval actions that strictly require HUMAN principal
        APPROVAL_ACTIONS = frozenset({
            "APPROVAL_GRANTED",
            "REPAIR_APPROVED",
        })

        is_human_claim = (
            principal_type == PRINCIPAL_TYPE_HUMAN
            or (principal is not None and getattr(principal, "principal_type", None) == PRINCIPAL_TYPE_HUMAN)
            or (action in APPROVAL_ACTIONS and (principal is not None or principal_type is not None or (self.auth_service is not None and getattr(self.auth_service, "is_configured", False))))
        )

        is_system_claim = (
            system_capability is not None
            or principal_type == PRINCIPAL_TYPE_SYSTEM
            or (isinstance(principal_type, str) and principal_type.upper() == PRINCIPAL_TYPE_SYSTEM)
            or (authenticated_actor is not None and str(authenticated_actor).lower() in ("system_bootstrap", "system_migration"))
            or (actor is not None and str(actor).lower() in ("system_bootstrap", "system_migration"))
        )

        # Human approval actions can NEVER be performed by SYSTEM
        if action in APPROVAL_ACTIONS and is_system_claim:
            raise AuditIntegrityError(
                f"Security violation: Action '{action}' requires PRINCIPAL_TYPE_HUMAN. SYSTEM and forbidden/synthetic principals are unauthorized."
            )

        eff_label = actor_label

        claimed_actor = (
            getattr(principal, "actor_id", None)
            or authenticated_actor
            or actor
        )
        if is_human_claim and claimed_actor and claimed_actor.lower() in FORBIDDEN_HUMAN_IDENTITIES:
            raise AuditIntegrityError(
                f"Security violation: Identity '{claimed_actor}' is a forbidden reserved synthetic/default identity and cannot be a HUMAN principal."
            )

        if is_human_claim:
            # HUMAN audit events must be derived exclusively from a genuine AuthenticatedPrincipal
            if principal is None:
                raise AuditIntegrityError(
                    "Security violation: HUMAN audit events and approval actions must be derived "
                    "exclusively from an authenticated HUMAN principal object (caller-supplied strings and forbidden/synthetic identities rejected)."
                )
            if not isinstance(principal, AuthenticatedPrincipal) or getattr(principal, "principal_type", None) != PRINCIPAL_TYPE_HUMAN:
                raise AuditIntegrityError(
                    f"Security violation: Principal must be a genuine AuthenticatedPrincipal with principal_type HUMAN, "
                    f"got '{getattr(principal, 'principal_type', None)}'."
                )
            effective_auth = auth_service or self.auth_service
            if effective_auth is None or not getattr(effective_auth, "is_configured", False):
                raise AuditIntegrityError(
                    "Security violation: Cannot verify HUMAN principal: AuthService is missing or unconfigured."
                )

            # Validate against authoritative session registry at the point of the protected operation
            op = "grant_human_approval" if action in APPROVAL_ACTIONS else action
            try:
                is_authorized = effective_auth.authorize_operation(
                    principal,
                    operation=op if op in OPERATION_POLICIES else None,
                    require_human=True,
                )
                if not is_authorized:
                    raise AuditIntegrityError(
                        "Security violation: HUMAN principal authorization failed against authoritative AuthService session registry."
                    )
            except (AuthorizationDeniedError, AuthError, Exception) as auth_err:
                if isinstance(auth_err, AuditIntegrityError):
                    raise
                raise AuditIntegrityError(
                    f"Security violation: HUMAN principal authorization failed against authoritative AuthService session registry: {auth_err}"
                )

            # Derive identity fields EXCLUSIVELY from validated authorization result, not free-form caller arguments
            eff_auth_actor = principal.actor_id
            eff_ptype = PRINCIPAL_TYPE_HUMAN
            eff_amethod = principal.auth_method
            eff_actor = principal.actor_id

            if eff_auth_actor.lower() in FORBIDDEN_HUMAN_IDENTITIES:
                raise AuditIntegrityError(
                    f"Security violation: Identity '{eff_auth_actor}' is a forbidden reserved synthetic/default identity and cannot be a HUMAN principal."
                )

            # HUMAN approval binding verification
            if action in APPROVAL_ACTIONS and isinstance(details, dict):
                if "approval_record" in details and isinstance(details["approval_record"], dict):
                    appr_rec = details["approval_record"]
                    if not effective_auth.verify_human_approval_record(appr_rec):
                        raise AuditIntegrityError("Human approval record cryptographic signature verification failed.")
                    if appr_rec.get("task_id") != task_id:
                        raise AuditIntegrityError(f"Approval record task_id mismatch ('{appr_rec.get('task_id')}' != '{task_id}').")
                    if appr_rec.get("repo_id") != repo_id:
                        raise AuditIntegrityError(f"Approval record repo_id mismatch ('{appr_rec.get('repo_id')}' != '{repo_id}').")
                    if appr_rec.get("approver_actor_id") != principal.actor_id:
                        raise AuditIntegrityError(f"Approval record approver mismatch ('{appr_rec.get('approver_actor_id')}' != '{principal.actor_id}').")
                    if "patch_fingerprint" in details and details["patch_fingerprint"]:
                        if not hmac.compare_digest(str(appr_rec.get("patch_fingerprint")), str(details["patch_fingerprint"])):
                            raise AuditIntegrityError("Patch fingerprint has changed since human approval was granted.")

        elif is_system_claim:
            if not self._verify_system_capability(
                system_capability,
                expected_operation=action,
                expected_task_id=task_id,
                expected_repo_id=repo_id,
                now=timestamp,
                consume=True,
            ):
                raise AuditIntegrityError(
                    f"Security violation: Assigning PRINCIPAL_TYPE_SYSTEM or reserved system identity "
                    f"for action '{action}' on task '{task_id}' requires an authorized "
                    f"internal SystemAuditCapability bound to this operation and task."
                )
            eff_ptype = PRINCIPAL_TYPE_SYSTEM
            eff_auth_actor = "system_bootstrap" if action == "TASK_CREATED" else "system_migration"
            eff_actor = eff_auth_actor
            eff_amethod = "INTERNAL"
        else:
            # Non-human, non-system (SERVICE or SYNTHETIC)
            eff_auth_actor = authenticated_actor
            eff_ptype = principal_type
            eff_amethod = auth_method
            eff_actor = actor

            if principal is not None:
                eff_auth_actor = getattr(principal, "actor_id", None) or eff_auth_actor
                eff_ptype = getattr(principal, "principal_type", None) or eff_ptype
                eff_amethod = getattr(principal, "auth_method", None) or eff_amethod or "SESSION_HMAC"
                eff_label = getattr(principal, "actor_label", None) or eff_label
                if eff_label:
                    eff_actor = eff_label
                elif eff_auth_actor:
                    eff_actor = eff_auth_actor

            if not eff_auth_actor:
                eff_auth_actor = eff_actor if eff_actor else "agent"
                eff_amethod = eff_amethod or "INTERNAL_STATE_MANAGER"

            if not eff_ptype:
                eff_ptype = PRINCIPAL_TYPE_SERVICE

        if not eff_ptype or eff_ptype not in VALID_PRINCIPAL_TYPES:
            raise ValueError(f"Mandatory audit event field 'principal_type' invalid: '{eff_ptype}'.")

        now = float(time.time() if timestamp is None else timestamp)
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        trail = current_audit_trail or []
        seq = len(trail)
        prev_hash = trail[-1].get("event_hash", "GENESIS") if trail else "GENESIS"
        event_id = f"evt_{task_id}_{seq}_{uuid.uuid4().hex[:8]}"

        event_data: Dict[str, Any] = {
            "audit_schema_version": AUDIT_SCHEMA_VERSION_V2,
            "event_id": event_id,
            "sequence": seq,
            "timestamp": now,
            "timestamp_iso": now_iso,
            "action": action,
            "actor": eff_actor,
            "authenticated_actor": eff_auth_actor,
            "principal_type": eff_ptype,
            "auth_method": eff_amethod or "INTERNAL",
            "actor_label": eff_label,
            "from_state": from_state or "",
            "to_state": to_state or "",
            "details": details if isinstance(details, dict) else {},
            "event_type": event_type,
            "policy_outcome": pol_outcome,
            "task_id": task_id,
            "repo_id": repo_id,
            "prev_event_hash": prev_hash,
        }
        event_data["event_hash"] = self.compute_event_hash(event_data)
        return event_data

    # -------------------------------------------------------------------------
    # Cryptographic Audit Chain Verification (Fail-Closed)
    # -------------------------------------------------------------------------

    def verify_audit_chain(self, task_record: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Cryptographically validates the integrity of the task's audit trail (Fail-Closed).
        Validates schema version, timestamp consistency, identity bindings, sequence,
        hash linkage, and event hash against canonical serialization.
        Supports both Schema v2.0 (current) and v1.0 (legacy) without silent rewriting.
        """
        if not isinstance(task_record, dict):
            return False, "Task record is not a dictionary."

        task_id = task_record.get("task_id")
        repo_id = task_record.get("repo_id")
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            return False, "Task record missing mandatory non-empty 'task_id'."
        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            return False, "Task record missing mandatory non-empty 'repo_id'."

        audit = task_record.get("audit_trail")
        if audit is None or not isinstance(audit, list) or len(audit) == 0:
            return False, "Missing audit trail in task record: audit trail is empty or not a list."

        seen_ids: Set[str] = set()

        for idx, event in enumerate(audit):
            if not isinstance(event, dict):
                return False, f"Malformed audit evidence at index {idx}: not a valid dictionary."

            # 1. Core classification
            ev_type = event.get("event_type")
            if not ev_type:
                return False, f"Malformed audit evidence at index {idx}: missing mandatory event_type."
            if ev_type not in VALID_EVENT_TYPES:
                return False, f"Unknown event type '{ev_type}' at index {idx}."

            pol_outcome = event.get("policy_outcome")
            if not pol_outcome:
                return False, f"Malformed audit evidence at index {idx}: missing mandatory policy_outcome."
            if pol_outcome not in VALID_POLICY_OUTCOMES:
                return False, f"Unknown policy outcome '{pol_outcome}' at index {idx}."

            # 2. Identity bindings
            ev_tid = event.get("task_id")
            if not ev_tid or not str(ev_tid).strip():
                return False, f"Malformed audit evidence at index {idx}: missing mandatory task_id."
            if ev_tid != task_id:
                return False, f"Audit event task mismatch at index {idx}: expected '{task_id}', found '{ev_tid}'."

            ev_rid = event.get("repo_id")
            if not ev_rid or not str(ev_rid).strip():
                return False, f"Malformed audit evidence at index {idx}: missing mandatory repo_id."
            if ev_rid != repo_id:
                return False, f"Audit event repository mismatch at index {idx}: expected '{repo_id}', found '{ev_rid}'."

            # 3. Schema Version & Required Fields
            schema_ver = event.get("audit_schema_version")
            if schema_ver is not None and schema_ver not in VALID_AUDIT_SCHEMA_VERSIONS:
                return False, f"Unknown or invalid audit_schema_version '{schema_ver}' at index {idx}."

            if schema_ver == AUDIT_SCHEMA_VERSION_V2:
                required_fields = [
                    "audit_schema_version", "event_id", "sequence", "timestamp", "timestamp_iso",
                    "action", "actor", "authenticated_actor", "principal_type", "auth_method",
                    "from_state", "to_state", "event_type", "policy_outcome", "task_id", "repo_id",
                    "prev_event_hash", "event_hash", "details"
                ]
            else:
                # v1.0 legacy schema (15 fields)
                required_fields = [
                    "event_id", "sequence", "timestamp", "timestamp_iso", "action",
                    "actor", "from_state", "to_state", "event_type", "policy_outcome",
                    "task_id", "repo_id", "prev_event_hash", "event_hash", "details"
                ]

            for req_field in required_fields:
                if req_field not in event or event[req_field] is None:
                    return False, f"Malformed audit evidence at index {idx}: missing mandatory field '{req_field}'."

            # event_id uniqueness & format
            ev_id = event["event_id"]
            if not isinstance(ev_id, str) or not ev_id.strip():
                return False, f"Invalid event_id at index {idx}: must be non-empty string."
            if ev_id in seen_ids:
                return False, f"Duplicate event_id '{ev_id}' detected at index {idx}."
            seen_ids.add(ev_id)

            # sequence: exact int, strictly monotonic from 0
            seq = event["sequence"]
            if type(seq) is not int or isinstance(seq, bool):
                return False, f"Invalid sequence at index {idx}: must be an exact integer, got {type(seq).__name__}."
            if seq != idx:
                return False, f"Audit sequence discontinuity at index {idx}: expected {idx}, got {seq}."

            # timestamp: numeric, positive
            ts = event["timestamp"]
            if type(ts) not in (int, float) or isinstance(ts, bool) or ts <= 0:
                return False, f"Invalid timestamp at index {idx}: must be positive numeric timestamp."

            # timestamp_iso format & consistency with timestamp
            ts_iso = event["timestamp_iso"]
            if not isinstance(ts_iso, str) or not ts_iso.strip():
                return False, f"Invalid timestamp_iso at index {idx}: must be non-empty string."
            try:
                expected_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(ts)))
                if ts_iso != expected_iso:
                    return False, (
                        f"Audit event timestamp_iso inconsistency at index {idx}: "
                        f"timestamp_iso '{ts_iso}' does not match timestamp {ts} (expected '{expected_iso}')."
                    )
            except Exception as exc:
                return False, f"Invalid timestamp formatting at index {idx}: {exc}"

            if not isinstance(event["action"], str) or not event["action"].strip():
                return False, f"Invalid action at index {idx}: must be non-empty string."
            if not isinstance(event["actor"], str) or not event["actor"].strip():
                return False, f"Invalid actor at index {idx}: must be non-empty string."

            # v2-specific identity checks
            if schema_ver == AUDIT_SCHEMA_VERSION_V2:
                auth_actor = event.get("authenticated_actor")
                if not isinstance(auth_actor, str) or not auth_actor.strip():
                    return False, f"Audit event missing authenticated_actor at index {idx}."
                ptype = event.get("principal_type")
                if ptype not in VALID_PRINCIPAL_TYPES:
                    return False, f"Audit event invalid principal_type '{ptype}' at index {idx}."
                if ptype == PRINCIPAL_TYPE_HUMAN and auth_actor.lower() in FORBIDDEN_HUMAN_IDENTITIES:
                    return False, (
                        f"Audit event security violation at index {idx}: "
                        f"forbidden identity '{auth_actor}' cannot be registered as a HUMAN principal."
                    )

            if not isinstance(event["from_state"], str) or not isinstance(event["to_state"], str):
                return False, f"Invalid state fields at index {idx}: must be strings."
            if not isinstance(event["details"], dict):
                return False, f"Invalid details at index {idx}: must be a dictionary."

            # Cryptographic linkage
            prev_hash = event["prev_event_hash"]
            if not isinstance(prev_hash, str) or not prev_hash.strip():
                return False, f"Invalid prev_event_hash at index {idx}: must be non-empty string."

            if idx == 0:
                if prev_hash != "GENESIS":
                    return False, f"Genesis event at index 0 has invalid prev_event_hash: '{prev_hash}' (expected 'GENESIS')."
            else:
                expected_prev = audit[idx - 1].get("event_hash")
                if not expected_prev or prev_hash != expected_prev:
                    return False, f"Audit chain broken at index {idx}: prev_event_hash does not match preceding event hash."

            # Cryptographic hash verification (constant-time)
            ev_hash = event["event_hash"]
            if not isinstance(ev_hash, str) or len(ev_hash) != 64 or not SHA256_HEX_REGEX.match(ev_hash):
                return False, f"Invalid event_hash at index {idx}: must be 64-char SHA-256 hex string."

            expected_hash = self.compute_event_hash(event)
            if not hmac.compare_digest(ev_hash.lower(), expected_hash.lower()):
                return False, f"Audit event tampering detected at index {idx} ('{event['action']}'): hash mismatch."

        return True, f"Audit chain verified intact ({len(audit)} cryptographically chained events)."

    # -------------------------------------------------------------------------
    # Backward Compatibility & Classification
    # -------------------------------------------------------------------------

    def classify_task_record(self, task_record: Dict[str, Any]) -> Tuple[str, str]:
        """
        Classifies a task record into documented migration categories without modifying data:
        - VALID_V2: fully conformant v2 audit chain.
        - VALID_V1_LEGACY: intact historical v1 audit chain.
        - LEGACY_UNHASHED: historical record from early phases (unhashed events).
        - TAMPERED_OR_CORRUPT: failed cryptographic chain or invalid JSON structure.
        """
        if not isinstance(task_record, dict):
            return "TAMPERED_OR_CORRUPT", "Task record is not a dictionary."
        audit = task_record.get("audit_trail")
        if not isinstance(audit, list) or len(audit) == 0:
            return "TAMPERED_OR_CORRUPT", "Audit trail is empty or not a list."

        # Check for unhashed early legacy events (Phase 4.2.3 and earlier)
        first_ev = audit[0]
        if isinstance(first_ev, dict) and "event_hash" not in first_ev:
            return "LEGACY_UNHASHED", f"Legacy unhashed task record with {len(audit)} historical events."

        ok, msg = self.verify_audit_chain(task_record)
        if not ok:
            return "TAMPERED_OR_CORRUPT", f"Audit chain verification failure: {msg}"

        if all(isinstance(e, dict) and e.get("audit_schema_version") == AUDIT_SCHEMA_VERSION_V2 for e in audit):
            return "VALID_V2", f"Verified v2.0 audit chain with {len(audit)} events."
        return "VALID_V1_LEGACY", f"Verified historical v1.0 audit chain with {len(audit)} events."

    def migrate_v1_task_to_v2(
        self,
        task_record: Dict[str, Any],
        *,
        migrator_principal: Any,
        auth_service: Optional[Any] = None,
        expected_fingerprint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Non-destructively migrates a valid v1 task record to v2 by appending a formal
        SCHEMA_MIGRATION audit event. Never rewrites or discards historical v1 events.
        Requires an authenticated HUMAN principal with security_admin permission.
        Creates a non-destructive .v1.bak backup before persisting.
        """
        if not isinstance(task_record, dict):
            raise ValueError("task_record must be a dictionary.")
        task_id = task_record.get("task_id")
        self.validate_task_id(task_id)

        with self.task_lock(task_id):
            # 1. Authorize migration principal strictly through AuthService
            if migrator_principal is None:
                raise AuthenticationFailedError("Migration authorization failure: migrator_principal is required.", code="AUTHENTICATION_REQUIRED")

            effective_auth = auth_service or self.auth_service
            if effective_auth is None or not getattr(effective_auth, "is_configured", False):
                raise AuthStateCorruptedError("Migration authorization failure: Active configured AuthService is required to verify migration principal.")

            if isinstance(migrator_principal, str):
                migrator_principal = effective_auth.authenticate_token(migrator_principal)

            verified_principal = effective_auth.authorize_operation(
                migrator_principal,
                operation="migrate_task_schema",
                required_roles=[ROLE_SECURITY_ADMIN],
                require_human=True,
            )

            # 2. Reload persisted record under lock to detect version conflicts and prevent duplicate migrations
            canon_storage_dir = os.path.realpath(os.path.abspath(self.storage_dir))
            file_path = os.path.abspath(os.path.join(self.storage_dir, f"{task_id}.json"))
            canon_target = os.path.realpath(file_path)

            try:
                common = os.path.commonpath([canon_target, canon_storage_dir])
            except Exception:
                raise ValueError(f"Path traversal security violation for task_id: '{task_id}'.")
            if common != canon_storage_dir or _is_reparse_point_or_link(file_path):
                raise ValueError(f"Path containment violation or symlink detected for task_id: '{task_id}'.")

            if not os.path.exists(file_path):
                raise AuditIntegrityError(f"Cannot migrate task '{task_id}': persisted task record does not exist on disk.")

            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    disk_record = json.load(f)
            except Exception as exc:
                raise AuditIntegrityError(f"Failed to read persisted task '{task_id}' for migration: {exc}")

            if not isinstance(disk_record, dict):
                raise AuditIntegrityError(f"Persisted task '{task_id}' content is not a dictionary.")

            # If disk record was already migrated (has SCHEMA_MIGRATION event or audit_schema_version v2.0),
            # return it immediately after verifying its v2 audit chain (prevents duplicate migration events)
            already_migrated = (
                disk_record.get("audit_schema_version") == CURRENT_AUDIT_SCHEMA_VERSION
                or any(isinstance(e, dict) and e.get("action") == "SCHEMA_MIGRATION" for e in disk_record.get("audit_trail", []))
            )
            if already_migrated:
                ok, msg = self.verify_audit_chain(disk_record)
                if not ok:
                    raise AuditIntegrityError(f"Persisted v2 task '{task_id}' has corrupted audit chain: {msg}")
                task_record.clear()
                task_record.update(disk_record)
                return task_record

            # Validate caller-supplied in-memory record matches persisted record
            if task_record.get("task_id") != disk_record.get("task_id"):
                raise AuditIntegrityError(f"Task ID mismatch between memory and disk ('{task_record.get('task_id')}' != '{disk_record.get('task_id')}').")
            if task_record.get("repo_id") and disk_record.get("repo_id") and task_record.get("repo_id") != disk_record.get("repo_id"):
                raise ConcurrencyConflictError(f"Repository ID mismatch for task '{task_id}': memory has '{task_record.get('repo_id')}', disk has '{disk_record.get('repo_id')}'.")
            mem_version = task_record.get("version")
            disk_version = disk_record.get("version")
            if mem_version is not None and disk_version is not None and mem_version != disk_version:
                raise ConcurrencyConflictError(
                    f"Concurrency conflict: In-memory task version {mem_version} is stale compared to disk version {disk_version}."
                )

            record_to_migrate = disk_record

            if expected_fingerprint is not None:
                current_trail = record_to_migrate.get("audit_trail", [])
                latest_hash = current_trail[-1].get("event_hash") if current_trail else None
                if latest_hash != expected_fingerprint:
                    raise ConcurrencyConflictError(
                        f"Audit fingerprint mismatch for task '{task_id}': expected {expected_fingerprint}, found {latest_hash}."
                    )

            classification, desc = self.classify_task_record(record_to_migrate)
            if classification == "VALID_V2":
                ok, msg = self.verify_audit_chain(record_to_migrate)
                if not ok:
                    raise AuditIntegrityError(f"Persisted v2 task '{task_id}' has corrupted audit chain: {msg}")
                task_record.clear()
                task_record.update(record_to_migrate)
                return task_record
            if classification != "VALID_V1_LEGACY":
                raise AuditIntegrityError(f"Cannot migrate task '{task_id}': status is {classification} ({desc}).")

            # 3. Non-destructive backup of original v1 record on disk using exclusive creation (never truncate or overwrite existing backup)
            bak_path = os.path.abspath(os.path.join(self.storage_dir, f"{task_id}.v1.bak"))
            canon_bak = os.path.realpath(bak_path)
            try:
                common_bak = os.path.commonpath([canon_bak, canon_storage_dir])
            except Exception:
                raise ValueError(f"Path traversal security violation for backup task_id: '{task_id}'.")
            if common_bak != canon_storage_dir or _is_reparse_point_or_link(bak_path):
                raise ValueError(f"Path containment violation or symlink detected for backup '{bak_path}'.")

            if not os.path.exists(bak_path):
                try:
                    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
                    fd = os.open(bak_path, flags)
                    with open(fd, "wb") as f_dst, open(file_path, "rb") as f_src:
                        f_dst.write(f_src.read())
                        f_dst.flush()
                        os.fsync(f_dst.fileno())
                except FileExistsError:
                    pass  # Concurrent worker created backup; existing backup verified below
                except Exception as e:
                    raise IOError(f"Failed to create non-destructive backup '{bak_path}': {e}")

            # Verify backup integrity (never truncate or overwrite existing non-empty backup)
            if not os.path.exists(bak_path) or os.path.getsize(bak_path) == 0:
                raise AuditIntegrityError(f"Backup file '{bak_path}' is missing or corrupted (0 bytes).")
            try:
                with open(bak_path, "r", encoding="utf-8") as f_bak:
                    bak_record = json.load(f_bak)
                if isinstance(bak_record, dict) and bak_record.get("task_id") and bak_record.get("task_id") != task_id:
                    raise AuditIntegrityError(f"Backup file '{bak_path}' belongs to a different task_id ('{bak_record.get('task_id')}' != '{task_id}').")
            except json.JSONDecodeError:
                # Pre-existing non-JSON backup preserved as long as non-empty
                pass
            except Exception as e:
                if isinstance(e, AuditIntegrityError):
                    raise
                raise AuditIntegrityError(f"Existing backup file '{bak_path}' is unreadable: {e}")

            # 4. Mint internal capability for SCHEMA_MIGRATION event bound to task and repo
            cap = self._mint_system_capability(
                operation="SCHEMA_MIGRATION",
                task_id=task_id,
                repo_id=record_to_migrate.get("repo_id", ""),
                service_auth_key=self._internal_service_key,
            )

            migrated = copy.deepcopy(record_to_migrate)
            curr_state = migrated.get("state", TaskState.CREATED)
            migration_event = self.build_audit_event(
                task_id=task_id,
                repo_id=migrated.get("repo_id", ""),
                action="SCHEMA_MIGRATION",
                actor="system_migration",
                from_state=curr_state,
                to_state=curr_state,
                details={
                    "migration": "v1_to_v2",
                    "previous_schema": AUDIT_SCHEMA_VERSION_V1,
                    "target_schema": AUDIT_SCHEMA_VERSION_V2,
                    "migrated_events_count": len(migrated.get("audit_trail", [])),
                    "migrated_by": verified_principal.actor_id,
                    "migrator_principal_type": verified_principal.principal_type,
                    "migrator_roles": list(verified_principal.roles),
                },
                event_type=AuditEventType.TASK_LIFECYCLE,
                policy_outcome=PolicyOutcome.AUTHORIZED,
                current_audit_trail=migrated.get("audit_trail", []),
                authenticated_actor="system_migration",
                principal_type=PRINCIPAL_TYPE_SYSTEM,
                auth_method=verified_principal.auth_method,
                actor_label=f"migrated_by_{verified_principal.actor_id}",
                system_capability=cap,
            )
            migrated.setdefault("audit_trail", []).append(migration_event)
            migrated["audit_schema_version"] = CURRENT_AUDIT_SCHEMA_VERSION
            ok, msg = self.verify_audit_chain(migrated)
            if not ok:
                raise AuditIntegrityError(f"Post-migration audit chain verification failure: {msg}")

            self.save_task(migrated)

            # 5. Reload and verify final v2 audit chain from the persisted file on disk before reporting success
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    persisted_v2 = json.load(f)
            except Exception as e:
                raise AuditIntegrityError(f"Failed to read persisted migrated task '{task_id}' from disk: {e}")

            ok, msg = self.verify_audit_chain(persisted_v2)
            if not ok:
                raise AuditIntegrityError(f"Persisted v2 task '{task_id}' audit verification failed after save: {msg}")

            task_record.clear()
            task_record.update(persisted_v2)
            return task_record

    # -------------------------------------------------------------------------
    # Task Creation (Strict Repository Identity, Zero sample_project Default)
    # -------------------------------------------------------------------------

    def create_task(
        self,
        task_prompt: str,
        repo_id: str,
        model: str = "qwen2.5-coder:1.5b",
        risk_level: str = "LOW",
        *,
        principal: Optional[Any] = None,
        authenticated_actor: Optional[str] = None,
        principal_type: Optional[str] = None,
        auth_method: Optional[str] = None,
        actor_label: Optional[str] = None,
        service_context: Any = _DEFAULT_SERVICE_CONTEXT,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Creates a new autonomous engineering task in CREATED state.
        Requires explicit repository identity (repo_id); zero implicit defaults.
        Binds genesis audit event to authenticated principal metadata.
        """
        if not task_prompt or not isinstance(task_prompt, str) or not task_prompt.strip():
            raise ValueError("Task prompt must be a non-empty string.")
        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            raise ValueError("Repository ID ('repo_id') is required and must be a non-empty string.")

        if principal is None and (not principal_type or principal_type == PRINCIPAL_TYPE_SYSTEM):
            if service_context is None or (service_context is not _DEFAULT_SERVICE_CONTEXT and service_context != self._internal_service_token):
                raise AuthorizationDeniedError("Task creation without authorized service context cannot produce a SYSTEM genesis event.")

        if principal is not None and self.auth_service is not None and getattr(self.auth_service, "is_configured", False):
            self.auth_service.authorize_operation(principal, "create_plan_task")

        now = time.time()
        task_id = f"task_{int(now)}_{uuid.uuid4().hex[:8]}"
        file_path = os.path.join(self.storage_dir, f"{task_id}.json")
        if os.path.exists(file_path):
            task_id = f"task_{int(now)}_{uuid.uuid4().hex[:12]}"
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))

        cap = self._mint_system_capability(
            operation="TASK_CREATED",
            task_id=task_id,
            repo_id=repo_id,
            now=now,
            service_auth_key=self._internal_service_key,
        )
        initial_details = {"repo_id": repo_id, "prompt": task_prompt}
        if details and isinstance(details, dict):
            initial_details.update(details)

        initial_event = self.build_audit_event(
            task_id=task_id,
            repo_id=repo_id,
            action="TASK_CREATED",
            actor="user" if not principal else getattr(principal, "actor_id", "user"),
            from_state="",
            to_state=TaskState.CREATED,
            details=initial_details,
            event_type=AuditEventType.TASK_LIFECYCLE,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            current_audit_trail=[],
            principal=principal,
            authenticated_actor=authenticated_actor or ("system_bootstrap" if not principal else None),
            principal_type=principal_type or (PRINCIPAL_TYPE_SYSTEM if not principal else None),
            auth_method=auth_method or ("INTERNAL" if not principal else None),
            actor_label=actor_label,
            timestamp=now,
            system_capability=cap if (not principal and (not principal_type or principal_type == PRINCIPAL_TYPE_SYSTEM)) else (cap if principal_type == PRINCIPAL_TYPE_SYSTEM else None),
        )

        task_record = {
            "task_id": task_id,
            "created_at": now,
            "created_at_iso": now_iso,
            "updated_at": now,
            "repo_id": repo_id,
            "task_prompt": task_prompt,
            "model": model,
            "state": TaskState.CREATED,
            "risk_classification": {
                "level": risk_level,
                "rationale": "Initial task registration pending detailed planning analysis."
            },
            "version": 1,
            "plan": None,
            "patches": [],
            "current_patch": None,
            "target_file": None,
            "diff": None,
            "original_file_sha256": None,
            "approvals": [],
            "execution_history": [],
            "qa_results": None,
            "repair_attempts": 0,
            "max_repairs": 2,
            "audit_trail": [initial_event],
            "audit_schema_version": CURRENT_AUDIT_SCHEMA_VERSION,
            "rollback_snapshots": {},
            "final_status": None,
            "lifecycle_outcome": None,
            "engineering_result": None,
            "error_message": None,
        }

        self.save_task(task_record)
        return task_record

    # -------------------------------------------------------------------------
    # State Transitions (Protected by Cross-Process Locking)
    # -------------------------------------------------------------------------

    def transition_state(
        self,
        task_record: Dict[str, Any],
        new_state: str,
        action: str,
        actor: str = "agent",
        details: Optional[Dict[str, Any]] = None,
        event_type: str = AuditEventType.TASK_LIFECYCLE,
        policy_outcome: Optional[str] = None,
        *,
        principal: Optional[Any] = None,
        authenticated_actor: Optional[str] = None,
        principal_type: Optional[str] = None,
        auth_method: Optional[str] = None,
        actor_label: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Transitions task state using copy-on-write transactional semantics under a cross-process lock.
        Validates state machine transitions, appends an audit event, and atomically saves to disk.
        """
        curr_state = task_record.get("state", TaskState.CREATED)
        if curr_state == new_state:
            return True, f"Task already in state {new_state}"

        allowed = VALID_TRANSITIONS.get(curr_state, [])
        if new_state not in allowed:
            return False, f"Invalid state transition from {curr_state} to {new_state}. Allowed: {allowed}"

        task_id = task_record.get("task_id")
        repo_id = task_record.get("repo_id")
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            return False, "Task record missing mandatory non-empty 'task_id'."
        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            return False, "Task record missing mandatory non-empty 'repo_id'."

        try:
            self.validate_task_id(task_id)
        except ValueError as ve:
            return False, str(ve)

        with self.task_lock(task_id):
            # Transactional Isolation: Mutate a deep copy first
            task_clone = copy.deepcopy(task_record)
            now = time.time()
            task_clone["state"] = new_state
            task_clone["updated_at"] = now

            if policy_outcome is None:
                if new_state in (TaskState.BLOCKED, TaskState.REJECTED):
                    policy_outcome = PolicyOutcome.BLOCKED_SAFE_TERMINATION
                elif "violation" in action.lower() or "unauthorized" in action.lower():
                    policy_outcome = PolicyOutcome.POLICY_VIOLATION_DETECTED
                elif new_state == TaskState.APPROVED:
                    policy_outcome = PolicyOutcome.AUTHORIZED
                else:
                    policy_outcome = PolicyOutcome.AUTHORIZED

            audit_entry = self.build_audit_event(
                task_id=task_id,
                repo_id=repo_id,
                action=action,
                actor=actor,
                from_state=curr_state,
                to_state=new_state,
                details=details or {},
                event_type=event_type,
                policy_outcome=policy_outcome,
                current_audit_trail=task_clone.get("audit_trail", []),
                principal=principal,
                authenticated_actor=authenticated_actor,
                principal_type=principal_type,
                auth_method=auth_method,
                actor_label=actor_label,
                timestamp=now,
            )
            task_clone.setdefault("audit_trail", []).append(audit_entry)

            try:
                self.save_task(task_clone)
            except Exception as e:
                return False, f"State transition persistence failed: {e}"

            # Commit changes to live record only upon successful persistence
            task_record.clear()
            task_record.update(task_clone)
            return True, f"Transitioned to {new_state}"

    # -------------------------------------------------------------------------
    # Atomic Persistence & Strict Version Control (Zero validate_history Bypass)
    # -------------------------------------------------------------------------

    def save_task(self, task_record: Dict[str, Any], *args, **kwargs) -> None:
        """
        Persists task record atomically with strict cross-process locking, exact optimistic
        concurrency control, mandatory pre-save history verification, and fsync.
        Zero public validation bypass: history and audit integrity are validated unconditionally.
        """
        if not isinstance(task_record, dict):
            raise ValueError("task_record must be a dictionary.")

        task_id = task_record.get("task_id")
        repo_id = task_record.get("repo_id")
        self.validate_task_id(task_id)

        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            raise ValueError("Task record missing mandatory non-empty 'repo_id'.")

        file_path = os.path.join(self.storage_dir, f"{task_id}.json")

        with self.task_lock(task_id):
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f_ex:
                        existing = json.load(f_ex)
                except Exception as e:
                    raise ValueError(f"Cannot save task: Existing persisted record '{file_path}' is corrupted: {e}")

                if not isinstance(existing, dict):
                    raise ValueError(f"Cannot save task: Existing persisted record '{file_path}' is not a dictionary.")

                if existing.get("task_id") != task_id:
                    raise ValueError(f"Cannot save task: Task ID mismatch with existing persisted file ('{existing.get('task_id')}' != '{task_id}').")
                if existing.get("repo_id") != repo_id:
                    raise ValueError(f"Cannot save task: Repository ID mismatch with existing persisted file ('{existing.get('repo_id')}' != '{repo_id}').")

                # Strict Optimistic Concurrency: Exact Expected-Version Matching
                disk_version = existing.get("version", 1)
                rec_version = task_record.get("version", 1)
                if type(rec_version) is not int or isinstance(rec_version, bool):
                    raise ConcurrencyConflictError(f"Concurrency conflict: Invalid version field type for task '{task_id}'.")

                if rec_version != disk_version:
                    if rec_version < disk_version:
                        raise ConcurrencyConflictError(
                            f"Concurrency conflict: Stale write rejected for task '{task_id}'. "
                            f"In-memory version {rec_version} is older than persisted version {disk_version}."
                        )
                    else:
                        raise ConcurrencyConflictError(
                            f"Concurrency conflict: Version jump rejected for task '{task_id}'. "
                            f"In-memory version {rec_version} does not match persisted version {disk_version}."
                        )

                # Mandatory Unconditional History & Integrity Validation
                ok_ex, msg_ex = self.verify_audit_chain(existing)
                if not ok_ex:
                    raise AuditIntegrityError(f"Cannot save task: Existing persisted record has corrupted audit chain: {msg_ex}")

                existing_audit = existing.get("audit_trail", [])
                new_audit = task_record.get("audit_trail", [])
                if not isinstance(new_audit, list):
                    raise ValueError("Cannot save task: audit_trail must be a list.")
                if len(new_audit) < len(existing_audit):
                    raise ValueError(f"Cannot save task: Historical audit events cannot be deleted ({len(new_audit)} < {len(existing_audit)}).")

                for i in range(len(existing_audit)):
                    ex_ev = existing_audit[i]
                    new_ev = new_audit[i]
                    if not isinstance(new_ev, dict):
                        raise ValueError(f"Cannot save task: Historical audit event at index {i} is malformed.")
                    if new_ev.get("event_id") != ex_ev.get("event_id"):
                        raise ValueError(f"Cannot save task: Historical audit event at index {i} was deleted or reordered.")
                    if new_ev.get("event_hash") != ex_ev.get("event_hash"):
                        raise ValueError(f"Cannot save task: Historical audit event at index {i} hash was modified.")
                    if self.compute_event_hash(new_ev) != self.compute_event_hash(ex_ev):
                        raise ValueError(f"Cannot save task: Historical audit event at index {i} content was modified.")

                # Validate complete new audit chain integrity
                ok_self, msg_self = self.verify_audit_chain(task_record)
                if not ok_self:
                    raise AuditIntegrityError(f"Cannot save task: Task record has invalid audit chain: {msg_self}")

                next_version = disk_version + 1
            else:
                # New file creation: validate initial audit chain
                ok_self, msg_self = self.verify_audit_chain(task_record)
                if not ok_self:
                    raise AuditIntegrityError(f"Cannot save task: Task record has invalid audit chain: {msg_self}")
                next_version = task_record.get("version", 1)

            # Atomic persistence: write to temp file + flush + fsync + os.replace
            payload_to_write = dict(task_record)
            payload_to_write["version"] = next_version

            tmp_name = f".tmp_{task_id}_{uuid.uuid4().hex[:8]}.tmp"
            tmp_path = os.path.join(self.storage_dir, tmp_name)
            try:
                with open(tmp_path, "w", encoding="utf-8") as f_tmp:
                    json.dump(payload_to_write, f_tmp, indent=2, ensure_ascii=False)
                    f_tmp.flush()
                    os.fsync(f_tmp.fileno())
                os.replace(tmp_path, file_path)
            except Exception as e:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                raise IOError(f"Failed to atomically persist task '{task_id}': {e}")
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass

            # Commit version increment to caller's in-memory record only after replacement succeeds
            task_record["version"] = next_version

    # -------------------------------------------------------------------------
    # Integrity-Verified Reads
    # -------------------------------------------------------------------------

    def get_task(self, task_id: str, validate_integrity: bool = True) -> Optional[Dict[str, Any]]:
        """
        Retrieves task record by ID under cross-process lock.
        Always verifies audit integrity unconditionally, failing closed
        with AuditIntegrityError on corrupted or tampered records.
        Passing validate_integrity=False is forbidden and raises AuditIntegrityError.
        For authorized inspection of corrupted tasks, use get_corrupted_task_for_diagnostics.
        """
        if validate_integrity is False:
            raise AuditIntegrityError(
                "Audit integrity bypass is forbidden: get_task does not permit validate_integrity=False. "
                "Use get_corrupted_task_for_diagnostics with an authorized security_admin principal."
            )
        self.validate_task_id(task_id)
        file_path = os.path.join(self.storage_dir, f"{task_id}.json")
        if not os.path.exists(file_path):
            return None

        with self.task_lock(task_id):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except json.JSONDecodeError as e:
                raise ValueError(f"Corrupted task record: '{file_path}' contains invalid JSON: {e}")
            except Exception as e:
                raise IOError(f"Storage access error reading task record '{file_path}': {e}")

            if not isinstance(data, dict):
                raise ValueError(f"Corrupted task record: '{file_path}' content is not a dictionary.")

            if data.get("task_id") != task_id:
                raise ValueError(f"Corrupted task record: file '{file_path}' contains mismatched task_id '{data.get('task_id')}'.")

            ok, msg = self.verify_audit_chain(data)
            if not ok:
                raise AuditIntegrityError(f"Corrupted task record: Audit chain verification failure in '{task_id}': {msg}")

            data["_integrity_verified"] = True
            data["_integrity_error"] = None
            return data

    def _log_diagnostic_access(self, task_id: str, actor_id: str, success: bool, details: str = "") -> None:
        """Appends a diagnostic access record to .diagnostic_access.jsonl without mutating task audit history."""
        log_path = os.path.join(self.storage_dir, ".diagnostic_access.jsonl")
        log_entry = {
            "timestamp": time.time(),
            "timestamp_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "task_id": task_id,
            "actor_id": actor_id,
            "success": success,
            "details": details,
        }
        try:
            line = json.dumps(log_entry, sort_keys=True) + "\n"
            with _cross_process_file_lock(os.path.join(self.storage_dir, ".diagnostic_access.lock"), self._consumed_thread_lock):
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(line)
                    f.flush()
        except Exception:
            pass

    def get_corrupted_task_for_diagnostics(
        self,
        task_id: str,
        *,
        diagnostic_principal: Any,
        auth_service: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Restricted diagnostic retrieval of a task record without failing on audit integrity errors.
        Requires an authenticated HUMAN principal with security_admin permission.
        Used strictly for authorized administrative inspection and repair analysis.
        Fails closed if AuthService is missing, unconfigured, or unauthorized.
        Strictly prevents path traversal, symlink escapes, Windows directory junctions,
        reparse points, and TOCTOU validation race conditions.
        """
        self.validate_task_id(task_id)

        # 1. Authorize caller first (fail-closed before file inspection or lock acquisition)
        effective_auth = auth_service or self.auth_service
        if effective_auth is None or not getattr(effective_auth, "is_configured", False):
            self._log_diagnostic_access(task_id, getattr(diagnostic_principal, "actor_id", "unauthenticated"), success=False, details="auth_service_missing_or_unconfigured")
            raise AuthorizationDeniedError("Diagnostic access failure: Active configured AuthService is required to verify diagnostic principal.")

        if diagnostic_principal is None:
            self._log_diagnostic_access(task_id, "anonymous", success=False, details="missing_diagnostic_principal")
            raise AuthenticationFailedError("Diagnostic access failure: diagnostic_principal is required.", code="AUTHENTICATION_REQUIRED")

        if isinstance(diagnostic_principal, str):
            diagnostic_principal = effective_auth.authenticate_token(diagnostic_principal)

        try:
            verified_principal = effective_auth.authorize_operation(
                diagnostic_principal,
                operation="read_task_diagnostics",
                required_roles=[ROLE_SECURITY_ADMIN],
                require_human=True,
            )
        except (AuthorizationDeniedError, AuthError, Exception) as auth_err:
            self._log_diagnostic_access(task_id, getattr(diagnostic_principal, "actor_id", "unauthorized"), success=False, details=f"authorization_denied: {auth_err}")
            raise

        # 2. Acquire task lock to eliminate TOCTOU race conditions between validation and open
        with self.task_lock(task_id):
            canon_storage_dir = os.path.realpath(os.path.abspath(self.storage_dir))
            file_path = os.path.abspath(os.path.join(self.storage_dir, f"{task_id}.json"))

            # Check if file exists under lock
            if not os.path.lexists(file_path):
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=True, details="task_not_found")
                return None

            # Detect symlinks, Windows junctions, and reparse points under lock
            if _is_reparse_point_or_link(file_path):
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details="symlink_or_junction_escape_attempt")
                raise ValueError(f"Symlink or junction escape detected for task_id: '{task_id}'.")

            # Canonical path containment check under lock
            canon_target = os.path.realpath(file_path)
            try:
                common = os.path.commonpath([canon_target, canon_storage_dir])
            except Exception:
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details="path_traversal_exception")
                raise ValueError(f"Path traversal security violation for task_id: '{task_id}'.")

            if common != canon_storage_dir:
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details="path_traversal_escape")
                raise ValueError(f"Path traversal security violation for task_id: '{task_id}'.")

            # Open file and verify file descriptor properties (post-open TOCTOU guard)
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    fd_stat = os.fstat(f.fileno())
                    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                    if getattr(fd_stat, "st_file_attributes", 0) & reparse_flag:
                        self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details="reparse_point_on_descriptor")
                        raise ValueError(f"Symlink or junction escape detected for task_id: '{task_id}'.")
                    data = json.load(f)
            except json.JSONDecodeError as e:
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details=f"invalid_json: {e}")
                raise ValueError(f"Corrupted task record: '{file_path}' contains invalid JSON: {e}")
            except ValueError:
                raise
            except Exception as e:
                self._log_diagnostic_access(task_id, verified_principal.actor_id, success=False, details=f"io_error: {e}")
                raise IOError(f"Storage access error reading task record '{file_path}': {e}")

            if not isinstance(data, dict):
                raise ValueError(f"Corrupted task record: '{file_path}' content is not a dictionary.")

            if data.get("task_id") != task_id:
                raise ValueError(f"Corrupted task record: file '{file_path}' contains mismatched task_id '{data.get('task_id')}'.")

            ok, msg = self.verify_audit_chain(data)
            diag_data = copy.deepcopy(data)
            diag_data["_integrity_verified"] = ok
            diag_data["_integrity_error"] = msg if not ok else None
            diag_data["_diagnostic_access_by"] = verified_principal.actor_id
            self._log_diagnostic_access(task_id, verified_principal.actor_id, success=True, details="integrity_error" if not ok else "valid")
            return diag_data

    def list_tasks(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Lists recent tasks sorted by creation date descending.
        Verifies each returned task's audit chain; explicitly flags corrupted/tampered records
        with state='CORRUPTED' and ensures success=False is strictly enforced on corrupted tasks.
        """
        tasks = []
        if not os.path.exists(self.storage_dir):
            return []

        for f in os.listdir(self.storage_dir):
            if f.endswith(".json") and not f.startswith("."):
                full_p = os.path.join(self.storage_dir, f)
                tid_guess = f[:-5]
                try:
                    with open(full_p, "r", encoding="utf-8") as fp:
                        data = json.load(fp)

                    if not isinstance(data, dict):
                        tasks.append({
                            "task_id": tid_guess,
                            "state": "CORRUPTED",
                            "error": "File content is not a JSON object",
                            "_corrupted": True,
                            "corrupted": True,
                            "integrity_verified": False,
                            "integrity_error": "File content is not a JSON object",
                            "success": False,
                        })
                        continue

                    ok, msg = self.verify_audit_chain(data)
                    if not ok:
                        tasks.append({
                            "task_id": data.get("task_id", tid_guess),
                            "created_at_iso": data.get("created_at_iso"),
                            "repo_id": data.get("repo_id"),
                            "task_prompt": data.get("task_prompt"),
                            "state": "CORRUPTED",
                            "risk_level": data.get("risk_classification", {}).get("level", "LOW") if isinstance(data.get("risk_classification"), dict) else "LOW",
                            "target_file": data.get("target_file"),
                            "version": data.get("version", 1),
                            "lifecycle_outcome": data.get("lifecycle_outcome"),
                            "engineering_result": data.get("engineering_result"),
                            "applied_to_workspace": bool(data.get("applied_to_workspace", False)),
                            "error": f"Audit chain verification failure: {msg}",
                            "_corrupted": True,
                            "corrupted": True,
                            "integrity_verified": False,
                            "integrity_error": msg,
                            "success": False,
                        })
                        continue

                    tasks.append({
                        "task_id": data.get("task_id", tid_guess),
                        "created_at_iso": data.get("created_at_iso"),
                        "repo_id": data.get("repo_id"),
                        "task_prompt": data.get("task_prompt"),
                        "state": data.get("state"),
                        "risk_level": data.get("risk_classification", {}).get("level", "LOW") if isinstance(data.get("risk_classification"), dict) else "LOW",
                        "target_file": data.get("target_file"),
                        "version": data.get("version", 1),
                        "lifecycle_outcome": data.get("lifecycle_outcome"),
                        "engineering_result": data.get("engineering_result"),
                        "applied_to_workspace": bool(data.get("applied_to_workspace", False)),
                        "integrity_verified": True,
                        "integrity_error": None,
                        "success": data.get("state") == TaskState.COMPLETED and data.get("applied_to_workspace") is True,
                    })
                except Exception as err:
                    tasks.append({
                        "task_id": tid_guess,
                        "state": "CORRUPTED",
                        "error": f"Failed to load task file: {str(err)}",
                        "_corrupted": True,
                        "corrupted": True,
                        "integrity_verified": False,
                        "integrity_error": str(err),
                        "success": False,
                    })

        tasks.sort(key=lambda x: x.get("created_at_iso") or "", reverse=True)
        return tasks[:limit]
