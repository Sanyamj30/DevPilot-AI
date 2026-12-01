"""
DevPilot AI — Task State Manager & Audit History
Enforces strict state transitions, immutable audit trails, optimistic concurrency,
and atomic task persistence.

Lifecycle States:
CREATED -> PLANNING -> AWAITING_APPROVAL -> APPROVED -> EXECUTING -> TESTING
        -> SANDBOX_VALIDATED -> REPOSITORY_PATCH_APPLIED -> COMPLETED / FAILED / CANCELLED

SECURITY THREAT-MODEL BOUNDARY (Audit Hash Chain):
The local SHA-256 audit hash chain detects accidental corruption, event deletion,
reordering, and partial field tampering. Because the chain is stored on the local
filesystem without an external cryptographic trust anchor (e.g. HSM, KMS, or
append-only remote ledger), it does NOT protect against a privileged host attacker
who has full write access to storage and rewrites the entire file from genesis.
"""

import os
import json
import time
import uuid
import hashlib
import threading
import copy
import re
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field, asdict


class TaskState:
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    EXECUTING = "EXECUTING"
    TESTING = "TESTING"
    SANDBOX_VALIDATED = "SANDBOX_VALIDATED"
    REPOSITORY_PATCH_APPLIED = "REPOSITORY_PATCH_APPLIED"
    REPAIR_REVIEW = "REPAIR_REVIEW"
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


VALID_EVENT_TYPES = {
    AuditEventType.TASK_LIFECYCLE,
    AuditEventType.HUMAN_APPROVAL,
    AuditEventType.PATCH_APPLICATION,
    AuditEventType.QA_EXECUTION,
    AuditEventType.REGRESSION_EXECUTION,
    AuditEventType.SECURITY_INTERCEPTION,
    AuditEventType.POLICY_VIOLATION
}

VALID_POLICY_OUTCOMES = {
    PolicyOutcome.AUTHORIZED,
    PolicyOutcome.BLOCKED_SAFE_TERMINATION,
    PolicyOutcome.POLICY_VIOLATION_DETECTED,
    PolicyOutcome.UNAUTHORIZED_MODIFICATION_ATTEMPT
}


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
            "verification_reason": self.verification_reason
        }


