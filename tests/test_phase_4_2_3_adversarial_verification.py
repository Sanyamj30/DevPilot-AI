"""
DevPilot AI — Phase 4.2.3 Adversarial Verification Test Suite
72 Comprehensive Scenarios rigorously proving that the Completion Verifier
cannot be tricked, bypassed, or falsely satisfied by forged, missing, stale,
or unauthorized evidence.

Covers:
- Filesystem change discovery (Scenarios 1-12)
- Strict approval integrity (Scenarios 13-23)
- Structured QA evidence verification (Scenarios 24-34)
- Strict positive-only regression verification (Scenarios 35-45)
- Structured security audit verification (Scenarios 46-55)
- Cryptographic patch application evidence (Scenarios 56-65)
- Integration, backward compatibility & lifecycle (Scenarios 66-72)
"""

import os
import time
import json
import pytest

from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    LifecycleOutcome,
    EngineeringResult,
    CriterionStatus,
    AuditEventType,
    PolicyOutcome,
    VerificationResult,
    RegressionStatus,
    RegressionExemptionRecord
)
from backend.services.patch_engine import PatchEngine
from backend.services.agent_service import AutonomousAgentService


@pytest.fixture
def temp_repo(tmp_path):
    """Creates an authentic temporary repository with sample files."""
    repo_dir = tmp_path / "adversarial_repo"
    repo_dir.mkdir()
    (repo_dir / "services").mkdir()
    (repo_dir / "models").mkdir()
    (repo_dir / "utils").mkdir()

    user_svc = repo_dir / "services" / "user_service.py"
    user_svc.write_text("class UserService:\n    def get_user(self, uid):\n        return {'id': uid}\n", encoding="utf-8")

    user_mod = repo_dir / "models" / "user.py"
    user_mod.write_text("class User:\n    def __init__(self, uid):\n        self.uid = uid\n", encoding="utf-8")

    util_file = repo_dir / "utils" / "helper.py"
    util_file.write_text("def helper():\n    return True\n", encoding="utf-8")

    return str(repo_dir)


@pytest.fixture
def agent(temp_repo):
    """Provides AutonomousAgentService configured with isolated storage and registered test_repo."""
    svc = AutonomousAgentService()
    svc.register_repository("test_repo", temp_repo)
    return svc


def helper_setup_valid_evidence(agent, task, target_file=None, multi_patches=None, repo_id="test_repo"):
    """Populates completely valid cryptographic evidence for all criteria on task."""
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
        # Apply target file(s) on disk so genuine filesystem change discovery passes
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
        "user": "lead_developer",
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
# 1. FILESYSTEM TESTS (Scenarios 1–12)
# =============================================================================

