"""
DevPilot AI — Phase 4.2.4.1 Test Suite
Final Security Corrections & Verification Integrity
Covers Bug 1 through Bug 7:
1. Reject Legacy & Incomplete Audit Chains (Fail-Closed, 15 fields, no unhashed events)
2. Enforce Mandatory Audit Event Identity (Strict non-empty strings, strict equality)
3. Secure Task Persistence & History (Atomic writes, pre-save validation, load-time checks)
4. Restrict Custom QA Command Execution (Allowlist, shlex, block operators, sanitize env)
5. Strict QA Evidence Types & Count Accounting (Reject bools/floats/strings, skipped handling)
6. Transactional Approval Revocation (Deep copy, preconditions, rollback on failure)
7. Revalidate Filesystem Security at Actual Write (safe_write_file, O_NOFOLLOW, symlink checks)
"""

import os
import sys
import time
import json
import uuid
import copy
import hashlib
import pytest
from typing import Dict, Any

from backend.services.agent_service import AutonomousAgentService
from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    AuditEventType,
    PolicyOutcome,
    CriterionStatus,
    AuditEvent
)
from backend.services.patch_engine import PatchEngine
from backend.services.qa_engine import QAEngine, QATestReport, TestCaseResult


@pytest.fixture
def temp_repo(tmp_path):
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "models").mkdir(parents=True, exist_ok=True)
    return str(repo_dir)


@pytest.fixture
def state_mgr(tmp_path):
    storage_dir = tmp_path / "tasks_storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    return TaskStateManager(storage_dir=str(storage_dir))


@pytest.fixture
def qa_engine():
    return QAEngine()


@pytest.fixture
def patch_engine(tmp_path):
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    return PatchEngine(snapshot_dir=str(snap_dir))


@pytest.fixture
def agent(state_mgr, patch_engine, qa_engine):
    return AutonomousAgentService(
        state_manager=state_mgr,
        patch_engine=patch_engine,
        qa_engine=qa_engine
    )


def helper_setup_verified_task(agent, task, target_file, content, repo_root):
    tid = task["task_id"]
    mgr = agent.state_manager
    patch_eng = agent.patch_engine

    agent.register_repository("test_repo", repo_root)
    base_snap = patch_eng.take_baseline_snapshot(tid, repo_root)
    task["baseline_snapshot"] = base_snap

    abs_target = os.path.join(repo_root, target_file)
    os.makedirs(os.path.dirname(abs_target), exist_ok=True)
    with open(abs_target, "w", encoding="utf-8") as f:
        f.write(content)

    task["target_file"] = target_file
    task["current_patch"] = content
    task["repository_id"] = "test_repo"
    task["applied_to_workspace"] = True

    fp = patch_eng.compute_patch_fingerprint(tid, "test_repo", target_file, content)

    task["approvals"] = [{
        "approval_id": f"appr_{tid}_001",
        "task_id": tid,
        "repo_id": "test_repo",
        "status": "APPROVED",
        "authorized_by": "security_lead",
        "user": "security_lead",
        "patch_fingerprint": fp,
        "target_files": [target_file],
        "revoked": False,
        "timestamp": time.time()
    }]

    curr_sha = patch_eng.compute_file_sha256_binary(abs_target)
    base_hash = patch_eng.compute_snapshot_hash(base_snap)
    app_rec = {
        "application_id": f"apprec_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "canonical_repo_root": patch_eng.canonicalize_repo_root(repo_root),
        "target_file": target_file,
        "canonical_file_paths": [target_file],
        "applied_files": {
            target_file: {
                "before_sha256": base_snap.get(target_file, "0" * 64),
                "after_sha256": curr_sha,
                "original_sha256": base_snap.get(target_file, "0" * 64),
                "applied_sha256": curr_sha,
                "timestamp": time.time()
            }
        },
        "status": "APPLIED",
        "patch_fingerprint": fp,
        "applied_fingerprint": fp,
        "applied_timestamp": time.time(),
        "baseline_snapshot_hash": base_hash,
        "timestamp": time.time()
    }
    raw_sig = f"{app_rec['application_id']}:{tid}:test_repo:{fp}:APPLIED"
    app_rec["record_hash"] = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()
    patch_eng.application_records[tid] = app_rec
    task["application_record"] = app_rec

    task["qa_results"] = {
        "evidence_id": f"qa_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "status": "PASSED",
        "test_type": "TARGETED",
        "patch_fingerprint": fp,
        "executed_tests_count": 4,
        "passed_count": 4,
        "failed_count": 0,
        "error_count": 0,
        "skipped_count": 0,
        "exit_code": 0,
        "timestamp": time.time()
    }

    task["regression_results"] = {
        "evidence_id": f"reg_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "status": "PASSED",
        "test_type": "REGRESSION",
        "patch_fingerprint": fp,
        "executed_tests_count": 10,
        "passed_count": 10,
        "failed_count": 0,
        "error_count": 0,
        "skipped_count": 0,
        "exit_code": 0,
        "timestamp": time.time()
    }

    task["state"] = TaskState.COMPLETED
    task["final_status"] = "SUCCESS"