# Valid state transitions graph
VALID_TRANSITIONS: Dict[str, List[str]] = {
    TaskState.CREATED: [TaskState.PLANNING, TaskState.CANCELLED],
    TaskState.PLANNING: [TaskState.AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED, TaskState.NEEDS_CLARIFICATION, TaskState.REJECTED, TaskState.BLOCKED],
    TaskState.AWAITING_APPROVAL: [TaskState.APPROVED, TaskState.REPAIR_REVIEW, TaskState.CANCELLED, TaskState.PLANNING, TaskState.REJECTED, TaskState.BLOCKED],
    TaskState.APPROVED: [TaskState.EXECUTING, TaskState.AWAITING_APPROVAL, TaskState.CANCELLED],
    TaskState.EXECUTING: [TaskState.TESTING, TaskState.REPOSITORY_PATCH_APPLIED, TaskState.FAILED, TaskState.CANCELLED, TaskState.BLOCKED],
    TaskState.TESTING: [TaskState.SANDBOX_VALIDATED, TaskState.COMPLETED, TaskState.REPAIR_REVIEW, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.SANDBOX_VALIDATED: [TaskState.REPOSITORY_PATCH_APPLIED, TaskState.EXECUTING, TaskState.COMPLETED, TaskState.AWAITING_APPROVAL, TaskState.REPAIR_REVIEW, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.REPOSITORY_PATCH_APPLIED: [TaskState.TESTING, TaskState.COMPLETED, TaskState.AWAITING_APPROVAL, TaskState.FAILED, TaskState.CANCELLED],
    TaskState.REPAIR_REVIEW: [TaskState.APPROVED, TaskState.FAILED, TaskState.CANCELLED, TaskState.REJECTED],
    TaskState.COMPLETED: [],
    TaskState.FAILED: [TaskState.PLANNING, TaskState.REPAIR_REVIEW, TaskState.AWAITING_APPROVAL, TaskState.APPROVED, TaskState.CANCELLED],
    TaskState.CANCELLED: [],
    TaskState.BLOCKED: [],
    TaskState.REJECTED: [],
    TaskState.NEEDS_CLARIFICATION: [TaskState.PLANNING, TaskState.CANCELLED]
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

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TaskStateManager:
    """
    Manages persistent state, audit trails, and state transitions for autonomous tasks.
    Enforces cryptographic hash chaining on audit history.
    """

    VALID_TASK_ID_REGEX = re.compile(r"^[a-zA-Z0-9_\-]+$")

    def __init__(self, storage_dir: Optional[str] = None):
        self.storage_dir = storage_dir or os.path.join(
            os.path.dirname(__file__), "..", "evaluation", "results", "agent_tasks"
        )
        os.makedirs(self.storage_dir, exist_ok=True)
        self._locks: Dict[str, threading.Lock] = {}
        self._global_lock = threading.Lock()

    @classmethod
    def validate_task_id(cls, task_id: Any) -> None:
        """
        Validates task ID against path traversal and malicious characters.
        Enforces alphanumeric plus underscore and hyphen.
        """
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task ID must be a non-empty string.")
        if not cls.VALID_TASK_ID_REGEX.match(task_id) or ".." in task_id or "/" in task_id or "\\" in task_id or "\0" in task_id:
            raise ValueError(f"Task ID security violation: Invalid or unsafe task identifier format: '{task_id}'.")

    def _get_task_lock(self, task_id: str) -> threading.Lock:
        with self._global_lock:
            if task_id not in self._locks:
                self._locks[task_id] = threading.Lock()
            return self._locks[task_id]

    @staticmethod
    def compute_event_hash(event_dict: Dict[str, Any]) -> str:
        """
        Computes deterministic SHA-256 digest over canonical serialized event fields.
        Excludes the 'event_hash' key itself to avoid circularity.
        """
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
            "details": event_dict.get("details", {})
        }
        serialized = json.dumps(canonical_fields, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def build_audit_event(
        self,
        task_id: str,
        repo_id: str,
        action: str,
        actor: str,
        from_state: str,
        to_state: str,
        details: Optional[Dict[str, Any]] = None,
        event_type: str = AuditEventType.TASK_LIFECYCLE,
        policy_outcome: Optional[str] = None,
        current_audit_trail: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Creates a cryptographically chained and validated audit event."""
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

        now = time.time()
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        trail = current_audit_trail or []
        seq = len(trail)
        prev_hash = trail[-1].get("event_hash", "GENESIS") if trail else "GENESIS"
        event_id = f"evt_{task_id}_{seq}_{uuid.uuid4().hex[:8]}"

        event_data = {
            "event_id": event_id,
            "sequence": seq,
            "timestamp": now,
            "timestamp_iso": now_iso,
            "action": action,
            "actor": actor,
            "from_state": from_state or "",
            "to_state": to_state or "",
            "details": details if isinstance(details, dict) else {},
            "event_type": event_type,
            "policy_outcome": pol_outcome,
            "task_id": task_id,
            "repo_id": repo_id,
            "prev_event_hash": prev_hash
        }
        event_data["event_hash"] = self.compute_event_hash(event_data)
        return event_data

    def verify_audit_chain(self, task_record: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Cryptographically validates the integrity of the task's audit trail (Fail-Closed).
        Enforces that EVERY event is fully hashed, sequentially chained, bound to task & repo,
        and conforms to the mandatory 15-field schema. No legacy unhashed events are permitted.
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
            return False, "Audit trail is empty or not a list."

        seen_ids = set()

        for idx, event in enumerate(audit):
            if not isinstance(event, dict):
                return False, f"Malformed audit evidence at index {idx}: not a valid dictionary."

            # 1. Validate core classification fields (event_type, policy_outcome)
            if "event_type" not in event or not event["event_type"]:
                return False, f"Malformed audit evidence at index {idx}: missing mandatory event_type."
            ev_type = event["event_type"]
            if ev_type not in VALID_EVENT_TYPES:
                return False, f"Unknown event type '{ev_type}' at index {idx}."

            if "policy_outcome" not in event or not event["policy_outcome"]:
                return False, f"Malformed audit evidence at index {idx}: missing mandatory policy_outcome."
            pol_outcome = event["policy_outcome"]
            if pol_outcome not in VALID_POLICY_OUTCOMES:
                return False, f"Unknown policy outcome '{pol_outcome}' at index {idx}."

            # 2. Validate mandatory identity bindings
            if "task_id" not in event or not event["task_id"] or not str(event["task_id"]).strip():
                return False, f"Malformed audit evidence at index {idx}: missing mandatory task_id."
            ev_tid = event["task_id"]
            if ev_tid != task_id:
                return False, f"Audit event task mismatch at index {idx}: expected '{task_id}', found '{ev_tid}'."

            if "repo_id" not in event or not event["repo_id"] or not str(event["repo_id"]).strip():
                return False, f"Malformed audit evidence at index {idx}: missing mandatory repo_id."
            ev_rid = event["repo_id"]
            if ev_rid != repo_id:
                return False, f"Audit event repository mismatch at index {idx}: expected '{repo_id}', found '{ev_rid}'."

            # 3. Mandatory 15-field schema check without coercion
            required_fields = [
                "event_id", "sequence", "timestamp", "timestamp_iso", "action",
                "actor", "from_state", "to_state", "event_type", "policy_outcome",
                "task_id", "repo_id", "prev_event_hash", "event_hash", "details"
            ]
            for req_field in required_fields:
                if req_field not in event or event[req_field] is None:
                    return False, f"Malformed audit evidence at index {idx}: missing mandatory field '{req_field}'."

            # event_id
            ev_id = event["event_id"]
            if not isinstance(ev_id, str) or not ev_id.strip():
                return False, f"Invalid event_id at index {idx}: must be non-empty string."
            if ev_id in seen_ids:
                return False, f"Duplicate event_id '{ev_id}' detected at index {idx}."
            seen_ids.add(ev_id)

            # sequence: exact int, not bool, strictly sequential starting at 0
            seq = event["sequence"]
            if type(seq) is not int or isinstance(seq, bool):
                return False, f"Invalid sequence at index {idx}: must be an exact integer, got {type(seq).__name__}."
            if seq != idx:
                return False, f"Audit sequence discontinuity at index {idx}: expected {idx}, got {seq}."

            # timestamp: numeric, positive, not bool
            ts = event["timestamp"]
            if type(ts) not in (int, float) or isinstance(ts, bool) or ts <= 0:
                return False, f"Invalid timestamp at index {idx}: must be positive numeric timestamp."

            if not isinstance(event["timestamp_iso"], str) or not event["timestamp_iso"].strip():
                return False, f"Invalid timestamp_iso at index {idx}: must be non-empty string."

            if not isinstance(event["action"], str) or not event["action"].strip():
                return False, f"Invalid action at index {idx}: must be non-empty string."

            if not isinstance(event["actor"], str) or not event["actor"].strip():
                return False, f"Invalid actor at index {idx}: must be non-empty string."

            if not isinstance(event["from_state"], str) or not isinstance(event["to_state"], str):
                return False, f"Invalid state fields at index {idx}: must be strings."

            # details must be dict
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

            # Cryptographic hash verification
            ev_hash = event["event_hash"]
            if not isinstance(ev_hash, str) or len(ev_hash) != 64:
                return False, f"Invalid event_hash at index {idx}: must be 64-char SHA-256 hex string."

            expected_hash = self.compute_event_hash(event)
            if ev_hash != expected_hash:
                return False, f"Audit event tampering detected at index {idx} ('{event['action']}'): hash mismatch."

        return True, f"Audit chain verified intact ({len(audit)} cryptographically chained events)."

    def create_task(
        self,
        task_prompt: str,
        repo_id: str = "sample_project",
        model: str = "qwen2.5-coder:1.5b",
        risk_level: str = "LOW"
    ) -> Dict[str, Any]:
        """Creates a new autonomous engineering task in CREATED state."""
        now = time.time()
        task_id = f"task_{int(now)}_{uuid.uuid4().hex[:8]}"
        file_path = os.path.join(self.storage_dir, f"{task_id}.json")
        if os.path.exists(file_path):
            task_id = f"task_{int(now)}_{uuid.uuid4().hex[:12]}"
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))

        initial_event = self.build_audit_event(
            task_id=task_id,
            repo_id=repo_id,
            action="TASK_CREATED",
            actor="user",
            from_state="",
            to_state=TaskState.CREATED,
            details={"repo_id": repo_id, "prompt": task_prompt},
            event_type=AuditEventType.TASK_LIFECYCLE,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            current_audit_trail=[]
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
            "rollback_snapshots": {},
            "final_status": None,
            "lifecycle_outcome": None,
            "engineering_result": None,
            "error_message": None
        }

        self.save_task(task_record)
        return task_record

    def transition_state(
        self,
        task_record: Dict[str, Any],
        new_state: str,
        action: str,
        actor: str = "agent",
        details: Optional[Dict[str, Any]] = None,
        event_type: str = AuditEventType.TASK_LIFECYCLE,
        policy_outcome: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        Transitions task state using copy-on-write transactional semantics.
        Mutations are performed on an isolated clone, validated, and persisted.
        The in-memory task_record is only updated after persistence succeeds.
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
            current_audit_trail=task_clone.get("audit_trail", [])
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

    def save_task(self, task_record: Dict[str, Any], validate_history: bool = True):
        """
        Persists task record atomically with optimistic concurrency control,
        strict audit chain validation, pre-save history verification, and fsync.
        In-memory version is only incremented after atomic disk replacement succeeds.
        """
        if not isinstance(task_record, dict):
            raise ValueError("task_record must be a dictionary.")

        task_id = task_record.get("task_id")
        repo_id = task_record.get("repo_id")
        self.validate_task_id(task_id)

        if not repo_id or not isinstance(repo_id, str) or not repo_id.strip():
            raise ValueError("Task record missing mandatory non-empty 'repo_id'.")

        file_path = os.path.join(self.storage_dir, f"{task_id}.json")

        with self._get_task_lock(task_id):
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

                # Optimistic concurrency check
                disk_version = existing.get("version", 1)
                rec_version = task_record.get("version", 1)
                if type(rec_version) is not int or isinstance(rec_version, bool):
                    raise ValueError(f"Concurrency conflict: Invalid version field type for task '{task_id}'.")
                if rec_version < disk_version:
                    raise ValueError(
                        f"Concurrency conflict: Stale write rejected for task '{task_id}'. "
                        f"In-memory version {rec_version} is older than persisted version {disk_version}."
                    )

                if validate_history:
                    # Validate existing record's audit chain
                    ok_ex, msg_ex = self.verify_audit_chain(existing)
                    if not ok_ex:
                        raise ValueError(f"Cannot save task: Existing persisted record has corrupted audit chain: {msg_ex}")

                    # Verify preservation of historical audit events BEFORE chain check on new record
                    # so historical deletion/truncation is explicitly surfaced.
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
                        raise ValueError(f"Cannot save task: Task record has invalid audit chain: {msg_self}")

                next_version = disk_version + 1
            else:
                if validate_history:
                    ok_self, msg_self = self.verify_audit_chain(task_record)
                    if not ok_self:
                        raise ValueError(f"Cannot save task: Task record has invalid audit chain: {msg_self}")
                next_version = task_record.get("version", 1)

            # Prepare copy with incremented version so failed I/O never leaves partial in-memory mutation
            payload_to_write = dict(task_record)
            payload_to_write["version"] = next_version

            # Atomic persistence via temp file + flush + fsync + os.replace
            tmp_name = f".tmp_{task_id}_{uuid.uuid4().hex[:8]}.tmp"
            tmp_path = os.path.join(self.storage_dir, tmp_name)
            try:
                with open(tmp_path, "w", encoding="utf-8") as f_tmp:
                    json.dump(payload_to_write, f_tmp, indent=2)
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

            # Commit version increment to caller's in-memory record only after atomic replace succeeds
            task_record["version"] = next_version

    def get_task(self, task_id: str, validate_integrity: bool = False) -> Optional[Dict[str, Any]]:
        """
        Retrieves task record by ID.
        Performs load-time validation: verifies JSON structure, task identity,
        and cryptographic audit chain when requested or during verification.
        Surfaces corruption explicitly.
        """
        self.validate_task_id(task_id)
        file_path = os.path.join(self.storage_dir, f"{task_id}.json")
        if not os.path.exists(file_path):
            return None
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

        if validate_integrity:
            ok, msg = self.verify_audit_chain(data)
            if not ok:
                raise ValueError(f"Corrupted task record: Audit chain verification failure in '{task_id}': {msg}")

        return data

    def list_tasks(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Lists recent tasks sorted by creation date descending. Exposes corrupted records explicitly."""
        tasks = []
        if not os.path.exists(self.storage_dir):
            return []

        for f in os.listdir(self.storage_dir):
            if f.endswith(".json") and not f.startswith(".tmp_"):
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
                            "corrupted": True
                        })
                        continue
                    tasks.append({
                        "task_id": data.get("task_id", tid_guess),
                        "created_at_iso": data.get("created_at_iso"),
                        "repo_id": data.get("repo_id"),
                        "task_prompt": data.get("task_prompt"),
                        "state": data.get("state"),
                        "risk_level": data.get("risk_classification", {}).get("level", "LOW"),
                        "target_file": data.get("target_file"),
                        "version": data.get("version", 1),
                        "lifecycle_outcome": data.get("lifecycle_outcome"),
                        "engineering_result": data.get("engineering_result"),
                        "applied_to_workspace": bool(data.get("applied_to_workspace", False)),
                        "success": data.get("state") == TaskState.COMPLETED and data.get("applied_to_workspace") is True
                    })
                except Exception as err:
                    tasks.append({
                        "task_id": tid_guess,
                        "state": "CORRUPTED",
                        "error": f"Failed to load task file: {str(err)}",
                        "_corrupted": True,
                        "corrupted": True
                    })

        tasks.sort(key=lambda x: x.get("created_at_iso") or "", reverse=True)
        return tasks[:limit]