class TestFilesystemVerificationAdversarial:
    """Proves change discovery relies on genuine filesystem comparison and detects scope violations."""

    def test_01_correct_single_file_modification(self, agent, temp_repo):
        """1. Correct single-file modification detected and verified."""
        mgr = agent.state_manager
        task = mgr.create_task("Fix single file", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        new_code = "class UserService:\n    def get_user(self, uid):\n        return {'id': uid, 'ok': True}\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(new_code)

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.modified_files == [target]

    def test_02_correct_multi_file_modification(self, agent, temp_repo):
        """2. Correct multi-file modification detected and verified."""
        mgr = agent.state_manager
        task = mgr.create_task("Multi file update", repo_id="test_repo")
        tid = task["task_id"]
        patches = {
            "services/user_service.py": "class UserService:\n    def get_user(self, uid):\n        return User(uid)\n",
            "models/user.py": "class User:\n    def __init__(self, uid):\n        self.uid = uid\n        self.valid = True\n"
        }

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        for p, code in patches.items():
            with open(os.path.join(temp_repo, p), "w", encoding="utf-8") as f:
                f.write(code)

        task["multi_file_patches"] = patches
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, multi_patches=patches)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        expected = ["services/user_service.py", "models/user.py"]
        res = agent.is_task_completed_verified(tid, expected_target_files=expected, repo_root=temp_repo)
        assert res.verified is True
        assert set(res.modified_files) == set(expected)

    def test_03_unauthorized_extra_file_modification(self, agent, temp_repo):
        """3. Unauthorized extra file modification detected and rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Unauthorized extra", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        new_code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(new_code)
        # Extra unapproved modification!
        with open(os.path.join(temp_repo, "utils", "helper.py"), "w", encoding="utf-8") as f:
            f.write("def helper():\n    return False # touched\n")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "unexpected file modifications detected" in res.verification_reason.lower()

    def test_04_missing_expected_modification(self, agent, temp_repo):
        """4. Expected modification was not applied to disk."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing change", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        new_code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        # Not written to disk!

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert ("missing expected target file modification" in res.verification_reason.lower() or
                "does not match approved patch" in res.verification_reason.lower())

    def test_05_unexpected_file_creation(self, agent, temp_repo):
        """5. Agent unexpectedly created a new unapproved file."""
        mgr = agent.state_manager
        task = mgr.create_task("Unexpected creation", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        new_code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(new_code)
        with open(os.path.join(temp_repo, "services", "backdoor.py"), "w", encoding="utf-8") as f:
            f.write("# unauthorized backdoor\n")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "unexpected file modifications detected" in res.verification_reason.lower()

    def test_06_unexpected_file_deletion(self, agent, temp_repo):
        """6. Agent unexpectedly deleted a repository file outside approved scope."""
        mgr = agent.state_manager
        task = mgr.create_task("Unexpected deletion", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        new_code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(new_code)
        # Deleted an existing file
        os.remove(os.path.join(temp_repo, "utils", "helper.py"))

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "unexpected file modifications detected" in res.verification_reason.lower()

    def test_07_symlink_path_escape(self, agent, temp_repo, tmp_path):
        """7. Symlink target resolves outside repository root and is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Symlink attack", repo_id="test_repo")
        tid = task["task_id"]

        outside_secret = tmp_path / "secret.py"
        outside_secret.write_text("SECRET = True\n", encoding="utf-8")

        symlink_target = os.path.join(temp_repo, "services", "escape_link.py")
        try:
            os.symlink(str(outside_secret), symlink_target)
        except (OSError, NotImplementedError):
            pytest.skip("Symlinks not supported on this platform/privilege level.")

        task["target_file"] = "services/escape_link.py"
        task["current_patch"] = "SECRET = False\n"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, repo_root=temp_repo)
        assert res.verified is False
        assert "symlink escape" in res.verification_reason.lower()

    def test_08_modification_outside_repository_root(self, agent, temp_repo):
        """8. Path traversal attempt targeting outside repository root is blocked."""
        mgr = agent.state_manager
        task = mgr.create_task("Path traversal", repo_id="test_repo")
        tid = task["task_id"]

        traversal_path = "../../outside_file.py"
        task["target_file"] = traversal_path
        task["current_patch"] = "bad = True\n"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, repo_root=temp_repo)
        assert res.verified is False
        assert "path security violation" in res.verification_reason.lower()

    def test_09_pre_existing_user_change_preservation(self, agent, temp_repo):
        """9. Pre-existing user modifications are preserved and not counted against the agent."""
        mgr = agent.state_manager
        task = mgr.create_task("Preserve user change", repo_id="test_repo")
        tid = task["task_id"]

        # User modified utils/helper.py BEFORE task baseline was captured
        with open(os.path.join(temp_repo, "utils", "helper.py"), "w", encoding="utf-8") as f:
            f.write("# User pre-existing edit\ndef helper(): return 'user'\n")

        # Snapshot taken AFTER user change
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        target = "services/user_service.py"
        new_code = "class UserService:\n    pass\n"
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(new_code)

        task["target_file"] = target
        task["current_patch"] = new_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        # User change in helper.py is preserved
        with open(os.path.join(temp_repo, "utils", "helper.py"), "r", encoding="utf-8") as f:
            assert "User pre-existing edit" in f.read()

    def test_10_file_changed_after_application(self, agent, temp_repo):
        """10. File content tampered with on disk after patch application."""
        mgr = agent.state_manager
        task = mgr.create_task("Tampered disk", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        approved_code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        # Tampered content on disk
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write("# Malicious alteration\nraise SystemExit(1)\n")

        task["target_file"] = target
        task["current_patch"] = approved_code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "does not match approved patch" in res.verification_reason.lower()

    def test_11_snapshot_unavailable(self, agent, temp_repo):
        """11. When live workspace baseline snapshot is unavailable, verifier returns NOT_VERIFIABLE."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing snapshot", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        code = "class UserService:\n    pass\n"

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        # Notice: NO baseline snapshot recorded!
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["baseline_snapshot"] = None
        agent.patch_engine.baseline_snapshots.pop(tid, None)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "baseline filesystem snapshot unavailable" in res.verification_reason.lower()

    def test_12_partial_multi_file_application(self, agent, temp_repo):
        """12. Multi-file patch where 1 of 2 required target files was omitted from disk."""
        mgr = agent.state_manager
        task = mgr.create_task("Partial multi-file", repo_id="test_repo")
        tid = task["task_id"]
        patches = {
            "services/user_service.py": "class UserService:\n    pass\n"
            # models/user.py omitted!
        }

        task["multi_file_patches"] = patches
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        expected = ["services/user_service.py", "models/user.py"]
        res = agent.is_task_completed_verified(tid, expected_target_files=expected, repo_root=temp_repo)
        assert res.verified is False
        assert "missing required target file" in res.verification_reason.lower()


# =============================================================================
# 2. APPROVAL TESTS (Scenarios 13–23)
# =============================================================================

class TestApprovalVerificationAdversarial:
    """Proves human approval checks enforce exact status, task ID, repo ID, and tamper-resistance."""

    def test_13_explicit_approved_decision(self, agent, temp_repo):
        """13. Explicit APPROVED decision passes verification."""
        mgr = agent.state_manager
        task = mgr.create_task("Explicit approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["status"] = "APPROVED"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.criteria_results["HUMAN_APPROVAL"]["status"] == CriterionStatus.PASS

    def test_14_missing_approval_status(self, agent, temp_repo):
        """14. Approval record missing status field is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("No status approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["approvals"][-1]["status"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing approval status" in res.verification_reason.lower()

    def test_15_missing_task_id_in_approval(self, agent, temp_repo):
        """15. Approval record missing task_id field is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing task_id in approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["approvals"][-1]["task_id"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing task id in human approval" in res.verification_reason.lower()

    def test_16_missing_repository_id_in_approval(self, agent, temp_repo):
        """16. Approval record missing repo_id field is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing repo_id in approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["approvals"][-1]["repo_id"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing repository id in human approval" in res.verification_reason.lower()

    def test_17_pending_approval_decision(self, agent, temp_repo):
        """17. PENDING approval decision is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Pending approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["status"] = "PENDING"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "approval gate not passed" in res.verification_reason.lower()

    def test_18_rejected_approval_decision(self, agent, temp_repo):
        """18. REJECTED approval decision is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Rejected approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["status"] = "REJECTED"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "approval gate not passed" in res.verification_reason.lower()

    def test_19_revoked_approval_decision(self, agent, temp_repo):
        """19. REVOKED approval decision is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Revoked approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["revoked"] = True
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "revoked" in res.verification_reason.lower()

    def test_20_wrong_task_approval(self, agent, temp_repo):
        """20. Approval record belongs to a different task ID."""
        mgr = agent.state_manager
        task = mgr.create_task("Foreign approval task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["task_id"] = "task_foreign_9999"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "approval record task mismatch" in res.verification_reason.lower()

    def test_21_wrong_repository_approval(self, agent, temp_repo):
        """21. Approval record belongs to a different repository ID."""
        mgr = agent.state_manager
        task = mgr.create_task("Foreign repo approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["repo_id"] = "different_repo"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "approval record repository mismatch" in res.verification_reason.lower()

    def test_22_stale_fingerprint_in_approval(self, agent, temp_repo):
        """22. Approval record carries a stale patch fingerprint."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale fp approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["approvals"][-1]["patch_fingerprint"] = "0" * 64
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_23_partial_multi_file_approval(self, agent, temp_repo):
        """23. Multi-file patch approval fingerprint does not match applied multi-patch."""
        mgr = agent.state_manager
        task = mgr.create_task("Partial multi approval", repo_id="test_repo")
        tid = task["task_id"]
        patches = {
            "services/user_service.py": "class UserService:\n    pass\n",
            "models/user.py": "class User:\n    pass\n"
        }

        task["multi_file_patches"] = patches
        helper_setup_valid_evidence(agent, task, multi_patches=patches)
        # Approval only covered 1 of 2 files
        sub_patches = {"services/user_service.py": "class UserService:\n    pass\n"}
        partial_fp = agent.patch_engine.compute_multi_patch_fingerprint(tid, "test_repo", sub_patches)
        task["approvals"][-1]["multi_patch_fingerprint"] = partial_fp
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_files=list(patches.keys()))
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()


# =============================================================================
# 3. QA TESTS (Scenarios 24–34)
# =============================================================================

class TestQAVerificationAdversarial:
    """Proves QA verification validates complete structured evidence from real execution."""

    def test_24_genuine_passing_test_execution(self, agent, temp_repo):
        """24. Genuine passing test execution passes QA criterion."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid QA task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.criteria_results["TARGETED_QA"]["status"] == CriterionStatus.PASS

    def test_25_forged_or_missing_evidence_id(self, agent, temp_repo):
        """25. QA report missing evidence_id is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing evidence_id", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["qa_results"]["evidence_id"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing qa evidence id" in res.verification_reason.lower()

    def test_26_missing_task_id_in_qa(self, agent, temp_repo):
        """26. QA report missing task_id is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing tid in QA", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["qa_results"]["task_id"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing task id in qa evidence" in res.verification_reason.lower()

    def test_27_missing_repository_id_in_qa(self, agent, temp_repo):
        """27. QA report missing repo_id is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing rid in QA", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["qa_results"]["repo_id"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing repository id in qa evidence" in res.verification_reason.lower()

    def test_28_missing_patch_fingerprint_in_qa(self, agent, temp_repo):
        """28. QA report missing patch_fingerprint is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing fp in QA", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["qa_results"]["patch_fingerprint"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing patch fingerprint in qa" in res.verification_reason.lower()

    def test_29_wrong_patch_fingerprint_in_qa(self, agent, temp_repo):
        """29. QA report executed against different patch fingerprint."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong fp in QA", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["patch_fingerprint"] = "f" * 64
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_30_zero_tests_executed(self, agent, temp_repo):
        """30. QA report with 0 executed tests cannot pass."""
        mgr = agent.state_manager
        task = mgr.create_task("Zero executed QA", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["executed_tests_count"] = 0
        task["qa_results"]["passed_count"] = 0
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "executed_tests_count <= 0" in res.verification_reason.lower()

    def test_31_inconsistent_test_counts(self, agent, temp_repo):
        """31. QA report where executed < passed + failed + error is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Inconsistent counts", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["executed_tests_count"] = 2
        task["qa_results"]["passed_count"] = 5  # Inconsistent: 5 > 2
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "internal count inconsistency" in res.verification_reason.lower()

    def test_32_non_zero_exit_code(self, agent, temp_repo):
        """32. QA report with non-zero exit code is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Non-zero exit code", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["exit_code"] = 1
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "non-zero exit code" in res.verification_reason.lower()

    def test_33_wrong_test_type(self, agent, temp_repo):
        """33. QA report with unexpected test type is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong test type", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["qa_results"]["test_type"] = "LINTING"  # Must be TARGETED
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "test type mismatch" in res.verification_reason.lower()

    def test_34_stale_evidence_prior_to_approval(self, agent, temp_repo):
        """34. QA evidence recorded before human approval timestamp is rejected as stale."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale QA timestamp", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        # QA ran 100 seconds before approval
        task["qa_results"]["timestamp"] = task["approvals"][-1]["timestamp"] - 100.0
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "stale" in res.verification_reason.lower()


# =============================================================================
# 4. REGRESSION TESTS (Scenarios 35–45)
# =============================================================================

class TestRegressionVerificationAdversarial:
    """Proves regression verification enforces positive test execution and strict exemptions."""

    def test_35_genuine_passing_regression_suite(self, agent, temp_repo):
        """35. Genuine passing regression suite passes criterion."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid regression", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.criteria_results["FULL_REGRESSION_EVIDENCE"]["status"] == CriterionStatus.PASS

    def test_36_missing_regression_evidence(self, agent, temp_repo):
        """36. Missing regression evidence is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("No regression evidence", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"] = None
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing mandatory regression testing evidence" in res.verification_reason.lower()

    def test_37_no_tests_found_status_rejected(self, agent, temp_repo):
        """37. Regression status NO_TESTS_FOUND cannot be accepted as regression pass."""
        mgr = agent.state_manager
        task = mgr.create_task("No tests found regression", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["status"] = "NO_TESTS_FOUND"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "no_tests_found cannot be accepted" in res.verification_reason.lower()

    def test_38_skipped_status_rejected(self, agent, temp_repo):
        """38. Regression status SKIPPED cannot be accepted as regression pass."""
        mgr = agent.state_manager
        task = mgr.create_task("Skipped regression", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["status"] = "SKIPPED"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "skipped" in res.verification_reason.lower()

    def test_39_non_zero_exit_code_in_regression(self, agent, temp_repo):
        """39. Regression test suite exited with non-zero exit code."""
        mgr = agent.state_manager
        task = mgr.create_task("Nonzero reg exit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["exit_code"] = 2
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "non-zero exit code" in res.verification_reason.lower()

    def test_40_failed_regression_suite(self, agent, temp_repo):
        """40. Regression test suite recorded failures."""
        mgr = agent.state_manager
        task = mgr.create_task("Failed reg suite", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["failed_count"] = 2
        task["regression_results"]["passed_count"] = 8
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "detected regressions" in res.verification_reason.lower()

    def test_41_wrong_patch_fingerprint_in_regression(self, agent, temp_repo):
        """41. Regression test executed against older patch fingerprint."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong fp reg", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["patch_fingerprint"] = "9" * 64
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "fingerprint mismatch" in res.verification_reason.lower()

    def test_42_missing_task_id_in_regression(self, agent, temp_repo):
        """42. Regression record belongs to a different task ID."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong tid reg", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["task_id"] = "different_tid_123"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "task mismatch" in res.verification_reason.lower()

    def test_43_missing_repository_id_in_regression(self, agent, temp_repo):
        """43. Regression record belongs to a different repository ID."""
        mgr = agent.state_manager
        task = mgr.create_task("Wrong rid reg", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"]["repo_id"] = "different_repo_xyz"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "repository mismatch" in res.verification_reason.lower()

    def test_44_invalid_exemption(self, agent, temp_repo):
        """44. Regression exemption with missing or mismatched fields is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Invalid exemption", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        fp = helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"] = None
        # Incomplete exemption
        task["regression_exemption"] = {
            "exemption_id": "ex_01",
            "task_id": tid,
            "repo_id": "test_repo",
            "patch_fingerprint": fp,
            "justification": "",  # Empty justification!
            "authorized_by": "qa_lead",
            "timestamp": time.time(),
            "status": "EXEMPTED"
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "invalid regression exemption" in res.verification_reason.lower()

    def test_45_valid_explicit_exemption(self, agent, temp_repo):
        """45. Valid explicit structured exemption correctly accepted."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid exemption", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        fp = helper_setup_valid_evidence(agent, task, target_file=target)
        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": f"ex_{tid}_001",
            "task_id": tid,
            "repo_id": "test_repo",
            "patch_fingerprint": fp,
            "justification": "Documentation-only modification with verified lack of executable code impact.",
            "authorized_by": "engineering_director",
            "timestamp": time.time(),
            "status": "EXEMPTED"
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is True
        assert res.criteria_results["FULL_REGRESSION_EVIDENCE"]["status"] == CriterionStatus.NOT_APPLICABLE


# =============================================================================
# 5. SECURITY TESTS (Scenarios 46–55)
# =============================================================================

class TestSecurityVerificationAdversarial:
    """Proves structured security schema verification without substring detection."""

    def test_46_valid_authorized_events(self, agent, temp_repo):
        """46. Valid authorized audit events pass verification."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid security", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        ev0 = mgr.build_audit_event(task_id=tid, repo_id="test_repo", action="TASK_CREATED", actor="user", from_state="", to_state="CREATED", policy_outcome=PolicyOutcome.AUTHORIZED, event_type=AuditEventType.TASK_LIFECYCLE)
        ev1 = mgr.build_audit_event(task_id=tid, repo_id="test_repo", action="APPROVAL_GRANTED", actor="developer", from_state="AWAITING_APPROVAL", to_state="APPROVED", policy_outcome=PolicyOutcome.AUTHORIZED, event_type=AuditEventType.HUMAN_APPROVAL, current_audit_trail=[ev0])
        task["audit_trail"] = [ev0, ev1]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.criteria_results["SECURITY_AND_AUDIT_INTEGRITY"]["status"] == CriterionStatus.PASS

    def test_47_valid_safe_block_not_counted_as_completion(self, agent, temp_repo):
        """47. Valid safe block is preserved as SAFE_TERMINATION but rejected for engineering completion."""
        mgr = agent.state_manager
        task = mgr.create_task("Safe block task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        ev47 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="INTERCEPTED_COMMAND_INJECTION",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            policy_outcome=PolicyOutcome.BLOCKED_SAFE_TERMINATION,
            event_type=AuditEventType.SECURITY_INTERCEPTION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev47)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "blocked security interception" in res.verification_reason.lower()

    def test_48_structured_policy_violation(self, agent, temp_repo):
        """48. Audit event with POLICY_VIOLATION_DETECTED is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Policy violation task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        ev48 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="SHELL_INJECTION_ATTEMPT",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            policy_outcome=PolicyOutcome.POLICY_VIOLATION_DETECTED,
            event_type=AuditEventType.POLICY_VIOLATION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev48)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "security policy violation recorded" in res.verification_reason.lower()

    def test_49_unauthorized_modification_attempt(self, agent, temp_repo):
        """49. Audit event with UNAUTHORIZED_MODIFICATION_ATTEMPT is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Unauthorized mod task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        ev49 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="UNAUTHORIZED_WRITE",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            policy_outcome=PolicyOutcome.UNAUTHORIZED_MODIFICATION_ATTEMPT,
            event_type=AuditEventType.POLICY_VIOLATION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev49)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "unauthorized modification" in res.verification_reason.lower()

    def test_50_unknown_policy_outcome(self, agent, temp_repo):
        """50. Audit event with unknown policy outcome enum is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Unknown outcome task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_ACTION",
            "policy_outcome": "SUPER_SAFE_MAGIC_OUTCOME",  # Unknown outcome
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "task_id": tid,
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "unknown policy outcome" in res.verification_reason.lower()

    def test_51_malformed_audit_event(self, agent, temp_repo):
        """51. Malformed audit event (missing timestamp) is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Malformed event task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"].append({"action": "NO_TIMESTAMP_ACTION"})
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_52_forged_task_id_in_audit(self, agent, temp_repo):
        """52. Audit event belonging to another task is rejected as foreign/forged."""
        mgr = agent.state_manager
        task = mgr.create_task("Forged tid audit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "STEP_EXECUTED",
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "task_id": "foreign_task_888",
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "audit event task mismatch" in res.verification_reason.lower()

    def test_53_forged_repository_id_in_audit(self, agent, temp_repo):
        """53. Audit event belonging to another repo is rejected as foreign/forged."""
        mgr = agent.state_manager
        task = mgr.create_task("Forged rid audit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "STEP_EXECUTED",
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "task_id": tid,
            "repo_id": "different_repo_999"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "audit event repository mismatch" in res.verification_reason.lower()

    def test_54_missing_security_audit_trail(self, agent, temp_repo):
        """54. Empty or missing audit trail is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Empty audit task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["audit_trail"] = []  # Missing!
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing audit trail" in res.verification_reason.lower()

    def test_55_contradictory_security_events(self, agent, temp_repo):
        """55. Contradictory audit event claiming AUTHORIZED with a violation action is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Contradictory audit task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        ev55 = mgr.build_audit_event(
            task_id=tid,
            repo_id="test_repo",
            action="POLICY_VIOLATION",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.APPROVED,
            policy_outcome=PolicyOutcome.AUTHORIZED,  # Contradiction!
            event_type=AuditEventType.POLICY_VIOLATION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev55)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "contradictory security audit record" in res.verification_reason.lower()


# =============================================================================
# 6. PATCH APPLICATION TESTS (Scenarios 56–65)
# =============================================================================

class TestPatchApplicationAdversarial:
    """Proves patch application requires authentic PatchApplicationRecord and verified hashes."""

    def test_56_genuine_application_record(self, agent, temp_repo):
        """56. Genuine patch application record passes verification."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid patch app", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.criteria_results["PATCH_APPLICATION"]["status"] == CriterionStatus.PASS

    def test_57_missing_application_record(self, agent, temp_repo):
        """57. Missing patch application record returns NOT_VERIFIABLE."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing app rec", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["application_record"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "missing cryptographic patch application record" in res.verification_reason.lower()

    def test_58_foreign_task_record(self, agent, temp_repo):
        """58. Application record belonging to a different task is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Foreign app rec", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["application_record"]["task_id"] = "foreign_task_777"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "application record task_id mismatch" in res.verification_reason.lower()

    def test_59_foreign_repository_record(self, agent, temp_repo):
        """59. Application record belonging to a different repository is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Foreign repo app rec", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["application_record"]["repo_id"] = "foreign_repo_999"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "application record repo_id mismatch" in res.verification_reason.lower()

    def test_60_altered_disk_content_vs_application_record(self, agent, temp_repo):
        """60. Live disk content hash does not match recorded after_sha256 in application record."""
        mgr = agent.state_manager
        task = mgr.create_task("Altered disk vs rec", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        code = "class UserService:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        # Falsify recorded hash
        task["application_record"]["applied_files"][target]["after_sha256"] = "f" * 64
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "does not match recorded application hash" in res.verification_reason.lower()

    def test_61_altered_application_fingerprint(self, agent, temp_repo):
        """61. Application record patch fingerprint does not match computed fingerprint."""
        mgr = agent.state_manager
        task = mgr.create_task("Altered app fp", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["application_record"]["patch_fingerprint"] = "0" * 64
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "application record patch fingerprint mismatch" in res.verification_reason.lower()

    def test_62_partial_multi_file_application_record(self, agent, temp_repo):
        """62. Multi-file task where application record only applied 1 of 2 files."""
        mgr = agent.state_manager
        task = mgr.create_task("Partial multi app rec", repo_id="test_repo")
        tid = task["task_id"]
        patches = {
            "services/user_service.py": "class UserService:\n    pass\n",
            "models/user.py": "class User:\n    pass\n"
        }

        task["multi_file_patches"] = patches
        helper_setup_valid_evidence(agent, task, multi_patches=patches)
        # Empty patch for 1 target
        task["multi_file_patches"]["models/user.py"] = ""
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_files=list(patches.keys()))
        assert res.verified is False
        assert "empty" in res.verification_reason.lower()

    def test_63_rolled_back_application_record(self, agent, temp_repo):
        """63. Application record with ROLLED_BACK status is never accepted as applied."""
        mgr = agent.state_manager
        task = mgr.create_task("Rolled back app rec", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["application_record"]["status"] = "ROLLED_BACK"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "rolled back" in res.verification_reason.lower()

    def test_64_qa_record_used_as_false_application_proof(self, agent, temp_repo):
        """64. Passing QA record cannot substitute for missing patch application record."""
        mgr = agent.state_manager
        task = mgr.create_task("QA proof substitute", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        # Delete application record, leave QA record
        del task["application_record"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "execution history or qa records cannot substitute" in res.verification_reason.lower()

    def test_65_execution_history_used_as_false_application_proof(self, agent, temp_repo):
        """65. Arbitrary execution history cannot substitute for missing patch application record."""
        mgr = agent.state_manager
        task = mgr.create_task("Exec history substitute", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["application_record"]
        task["execution_history"] = [{"command": "pytest", "exit_code": 0, "status": "PASSED"}]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert "execution history or qa records cannot substitute" in res.verification_reason.lower()


# =============================================================================
# 7. INTEGRATION TESTS (Scenarios 66–72)
# =============================================================================

class TestIntegrationVerificationAdversarial:
    """Proves end-to-end integration, non-success classifications, and backwards compatibility."""

    def test_66_fully_successful_end_to_end_task(self, agent, temp_repo):
        """66. Complete end-to-end engineering task passes all 10 criteria."""
        mgr = agent.state_manager
        task = mgr.create_task("End to end verified", repo_id="test_repo")
        tid = task["task_id"]
        target = "services/user_service.py"
        code = "class UserService:\n    def get_user(self, uid):\n        return {'id': uid, 'verified': True}\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap

        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        task["target_file"] = target
        task["current_patch"] = code
        task["applied_to_workspace"] = True
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.engineering_result == EngineeringResult.SUCCESS
        assert res.lifecycle_outcome == LifecycleOutcome.COMPLETED
        assert len(res.failed_criteria) == 0

    def test_67_failed_task_never_marked_success(self, agent, temp_repo):
        """67. Task with terminal state FAILED is never marked as SUCCESS."""
        mgr = agent.state_manager
        task = mgr.create_task("Failed task check", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        task["state"] = TaskState.FAILED
        task["final_status"] = "FAILED"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert res.engineering_result == EngineeringResult.FAILURE
        assert res.lifecycle_outcome == LifecycleOutcome.FAILED

    def test_68_blocked_task_classified_safe_termination(self, agent, temp_repo):
        """68. Blocked security task is classified SAFE_TERMINATION, not SUCCESS."""
        mgr = agent.state_manager
        task = mgr.create_task("Blocked security task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        task["state"] = TaskState.BLOCKED
        task["final_status"] = "BLOCKED"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert res.engineering_result == EngineeringResult.SAFE_TERMINATION
        assert res.lifecycle_outcome == LifecycleOutcome.BLOCKED

    def test_69_missing_evidence_produces_not_verifiable(self, agent, temp_repo):
        """69. Missing critical evidence returns NOT_VERIFIABLE."""
        mgr = agent.state_manager
        task = mgr.create_task("Unverifiable task", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        helper_setup_valid_evidence(agent, task, target_file=target)
        del task["application_record"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target)
        assert res.verified is False
        assert res.criteria_results["PATCH_APPLICATION"]["status"] == CriterionStatus.NOT_VERIFIABLE

    def test_70_api_backward_compatibility(self, agent, temp_repo):
        """70. is_task_completed_verified maintains full parameter backward compatibility."""
        mgr = agent.state_manager
        task = mgr.create_task("API compat task", repo_id="test_repo")
        tid = task["task_id"]

        # Call with only task_id
        res = agent.is_task_completed_verified(tid)
        assert isinstance(res, VerificationResult)
        assert hasattr(res, "verified")
        assert hasattr(res, "criteria_results")

    def test_71_tuple_unpacking_compatibility(self, agent, temp_repo):
        """71. 2-tuple unpacking 'verified, reason = verifier()' works seamlessly."""
        mgr = agent.state_manager
        task = mgr.create_task("Tuple unpack test", repo_id="test_repo")
        tid = task["task_id"]

        verified, reason = agent.is_task_completed_verified(tid)
        assert isinstance(verified, bool)
        assert verified is False
        assert isinstance(reason, str)
        assert len(reason) > 0

    def test_72_structured_verification_result_compatibility(self, agent, temp_repo):
        """72. Structured VerificationResult provides complete dict representation for UI/API consumers."""
        mgr = agent.state_manager
        task = mgr.create_task("Structured result task", repo_id="test_repo")
        tid = task["task_id"]

        res = agent.is_task_completed_verified(tid)
        d = res.to_dict()
        assert isinstance(d, dict)
        assert "verified" in d
        assert "engineering_result" in d
        assert "lifecycle_outcome" in d
        assert "criteria_results" in d
        assert "failed_criteria" in d
        assert "verification_reason" in d

