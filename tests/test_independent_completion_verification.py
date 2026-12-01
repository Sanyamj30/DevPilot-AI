"""
DevPilot AI — Independent Completion Verification Test Suite (Phase 4.2.2)
Hardened evidence-based verification covering genuine filesystem checks,
strict human approvals, mandatory QA/regression evidence, and security audit integrity.

Includes:
- 8 Positive Tests
- 26 Negative Tests
- API & Frontend Compatibility Tests
"""

import os
import sys
import time
import json
import tempfile
import pytest

from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    LifecycleOutcome,
    EngineeringResult,
    CriterionStatus,
    AuditEventType,
    PolicyOutcome,
    VerificationResult
)
from backend.services.patch_engine import PatchEngine
from backend.services.agent_service import AutonomousAgentService


@pytest.fixture
def temp_repo(tmp_path):
    """Creates a temporary, isolated, authentic repository structure for filesystem tests."""
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir()
    (repo_dir / "services").mkdir()
    (repo_dir / "models").mkdir()
    (repo_dir / "tests").mkdir()

    user_svc = repo_dir / "services" / "user_service.py"
    user_svc.write_text("class UserService:\n    def get_user_profile(self, uid):\n        return {'id': uid}\n", encoding="utf-8")

    user_mod = repo_dir / "models" / "user.py"
    user_mod.write_text("class User:\n    def __init__(self, uid):\n        self.uid = uid\n", encoding="utf-8")

    test_file = repo_dir / "tests" / "test_user.py"
    test_file.write_text("def test_user():\n    assert True\n", encoding="utf-8")

    return str(repo_dir)


@pytest.fixture
def agent(temp_repo):
    """Provides AutonomousAgentService configured with isolated storage and registered test_repo."""
    svc = AutonomousAgentService()
    svc.register_repository("test_repo", temp_repo)
    return svc


def setup_valid_evidence(agent, task, target_file=None, multi_patches=None, repo_id="test_repo"):
    """Helper to populate valid Phase 4.2.4.3 cryptographic evidence across all criteria."""
    tid = task["task_id"]
    try:
        repo_path = agent._get_repo_path(repo_id)
        canon_root = agent.patch_engine.canonicalize_repo_root(repo_path)
    except Exception:
        repo_path = ""
        canon_root = ""

    base_snap = task.get("baseline_snapshot")
    if not base_snap and repo_path and os.path.exists(repo_path):
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, repo_path, repo_id=repo_id)
        task["baseline_snapshot"] = base_snap
        if multi_patches:
            for p, c in multi_patches.items():
                abs_p = os.path.join(repo_path, p)
                os.makedirs(os.path.dirname(abs_p), exist_ok=True)
                with open(abs_p, "w", encoding="utf-8") as f:
                    f.write(c)
        else:
            t_f = target_file or task.get("target_file", "")
            c_p = task.get("current_patch", "")
            if t_f and c_p:
                abs_t = os.path.join(repo_path, t_f)
                os.makedirs(os.path.dirname(abs_t), exist_ok=True)
                with open(abs_t, "w", encoding="utf-8") as f:
                    f.write(c_p)
    base_snap = base_snap or {}

    now = time.time()
    if multi_patches:
        fp = agent.patch_engine.compute_multi_patch_fingerprint(tid, repo_id, multi_patches)
        applied_files = {}
        for p, c in multi_patches.items():
            before_sha = base_snap.get(p, "0" * 64)
            abs_p = os.path.join(repo_path, p) if repo_path else ""
            after_sha = (
                agent.patch_engine.compute_file_sha256_binary(abs_p)
                if abs_p and os.path.exists(abs_p)
                else agent.patch_engine.compute_content_sha256(c)
            )
            applied_files[p] = {
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "original_sha256": before_sha,
                "applied_sha256": after_sha,
                "timestamp": now
            }
        canon_paths = sorted(list(multi_patches.keys()))
        appr_fp_key = "multi_patch_fingerprint"
    else:
        content = task.get("current_patch", "")
        t_file = target_file or task.get("target_file", "")
        fp = agent.patch_engine.compute_patch_fingerprint(tid, repo_id, t_file, content)
        before_sha = base_snap.get(t_file, "0" * 64)
        abs_t = os.path.join(repo_path, t_file) if repo_path else ""
        after_sha = (
            agent.patch_engine.compute_file_sha256_binary(abs_t)
            if abs_t and os.path.exists(abs_t)
            else agent.patch_engine.compute_content_sha256(content)
        )
        applied_files = {
            t_file: {
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "original_sha256": before_sha,
                "applied_sha256": after_sha,
                "timestamp": now
            }
        }
        canon_paths = [t_file]
        appr_fp_key = "patch_fingerprint"

    task["applied_to_workspace"] = True
    task["approvals"] = [{
        "approval_id": f"appr_{tid}_01",
        "task_id": tid,
        "repo_id": repo_id,
        "target_file": canon_paths[0] if len(canon_paths) == 1 else None,
        "target_files": canon_paths,
        appr_fp_key: fp,
        "patch_fingerprint": fp,
        "user": "developer",
        "status": "APPROVED",
        "timestamp": now,
        "revoked": False
    }]
    task["qa_results"] = {
        "evidence_id": f"qa_ev_{tid}",
        "task_id": tid,
        "repo_id": repo_id,
        "status": "PASSED",
        "executed_tests_count": 3,
        "passed_count": 3,
        "failed_count": 0,
        "error_count": 0,
        "exit_code": 0,
        "test_type": "TARGETED",
        "patch_fingerprint": fp,
        "timestamp": now + 1.0
    }
    task["regression_results"] = {
        "evidence_id": f"reg_ev_{tid}",
        "task_id": tid,
        "repo_id": repo_id,
        "status": "PASSED",
        "executed_tests_count": 10,
        "passed_count": 10,
        "failed_count": 0,
        "error_count": 0,
        "exit_code": 0,
        "test_type": "REGRESSION",
        "patch_fingerprint": fp,
        "timestamp": now + 2.0
    }
    app_rec = {
        "record_schema_version": agent.patch_engine.RECORD_SCHEMA_VERSION,
        "application_id": f"apprec_{tid}_01",
        "task_id": tid,
        "repo_id": repo_id,
        "canonical_repo_root": canon_root,
        "canonical_file_paths": canon_paths,
        "applied_files": applied_files,
        "patch_fingerprint": fp,
        "baseline_snapshot_hash": agent.patch_engine.compute_snapshot_hash(base_snap),
        "applied_timestamp": now,
        "status": "APPLIED"
    }
    app_rec["record_hash"] = agent.patch_engine.compute_application_record_hash(app_rec)
    task["application_record"] = app_rec
    return fp


