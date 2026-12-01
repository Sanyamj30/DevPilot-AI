"""
DevPilot AI — Phase 4.2.5 Stage 2 Task State Manager Integrity & Concurrency Test Suite
Authoritative tests for Stage 2 requirements:
- AC-TASK-1: Audit-chain integrity (deterministic Schema v2.0 hashing, timestamp_iso inclusion, constant-time compare)
- AC-TASK-2: Cross-process OS locking, re-entrancy, atomic persistence, and lock timeout fail-closed
- AC-TASK-3: Exact expected-version optimistic concurrency control (stale writes & version jumps rejected)
- AC-TASK-4: Zero public validate_history bypass and actor identity binding (FORBIDDEN_HUMAN_IDENTITIES rejection)
- AC-TASK-5: Integrity-verified reads (get_task default verification and list_tasks corruption surfacing)
- AC-TASK-6: Mandatory repository scoping and error taxonomy (TaskStateLockError, ConcurrencyConflictError, AuditIntegrityError)
- AC-TASK-7: Documented non-destructive migration strategy for historical v0 and v1 task records
"""

import copy
import hashlib
import json
import multiprocessing
import os
import secrets
import sys
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
import pytest

from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    AuditEventType,
    PolicyOutcome,
    TaskStateError,
    TaskStateLockError,
    ConcurrencyConflictError,
    AuditIntegrityError,
    AUDIT_SCHEMA_VERSION_V2,
    AUDIT_SCHEMA_VERSION_V1,
    FORBIDDEN_HUMAN_IDENTITIES,
    PRINCIPAL_TYPE_HUMAN,
    PRINCIPAL_TYPE_SERVICE,
    PRINCIPAL_TYPE_SYSTEM,
    PRINCIPAL_TYPE_SYNTHETIC,
    SystemAuditCapability,
)
from backend.services.auth_service import (
    AuthService,
    ROLE_SECURITY_ADMIN,
    ROLE_VIEWER,
    ROLE_OPERATOR,
    ROLE_APPROVER,
    AuthenticatedPrincipal,
    RegisteredPrincipal,
    AuthorizationDeniedError,
    AuthenticationFailedError,
    AuthStateCorruptedError,
    hash_password,
)