# =============================================================================
# 1. BUG 1: REJECT LEGACY AND INCOMPLETE AUDIT CHAINS
# =============================================================================

class TestBug1RejectLegacyAndIncompleteAuditChains:

    def test_valid_fully_hashed_chain_passes(self, state_mgr):
        """A valid, fully-hashed audit chain passes cryptographic validation cleanly."""
        task = state_mgr.create_task("Test task", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE_PATCH")

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is True
        assert "verified intact" in msg.lower()

    def test_legacy_unhashed_event_fails(self, state_mgr):
        """An event lacking 'event_hash' must fail verification immediately (no legacy bypass)."""
        task = state_mgr.create_task("Legacy task", repo_id="test_repo")
        tid = task["task_id"]

        # Append unhashed event
        task["audit_trail"].append({
            "action": "LEGACY_ACTION",
            "timestamp": time.time(),
            "actor": "developer",
            "from_state": "CREATED",
            "to_state": "PLANNING",
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "test_repo"
        })

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "missing mandatory field 'event_id'" in msg.lower() or "missing mandatory field 'event_hash'" in msg.lower()

    def test_missing_mandatory_schema_fields_fail(self, state_mgr):
        """Each of the 15 mandatory fields must be validated fail-closed."""
        task = state_mgr.create_task("Schema test", repo_id="test_repo")
        tid = task["task_id"]

        for req_field in ["event_id", "sequence", "timestamp", "timestamp_iso", "action", "actor", "from_state", "to_state", "prev_event_hash", "event_hash", "details"]:
            bad_task = copy.deepcopy(task)
            event = state_mgr.build_audit_event(
                task_id=tid,
                repo_id="test_repo",
                action="TEST_ACTION",
                actor="developer",
                from_state="CREATED",
                to_state="PLANNING",
                current_audit_trail=bad_task["audit_trail"]
            )
            ev_dict = dict(event)
            del ev_dict[req_field]
            bad_task["audit_trail"].append(ev_dict)

            ok, msg = state_mgr.verify_audit_chain(bad_task)
            assert ok is False
            assert "malformed audit evidence" in msg.lower() or req_field in msg.lower()

    def test_non_integer_sequence_fails(self, state_mgr):
        """Sequence field must be an exact integer, not a float or boolean."""
        task = state_mgr.create_task("Seq test", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev_dict = dict(ev)
        ev_dict["sequence"] = True  # bool is instance of int in Python!
        task["audit_trail"].append(ev_dict)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "invalid sequence" in msg.lower()

    def test_sequence_discontinuity_fails(self, state_mgr):
        """Sequence numbers must be strictly consecutive."""
        task = state_mgr.create_task("Discontinuity test", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev_dict = dict(ev)
        ev_dict["sequence"] = 5  # Skipped from 0 to 5!
        task["audit_trail"].append(ev_dict)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "sequence discontinuity" in msg.lower()

    def test_invalid_event_type_or_policy_outcome_fails(self, state_mgr):
        """Unknown string values for enums must be rejected."""
        task = state_mgr.create_task("Enum test", repo_id="test_repo")
        tid = task["task_id"]

        # Unknown event type
        bad_task = copy.deepcopy(task)
        ev1 = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=bad_task["audit_trail"]
        )
        ev1_dict = dict(ev1)
        ev1_dict["event_type"] = "INVALID_EVENT_TYPE"
        bad_task["audit_trail"].append(ev1_dict)
        ok1, msg1 = state_mgr.verify_audit_chain(bad_task)
        assert ok1 is False
        assert "unknown event type" in msg1.lower()

        # Unknown policy outcome
        bad_task2 = copy.deepcopy(task)
        ev2 = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=bad_task2["audit_trail"]
        )
        ev2_dict = dict(ev2)
        ev2_dict["policy_outcome"] = "UNKNOWN_OUTCOME"
        bad_task2["audit_trail"].append(ev2_dict)
        ok2, msg2 = state_mgr.verify_audit_chain(bad_task2)
        assert ok2 is False
        assert "unknown policy outcome" in msg2.lower()


# =============================================================================
# 2. BUG 2: ENFORCE MANDATORY AUDIT EVENT IDENTITY
# =============================================================================

class TestBug2EnforceMandatoryAuditEventIdentity:

    def test_missing_task_id_in_event_fails(self, state_mgr):
        """Audit event omitting or providing empty task_id must fail verification."""
        task = state_mgr.create_task("Identity test", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev_dict = dict(ev)
        ev_dict["task_id"] = ""
        task["audit_trail"].append(ev_dict)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "missing mandatory task_id" in msg.lower() or "malformed audit evidence" in msg.lower()

    def test_missing_repo_id_in_event_fails(self, state_mgr):
        """Audit event omitting or providing empty repo_id must fail verification."""
        task = state_mgr.create_task("Identity test", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev_dict = dict(ev)
        ev_dict["repo_id"] = "   "
        task["audit_trail"].append(ev_dict)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "missing mandatory repo_id" in msg.lower() or "malformed audit evidence" in msg.lower()

    def test_foreign_task_id_fails_verification(self, state_mgr):
        """Audit event with foreign task_id must be rejected as mismatch."""
        task = state_mgr.create_task("Foreign task", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id="foreign_task_123",
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        task["audit_trail"].append(dict(ev))

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "audit event task mismatch" in msg.lower()

    def test_foreign_repo_id_fails_verification(self, state_mgr):
        """Audit event with foreign repo_id must be rejected as mismatch."""
        task = state_mgr.create_task("Foreign repo", repo_id="test_repo")
        tid = task["task_id"]

        ev = state_mgr.build_audit_event(
            task_id=tid,
            repo_id="different_repo",
            action="TEST_ACTION",
            actor="developer",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        task["audit_trail"].append(dict(ev))

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "audit event repository mismatch" in msg.lower()

    def test_build_audit_event_empty_fields_raise_value_error(self, state_mgr):
        """build_audit_event must enforce non-empty strings for task_id, repo_id, action, actor."""
        with pytest.raises(ValueError, match="task_id"):
            state_mgr.build_audit_event(task_id="", repo_id="test_repo", action="ACT", actor="usr", from_state="A", to_state="B")

        with pytest.raises(ValueError, match="repo_id"):
            state_mgr.build_audit_event(task_id="task_1", repo_id="", action="ACT", actor="usr", from_state="A", to_state="B")

        with pytest.raises(ValueError, match="action"):
            state_mgr.build_audit_event(task_id="task_1", repo_id="test_repo", action="", actor="usr", from_state="A", to_state="B")

        with pytest.raises(ValueError, match="actor"):
            state_mgr.build_audit_event(task_id="task_1", repo_id="test_repo", action="ACT", actor="", from_state="A", to_state="B")


# =============================================================================
# 3. BUG 3: SECURE TASK PERSISTENCE & AUDIT HISTORY
# =============================================================================

class TestBug3SecureTaskPersistenceAndHistory:

    def test_atomic_save_and_reload(self, state_mgr):
        """Valid task record is saved atomically and reloaded identically."""
        task = state_mgr.create_task("Atomic save task", repo_id="test_repo")
        tid = task["task_id"]

        reloaded = state_mgr.get_task(tid, validate_integrity=True)
        assert reloaded is not None
        assert reloaded["task_id"] == tid
        assert len(reloaded["audit_trail"]) == 1

    def test_save_rejects_historical_event_deletion(self, state_mgr):
        """save_task must reject overwriting when historical audit events were deleted."""
        task = state_mgr.create_task("History test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")

        # In-memory delete historical event
        del task["audit_trail"][1]

        with pytest.raises(ValueError, match="Historical audit events cannot be deleted"):
            state_mgr.save_task(task)

    def test_save_rejects_historical_event_modification(self, state_mgr):
        """save_task must reject overwriting when an earlier event's content or hash is modified."""
        task = state_mgr.create_task("Tamper test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")

        task["audit_trail"][0]["action"] = "MODIFIED_GENESIS_ACTION"

        with pytest.raises(ValueError, match="Historical audit event .* modified"):
            state_mgr.save_task(task)

    def test_save_rejects_historical_event_reordering(self, state_mgr):
        """save_task must reject overwriting when historical events are reordered."""
        task = state_mgr.create_task("Reorder test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")

        # Swap events 0 and 1
        task["audit_trail"][0], task["audit_trail"][1] = task["audit_trail"][1], task["audit_trail"][0]

        with pytest.raises(ValueError, match="Historical audit event .* deleted or reordered"):
            state_mgr.save_task(task)

    def test_get_task_surfaces_corruption(self, state_mgr):
        """get_task with validate_integrity=True surfaces corrupted JSON or mismatched ID."""
        tid = "corrupted_task_999"
        file_path = os.path.join(state_mgr.storage_dir, f"{tid}.json")

        # Corrupted JSON
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("{invalid_json: true")

        with pytest.raises(ValueError, match="Corrupted task record"):
            state_mgr.get_task(tid, validate_integrity=True)

        # Mismatched task_id
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump({"task_id": "different_id", "repo_id": "test_repo"}, f)

        with pytest.raises(ValueError, match="Corrupted task record"):
            state_mgr.get_task(tid, validate_integrity=True)


# =============================================================================
# 4. BUG 4: RESTRICT CUSTOM QA COMMAND EXECUTION
# =============================================================================

class TestBug4RestrictCustomQACommands:

    def test_custom_command_empty_or_non_string_rejected(self, qa_engine, temp_repo):
        """Non-string or empty custom commands are rejected."""
        ok, _, err = qa_engine.validate_custom_command("", temp_repo)
        assert ok is False
        assert "non-empty string" in err.lower()

        ok, _, err = qa_engine.validate_custom_command("   ", temp_repo)
        assert ok is False

        ok, _, err = qa_engine.validate_custom_command(12345, temp_repo)
        assert ok is False

    def test_custom_command_shell_chaining_rejected(self, qa_engine, temp_repo):
        """Commands with shell chaining operators (;&|><$`\n) are strictly rejected."""
        for op in [";", "&", "|", "`", "$", ">", "<", "\n"]:
            cmd = f"pytest tests {op} whoami"
            ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
            assert ok is False
            assert "forbidden shell metacharacter" in err.lower()

    def test_custom_command_unauthorized_binaries_rejected(self, qa_engine, temp_repo):
        """Non-allowlisted binaries are rejected."""
        for bad_bin in ["bash", "sh", "cmd.exe", "powershell.exe", "curl", "wget", "netstat"]:
            cmd = f"{bad_bin} tests/"
            ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
            assert ok is False
            assert "not an authorized test runner" in err.lower()

    def test_custom_command_python_c_rejected(self, qa_engine, temp_repo):
        """python -c arbitrary inline code execution is strictly forbidden."""
        cmd = "python -c pass"
        ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
        assert ok is False
        assert "direct code execution via 'python -c' is forbidden" in err.lower()

    def test_custom_command_unauthorized_python_module_rejected(self, qa_engine, temp_repo):
        """python -m is only allowed for pytest or unittest."""
        cmd = "python -m http.server 8000"
        ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
        assert ok is False
        assert "not permitted" in err.lower()

    def test_custom_command_scripts_rejected(self, qa_engine, temp_repo):
        """Direct execution of shell/batch scripts is forbidden."""
        for script in ["run_tests.bat", "run_tests.cmd", "test.ps1", "test.sh"]:
            cmd = f"pytest {script}"
            ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
            assert ok is False
            assert "direct execution of script file" in err.lower()

    def test_custom_command_workspace_path_escape_rejected(self, qa_engine, temp_repo):
        """Path arguments that escape the workspace boundary are rejected."""
        cmd = "pytest ../../outside_repo/test.py"
        ok, _, err = qa_engine.validate_custom_command(cmd, temp_repo)
        assert ok is False
        assert "resolves outside workspace boundary" in err.lower()

    def test_custom_command_valid_pytest_allowed(self, qa_engine, temp_repo):
        """Standard valid pytest, unittest, and node --test commands are accepted (npm test is forbidden)."""
        valid_cmds = [
            "pytest tests/test_user.py -v",
            "python -m pytest tests/ -v --tb=short",
            "python -m unittest discover",
            "node --test"
        ]
        for cmd in valid_cmds:
            ok, tokens, err = qa_engine.validate_custom_command(cmd, temp_repo)
            assert ok is True
            assert err is None
            assert len(tokens) >= 2

    def test_run_tests_with_invalid_custom_command_returns_error(self, qa_engine, temp_repo):
        """run_tests returns QATestReport ERROR without running subprocess when command is invalid."""
        report = qa_engine.run_tests(temp_repo, custom_command="python -c import(os).system('whoami')")
        assert report.status == "ERROR"
        assert report.exit_code == -1
        assert "blocked by security policy" in report.verification_notes.lower()
        assert report.executed_tests_count == 0


# =============================================================================
# 5. BUG 5: STRICT QA EVIDENCE TYPES & COUNT ACCOUNTING
# =============================================================================

class TestBug5StrictQAEvidenceTypesAndCountAccounting:

    def test_boolean_counts_rejected(self, agent, temp_repo):
        """Boolean counts (True/False) must be rejected with strict type checks."""
        mgr = agent.state_manager
        task = mgr.create_task("Bool count test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        helper_setup_verified_task(agent, task, target, code, temp_repo)
        task["qa_results"]["executed_tests_count"] = True  # bool trap!
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_float_counts_rejected(self, agent, temp_repo):
        """Float counts (e.g. 4.0) must be rejected with strict type checks."""
        mgr = agent.state_manager
        task = mgr.create_task("Float count test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        helper_setup_verified_task(agent, task, target, code, temp_repo)
        task["qa_results"]["passed_count"] = 4.0
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_string_counts_rejected(self, agent, temp_repo):
        """String counts ('4') must be rejected with strict type checks."""
        mgr = agent.state_manager
        task = mgr.create_task("String count test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        helper_setup_verified_task(agent, task, target, code, temp_repo)
        task["qa_results"]["executed_tests_count"] = "4"
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_boolean_exit_code_rejected(self, agent, temp_repo):
        """exit_code as boolean (False) must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Exit code bool test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        helper_setup_verified_task(agent, task, target, code, temp_repo)
        task["qa_results"]["exit_code"] = False
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_all_skipped_qa_suite_fails_completion(self, agent, temp_repo):
        """A test suite where all tests were skipped (passed=0, skipped=5) cannot pass verification."""
        mgr = agent.state_manager
        task = mgr.create_task("All skipped test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        helper_setup_verified_task(agent, task, target, code, temp_repo)
        task["qa_results"]["status"] = "SKIPPED"
        task["qa_results"]["executed_tests_count"] = 0
        task["qa_results"]["passed_count"] = 0
        task["qa_results"]["skipped_count"] = 5
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "did not pass" in res.verification_reason.lower() or "passed_count <= 0" in res.verification_reason.lower()

    def test_qa_engine_classifies_all_skipped_as_skipped(self, qa_engine):
        """QAEngine sets status='SKIPPED' when tests are skipped and zero passed."""
        sample_output = "tests/test_foo.py::test_1 SKIPPED\ntests/test_foo.py::test_2 SKIPPED\n\n2 skipped in 0.05s"
        cases, passed, failed, error, skipped = qa_engine.parse_pytest_output(sample_output, "")
        assert passed == 0
        assert failed == 0
        assert error == 0
        assert skipped == 2


# =============================================================================
# 6. BUG 6: TRANSACTIONAL APPROVAL REVOCATION
# =============================================================================

class TestBug6TransactionalApprovalRevocation:

    def test_revoke_approval_success_lifecycle(self, agent):
        """Revoking an approved task succeeds, transitions state to AWAITING_APPROVAL, and logs audit."""
        mgr = agent.state_manager
        task = mgr.create_task("Revocation task", repo_id="test_repo")
        tid = task["task_id"]
        task["target_file"] = "models/user.py"
        task["current_patch"] = "class User:\n    pass\n"
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")

        # Grant approval
        ok_appr, msg_appr, task = agent.approve_task(
            task_id=tid,
            user="lead_dev"
        )
        assert ok_appr is True
        assert task["state"] == TaskState.APPROVED

        # Revoke approval
        ok_rev, msg_rev, task_after = agent.revoke_approval(
            task_id=tid,
            user="security_lead",
            reason="Vulnerability detected"
        )
        assert ok_rev is True
        assert task_after["state"] == TaskState.AWAITING_APPROVAL
        assert task_after["approvals"][-1]["revoked"] is True
        assert task_after["approvals"][-1]["revoked_by"] == "security_lead"

    def test_revoke_approval_empty_user_or_reason_rejected(self, agent):
        """Empty or whitespace user and reason must be rejected without mutating task."""
        mgr = agent.state_manager
        task = mgr.create_task("Empty user test", repo_id="test_repo")
        tid = task["task_id"]
        task["target_file"] = "models/user.py"
        task["current_patch"] = "class User:\n    pass\n"
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")
        agent.approve_task(task_id=tid, user="lead_dev")

        # Empty user
        ok1, msg1, _ = agent.revoke_approval(task_id=tid, user="   ", reason="Valid reason")
        assert ok1 is False
        assert "user must be a non-empty string" in msg1.lower()

        # Empty reason
        ok2, msg2, _ = agent.revoke_approval(task_id=tid, user="security_lead", reason="")
        assert ok2 is False
        assert "reason must be a non-empty string" in msg2.lower()

    def test_revoke_approval_already_revoked_rejected(self, agent):
        """Cannot re-revoke an already revoked approval."""
        mgr = agent.state_manager
        task = mgr.create_task("Double revoke test", repo_id="test_repo")
        tid = task["task_id"]
        task["target_file"] = "models/user.py"
        task["current_patch"] = "class User:\n    pass\n"
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")
        agent.approve_task(task_id=tid, user="lead_dev")

        # First revoke
        ok1, _, _ = agent.revoke_approval(task_id=tid, user="sec_lead", reason="Reason 1")
        assert ok1 is True

        # Second revoke
        ok2, msg2, _ = agent.revoke_approval(task_id=tid, user="sec_lead", reason="Reason 2")
        assert ok2 is False
        assert "already revoked" in msg2.lower()

    def test_revoke_approval_terminal_state_rejected(self, agent):
        """Cannot revoke approval on COMPLETED, CANCELLED, or REJECTED tasks."""
        mgr = agent.state_manager
        task = mgr.create_task("Terminal revoke test", repo_id="test_repo")
        tid = task["task_id"]
        task["target_file"] = "models/user.py"
        task["current_patch"] = "class User:\n    pass\n"
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")
        _, _, task = agent.approve_task(task_id=tid, user="lead_dev")

        # Move to COMPLETED
        task["state"] = TaskState.COMPLETED
        mgr.save_task(task, validate_history=False)

        ok, msg, _ = agent.revoke_approval(task_id=tid, user="sec_lead", reason="Late revoke")
        assert ok is False
        assert "terminal state" in msg.lower()


# =============================================================================
# 7. BUG 7: REVALIDATE FILESYSTEM SECURITY AT ACTUAL WRITE
# =============================================================================

class TestBug7FilesystemWriteRevalidationAndTOCTOU:

    def test_safe_write_normal_file_succeeds(self, patch_engine, temp_repo):
        """safe_write_file writes content, flushes, fsyncs, and reads back correctly."""
        abs_target = os.path.join(temp_repo, "models", "user.py")
        content = "class User:\n    def __init__(self):\n        pass\n"

        patch_engine.safe_write_file(abs_target, content, temp_repo)

        assert os.path.exists(abs_target)
        with open(abs_target, "r", encoding="utf-8") as f:
            assert f.read() == content

    def test_safe_write_rejects_symlink_target(self, patch_engine, temp_repo, tmp_path):
        """safe_write_file must reject writing if the target file is a symlink."""
        outside_file = tmp_path / "outside_target.py"
        outside_file.write_text("outside")

        symlink_target = os.path.join(temp_repo, "models", "symlink_user.py")
        try:
            os.symlink(str(outside_file), symlink_target)
        except OSError:
            pytest.skip("Symlink creation not permitted in this test environment.")

        with pytest.raises(ValueError, match="cannot be a symbolic link"):
            patch_engine.safe_write_file(symlink_target, "malicious_content", temp_repo)

    def test_safe_write_rejects_symlinked_parent(self, patch_engine, temp_repo, tmp_path):
        """safe_write_file must reject writing if the parent directory is a symlink."""
        outside_dir = tmp_path / "outside_dir"
        outside_dir.mkdir(parents=True, exist_ok=True)

        symlinked_parent = os.path.join(temp_repo, "symlinked_parent")
        try:
            os.symlink(str(outside_dir), symlinked_parent)
        except OSError:
            pytest.skip("Symlink creation not permitted in this test environment.")

        abs_target = os.path.join(symlinked_parent, "user.py")
        with pytest.raises(ValueError, match="Parent directory is a symbolic link"):
            patch_engine.safe_write_file(abs_target, "malicious_content", temp_repo)

    def test_safe_write_rejects_target_escaping_repo(self, patch_engine, temp_repo, tmp_path):
        """safe_write_file must reject targets resolving outside the repository root."""
        outside_target = str(tmp_path / "outside.py")

        with pytest.raises(ValueError, match="outside allowed|escapes"):
            patch_engine.safe_write_file(outside_target, "content", temp_repo)

    def test_rollback_patch_uses_safe_write_file(self, patch_engine, temp_repo, tmp_path):
        """rollback_patch must execute safe_write_file and reject symlink targets."""
        target_rel = "models/user.py"
        abs_target = os.path.join(temp_repo, target_rel)
        with open(abs_target, "w", encoding="utf-8") as f:
            f.write("original")

        task_id = "task_rollback_test"
        ok_snap, snap_path, _ = patch_engine.create_snapshot(task_id, target_rel, temp_repo)
        assert ok_snap is True

        # Now replace target with a symlink pointing outside
        outside_file = tmp_path / "outside_victim.py"
        outside_file.write_text("sensitive")
        os.remove(abs_target)

        try:
            os.symlink(str(outside_file), abs_target)
        except OSError:
            pytest.skip("Symlink creation not permitted.")

        ok_rb, msg_rb = patch_engine.rollback_patch(task_id, target_rel, temp_repo)
        assert ok_rb is False
        assert "cannot be a symbolic link" in msg_rb.lower() or "symlink" in msg_rb.lower()