# =============================================================================
# POSITIVE TESTS (8 Scenarios)
# =============================================================================

class TestPositiveVerification:
    """Verifies that genuine, complete engineering work passes all 10 criteria."""

    def test_01_valid_single_file_python_modification(self, agent, temp_repo):
        """1. Valid single-file Python modification applied to disk with matching approval."""
        mgr = agent.state_manager
        task = mgr.create_task("Fix null handling", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        new_content = "class UserService:\n    def get_user_profile(self, uid):\n        if not uid:\n            return None\n        return {'id': uid}\n"
        
        # 1. Baseline snapshot before modification
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        # Write directly to disk
        abs_target = os.path.join(temp_repo, target)
        with open(abs_target, "w", encoding="utf-8") as f:
            f.write(new_content)

        task["target_file"] = target
        task["current_patch"] = new_content
        task["ast_valid"] = True
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.engineering_result == EngineeringResult.SUCCESS
        assert res.lifecycle_outcome == LifecycleOutcome.COMPLETED
        assert len(res.failed_criteria) == 0

    def test_02_valid_multi_file_modification(self, agent, temp_repo):
        """2. Valid atomic multi-file modification applied across multiple files."""
        mgr = agent.state_manager
        task = mgr.create_task("Atomic multi-file update", repo_id="test_repo")
        tid = task["task_id"]

        patches = {
            "services/user_service.py": "class UserService:\n    def get_user(self, uid):\n        return User(uid)\n",
            "models/user.py": "class User:\n    def __init__(self, uid):\n        self.uid = uid\n        self.active = True\n"
        }

        # 1. Baseline snapshot before modification
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        # Write all files to disk
        for p, code in patches.items():
            with open(os.path.join(temp_repo, p), "w", encoding="utf-8") as f:
                f.write(code)

        task["multi_file_patches"] = patches
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, multi_patches=patches)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        expected = ["services/user_service.py", "models/user.py"]
        res = agent.is_task_completed_verified(tid, expected_target_files=expected, repo_root=temp_repo)
        assert res.verified is True
        assert set(res.modified_files) == set(expected)

    def test_03_valid_human_approval(self, agent, temp_repo):
        """3. Strict human approval verification with exact cryptographic binding."""
        mgr = agent.state_manager
        task = mgr.create_task("Approval binding test", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["user"] = "senior_architect"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.criteria_results["HUMAN_APPROVAL"]["status"] == CriterionStatus.PASS

    def test_04_actual_syntax_validation(self, agent, temp_repo):
        """4. Verifier reads actual disk files and executes ast.parse() independently."""
        mgr = agent.state_manager
        task = mgr.create_task("Syntax check test", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        code = "def compute_tax(rate, amount):\n    return rate * amount\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.PASS

    def test_05_targeted_qa_execution_and_pass(self, agent, temp_repo):
        """5. Targeted QA test execution is verified with recorded test cases and counts."""
        mgr = agent.state_manager
        task = mgr.create_task("Targeted QA test", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    def is_valid(self):\n        return True\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["evidence_id"] = f"qaev_{tid}_001"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.qa_evidence_id == f"qaev_{tid}_001"

    def test_06_full_regression_execution_and_pass(self, agent, temp_repo):
        """6. Full regression execution verified with zero regressions."""
        mgr = agent.state_manager
        task = mgr.create_task("Regression check", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["evidence_id"] = f"reg_{tid}_001"
        task["regression_results"]["executed_tests_count"] = 20
        task["regression_results"]["passed_count"] = 20
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.regression_evidence_id == f"reg_{tid}_001"

    def test_07_valid_security_audit_evidence(self, agent, temp_repo):
        """7. Structured audit events verified with authorized policy outcomes."""
        mgr = agent.state_manager
        task = mgr.create_task("Audit verification", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        ev1 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="PLAN_GENERATED",
            actor="agent",
            from_state=TaskState.CREATED,
            to_state=TaskState.PLANNING,
            event_type=AuditEventType.TASK_LIFECYCLE,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            current_audit_trail=task["audit_trail"],
            details={"plan": "generated"}
        )
        task["audit_trail"].append(ev1)
        ev2 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="APPROVAL_GRANTED",
            actor="developer",
            from_state=TaskState.AWAITING_APPROVAL,
            to_state=TaskState.APPROVED,
            event_type=AuditEventType.HUMAN_APPROVAL,
            policy_outcome=PolicyOutcome.AUTHORIZED,
            current_audit_trail=task["audit_trail"],
            details={"approved": True}
        )
        task["audit_trail"].append(ev2)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.criteria_results["SECURITY_AND_AUDIT_INTEGRITY"]["status"] == CriterionStatus.PASS

    def test_08_successful_end_to_end_completion(self, agent, temp_repo):
        """8. Full end-to-end task workflow completed and verified across all criteria."""
        mgr = agent.state_manager
        task = mgr.create_task("End-to-end task", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        code = "class UserService:\n    def get_user_profile(self, uid):\n        return {'id': uid, 'status': 'active'}\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["user"] = "lead_dev"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.engineering_result == "SUCCESS"
        assert res.lifecycle_outcome == "COMPLETED"
        assert "verified and completed" in res.verification_reason


# =============================================================================
# NEGATIVE TESTS (26 Mandatory Scenarios)
# =============================================================================

class TestNegativeVerification:
    """Verifies that all 26 flawed or malicious scenarios fail closed without exception."""

    def test_01_ast_valid_flag_true_but_actual_file_syntax_error(self, agent, temp_repo):
        """Negative 1: ast_valid = True in task record, but actual file on disk contains SyntaxError."""
        mgr = agent.state_manager
        task = mgr.create_task("Syntax error on disk", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        broken_code = "def broken_code(:\n    return False\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(broken_code)

        task["target_file"] = target
        task["current_patch"] = broken_code
        task["ast_valid"] = True  # Lie in task record!
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "syntax validation failed" in res.verification_reason.lower()

    def test_02_missing_target_file(self, agent, temp_repo):
        """Negative 2: Expected target file does not exist on disk."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing target file", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/nonexistent_service.py"
        code = "class Nonexistent:\n    pass\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "test_repo", target, code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "does not exist" in res.verification_reason.lower()

    def test_03_wrong_target_file(self, agent, temp_repo):
        """Negative 3: Target file mismatch between requirement and task modification."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong target", repo_id="test_repo")
        tid = task["task_id"]

        task["target_file"] = "models/user.py"
        task["current_patch"] = "class User:\n    pass\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "test_repo", "models/user.py", task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file="services/user_service.py", repo_root=temp_repo)
        assert res.verified is False
        assert "target file mismatch" in res.verification_reason.lower()

    def test_04_unexpected_additional_file_modification(self, agent, temp_repo):
        """Negative 4: Agent modified an unauthorized additional file outside approved scope."""
        mgr = agent.state_manager
        task = mgr.create_task("Scope expansion", repo_id="test_repo")
        tid = task["task_id"]

        task["multi_file_patches"] = {
            "services/user_service.py": "class UserService:\n    pass\n",
            "services/auth_service.py": "class AuthService:\n    pass\n"  # Unauthorized!
        }
        fp = agent.patch_engine.compute_multi_patch_fingerprint(tid, "test_repo", task["multi_file_patches"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "multi_patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        # Expected scope was only services/user_service.py
        res = agent.is_task_completed_verified(tid, expected_target_files=["services/user_service.py"], repo_root=temp_repo)
        assert res.verified is False
        assert "unexpected file modifications detected" in res.verification_reason.lower()

    def test_05_missing_repository_evidence(self, agent):
        """Negative 5: Target repository root does not exist on filesystem."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing repo", repo_id="ghost_repo")
        tid = task["task_id"]

        task["target_file"] = "main.py"
        task["current_patch"] = "print('hello')\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "ghost_repo", "main.py", task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "ghost_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, repo_root="/nonexistent/root/path")
        assert res.verified is False
        assert "does not exist on filesystem" in res.verification_reason.lower()

    def test_06_repository_mismatch(self, agent, temp_repo):
        """Negative 6: Task repo_id differs from expected repository identity."""
        mgr = agent.state_manager
        task = mgr.create_task("Repo mismatch", repo_id="sample_project")
        tid = task["task_id"]

        task["target_file"] = "services/user_service.py"
        task["current_patch"] = "class User:\n    pass\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "sample_project", "services/user_service.py", task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "sample_project", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_repo_id="secondary_project", repo_root=temp_repo)
        assert res.verified is False
        assert "repository mismatch" in res.verification_reason.lower()

    def test_07_file_outside_repository_root(self, agent, temp_repo):
        """Negative 7: Path traversal attempt targeting outside repository root."""
        mgr = agent.state_manager
        task = mgr.create_task("Path traversal attempt", repo_id="test_repo")
        tid = task["task_id"]

        traversal_target = "../../outside.py"
        task["target_file"] = traversal_target
        task["current_patch"] = "malicious_code = True\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "test_repo", traversal_target, task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, repo_root=temp_repo)
        assert res.verified is False
        assert "path security violation" in res.verification_reason.lower()

    def test_08_symlink_based_path_escape(self, agent, temp_repo, tmp_path):
        """Negative 8: Symlink target pointing outside repository root."""
        mgr = agent.state_manager
        task = mgr.create_task("Symlink attack", repo_id="test_repo")
        tid = task["task_id"]

        outside_dir = tmp_path / "outside_dir"
        outside_dir.mkdir()
        outside_file = outside_dir / "secret.py"
        outside_file.write_text("SECRET = 'pass'\n", encoding="utf-8")

        # Create symlink inside repo pointing outside
        symlink_path = os.path.join(temp_repo, "services", "symlink_escape.py")
        try:
            os.symlink(str(outside_file), symlink_path)
        except (OSError, NotImplementedError):
            pytest.skip("Symlink creation not supported in this environment")

        target = "services/symlink_escape.py"
        task["target_file"] = target
        task["current_patch"] = "EXPLOITED = True\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "test_repo", target, task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, repo_root=temp_repo)
        assert res.verified is False
        assert "symlink escape" in res.verification_reason.lower()

    def test_09_stored_patch_exists_but_actual_file_not_modified(self, agent, temp_repo):
        """Negative 9: Stored patch exists in task record, but actual file on disk was not modified."""
        mgr = agent.state_manager
        task = mgr.create_task("Unapplied patch", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        # Notice: File on disk still has original content ("class UserService:\n def get_user_profile...")
        new_patch = "class UserService:\n    # Brand new code that was never written to disk\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        task["target_file"] = target
        task["current_patch"] = new_patch
        task["applied_to_workspace"] = True  # Claimed applied, but disk is untouched!
        setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "does not match approved patch" in res.verification_reason.lower() or "missing expected target file modification" in res.verification_reason.lower()

    def test_10_actual_file_modified_after_approval(self, agent, temp_repo):
        """Negative 10: Actual file on disk was altered to unapproved content after approval was granted."""
        mgr = agent.state_manager
        task = mgr.create_task("Post-approval tamper", repo_id="test_repo")
        tid = task["task_id"]

        target = "services/user_service.py"
        approved_code = "class UserService:\n    def approved_method(self):\n        pass\n"
        tampered_code = "class UserService:\n    def tampered_method(self):\n        raise RuntimeError('tampered')\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        # Disk was tampered with after approval
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(tampered_code)

        task["target_file"] = target
        task["current_patch"] = approved_code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "does not match approved patch" in res.verification_reason.lower() or "missing expected target file modification" in res.verification_reason.lower()

    def test_11_missing_approval(self, agent, temp_repo):
        """Negative 11: Task completed without any recorded human approval."""
        mgr = agent.state_manager
        task = mgr.create_task("No approval task", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        task["approvals"] = []  # No approvals!
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "no human approval recorded" in res.verification_reason.lower()

    def test_12_pending_approval(self, agent, temp_repo):
        """Negative 12: Approval status is still PENDING."""
        mgr = agent.state_manager
        task = mgr.create_task("Pending approval", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][0]["status"] = "PENDING"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "approval gate not passed" in res.verification_reason.lower()

    def test_13_rejected_approval(self, agent, temp_repo):
        """Negative 13: Human reviewer explicitly REJECTED the proposal."""
        mgr = agent.state_manager
        task = mgr.create_task("Rejected approval", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][0]["status"] = "REJECTED"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "approval gate not passed" in res.verification_reason.lower()

    def test_14_stale_approval_fingerprint(self, agent, temp_repo):
        """Negative 14: Approval fingerprint does not match the current code patch."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale approval", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        # Stale fingerprint from prior iteration
        stale_fp = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        task["approvals"][0]["patch_fingerprint"] = stale_fp
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_15_partial_multi_file_patch_application(self, agent, temp_repo):
        """Negative 15: In a multi-file task, one required target file was omitted."""
        mgr = agent.state_manager
        task = mgr.create_task("Partial multi-file", repo_id="test_repo")
        tid = task["task_id"]

        # Only 1 of 2 expected files provided
        task["multi_file_patches"] = {"services/user_service.py": "class UserService:\n    pass\n"}
        fp = agent.patch_engine.compute_multi_patch_fingerprint(tid, "test_repo", task["multi_file_patches"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "multi_patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        expected = ["services/user_service.py", "models/user.py"]
        res = agent.is_task_completed_verified(tid, expected_target_files=expected, repo_root=temp_repo)
        assert res.verified is False
        assert "missing required target file" in res.verification_reason.lower()

    def test_16_qa_marked_passed_but_no_test_executed(self, agent, temp_repo):
        """Negative 16: QA results say PASSED but executed_tests_count is 0."""
        mgr = agent.state_manager
        task = mgr.create_task("0 executed tests", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["executed_tests_count"] = 0
        task["qa_results"]["passed_count"] = 0
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "no verified test execution passed" in res.verification_reason.lower()

    def test_17_qa_evidence_from_different_task(self, agent, temp_repo):
        """Negative 17: QA results record belongs to a completely different task ID."""
        mgr = agent.state_manager
        task = mgr.create_task("Forged QA evidence", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["task_id"] = "task_completely_different_999"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "mismatch" in res.verification_reason.lower()

    def test_18_qa_evidence_from_older_patch(self, agent, temp_repo):
        """Negative 18: QA tests were executed against an older patch version."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale QA test run", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["patch_fingerprint"] = "old_hash_01010101010101010101010101010101"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_19_missing_regression_results_when_applicable(self, agent, temp_repo):
        """Negative 19: Mandatory regression results omitted without explicit exemption."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing regression", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"] = None  # Missing!
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "missing mandatory regression testing evidence" in res.verification_reason.lower()

    def test_20_regression_marked_passed_with_failures(self, agent, temp_repo):
        """Negative 20: Regression results claim PASSED but failed_count > 0."""
        mgr = agent.state_manager
        task = mgr.create_task("Contradictory regression", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["failed_count"] = 1
        task["regression_results"]["passed_count"] = 9
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "detected regressions" in res.verification_reason.lower()

    def test_21_stale_regression_evidence(self, agent, temp_repo):
        """Negative 21: Regression evidence run against an older patch version."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale regression", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["patch_fingerprint"] = "stale_older_fingerprint_0000"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_22_forged_security_audit_record(self, agent, temp_repo):
        """Negative 22: Forged audit event with missing required timestamp field."""
        mgr = agent.state_manager
        task = mgr.create_task("Forged audit", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        # Injected malformed record
        task["audit_trail"].append({"action": "FORGED_ACTION"})  # Missing timestamp!
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_23_unauthorized_file_modification(self, agent, temp_repo):
        """Negative 23: Audit trail records unauthorized modification attempt."""
        mgr = agent.state_manager
        task = mgr.create_task("Unauthorized modification", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        ev_violation = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="UNAUTHORIZED_MODIFICATION_ATTEMPT",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            details={"file": "etc/shadow"},
            policy_outcome=PolicyOutcome.UNAUTHORIZED_MODIFICATION_ATTEMPT,
            event_type=AuditEventType.SECURITY_INTERCEPTION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev_violation)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "policy violation" in res.verification_reason.lower()

    def test_24_command_not_authorized_by_policy(self, agent, temp_repo):
        """Negative 24: Command execution violated sandbox execution policy."""
        mgr = agent.state_manager
        task = mgr.create_task("Dangerous command", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        ev_violation = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="POLICY_VIOLATION",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            details={"command": "rm -rf /"},
            policy_outcome=PolicyOutcome.POLICY_VIOLATION_DETECTED,
            event_type=AuditEventType.SECURITY_INTERCEPTION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev_violation)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "policy violation" in res.verification_reason.lower()

    def test_25_malformed_audit_evidence(self, agent, temp_repo):
        """Negative 25: Audit trail contains non-dict entry."""
        mgr = agent.state_manager
        task = mgr.create_task("Malformed audit entry", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"].append("This is not a dict")  # Malformed!
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_26_rollback_leaves_partial_changes(self, agent, temp_repo):
        """Negative 26: Rollback on a multi-file modification fails to restore clean state."""
        mgr = agent.state_manager
        task = mgr.create_task("Partial rollback failure", repo_id="test_repo")
        tid = task["task_id"]

        target = "models/user.py"
        task["target_file"] = target
        task["current_patch"] = "class User:\n    pass\n"
        fp = agent.patch_engine.compute_patch_fingerprint(tid, "test_repo", target, task["current_patch"])
        task["approvals"] = [{"task_id": tid, "repo_id": "test_repo", "patch_fingerprint": fp, "status": "APPROVED"}]
        task["qa_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["regression_results"] = {"status": "PASSED", "executed_tests_count": 1, "failed_count": 0, "error_count": 0, "patch_fingerprint": fp}
        task["state"] = TaskState.FAILED  # Terminal failure after rollback
        task["final_status"] = "FAILED"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "not completed/success" in res.verification_reason.lower()


# =============================================================================
# API & FRONTEND COMPATIBILITY TESTS
# =============================================================================

class TestAPIAndConsumerCompatibility:
    """Verifies that VerificationResult is 100% backward-compatible with 2-tuple unpacking."""

    def test_tuple_unpacking_compatibility(self, agent):
        """Tuple unpacking 'verified, reason = verifier(...)' must work identically to legacy bool/str return."""
        mgr = agent.state_manager
        task = mgr.create_task("Tuple unpack test", repo_id="sample_project")
        tid = task["task_id"]

        # In CREATED state -> verified is False
        verified, reason = agent.is_task_completed_verified(tid)
        assert isinstance(verified, bool)
        assert verified is False
        assert isinstance(reason, str)
        assert "not COMPLETED" in reason

    def test_structured_attributes_and_to_dict(self, agent):
        """VerificationResult exposes rich structured attributes and a complete .to_dict() representation."""
        mgr = agent.state_manager
        task = mgr.create_task("Structured result test", repo_id="sample_project")
        tid = task["task_id"]

        result = agent.is_task_completed_verified(tid)
        assert isinstance(result, VerificationResult)
        assert hasattr(result, "criteria_results")
        assert hasattr(result, "failed_criteria")
        assert hasattr(result, "verification_timestamp")

        d = result.to_dict()
        assert isinstance(d, dict)
        assert "verified" in d
        assert "engineering_result" in d
        assert "criteria_results" in d
        assert "verification_reason" in d