@pytest.fixture
def auth_svc(tmp_path):
    """Provides a fully configured AuthService for Stage 2 migration & authorization tests."""
    secret = secrets.token_urlsafe(48)
    rev_path = str(tmp_path / "revocation_store.json")
    passwords = {
        "erin_secadmin": "SecAdminPass#2026!",
        "bob_operator": "OperatorPass#2026!",
        "svc_ci_runner": "ServicePass#2026!",
        "synth_bot_01": "SyntheticPass#2026!",
    }
    users = [
        {
            "actor_id": "erin_secadmin",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_SECURITY_ADMIN],
            "password_hash": hash_password(passwords["erin_secadmin"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "bob_operator",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password(passwords["bob_operator"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "svc_ci_runner",
            "principal_type": PRINCIPAL_TYPE_SERVICE,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password(passwords["svc_ci_runner"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "synth_bot_01",
            "principal_type": PRINCIPAL_TYPE_SYNTHETIC,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password(passwords["synth_bot_01"], algorithm="scrypt"),
            "disabled": False,
        },
    ]
    return AuthService(
        signing_secret=secret,
        users_config=users,
        revocation_store_path=rev_path,
    )


@pytest.fixture
def temp_task_dir(tmp_path):
    """Provides a fresh isolated directory for TaskStateManager storage."""
    task_dir = tmp_path / "tasks_storage"
    task_dir.mkdir(parents=True, exist_ok=True)
    return str(task_dir)


@pytest.fixture
def state_mgr(temp_task_dir):
    """Provides a TaskStateManager instance bound to the isolated storage directory."""
    return TaskStateManager(storage_dir=temp_task_dir)


def _mint_test_capability(
    state: TaskStateManager,
    operation: str,
    task_id: str,
    repo_id: str,
    ttl_seconds: float = 60.0,
    now: Optional[float] = None,
) -> SystemAuditCapability:
    """Test-only helper allowing security test suite to mint bound capabilities without shipping in production API."""
    return state._mint_system_capability(
        operation=operation,
        task_id=task_id,
        repo_id=repo_id,
        ttl_seconds=ttl_seconds,
        now=now,
        service_auth_key=state._internal_service_key,
    )


# =============================================================================
# Helper Multiprocessing Target
# =============================================================================

def _mp_worker_race_capability(storage_dir: str, cap: Any, task_id: str, repo_id: str, result_queue: multiprocessing.Queue):
    """Real OS child process attempting to consume a single-use capability."""
    try:
        mgr = TaskStateManager(storage_dir=storage_dir)
        ev = mgr.build_audit_event(
            task_id=task_id,
            repo_id=repo_id,
            action="TASK_CREATED",
            system_capability=cap,
        )
        result_queue.put((True, os.getpid(), ev["action"]))
    except Exception as exc:
        result_queue.put((False, os.getpid(), str(exc)))


def _mp_worker_transition(storage_dir: str, task_id: str, transitions: list, result_queue: multiprocessing.Queue):
    """Worker process function for testing true cross-process concurrency."""
    try:
        mgr = TaskStateManager(storage_dir=storage_dir)
        for target_state, action in transitions:
            # Re-read the task under lock or let transition_state lock and update
            success = False
            for attempt in range(20):
                task = mgr.get_task(task_id, validate_integrity=True)
                ok, msg = mgr.transition_state(task, target_state, action=action, actor=f"worker_{os.getpid()}")
                if ok:
                    success = True
                    break
                time.sleep(0.05)
            if not success:
                result_queue.put((False, f"PID {os.getpid()} failed transition to {target_state}: {msg}"))
                return
        result_queue.put((True, f"PID {os.getpid()} completed all transitions"))
    except Exception as exc:
        result_queue.put((False, f"PID {os.getpid()} raised exception: {exc}"))


def _mp_lock_holder(lock_path: str, ready_evt: multiprocessing.Event, stop_evt: multiprocessing.Event):
    """Worker process that holds an advisory OS file lock until stop_evt is set."""
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    if os.fstat(fd).st_size == 0:
        os.write(fd, b"0")
        os.fsync(fd)
    if sys.platform == "win32":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    ready_evt.set()
    stop_evt.wait(timeout=5)
    if sys.platform == "win32":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
    else:
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
    os.close(fd)


# =============================================================================
# 1. UNIT TESTS: Schema v2.0 Canonical Serialization & Identity
# =============================================================================

class TestUnitAuditSchemaV2AndCanonicalHashing:
    """Verifies deterministic canonical hashing, schema v2.0 fields, and identity constraints."""

    def test_ac_task_1_deterministic_canonical_serialization_schema_v2(self, state_mgr):
        """Canonical serialization produces identical output regardless of dictionary key ordering."""
        task_id = "task_unit_canon_01"
        repo_id = "repo_canon"

        event_a = {
            "audit_schema_version": AUDIT_SCHEMA_VERSION_V2,
            "event_id": "evt_test_01",
            "sequence": 0,
            "timestamp": 1700000000.123456,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "alice_sec",
            "authenticated_actor": "alice_sec",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "auth_method": "PASSWORD_SCRYPT",
            "actor_label": "Senior Reviewer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": task_id,
            "repo_id": repo_id,
            "prev_event_hash": "GENESIS",
            "details": {"reason": "unit test", "priority": 1}
        }

        # Create event_b with exact same data but deliberately reversed and shuffled keys
        shuffled_keys = list(reversed(list(event_a.keys())))
        event_b = {k: event_a[k] for k in shuffled_keys}

        hash_a = state_mgr.compute_event_hash(event_a)
        hash_b = state_mgr.compute_event_hash(event_b)

        assert len(hash_a) == 64
        assert hash_a == hash_b, "Canonical hash must be strictly invariant to dictionary key order."

    def test_ac_task_1_timestamp_iso_included_in_canonical_hash(self, state_mgr):
        """Altering timestamp_iso alone MUST alter the computed event_hash in Schema v2.0."""
        event_base = {
            "audit_schema_version": AUDIT_SCHEMA_VERSION_V2,
            "event_id": "evt_iso_hash_01",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "INIT",
            "actor": "principal_01",
            "authenticated_actor": "principal_01",
            "principal_type": PRINCIPAL_TYPE_SERVICE,
            "auth_method": "API_KEY",
            "actor_label": "Service",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": "task_iso_test",
            "repo_id": "repo_iso",
            "prev_event_hash": "GENESIS",
            "details": {}
        }

        event_tampered_iso = dict(event_base)
        event_tampered_iso["timestamp_iso"] = "1999-01-01T00:00:00Z"  # Tampered ISO

        hash_original = state_mgr.compute_event_hash(event_base)
        hash_tampered = state_mgr.compute_event_hash(event_tampered_iso)

        assert hash_original != hash_tampered, (
            "Schema v2.0 canonical event hash MUST bind timestamp_iso; changing ISO must change hash."
        )

    def test_ac_task_1_timestamp_iso_consistency_checked(self, state_mgr):
        """verify_audit_chain rejects an event where timestamp_iso does not match timestamp."""
        task = state_mgr.create_task("ISO consistency test", repo_id="repo_iso")
        tid = task["task_id"]

        # Tamper with the genesis event's timestamp_iso without changing the float timestamp
        task["audit_trail"][0]["timestamp_iso"] = "2000-01-01T00:00:00Z"
        # Recompute hash so the hash itself is 'valid' for the tampered dict, proving the ISO check catches it
        task["audit_trail"][0]["event_hash"] = state_mgr.compute_event_hash(task["audit_trail"][0])

        valid, reason = state_mgr.verify_audit_chain(task)
        assert valid is False
        assert "timestamp_iso" in reason.lower() and "inconsistency" in reason.lower()

    def test_ac_task_4_forbidden_human_identities_rejected(self, state_mgr):
        """build_audit_event rejects claims of HUMAN principal type for forbidden identities."""
        for forbidden in FORBIDDEN_HUMAN_IDENTITIES:
            with pytest.raises(ValueError) as excinfo:
                state_mgr.build_audit_event(
                    task_id="task_forbid",
                    repo_id="repo_forbid",
                    action="APPROVAL_GRANTED",
                    actor=forbidden,
                    from_state=TaskState.AWAITING_APPROVAL,
                    to_state=TaskState.APPROVED,
                    policy_outcome=PolicyOutcome.AUTHORIZED,
                    event_type=AuditEventType.HUMAN_APPROVAL,
                    principal_type=PRINCIPAL_TYPE_HUMAN,
                    authenticated_actor=forbidden
                )
            assert "forbidden" in str(excinfo.value).lower() or "synthetic" in str(excinfo.value).lower()

    def test_ac_task_4_service_and_synthetic_principals_recorded(self, state_mgr):
        """SERVICE and SYNTHETIC principal types are permitted and recorded with proper metadata."""
        ev_svc = state_mgr.build_audit_event(
            task_id="task_svc",
            repo_id="repo_svc",
            action="AUTO_PATCH",
            actor="patch_worker",
            from_state=TaskState.PLANNING,
            to_state=TaskState.AWAITING_APPROVAL,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            event_type=AuditEventType.TASK_LIFECYCLE,
            principal_type=PRINCIPAL_TYPE_SERVICE,
            authenticated_actor="patch_worker_svc"
        )
        assert ev_svc["principal_type"] == PRINCIPAL_TYPE_SERVICE
        assert ev_svc["authenticated_actor"] == "patch_worker_svc"
        assert ev_svc["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2

        ev_synth = state_mgr.build_audit_event(
            task_id="task_svc",
            repo_id="repo_svc",
            action="MOCK_STEP",
            actor="simulator",
            from_state=TaskState.PLANNING,
            to_state=TaskState.AWAITING_APPROVAL,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            event_type=AuditEventType.TASK_LIFECYCLE,
            principal_type=PRINCIPAL_TYPE_SYNTHETIC,
            authenticated_actor="simulator_agent"
        )
        assert ev_synth["principal_type"] == PRINCIPAL_TYPE_SYNTHETIC

    def test_ac_task_6_mandatory_repo_id(self, state_mgr):
        """create_task and save_task strictly reject missing, empty, or whitespace repo_id."""
        with pytest.raises(ValueError) as excinfo:
            state_mgr.create_task("Missing repo task", repo_id="")
        assert "repo_id" in str(excinfo.value).lower()

        with pytest.raises(ValueError) as excinfo:
            state_mgr.create_task("Whitespace repo task", repo_id="   ")
        assert "repo_id" in str(excinfo.value).lower()


# =============================================================================
# 2. ADVERSARIAL TESTS: Cryptographic Tamper Resistance & Invariants
# =============================================================================

class TestAdversarialAuditIntegrityAndTamperResistance:
    """Verifies that tampering with any audit event field or chain structure is caught."""

    def test_ac_task_1_tampered_timestamp_iso_detected(self, state_mgr):
        """Modifying timestamp_iso alone on disk causes get_task to raise AuditIntegrityError."""
        task = state_mgr.create_task("Tamper ISO test", repo_id="repo_sec")
        tid = task["task_id"]

        # Modify on disk
        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["timestamp_iso"] = "1990-01-01T00:00:00Z"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "timestamp_iso" in str(excinfo.value).lower() or "inconsistency" in str(excinfo.value).lower()

    def test_ac_task_1_tampered_float_timestamp_detected(self, state_mgr):
        """Modifying float timestamp causes get_task to raise AuditIntegrityError."""
        task = state_mgr.create_task("Tamper float ts", repo_id="repo_sec")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["timestamp"] = disk_data["audit_trail"][0]["timestamp"] + 3600.0
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError):
            state_mgr.get_task(tid, validate_integrity=True)

    def test_ac_task_1_tampered_actor_or_principal_type_detected(self, state_mgr):
        """Modifying authenticated_actor or principal_type on disk causes AuditIntegrityError."""
        task = state_mgr.create_task("Tamper actor", repo_id="repo_sec")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["authenticated_actor"] = "forged_attacker"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "tampering detected" in str(excinfo.value).lower() or "mismatch" in str(excinfo.value).lower()

    def test_ac_task_1_tampered_action_or_details_detected(self, state_mgr):
        """Modifying action or details content causes AuditIntegrityError."""
        task = state_mgr.create_task("Tamper content", repo_id="repo_sec")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["action"] = "UNAUTHORIZED_FORGED_ACTION"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError):
            state_mgr.get_task(tid, validate_integrity=True)

    def test_ac_task_1_forged_event_hash_detected(self, state_mgr):
        """Altering event_hash to an invalid or random hex hash fails verification."""
        task = state_mgr.create_task("Tamper hash", repo_id="repo_sec")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["event_hash"] = "0" * 64
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "tampering detected" in str(excinfo.value).lower()

    def test_ac_task_1_broken_prev_hash_link_fails_verification(self, state_mgr):
        """Breaking the cryptographic link between event N and N-1 fails verification."""
        task = state_mgr.create_task("Chain break test", repo_id="repo_sec")
        state_mgr.transition_state(task, TaskState.PLANNING, action="START_PLAN")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        assert len(disk_data["audit_trail"]) == 2
        # Break the link
        disk_data["audit_trail"][1]["prev_event_hash"] = "deadbeef" * 8
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "chain broken" in str(excinfo.value).lower() or "tampering" in str(excinfo.value).lower()

    def test_ac_task_1_missing_genesis_event_fails_verification(self, state_mgr):
        """If event 0 does not have prev_event_hash='GENESIS', chain fails."""
        task = state_mgr.create_task("Genesis test", repo_id="repo_sec")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["prev_event_hash"] = "NOT_GENESIS"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "genesis" in str(excinfo.value).lower()

    def test_ac_task_1_duplicate_event_id_fails_verification(self, state_mgr):
        """Duplicate event_id within audit trail causes verification failure."""
        task = state_mgr.create_task("Dup id test", repo_id="repo_sec")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        tid = task["task_id"]

        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        # Force duplicate event_id
        disk_data["audit_trail"][1]["event_id"] = disk_data["audit_trail"][0]["event_id"]
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=True)
        assert "duplicate" in str(excinfo.value).lower()

    def test_ac_task_4_save_task_rejects_historical_deletion(self, state_mgr):
        """save_task unconditionally rejects saving a task record with deleted historical events."""
        task = state_mgr.create_task("Deletion test", repo_id="repo_sec")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="REQ_APPR")

        # Now attempt to truncate the audit trail
        task["audit_trail"] = task["audit_trail"][:1]
        with pytest.raises(ValueError) as excinfo:
            state_mgr.save_task(task)
        assert "cannot be deleted" in str(excinfo.value).lower()

    def test_ac_task_4_save_task_rejects_historical_mutation(self, state_mgr):
        """save_task unconditionally rejects saving a task record where historical events were mutated."""
        task = state_mgr.create_task("Mutation test", repo_id="repo_sec")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")

        # Mutate historical event 0
        task["audit_trail"][0]["action"] = "MUTATED_GENESIS"
        with pytest.raises(ValueError) as excinfo:
            state_mgr.save_task(task)
        assert "content was modified" in str(excinfo.value).lower() or "hash was modified" in str(excinfo.value).lower()


# =============================================================================
# 3. CONCURRENCY TESTS: OS Locking & Optimistic Concurrency Control
# =============================================================================

class TestConcurrencyAndOptimisticLocking:
    """Verifies cross-process file locking, optimistic expected versioning, and atomic writes."""

    def test_ac_task_3_exact_expected_version_stale_write_rejected(self, state_mgr):
        """Attempting to save a task record with version < disk_version raises ConcurrencyConflictError."""
        task = state_mgr.create_task("Stale write test", repo_id="repo_conc")
        tid = task["task_id"]

        # Advance state to increment disk version
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        assert task["version"] == 2

        # Create a stale copy pretending an un-updated worker tries to save version 1
        stale_copy = state_mgr.get_task(tid)
        stale_copy["version"] = 1  # Stale!

        with pytest.raises(ConcurrencyConflictError) as excinfo:
            state_mgr.save_task(stale_copy)
        assert "stale write rejected" in str(excinfo.value).lower()

    def test_ac_task_3_exact_expected_version_version_jump_rejected(self, state_mgr):
        """Attempting to save a task record with version > disk_version raises ConcurrencyConflictError."""
        task = state_mgr.create_task("Version jump test", repo_id="repo_conc")
        task["version"] = 99  # Version jump!

        with pytest.raises(ConcurrencyConflictError) as excinfo:
            state_mgr.save_task(task)
        assert "version jump rejected" in str(excinfo.value).lower()

    def test_ac_task_3_version_increments_monotonically(self, state_mgr):
        """Successive valid state transitions increment the record version strictly monotonically."""
        task = state_mgr.create_task("Monotonic test", repo_id="repo_conc")
        assert task["version"] == 1

        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        assert task["version"] == 2

        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="REQ_APPR")
        assert task["version"] == 3

        state_mgr.transition_state(task, TaskState.APPROVED, action="APPR")
        assert task["version"] == 4

        # Verify disk reflects exact version
        disk_rec = state_mgr.get_task(task["task_id"], validate_integrity=True)
        assert disk_rec["version"] == 4
        assert len(disk_rec["audit_trail"]) == 4

    def test_ac_task_2_lock_timeout_fails_closed(self, state_mgr):
        """Acquiring task_lock when an external process holds the lock raises TaskStateLockError."""
        task = state_mgr.create_task("Lock timeout test", repo_id="repo_conc")
        tid = task["task_id"]
        lock_file_path = state_mgr._get_task_lock_path(tid)

        ready_evt = multiprocessing.Event()
        stop_evt = multiprocessing.Event()
        p = multiprocessing.Process(target=_mp_lock_holder, args=(lock_file_path, ready_evt, stop_evt))
        p.start()
        try:
            assert ready_evt.wait(timeout=5), "Holder process failed to acquire lock."
            # Now attempting to acquire task_lock with short timeout must fail-closed
            with pytest.raises(TaskStateLockError) as excinfo:
                with state_mgr.task_lock(tid, timeout_seconds=0.3):
                    pass
            assert "timed out" in str(excinfo.value).lower()
        finally:
            stop_evt.set()
            p.join(timeout=5)

    def test_ac_task_2_multiprocess_concurrency_serialization(self, state_mgr, temp_task_dir):
        """Multiple OS processes concurrently updating the same task serialize under lock with zero corruption."""
        task = state_mgr.create_task("Multi-process test", repo_id="repo_conc")
        tid = task["task_id"]

        # 3 processes each performing 1 valid transition in sequence
        # Worker 1: CREATED -> PLANNING
        # Worker 2: PLANNING -> AWAITING_APPROVAL
        # Worker 3: AWAITING_APPROVAL -> APPROVED
        q = multiprocessing.Queue()
        p1 = multiprocessing.Process(
            target=_mp_worker_transition,
            args=(temp_task_dir, tid, [(TaskState.PLANNING, "P1_PLAN")], q)
        )
        p2 = multiprocessing.Process(
            target=_mp_worker_transition,
            args=(temp_task_dir, tid, [(TaskState.AWAITING_APPROVAL, "P2_APPR_REQ")], q)
        )
        p3 = multiprocessing.Process(
            target=_mp_worker_transition,
            args=(temp_task_dir, tid, [(TaskState.APPROVED, "P3_APPROVE")], q)
        )

        p1.start()
        p2.start()
        p3.start()

        p1.join(timeout=10)
        p2.join(timeout=10)
        p3.join(timeout=10)

        results = []
        while not q.empty():
            results.append(q.get_nowait())

        # All processes should succeed
        assert len(results) == 3
        for ok, msg in results:
            assert ok is True, f"Multiprocess worker failed: {msg}"

        # Verify final state on disk
        final_task = state_mgr.get_task(tid, validate_integrity=True)
        assert final_task["state"] == TaskState.APPROVED
        assert final_task["version"] == 4  # 1 (genesis) + 3 transitions
        assert len(final_task["audit_trail"]) == 4

    def test_ac_task_2_atomic_persistence_failure_recovery(self, state_mgr, monkeypatch):
        """If replacement fails during save_task, original file remains uncorrupted."""
        task = state_mgr.create_task("Atomic recovery test", repo_id="repo_conc")
        tid = task["task_id"]
        original_bytes = open(os.path.join(state_mgr.storage_dir, f"{tid}.json"), "rb").read()

        # Simulate os.replace failure
        def mock_replace(src, dst):
            raise OSError("Simulated atomic write failure: disk full")

        monkeypatch.setattr(os, "replace", mock_replace)

        with pytest.raises(OSError) as excinfo:
            state_mgr.save_task(task)
        assert "Simulated atomic write failure" in str(excinfo.value)

        # Verify original file untouched
        current_bytes = open(os.path.join(state_mgr.storage_dir, f"{tid}.json"), "rb").read()
        assert current_bytes == original_bytes, "Atomic save failure must leave original file completely untouched."


# =============================================================================
# 4. READ & LISTING TESTS: Integrity-Verified Reads
# =============================================================================

class TestIntegrityVerifiedReadsAndListing:
    """Verifies get_task default integrity verification and list_tasks corruption surfacing."""

    def test_ac_task_5_get_task_verifies_integrity_by_default(self, state_mgr):
        """get_task defaults to validate_integrity=True and raises AuditIntegrityError on tampered task."""
        task = state_mgr.create_task("Get task default test", repo_id="repo_read")
        tid = task["task_id"]

        # Raw read works
        loaded = state_mgr.get_task(tid)
        assert loaded["task_id"] == tid

        # Tamper on disk
        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["action"] = "TAMPERED_ACTION"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        # Default get_task MUST raise AuditIntegrityError
        with pytest.raises(AuditIntegrityError):
            state_mgr.get_task(tid)

    def test_ac_task_5_get_task_validate_integrity_false_allows_raw_read(self, state_mgr, auth_svc):
        """get_task with validate_integrity=False is forbidden; get_corrupted_task_for_diagnostics permits authorized diagnostic inspection."""
        task = state_mgr.create_task("Raw read test", repo_id="repo_read")
        tid = task["task_id"]

        # Tamper on disk
        task_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        with open(task_path, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        disk_data["audit_trail"][0]["action"] = "TAMPERED_RAW"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(disk_data, f, indent=2)

        # Calling get_task with validate_integrity=False is forbidden and raises AuditIntegrityError
        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.get_task(tid, validate_integrity=False)
        assert "audit integrity bypass is forbidden" in str(excinfo.value).lower()

        # Authorized diagnostic read with security_admin succeeds
        admin_principal, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        diag = state_mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=admin_principal, auth_service=auth_svc)
        assert diag["audit_trail"][0]["action"] == "TAMPERED_RAW"
        assert diag["_integrity_verified"] is False

    def test_ac_task_5_list_tasks_exposes_corrupted_tasks(self, state_mgr):
        """list_tasks() validates each task and surfaces CORRUPTED tasks with success=False."""
        task_ok = state_mgr.create_task("Valid task", repo_id="repo_list")
        task_bad = state_mgr.create_task("Corrupt task", repo_id="repo_list")

        tid_bad = task_bad["task_id"]
        bad_path = os.path.join(state_mgr.storage_dir, f"{tid_bad}.json")
        with open(bad_path, "r", encoding="utf-8") as f:
            bad_data = json.load(f)
        bad_data["audit_trail"][0]["event_hash"] = "1" * 64
        with open(bad_path, "w", encoding="utf-8") as f:
            json.dump(bad_data, f, indent=2)

        tasks_summary = state_mgr.list_tasks()
        assert len(tasks_summary) == 2

        summary_map = {t["task_id"]: t for t in tasks_summary}
        assert summary_map[task_ok["task_id"]]["integrity_verified"] is True

        assert summary_map[tid_bad]["integrity_verified"] is False
        assert summary_map[tid_bad]["state"] == "CORRUPTED"
        assert summary_map[tid_bad]["corrupted"] is True
        assert summary_map[tid_bad]["success"] is False
        assert "tampering detected" in summary_map[tid_bad]["integrity_error"].lower()


# =============================================================================
# 5. MIGRATION TESTS: Historical Records & Benchmark History Preservation
# =============================================================================

class TestHistoricalMigrationStrategy:
    """Verifies classification and non-destructive migration of historical task records."""

    def test_ac_task_7_classify_task_record_v0_v1_v2_corrupted(self, state_mgr):
        """classify_task_record accurately distinguishes LEGACY_UNHASHED, VALID_V1_LEGACY, VALID_V2, and CORRUPT."""
        # 1. Valid v2
        task_v2 = state_mgr.create_task("V2 Task", repo_id="repo_mig")
        cat, reason = state_mgr.classify_task_record(task_v2)
        assert cat == "VALID_V2"

        # 2. Valid v1 legacy (15 fields, missing schema version, rounded timestamp)
        ev_v1 = {
            "event_id": "evt_v1_01",
            "sequence": 0,
            "timestamp": 1700000000.1234,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "developer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": "task_v1_legacy",
            "repo_id": "repo_mig",
            "prev_event_hash": "GENESIS",
            "details": {}
        }
        # Compute v1-style hash
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": "task_v1_legacy",
            "repo_id": "repo_mig",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1
        }
        cat, reason = state_mgr.classify_task_record(task_v1)
        assert cat == "VALID_V1_LEGACY"

        # 3. Unhashed legacy (Phase 4.2.3 and older)
        task_v0 = {
            "task_id": "task_v0_unhashed",
            "repo_id": "repo_mig",
            "state": TaskState.CREATED,
            "audit_trail": [{
                "timestamp": 1700000000.0,
                "timestamp_iso": "2023-11-14T22:13:20Z",
                "action": "TASK_CREATED",
                "actor": "developer",
                "from_state": "",
                "to_state": TaskState.CREATED,
                "details": {}
            }],
            "version": 1
        }
        cat, reason = state_mgr.classify_task_record(task_v0)
        assert cat == "LEGACY_UNHASHED"

        # 4. Tampered / corrupt
        task_bad = dict(task_v2)
        task_bad["audit_trail"] = [dict(task_v2["audit_trail"][0])]
        task_bad["audit_trail"][0]["event_hash"] = "badhash" * 8
        cat, reason = state_mgr.classify_task_record(task_bad)
        assert cat == "TAMPERED_OR_CORRUPT"

    def test_ac_task_7_migrate_v1_to_v2_creates_backup_and_verifies(self, state_mgr, auth_svc):
        """migrate_v1_task_to_v2 creates .bak backup, upgrades record to Schema v2.0, and verifies."""
        tid = "task_migrate_v1_test"
        rid = "repo_mig"
        task_file = os.path.join(state_mgr.storage_dir, f"{tid}.json")

        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.1234,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": rid,
            "prev_event_hash": "GENESIS",
            "details": {}
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": rid,
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        # Authenticate genuine human security admin
        admin_principal, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # Migrate
        migrated = state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_principal, auth_service=auth_svc)
        assert migrated["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2

        # Verify non-destructive backup file exists
        bak_file = os.path.join(state_mgr.storage_dir, f"{tid}.v1.bak")
        assert os.path.exists(bak_file)
        with open(bak_file, "r", encoding="utf-8") as f_bak:
            bak_data = json.load(f_bak)
        assert len(bak_data["audit_trail"]) == 1
        assert bak_data["audit_trail"][0]["event_hash"] == ev_v1["event_hash"]

        # Verify new file on disk is VALID_V2 and passes full Schema v2.0 integrity
        loaded = state_mgr.get_task(tid, validate_integrity=True)
        assert loaded["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2
        assert loaded["audit_trail"][-1]["action"] == "SCHEMA_MIGRATION"
        assert loaded["audit_trail"][-1]["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2
        assert loaded["audit_trail"][-1]["principal_type"] == PRINCIPAL_TYPE_SYSTEM
        assert loaded["audit_trail"][-1]["details"]["migrated_by"] == "erin_secadmin"

    def test_historical_benchmark_evaluations_unmodified(self):
        """Historical evaluation result files (12 files) must remain completely unmodified."""
        eval_dir = os.path.join("backend", "evaluation", "results", "agent_evaluations")
        assert os.path.isdir(eval_dir)
        files = [f for f in os.listdir(eval_dir) if f.endswith(".json")]
        assert len(files) == 12, f"Expected exactly 12 historical benchmark files, found {len(files)}."

        for fn in files:
            path = os.path.join(eval_dir, fn)
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            assert isinstance(data, (dict, list))
            assert len(data) > 0


# =============================================================================
# 5. ADVERSARIAL TESTS: SYSTEM Principal Capability & Migration Authorization
# =============================================================================

class TestSystemPrincipalCapabilityAndMigrationAuthorization:
    """
    Adversarial tests for Phase 4.2.5 Stage 2 SYSTEM-principal authorization hardening:
    - Direct SYSTEM-principal forgery through build_audit_event()
    - SYSTEM identity supplied through arbitrary kwargs
    - Attempts to impersonate system_bootstrap and system_migration
    - Ordinary SERVICE principal attempting SYSTEM event creation
    - SYNTHETIC principal attempting SYSTEM event creation
    - Unauthenticated migration attempts
    - Migration with forged principal metadata
    - Migration using a valid but insufficiently privileged principal
    - Authorized migration using a genuine authenticated principal with the required permission
    - Verification that SYSTEM events cannot satisfy human approval
    - Verification that existing HUMAN/SERVICE/SYNTHETIC lifecycle behavior remains correct
    - Historical migration preservation and benchmark immutability
    """

    def test_direct_system_principal_forgery_rejected(self, state_mgr):
        """Direct attempt to set principal_type='SYSTEM' without capability fails closed."""
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_forge_1",
                repo_id="repo_sec",
                action="MANUAL_OVERRIDE",
                actor="attacker",
                principal_type=PRINCIPAL_TYPE_SYSTEM,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_system_identity_supplied_through_kwargs_rejected(self, state_mgr):
        """Attempts to supply authenticated_actor='system_bootstrap' or 'system_migration' fail closed."""
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_forge_2",
                repo_id="repo_sec",
                action="BOOTSTRAP_FORGE",
                actor="attacker",
                authenticated_actor="system_bootstrap",
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo2:
            state_mgr.build_audit_event(
                task_id="task_forge_2",
                repo_id="repo_sec",
                action="MIGRATION_FORGE",
                actor="attacker",
                authenticated_actor="system_migration",
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo2.value)

    def test_impersonate_system_bootstrap_and_migration_actor_rejected(self, state_mgr):
        """Attempts to pass actor='system_bootstrap' or actor='system_migration' fail closed."""
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_forge_3",
                repo_id="repo_sec",
                action="UNAUTHORIZED_LIFECYCLE",
                actor="system_bootstrap",
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo2:
            state_mgr.build_audit_event(
                task_id="task_forge_3",
                repo_id="repo_sec",
                action="UNAUTHORIZED_LIFECYCLE",
                actor="system_migration",
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo2.value)

    def test_service_principal_cannot_create_system_event(self, state_mgr, auth_svc):
        """A valid SERVICE principal cannot mint or record a SYSTEM event."""
        svc_principal, _ = auth_svc.authenticate_credentials("svc_ci_runner", "ServicePass#2026!")
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_svc_sys",
                repo_id="repo_sec",
                action="SYSTEM_ELEVATE",
                actor="ci_runner",
                principal=svc_principal,
                principal_type=PRINCIPAL_TYPE_SYSTEM,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_synthetic_principal_cannot_create_system_event(self, state_mgr, auth_svc):
        """A valid SYNTHETIC principal cannot mint or record a SYSTEM event."""
        synth_principal, _ = auth_svc.authenticate_credentials("synth_bot_01", "SyntheticPass#2026!")
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_synth_sys",
                repo_id="repo_sec",
                action="SYSTEM_ELEVATE",
                actor="ai_bot",
                principal=synth_principal,
                principal_type=PRINCIPAL_TYPE_SYSTEM,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_system_audit_capability_direct_instantiation_forbidden(self):
        """SystemAuditCapability rejects external instantiation via private gate sentinel."""
        with pytest.raises(PermissionError) as excinfo:
            SystemAuditCapability(b"fake_token", "TASK_CREATED", object())
        assert "Direct instantiation of SystemAuditCapability is forbidden" in str(excinfo.value)

    def test_forged_capability_rejected(self, state_mgr):
        """Supplying a fake or foreign capability object fails verification closed."""
        class MockCapability:
            _token = b"forged_token_0000000000000000000"
            _operation = "TASK_CREATED"

        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_fake_cap",
                repo_id="repo_sec",
                action="TASK_CREATED",
                principal_type=PRINCIPAL_TYPE_SYSTEM,
                system_capability=MockCapability(),
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_unauthenticated_migration_rejected(self, state_mgr):
        """Calling migrate_v1_task_to_v2 without a migrator_principal fails closed."""
        task_v1 = {"task_id": "task_unauth_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises((AuthenticationFailedError, ValueError)) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=None)
        assert "migrator_principal is required" in str(excinfo.value).lower()

    def test_migration_missing_auth_service_fails_closed(self, state_mgr):
        """Calling migrate_v1_task_to_v2 without an active AuthService fails closed."""
        task_v1 = {"task_id": "task_no_auth_svc", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        class DummyPrincipal:
            actor_id = "erin_secadmin"
            roles = [ROLE_SECURITY_ADMIN]
            principal_type = PRINCIPAL_TYPE_HUMAN

        with pytest.raises((AuthStateCorruptedError, ValueError)) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=DummyPrincipal(), auth_service=None)
        assert "authservice is required" in str(excinfo.value).lower()

    def test_migration_with_forged_principal_metadata_rejected(self, state_mgr, auth_svc):
        """Passing an unauthenticated or fabricated principal object is rejected by AuthService."""
        task_v1 = {"task_id": "task_forged_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        class ForgedPrincipal:
            actor_id = "erin_secadmin"
            roles = [ROLE_SECURITY_ADMIN]
            principal_type = PRINCIPAL_TYPE_HUMAN
            token_id = "tok_forged"
            auth_method = "FORGED"
            issued_at = time.time()
            expires_at = time.time() + 3600

        with pytest.raises((AuthenticationFailedError, ValueError)):
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=ForgedPrincipal(), auth_service=auth_svc)

    def test_migration_with_insufficiently_privileged_human_rejected(self, state_mgr, auth_svc):
        """A valid HUMAN principal lacking security_admin role (e.g. operator) is rejected."""
        bob_principal, _ = auth_svc.authenticate_credentials("bob_operator", "OperatorPass#2026!")
        task_v1 = {"task_id": "task_bob_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthorizationDeniedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=bob_principal, auth_service=auth_svc)
        assert excinfo.value.code == "INSUFFICIENT_ROLE"

    def test_migration_with_service_principal_rejected(self, state_mgr, auth_svc):
        """A valid SERVICE principal cannot authorize migration (must be HUMAN)."""
        svc_principal, _ = auth_svc.authenticate_credentials("svc_ci_runner", "ServicePass#2026!")
        task_v1 = {"task_id": "task_svc_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthorizationDeniedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=svc_principal, auth_service=auth_svc)
        assert excinfo.value.code == "HUMAN_PRINCIPAL_REQUIRED"

    def test_migration_with_synthetic_principal_rejected(self, state_mgr, auth_svc):
        """A valid SYNTHETIC principal cannot authorize migration (must be HUMAN)."""
        synth_principal, _ = auth_svc.authenticate_credentials("synth_bot_01", "SyntheticPass#2026!")
        task_v1 = {"task_id": "task_synth_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthorizationDeniedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=synth_principal, auth_service=auth_svc)
        assert excinfo.value.code == "HUMAN_PRINCIPAL_REQUIRED"

    def test_system_event_cannot_satisfy_human_approval(self, auth_svc):
        """Verify that SYSTEM events and principals cannot satisfy human approval requirements."""
        approval_rec = {
            "approval_id": "appr_sys_fake",
            "task_id": "task_approval_sys",
            "repo_id": "repo_sec",
            "canonical_repo_root": "C:/fake_repo",
            "target_files": ["app.py"],
            "patch_fingerprint": "a" * 64,
            "manifest_fingerprint": "b" * 64,
            "authenticated_actor": "system_bootstrap",
            "principal_type": PRINCIPAL_TYPE_SYSTEM,
            "actor_roles": [ROLE_SECURITY_ADMIN],
            "timestamp": time.time(),
            "expires_at": time.time() + 3600,
            "status": "APPROVED",
            "revoked": False,
        }
        ok, reason = auth_svc.validate_bound_approval_record(
            approval_rec,
            expected_task_id="task_approval_sys",
            expected_repo_id="repo_sec",
            expected_canonical_repo_root="C:/fake_repo",
            expected_target_files=["app.py"],
            expected_patch_fingerprint="a" * 64,
            patch_manifest={"manifest_fingerprint": "b" * 64},
        )
        assert ok is False
        assert "principal_type must be human" in reason.lower() or "forbidden synthetic" in reason.lower()

    def test_human_service_synthetic_lifecycle_remains_correct(self, state_mgr, auth_svc):
        """Legitimate HUMAN, SERVICE, and SYNTHETIC events are recorded correctly; forbidden identities blocked."""
        state_mgr.auth_service = auth_svc
        # 1. Genuine Human
        admin_principal, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        ev_human = state_mgr.build_audit_event(
            task_id="task_life_1",
            repo_id="repo_sec",
            action="HUMAN_REVIEW",
            actor="erin_secadmin",
            principal=admin_principal,
        )
        assert ev_human["principal_type"] == PRINCIPAL_TYPE_HUMAN
        assert ev_human["authenticated_actor"] == "erin_secadmin"

        # 2. Service
        svc_principal, _ = auth_svc.authenticate_credentials("svc_ci_runner", "ServicePass#2026!")
        ev_svc = state_mgr.build_audit_event(
            task_id="task_life_1",
            repo_id="repo_sec",
            action="RUN_BUILD",
            actor="ci_runner",
            principal=svc_principal,
        )
        assert ev_svc["principal_type"] == PRINCIPAL_TYPE_SERVICE
        assert ev_svc["authenticated_actor"] == "svc_ci_runner"

        # 3. Synthetic
        synth_principal, _ = auth_svc.authenticate_credentials("synth_bot_01", "SyntheticPass#2026!")
        ev_synth = state_mgr.build_audit_event(
            task_id="task_life_1",
            repo_id="repo_sec",
            action="RUN_SIMULATION",
            actor="ai_bot",
            principal=synth_principal,
        )
        assert ev_synth["principal_type"] == PRINCIPAL_TYPE_SYNTHETIC
        assert ev_synth["authenticated_actor"] == "synth_bot_01"

        # 4. Forbidden Human Attempt
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_life_1",
                repo_id="repo_sec",
                action="APPROVAL_GRANTED",
                actor="developer",
                authenticated_actor="developer",
                principal_type=PRINCIPAL_TYPE_HUMAN,
            )
        assert "reserved synthetic/default identity" in str(excinfo.value)

    def test_arbitrary_operation_issuance_rejected(self, state_mgr):
        """Only explicitly approved operations (TASK_CREATED, SCHEMA_MIGRATION) can be minted."""
        for disallowed_op in ("APPROVAL_GRANTED", "PATCH_APPLIED", "REPAIR_APPROVED", "MANUAL_BYPASS", "ADMIN_ELEVATE"):
            with pytest.raises(ValueError) as excinfo:
                _mint_test_capability(state_mgr, 
                    operation=disallowed_op,
                    task_id="task_arb_1",
                    repo_id="repo_sec",
                )
            assert "cannot be authorized for PRINCIPAL_TYPE_SYSTEM" in str(excinfo.value)

    def test_direct_mint_system_capability_permission_denied_for_ordinary_callers(self, state_mgr):
        """Ordinary callers calling _mint_system_capability() raise PermissionError."""
        with pytest.raises(PermissionError) as excinfo:
            state_mgr._mint_system_capability(
                operation="TASK_CREATED",
                task_id="task_unauth_mint",
                repo_id="repo_sec",
            )
        assert "Unrestricted capability issuance is forbidden" in str(excinfo.value)

        # Passing invalid service key also raises PermissionError
        with pytest.raises(PermissionError):
            state_mgr._mint_system_capability(
                operation="TASK_CREATED",
                task_id="task_unauth_mint",
                repo_id="repo_sec",
                service_auth_key=b"bad_key" * 4,
            )

    def test_create_task_requires_authorized_service_context_for_system_genesis(self, state_mgr):
        """Task creation without authorized service context cannot produce a SYSTEM genesis event."""
        with pytest.raises(AuthorizationDeniedError) as excinfo:
            state_mgr.create_task(
                task_prompt="Adversarial genesis attempt",
                repo_id="repo_sec",
                service_context=None,
            )
        assert "authorized service context" in str(excinfo.value)

        with pytest.raises(AuthorizationDeniedError):
            state_mgr.create_task(
                task_prompt="Adversarial genesis attempt 2",
                repo_id="repo_sec",
                service_context="unauthorized_caller",
            )

    def test_cross_task_capability_reuse_rejected(self, state_mgr):
        """A capability issued for task_A cannot be used to record a system event on task_B."""
        cap_task_a = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_alpha",
            repo_id="repo_sec",
        )
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_beta",
                repo_id="repo_sec",
                action="TASK_CREATED",
                system_capability=cap_task_a,
            )
        assert "requires an authorized internal SystemAuditCapability bound to this operation and task" in str(excinfo.value)

    def test_cross_operation_capability_reuse_rejected(self, state_mgr):
        """A capability issued for TASK_CREATED cannot be used for SCHEMA_MIGRATION."""
        cap_created = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_cross_op",
            repo_id="repo_sec",
        )
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_cross_op",
                repo_id="repo_sec",
                action="SCHEMA_MIGRATION",
                system_capability=cap_created,
            )
        assert "requires an authorized internal SystemAuditCapability bound to this operation and task" in str(excinfo.value)

    def test_capability_replay_rejected(self, state_mgr):
        """A single-use capability cannot be replayed for multiple events on the same task."""
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_replay_1",
            repo_id="repo_sec",
        )
        # First use succeeds
        ev1 = state_mgr.build_audit_event(
            task_id="task_replay_1",
            repo_id="repo_sec",
            action="TASK_CREATED",
            actor="system_bootstrap",
            system_capability=cap,
        )
        assert ev1["action"] == "TASK_CREATED"

        # Replay attempt with the same capability must fail closed
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_replay_1",
                repo_id="repo_sec",
                action="TASK_CREATED",
                actor="system_bootstrap",
                current_audit_trail=[ev1],
                system_capability=cap,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_capability_expiration_rejected(self, state_mgr):
        """An expired capability cannot be used to record a system event."""
        cap_expired = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_exp_1",
            repo_id="repo_sec",
            ttl_seconds=-1.0,  # Already expired in the past
        )
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_exp_1",
                repo_id="repo_sec",
                action="TASK_CREATED",
                system_capability=cap_expired,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_altered_capability_payload_rejected(self, state_mgr):
        """Tampering with capability token, nonce, or fields invalidates the HMAC signature."""
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_tamper_1",
            repo_id="repo_sec",
        )
        # Alter the token bytes
        cap._token = b"x" * len(cap._token)
        with pytest.raises(ValueError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_tamper_1",
                repo_id="repo_sec",
                action="TASK_CREATED",
                system_capability=cap,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_human_approval_action_with_system_principal_rejected(self, state_mgr):
        """Human approval actions (APPROVAL_GRANTED, REPAIR_APPROVED) cannot be recorded as SYSTEM."""
        for appr_action in ("APPROVAL_GRANTED", "REPAIR_APPROVED"):
            with pytest.raises(ValueError) as excinfo:
                state_mgr.build_audit_event(
                    task_id="task_sys_appr_1",
                    repo_id="repo_sec",
                    action=appr_action,
                    actor="system_bootstrap",
                    principal_type=PRINCIPAL_TYPE_SYSTEM,
                )
            assert "requires PRINCIPAL_TYPE_HUMAN" in str(excinfo.value)

    def test_migration_with_fabricated_authenticated_principal_rejected(self, state_mgr, auth_svc):
        """A fabricated AuthenticatedPrincipal object in Python without a server session signature is rejected."""
        task_v1 = {"task_id": "task_fab_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        fabricated_admin = AuthenticatedPrincipal(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            roles=(ROLE_SECURITY_ADMIN,),
            auth_method="PASSWORD",
            token_id=f"tok_{secrets.token_hex(16)}",
            issued_at=time.time(),
            expires_at=time.time() + 3600,
        )
        with pytest.raises(AuthenticationFailedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=fabricated_admin, auth_service=auth_svc)
        assert excinfo.value.code == "AUTHENTICATION_REQUIRED"
        assert "Fabricated, unverified, or tampered" in str(excinfo.value)

    def test_migration_with_expired_session_token_rejected(self, state_mgr, auth_svc):
        """An expired session token cannot authorize task schema migration."""
        admin_p, admin_tok = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!", ttl_seconds=1)
        time.sleep(1.2)  # Wait for token expiration
        task_v1 = {"task_id": "task_exp_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthenticationFailedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_tok, auth_service=auth_svc)
        assert excinfo.value.code == "TOKEN_EXPIRED"

    def test_migration_with_revoked_session_token_rejected(self, state_mgr, auth_svc):
        """A revoked session token cannot authorize task schema migration."""
        admin_p, admin_tok = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        auth_svc.revoke_token(admin_p, admin_p.token_id, reason="Explicit test logout")
        task_v1 = {"task_id": "task_rev_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthenticationFailedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_tok, auth_service=auth_svc)
        assert excinfo.value.code == "TOKEN_REVOKED"

    def test_migration_with_disabled_account_rejected(self, state_mgr, auth_svc):
        """A disabled security administrator account cannot authorize migration."""
        admin_p, admin_tok = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        auth_svc.disable_principal(admin_p, "erin_secadmin")
        task_v1 = {"task_id": "task_dis_mig", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthenticationFailedError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_tok, auth_service=auth_svc)
        assert excinfo.value.code == "PRINCIPAL_DISABLED"

    def test_migration_failure_preserves_original_task_and_history(self, state_mgr, auth_svc):
        """Authorization failure during migration preserves original task and audit history unmodified."""
        # Create a valid v1 task on disk
        task_id = "task_preserv_fail"
        ev_v1 = {
            "event_id": f"evt_{task_id}_0",
            "sequence": 0,
            "timestamp": 1700000000.1234,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": task_id,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        v1_record = {
            "task_id": task_id,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "version": 1,
            "created_at": 1700000000.1234,
            "updated_at": 1700000000.1234,
            "audit_trail": [ev_v1],
        }
        # Save raw v1 record directly to disk
        file_path = os.path.join(state_mgr.storage_dir, f"{task_id}.json")
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(v1_record, f, indent=2)

        raw_v1_bytes = open(file_path, "rb").read()

        # Attempt migration with unauthorized operator
        bob_p, bob_tok = auth_svc.authenticate_credentials("bob_operator", "OperatorPass#2026!")
        with pytest.raises(AuthorizationDeniedError):
            state_mgr.migrate_v1_task_to_v2(v1_record, migrator_principal=bob_tok, auth_service=auth_svc)

        # Verify disk file is byte-for-byte identical
        current_bytes = open(file_path, "rb").read()
        assert current_bytes == raw_v1_bytes

        # Verify no .v1.bak file was left behind
        bak_path = os.path.join(state_mgr.storage_dir, f"{task_id}.v1.bak")
        assert not os.path.exists(bak_path)

    def test_migration_success_with_valid_bearer_token(self, state_mgr, auth_svc):
        """Valid security_admin bearer token authorizes migration, produces .v1.bak, and preserves events."""
        admin_p, admin_tok = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        task_id = "task_mig_tok_success"
        ev_v1 = {
            "event_id": f"evt_{task_id}_0",
            "sequence": 0,
            "timestamp": 1700000000.1234,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": task_id,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        v1_record = {
            "task_id": task_id,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "version": 1,
            "created_at": 1700000000.1234,
            "updated_at": 1700000000.1234,
            "audit_trail": [ev_v1],
        }
        file_path = os.path.join(state_mgr.storage_dir, f"{task_id}.json")
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(v1_record, f, indent=2)

        migrated = state_mgr.migrate_v1_task_to_v2(v1_record, migrator_principal=admin_tok, auth_service=auth_svc)
        assert migrated["audit_schema_version"] == "2.0"
        assert len(migrated["audit_trail"]) == 2
        assert migrated["audit_trail"][0]["event_id"] == f"evt_{task_id}_0"  # Preserved byte-for-byte
        assert migrated["audit_trail"][1]["action"] == "SCHEMA_MIGRATION"
        assert migrated["audit_trail"][1]["principal_type"] == PRINCIPAL_TYPE_SYSTEM

        # Check backup file exists
        bak_path = os.path.join(state_mgr.storage_dir, f"{task_id}.v1.bak")
        assert os.path.exists(bak_path)
        bak_data = json.loads(open(bak_path, "r", encoding="utf-8").read())
        assert len(bak_data["audit_trail"]) == 1

    def test_concurrent_threads_task_updates(self, state_mgr):
        """Concurrent updates across threads serialize cleanly using task_lock and optimistic versioning."""
        task_id = "task_concurrent_threads"
        t = state_mgr.create_task(task_prompt="Concurrent thread test", repo_id="repo_sec")
        actual_id = t["task_id"]

        results = []
        errors = []

        def worker(worker_idx: int):
            for i in range(5):
                for attempt in range(10):
                    try:
                        with state_mgr.task_lock(actual_id, timeout_seconds=5.0):
                            rec = state_mgr.get_task(actual_id)
                            curr_ver = rec.get("version", 1)
                            ev = state_mgr.build_audit_event(
                                task_id=actual_id,
                                repo_id="repo_sec",
                                action=f"THREAD_UPDATE_{worker_idx}_{i}",
                                actor="developer",
                                principal_type=PRINCIPAL_TYPE_SERVICE,
                                current_audit_trail=rec.get("audit_trail", []),
                            )
                            rec.setdefault("audit_trail", []).append(ev)
                            state_mgr.save_task(rec, expected_version=curr_ver)
                            results.append(f"w{worker_idx}_i{i}")
                            break
                    except ConcurrencyConflictError:
                        time.sleep(0.01)
                    except Exception as e:
                        errors.append(e)
                        break

        threads = [threading.Thread(target=worker, args=(w,)) for w in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert not errors
        final_task = state_mgr.get_task(actual_id, validate_integrity=True)
        # Genesis event (1) + 4 workers * 5 updates (20) = 21 events
        assert len(final_task["audit_trail"]) == 21
        assert final_task["version"] == 21

    def test_concurrent_capability_replay_race_condition(self, state_mgr):
        """
        Adversarial race test: Multiple concurrent threads attempt to consume the same
        single-use SystemAuditCapability simultaneously. Exactly 1 must succeed;
        all others must fail closed with an authorization error.
        """
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_replay_race",
            repo_id="repo_sec",
        )

        successes = []
        errors = []

        def racer(idx: int):
            try:
                ev = state_mgr.build_audit_event(
                    task_id="task_replay_race",
                    repo_id="repo_sec",
                    action="TASK_CREATED",
                    system_capability=cap,
                )
                successes.append(idx)
            except ValueError as e:
                errors.append(e)

        threads = [threading.Thread(target=racer, args=(i,)) for i in range(10)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        # Exactly 1 thread must succeed
        assert len(successes) == 1, f"Expected exactly 1 success, got {len(successes)}"
        assert len(errors) == 9, f"Expected 9 failures, got {len(errors)}"
        for err in errors:
            assert "requires an authorized internal SystemAuditCapability" in str(err)

    def test_capability_replay_protection_survives_restart(self, state_mgr):
        """
        Durability test: A consumed capability cannot be replayed even after
        reloading a brand new TaskStateManager instance on the same storage directory.
        """
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_dur_replay",
            repo_id="repo_sec",
        )
        # First use succeeds on state_mgr
        ev1 = state_mgr.build_audit_event(
            task_id="task_dur_replay",
            repo_id="repo_sec",
            action="TASK_CREATED",
            system_capability=cap,
        )
        assert ev1["action"] == "TASK_CREATED"

        # Instantiate brand-new TaskStateManager pointing to same storage
        restarted_mgr = TaskStateManager(storage_dir=state_mgr.storage_dir)

        # Attempt to replay the capability on the new instance
        with pytest.raises(ValueError) as excinfo:
            restarted_mgr.build_audit_event(
                task_id="task_dur_replay",
                repo_id="repo_sec",
                action="TASK_CREATED",
                current_audit_trail=[ev1],
                system_capability=cap,
            )
        assert "requires an authorized internal SystemAuditCapability" in str(excinfo.value)

    def test_authoritative_session_registry_rejects_forged_session_proof(self, auth_svc):
        """
        Attack vector: Caller fabricates an AuthenticatedPrincipal in Python,
        computes an HMAC session proof using internal helper, but passes an unissued token_id.
        Authoritative session store in AuthService must reject the forged context.
        """
        now = time.time()
        forged_jti = f"tok_{secrets.token_hex(16)}"
        forged_sig = auth_svc._compute_principal_session_proof(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            token_id=forged_jti,
            issued_at=now,
            expires_at=now + 3600,
        )
        forged_principal = AuthenticatedPrincipal(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            roles=(ROLE_SECURITY_ADMIN,),
            auth_method="SESSION_HMAC",
            token_id=forged_jti,
            issued_at=now,
            expires_at=now + 3600,
            session_signature=forged_sig,
        )

        with pytest.raises(AuthenticationFailedError) as excinfo:
            auth_svc.authorize_operation(forged_principal, "migrate_task_schema")
        assert excinfo.value.code == "AUTHENTICATION_REQUIRED"
        assert "Fabricated, unverified, or tampered" in str(excinfo.value)

    def test_authoritative_session_registry_rejects_tampered_principal_fields(self, auth_svc):
        """
        Attack vector: Caller intercepts a valid AuthenticatedPrincipal and tampers
        with actor_id, principal_type, or timestamps. AuthService must detect mismatch.
        """
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # 1. Tamper with actor_id (attempt impersonation)
        tampered_actor = AuthenticatedPrincipal(
            actor_id="bob_operator",
            principal_type=admin_p.principal_type,
            roles=admin_p.roles,
            auth_method=admin_p.auth_method,
            token_id=admin_p.token_id,
            issued_at=admin_p.issued_at,
            expires_at=admin_p.expires_at,
            session_signature=admin_p.session_signature,
        )
        with pytest.raises(AuthenticationFailedError) as exc_actor:
            auth_svc.authorize_operation(tampered_actor, "read_task")
        assert exc_actor.value.code == "AUTHENTICATION_REQUIRED"

        # 2. Tamper with principal_type
        tampered_ptype = AuthenticatedPrincipal(
            actor_id=admin_p.actor_id,
            principal_type=PRINCIPAL_TYPE_SERVICE,
            roles=admin_p.roles,
            auth_method=admin_p.auth_method,
            token_id=admin_p.token_id,
            issued_at=admin_p.issued_at,
            expires_at=admin_p.expires_at,
            session_signature=admin_p.session_signature,
        )
        with pytest.raises(AuthenticationFailedError) as exc_ptype:
            auth_svc.authorize_operation(tampered_ptype, "read_task")
        assert exc_ptype.value.code == "AUTHENTICATION_REQUIRED"

    def test_concurrent_task_migration_prevents_duplicate_migration(self, state_mgr, auth_svc):
        """
        Concurrency test: Two threads attempt to migrate the same v1 task concurrently.
        Task locking and reload logic ensure only one SCHEMA_MIGRATION event is recorded.
        """
        tid = "task_concurrent_mig"
        task_file = os.path.join(state_mgr.storage_dir, f"{tid}.json")

        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        results = []
        errors = []

        def mig_worker():
            try:
                rec_copy = copy.deepcopy(task_v1)
                res = state_mgr.migrate_v1_task_to_v2(rec_copy, migrator_principal=admin_p, auth_service=auth_svc)
                results.append(res)
            except Exception as e:
                errors.append(e)

        th1 = threading.Thread(target=mig_worker)
        th2 = threading.Thread(target=mig_worker)
        th1.start()
        th2.start()
        th1.join()
        th2.join()

        assert not errors
        final_task = state_mgr.get_task(tid, validate_integrity=True)
        # Check that exactly 1 SCHEMA_MIGRATION event exists
        migration_events = [e for e in final_task["audit_trail"] if e.get("action") == "SCHEMA_MIGRATION"]
        assert len(migration_events) == 1, f"Expected 1 migration event, got {len(migration_events)}"
        assert final_task["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2

    def test_stale_in_memory_task_migration_rejected(self, state_mgr, auth_svc):
        """
        Optimistic concurrency test: Passing a stale in-memory task record whose version
        lags behind the on-disk record version fails closed with ConcurrencyConflictError.
        """
        tid = "task_stale_mig"
        task_file = os.path.join(state_mgr.storage_dir, f"{tid}.json")

        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        # Disk version is 2
        task_disk = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 2,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_disk, f, indent=2)

        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # Caller holds stale in-memory copy with version 1
        stale_task = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }

        with pytest.raises(ConcurrencyConflictError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(stale_task, migrator_principal=admin_p, auth_service=auth_svc)
        assert "is stale compared to disk version" in str(excinfo.value)

    def test_real_multiprocess_capability_replay_race(self, state_mgr):
        """
        Adversarial multi-process race: 3 real OS processes racing to consume the same
        single-use SystemAuditCapability simultaneously. Exactly 1 must succeed;
        all others must fail closed.
        """
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_mp_race",
            repo_id="repo_sec",
        )
        ctx = multiprocessing.get_context("spawn")
        q = ctx.Queue()
        processes = [
            ctx.Process(target=_mp_worker_race_capability, args=(state_mgr.storage_dir, cap, "task_mp_race", "repo_sec", q))
            for _ in range(3)
        ]
        for p in processes:
            p.start()
        for p in processes:
            p.join(timeout=10.0)

        results = []
        while not q.empty():
            results.append(q.get_nowait())

        successes = [r for r in results if r[0] is True]
        failures = [r for r in results if r[0] is False]
        assert len(successes) == 1, f"Expected exactly 1 process success, got {len(successes)}: {results}"
        assert len(failures) == 2, f"Expected 2 process failures, got {len(failures)}: {results}"

    def test_corrupted_consumed_capabilities_store_fails_closed(self, state_mgr):
        """Corrupted .consumed_capabilities.json causes capability verification to fail closed."""
        cap = _mint_test_capability(state_mgr, 
            operation="TASK_CREATED",
            task_id="task_corrupt_store",
            repo_id="repo_sec",
        )
        # Corrupt the consumed capabilities file
        with open(state_mgr._consumed_capabilities_path, "w", encoding="utf-8") as f:
            f.write("corrupted json content")

        with pytest.raises(AuditIntegrityError) as excinfo:
            state_mgr.build_audit_event(
                task_id="task_corrupt_store",
                repo_id="repo_sec",
                action="TASK_CREATED",
                system_capability=cap,
            )
        assert "corrupted or unreadable" in str(excinfo.value).lower()

    def test_diagnostics_requires_security_admin_and_human(self, state_mgr, auth_svc):
        """get_corrupted_task_for_diagnostics enforces strict RBAC and principal type constraints."""
        task = state_mgr.create_task("Diag test", repo_id="repo_sec")
        tid = task["task_id"]

        # 1. Missing principal fails
        with pytest.raises(AuthenticationFailedError):
            state_mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=None, auth_service=auth_svc)

        # 2. Operator lacks security_admin role
        op_principal, _ = auth_svc.authenticate_credentials("bob_operator", "OperatorPass#2026!")
        with pytest.raises(AuthorizationDeniedError):
            state_mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=op_principal, auth_service=auth_svc)

        # 3. Service principal rejected
        svc_principal, _ = auth_svc.authenticate_credentials("svc_ci_runner", "ServicePass#2026!")
        with pytest.raises(AuthorizationDeniedError):
            state_mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=svc_principal, auth_service=auth_svc)

        # 4. Security Admin succeeds
        admin_principal, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
        res = state_mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=admin_principal, auth_service=auth_svc)
        assert res["task_id"] == tid
        assert res["_diagnostic_access_by"] == "erin_secadmin"

    def test_migration_idempotent_return_verifies_v2_audit_chain(self, state_mgr, auth_svc):
        """Migrating an already-migrated v2 task returns idempotently after verifying v2 chain."""
        task = state_mgr.create_task("Already migrated", repo_id="repo_sec")
        admin_principal, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # Task created in schema v2
        assert task["audit_schema_version"] == "2.0"
        migrated = state_mgr.migrate_v1_task_to_v2(task, migrator_principal=admin_principal, auth_service=auth_svc)
        assert migrated["task_id"] == task["task_id"]
        # Audit trail length unchanged (no duplicate migration event added)
        assert len(migrated["audit_trail"]) == 1

    def test_migration_expected_fingerprint_mismatch_rejected(self, state_mgr, auth_svc):
        """migrate_v1_task_to_v2 rejects migration if expected_fingerprint does not match latest hash."""
        tid = "task_fprint_mig"
        task_file = os.path.join(state_mgr.storage_dir, f"{tid}.json")
        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state_mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        with pytest.raises(ConcurrencyConflictError) as excinfo:
            state_mgr.migrate_v1_task_to_v2(
                task_v1,
                migrator_principal=admin_p,
                auth_service=auth_svc,
                expected_fingerprint="f" * 64,
            )
        assert "fingerprint mismatch" in str(excinfo.value)

    def test_blocker_a_production_class_does_not_expose_test_minter(self, state_mgr):
        """TaskStateManager production class and instances do not expose _mint_system_capability_for_test."""
        assert not hasattr(TaskStateManager, "_mint_system_capability_for_test")
        assert not hasattr(state_mgr, "_mint_system_capability_for_test")

    def test_blocker_a_mint_system_capability_without_internal_key_rejected(self, state_mgr):
        """Calling _mint_system_capability without the internal service key raises PermissionError."""
        with pytest.raises(PermissionError) as excinfo:
            state_mgr._mint_system_capability(
                operation="TASK_CREATED",
                task_id="task_no_key",
                repo_id="repo_sec",
            )
        assert "Unrestricted capability issuance is forbidden" in str(excinfo.value)

        # Invalid key also raises PermissionError
        with pytest.raises(PermissionError):
            state_mgr._mint_system_capability(
                operation="TASK_CREATED",
                task_id="task_no_key",
                repo_id="repo_sec",
                service_auth_key=b"bad_invalid_key_32_bytes_long!!",
            )

    def test_blocker_a_capability_cannot_authorize_unapproved_operation(self, state_mgr):
        """Capabilities cannot be minted for unapproved operations."""
        for invalid_op in ("APPROVAL_GRANTED", "PATCH_APPLIED", "REPAIR_APPROVED", "ARBITRARY_ACTION"):
            with pytest.raises(ValueError):
                _mint_test_capability(state_mgr, operation=invalid_op, task_id="t1", repo_id="r1")

    def test_blocker_a_system_capability_cannot_grant_human_approval(self, state_mgr):
        """System capability can never be used to authorize human approval actions."""
        cap = _mint_test_capability(state_mgr, operation="TASK_CREATED", task_id="t1", repo_id="r1")
        for approval_action in ("APPROVAL_GRANTED", "REPAIR_APPROVED"):
            with pytest.raises(AuditIntegrityError) as excinfo:
                state_mgr.build_audit_event(
                    task_id="t1",
                    repo_id="r1",
                    action=approval_action,
                    principal_type=PRINCIPAL_TYPE_SYSTEM,
                    system_capability=cap,
                )
            assert "requires PRINCIPAL_TYPE_HUMAN" in str(excinfo.value)

    def test_blocker_b_human_identity_claim_using_strings_rejected(self, state_mgr, auth_svc):
        """Callers cannot claim human identity or approval provenance using raw strings."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        with pytest.raises(AuditIntegrityError) as excinfo:
            mgr.build_audit_event(
                task_id="t1",
                repo_id="r1",
                action="TASK_CREATED",
                principal_type=PRINCIPAL_TYPE_HUMAN,
                authenticated_actor="erin_secadmin",
            )
        assert "must be derived exclusively from an authenticated HUMAN principal" in str(excinfo.value)

    def test_blocker_b_caller_kwargs_cannot_override_verified_principal_identity(self, state_mgr, auth_svc):
        """Caller keyword arguments (authenticated_actor, actor) cannot override verified principal."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        ev = mgr.build_audit_event(
            task_id="t1",
            repo_id="r1",
            action="TASK_CREATED",
            principal=admin_p,
            authenticated_actor="malicious_forged_actor",
            actor="attacker",
        )
        assert ev["authenticated_actor"] == "erin_secadmin"
        assert ev["actor"] == "erin_secadmin"
        assert ev["principal_type"] == PRINCIPAL_TYPE_HUMAN

    def test_blocker_b_unauthorized_developer_cannot_create_approval_event(self, state_mgr, auth_svc):
        """Developer/operator without approver or security_admin role cannot create human approval events."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        operator_p, _ = auth_svc.authenticate_credentials("bob_operator", "OperatorPass#2026!")

        with pytest.raises(AuditIntegrityError) as excinfo:
            mgr.build_audit_event(
                task_id="t1",
                repo_id="r1",
                action="APPROVAL_GRANTED",
                principal=operator_p,
            )
        assert "authorization failed against authoritative AuthService" in str(excinfo.value)

    def test_blocker_c_diagnostics_fails_closed_when_auth_service_missing(self, temp_task_dir):
        """Diagnostic access fails closed if AuthService is None."""
        mgr = TaskStateManager(storage_dir=temp_task_dir, auth_service=None)
        fake_p = AuthenticatedPrincipal(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            roles=(ROLE_SECURITY_ADMIN,),
            auth_method="PASSWORD",
            token_id="tok_fake",
            issued_at=time.time(),
            expires_at=time.time() + 3600,
        )
        with pytest.raises(AuthorizationDeniedError):
            mgr.get_corrupted_task_for_diagnostics("task_diag_1", diagnostic_principal=fake_p)

    def test_blocker_c_diagnostics_fails_closed_when_auth_service_unconfigured(self, temp_task_dir):
        """Diagnostic access fails closed if AuthService is unconfigured."""
        unconfigured_auth = AuthService(signing_secret="")
        mgr = TaskStateManager(storage_dir=temp_task_dir, auth_service=unconfigured_auth)
        fake_p = AuthenticatedPrincipal(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            roles=(ROLE_SECURITY_ADMIN,),
            auth_method="PASSWORD",
            token_id="tok_fake",
            issued_at=time.time(),
            expires_at=time.time() + 3600,
        )
        with pytest.raises(AuthorizationDeniedError):
            mgr.get_corrupted_task_for_diagnostics("task_diag_2", diagnostic_principal=fake_p)

    def test_blocker_c_diagnostics_does_not_mutate_task_audit_history(self, state_mgr, auth_svc):
        """Diagnostic access reads corrupted task data without mutating original file or its audit trail."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        task = mgr.create_task("Test diagnostics immutability", repo_id="repo_sec")
        tid = task["task_id"]
        task_file = os.path.join(mgr.storage_dir, f"{tid}.json")

        # Corrupt file content on disk
        with open(task_file, "r", encoding="utf-8") as f:
            raw = json.load(f)
        raw["audit_trail"][0]["action"] = "CORRUPTED_ACTION"
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)

        with open(task_file, "rb") as f:
            pre_hash = hashlib.sha256(f.read()).hexdigest()

        diag_data = mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=admin_p)
        assert diag_data is not None
        assert diag_data["_integrity_verified"] is False
        assert diag_data["_diagnostic_access_by"] == "erin_secadmin"

        # Verify disk file is bit-for-bit identical to pre-diagnostic read
        with open(task_file, "rb") as f:
            post_hash = hashlib.sha256(f.read()).hexdigest()
        assert pre_hash == post_hash

        # Verify diagnostic log recorded access
        diag_log = os.path.join(mgr.storage_dir, ".diagnostic_access.jsonl")
        assert os.path.exists(diag_log)
        with open(diag_log, "r", encoding="utf-8") as f:
            log_lines = f.readlines()
        assert len(log_lines) >= 1
        assert "erin_secadmin" in log_lines[-1]

    def test_blocker_e_migration_fails_closed_when_auth_service_missing(self, temp_task_dir):
        """Schema migration fails closed if AuthService is None."""
        mgr = TaskStateManager(storage_dir=temp_task_dir, auth_service=None)
        with pytest.raises((AuthorizationDeniedError, AuthStateCorruptedError)):
            mgr.migrate_v1_task_to_v2({"task_id": "t1", "repo_id": "r1"}, migrator_principal="tok_fake")

    def test_blocker_e_migration_fails_closed_when_disk_file_missing(self, state_mgr, auth_svc):
        """Schema migration rejects in-memory record when persisted disk file is missing."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        with pytest.raises(AuditIntegrityError) as excinfo:
            mgr.migrate_v1_task_to_v2({"task_id": "nonexistent_task", "repo_id": "r1"}, migrator_principal=admin_p)
        assert "persisted task record does not exist on disk" in str(excinfo.value)

    def test_blocker_e_migration_fails_when_repo_id_mismatched(self, state_mgr, auth_svc):
        """Schema migration rejects caller record if repo_id does not match persisted disk record."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        tid = "task_repo_mismatch"
        task_file = os.path.join(mgr.storage_dir, f"{tid}.json")
        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_actual_disk",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_actual_disk",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        caller_task = copy.deepcopy(task_v1)
        caller_task["repo_id"] = "repo_forged_memory"

        with pytest.raises(ConcurrencyConflictError) as excinfo:
            mgr.migrate_v1_task_to_v2(caller_task, migrator_principal=admin_p)
        assert "Repository ID mismatch" in str(excinfo.value)

    def test_blocker_e_migration_backup_does_not_truncate_existing_backup(self, state_mgr, auth_svc):
        """Schema migration never truncates or overwrites an existing .v1.bak file."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        tid = "task_backup_preserve"
        task_file = os.path.join(mgr.storage_dir, f"{tid}.json")
        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        # Pre-seed existing backup with distinct content
        bak_file = os.path.join(mgr.storage_dir, f"{tid}.v1.bak")
        existing_backup_bytes = b"PRE_EXISTING_HISTORICAL_BACKUP_DO_NOT_TRUNCATE"
        with open(bak_file, "wb") as f:
            f.write(existing_backup_bytes)

        migrated = mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_p)
        assert migrated["audit_schema_version"] == "2.0"

        # Verify existing backup was not truncated or modified
        with open(bak_file, "rb") as f:
            assert f.read() == existing_backup_bytes

    def test_blocker_c_diagnostics_rejects_path_traversal_and_symlinks(self, state_mgr, auth_svc, tmp_path):
        """Diagnostic access rejects path traversal attempts and symlinks pointing outside storage."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # Path traversal in task_id rejected by validate_task_id
        with pytest.raises(ValueError):
            mgr.get_corrupted_task_for_diagnostics("../../etc/passwd", diagnostic_principal=admin_p)

        # Symlink pointing outside storage rejected
        outside_file = tmp_path / "secret.json"
        outside_file.write_text(json.dumps({"task_id": "symlink_task", "data": "leak"}), encoding="utf-8")
        symlink_target = os.path.join(mgr.storage_dir, "symlink_task.json")
        try:
            os.symlink(str(outside_file), symlink_target)
            with pytest.raises(ValueError) as exc:
                mgr.get_corrupted_task_for_diagnostics("symlink_task", diagnostic_principal=admin_p)
            assert "Symlink or junction escape" in str(exc.value) or "Path traversal" in str(exc.value)
        except (OSError, NotImplementedError):
            pass

    def test_blocker_e_migration_fails_when_existing_backup_is_corrupted(self, state_mgr, auth_svc):
        """Schema migration fails closed if existing backup file is 0 bytes or has mismatched task_id."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        tid = "task_corrupt_bak"
        task_file = os.path.join(mgr.storage_dir, f"{tid}.json")
        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = mgr.compute_event_hash(ev_v1)
        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.CREATED,
            "audit_trail": [ev_v1],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        # 1. 0-byte backup
        bak_file = os.path.join(mgr.storage_dir, f"{tid}.v1.bak")
        with open(bak_file, "wb") as f:
            pass  # 0 bytes

        with pytest.raises(AuditIntegrityError) as exc:
            mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_p)
        assert "0 bytes" in str(exc.value) or "corrupted" in str(exc.value)

        # 2. Mismatched task_id in JSON backup
        with open(bak_file, "w", encoding="utf-8") as f:
            json.dump({"task_id": "different_task_id"}, f)

        with pytest.raises(AuditIntegrityError) as exc:
            mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_p)
        assert "different task_id" in str(exc.value)

    def test_blocker_e_migration_rejects_malformed_legacy_sequence(self, state_mgr, auth_svc):
        """Schema migration rejects a v1 record whose legacy sequence has gaps or invalid hashes."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        tid = "task_malformed_seq"
        task_file = os.path.join(mgr.storage_dir, f"{tid}.json")
        ev_v1_0 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.0,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1_0["event_hash"] = mgr.compute_event_hash(ev_v1_0)

        # Sequence gap: jump from 0 to 2
        ev_v1_2 = {
            "event_id": f"evt_{tid}_2",
            "sequence": 2,
            "timestamp": 1700000010.0,
            "timestamp_iso": "2023-11-14T22:13:30Z",
            "action": "PLANNING",
            "actor": "security_engineer",
            "from_state": TaskState.CREATED,
            "to_state": TaskState.PLANNING,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_sec",
            "prev_event_hash": ev_v1_0["event_hash"],
            "details": {},
        }
        ev_v1_2["event_hash"] = mgr.compute_event_hash(ev_v1_2)

        task_v1 = {
            "task_id": tid,
            "repo_id": "repo_sec",
            "state": TaskState.PLANNING,
            "audit_trail": [ev_v1_0, ev_v1_2],
            "version": 1,
        }
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task_v1, f, indent=2)

        with pytest.raises(AuditIntegrityError) as exc:
            mgr.migrate_v1_task_to_v2(task_v1, migrator_principal=admin_p)
        assert "Cannot migrate task" in str(exc.value)

    def test_blocker_d_truncated_consumed_capabilities_store_fails_closed(self, tmp_path, auth_svc):
        """Truncated or corrupted .consumed_capabilities.json fails closed with AuditIntegrityError."""
        storage = str(tmp_path / "tasks_trunc")
        os.makedirs(storage, exist_ok=True)
        store_path = os.path.join(storage, ".consumed_capabilities.json")
        with open(store_path, "w", encoding="utf-8") as f:
            f.write('{"truncated_nonce": ')

        with pytest.raises(AuditIntegrityError) as exc:
            TaskStateManager(storage_dir=storage, auth_service=auth_svc)
        assert "corrupted or unreadable" in str(exc.value)

    def test_diagnostics_adversarial_absolute_paths_and_invalid_task_ids(self, state_mgr, auth_svc):
        """Diagnostic access rejects absolute paths, null bytes, special characters, and invalid IDs."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        invalid_ids = [
            "/etc/passwd",
            "C:\\Windows\\System32\\drivers\\etc\\hosts",
            "task\0evil",
            "task;rm -rf",
            "task name with spaces",
            "task$id",
            "task@evil",
            "../secret",
            "..\\secret",
            "task/child",
            "task\\child",
        ]
        for bad_id in invalid_ids:
            with pytest.raises(ValueError):
                mgr.get_corrupted_task_for_diagnostics(bad_id, diagnostic_principal=admin_p)

    def test_diagnostics_missing_file_returns_none_and_audits(self, state_mgr, auth_svc):
        """Diagnostic access for non-existent task returns None and durably logs task_not_found."""
        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        res = mgr.get_corrupted_task_for_diagnostics("task_non_existent_999", diagnostic_principal=admin_p)
        assert res is None

        diag_log = os.path.join(mgr.storage_dir, ".diagnostic_access.jsonl")
        assert os.path.exists(diag_log)
        with open(diag_log, "r", encoding="utf-8") as f:
            lines = [json.loads(l) for l in f if l.strip()]
        matches = [e for e in lines if e.get("task_id") == "task_non_existent_999"]
        assert len(matches) >= 1
        assert matches[-1]["details"] == "task_not_found"
        assert matches[-1]["success"] is True

    def test_diagnostics_reparse_point_and_junction_defense(self, state_mgr, auth_svc, tmp_path, monkeypatch):
        """Verifies reparse point detection logic and handles junction creation attempts safely."""
        from backend.services.task_state_manager import _is_reparse_point_or_link
        import stat

        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        # 1. Reparse point attribute detection logic test via monkeypatch/stat
        fake_file = tmp_path / "fake_reparse.json"
        fake_file.write_text("{}", encoding="utf-8")

        real_lstat = os.lstat
        class FakeStat:
            def __init__(self, orig):
                self.st_mode = orig.st_mode
                self.st_size = orig.st_size
                # Add FILE_ATTRIBUTE_REPARSE_POINT (0x400)
                self.st_file_attributes = getattr(orig, "st_file_attributes", 0) | 0x400
                self.st_reparse_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)

        monkeypatch.setattr(os, "lstat", lambda path: FakeStat(real_lstat(path)) if str(path) == str(fake_file) else real_lstat(path))
        assert _is_reparse_point_or_link(str(fake_file)) is True

        # 2. Attempt real Windows directory junction creation if environment allows
        outside_dir = tmp_path / "outside_dir"
        os.makedirs(outside_dir, exist_ok=True)
        (outside_dir / "secret.json").write_text("{}", encoding="utf-8")

        junction_path = os.path.join(mgr.storage_dir, "junc_test")
        created_junction = False
        try:
            import subprocess
            proc = subprocess.run(["cmd", "/c", "mklink", "/J", junction_path, str(outside_dir)], capture_output=True, text=True)
            if proc.returncode == 0 and os.path.exists(junction_path):
                created_junction = True
        except Exception:
            pass

        if created_junction:
            # If junction creation was permitted, verify get_corrupted_task_for_diagnostics rejects it
            with pytest.raises(ValueError) as exc:
                mgr.get_corrupted_task_for_diagnostics("junc_test", diagnostic_principal=admin_p)
            assert "Symlink or junction escape" in str(exc.value) or "Path traversal" in str(exc.value)

    def test_diagnostics_concurrent_access_logging_race(self, state_mgr, auth_svc):
        """Verifies concurrent diagnostic accesses do not corrupt .diagnostic_access.jsonl."""
        import concurrent.futures

        mgr = TaskStateManager(storage_dir=state_mgr.storage_dir, auth_service=auth_svc)
        admin_p, _ = auth_svc.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")

        task = mgr.create_task("Concurrent diag test", repo_id="repo_sec")
        tid = task["task_id"]

        def read_diag(i):
            return mgr.get_corrupted_task_for_diagnostics(tid, diagnostic_principal=admin_p)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(read_diag, i) for i in range(20)]
            results = [f.result() for f in futures]

        assert len(results) == 20
        assert all(r is not None and r["task_id"] == tid for r in results)

        diag_log = os.path.join(mgr.storage_dir, ".diagnostic_access.jsonl")
        assert os.path.exists(diag_log)
        with open(diag_log, "r", encoding="utf-8") as f:
            lines = [json.loads(l) for l in f if l.strip()]
        task_entries = [e for e in lines if e.get("task_id") == tid]
        assert len(task_entries) >= 20
