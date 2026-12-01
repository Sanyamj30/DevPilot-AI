"""
DevPilot AI — Phase 4.2.4 Security Corrections & Verification Hardening Test Suite
Verifies root-cause resolutions across all 7 identified vulnerabilities:
- Bug 1: Secure Filesystem Write Paths (traversals, symlinks, cross-drive)
- Bug 2: Complete & Fail-Closed Snapshots (.github preservation, unreadable files)
- Bug 3: Strict Human Approval & Revocation Integrity (11 invariants, revoke_approval)
- Bug 4: Strict QA Evidence Validation (exact count equality, negative counts, missing fields)
- Bug 5: Regression Verification & Exemption Bypass (no caller bypass without exemption)
- Bug 6: Mandatory Structured Security Audit Schema (strict schema, no permissive skipping)
- Bug 7: Tamper-Evident Audit History (SHA-256 hash chaining, tamper/deletion detection)
"""

import os
import sys
import time
import json
import uuid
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
from backend.services.patch_engine import PatchEngine, resolve_safe_write_path, RepositorySnapshot
from backend.services.agent_service import AutonomousAgentService


@pytest.fixture
def temp_repo(tmp_path):
    """Creates an authentic temporary repository with standard directory tree."""
    repo_dir = tmp_path / "security_repo"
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


def helper_setup_valid_task_evidence(agent, task, target_file="models/user.py", content=None, repo_id="test_repo"):
    """Populates cryptographically valid evidence conforming to all Phase 4.2.4.3 invariants."""
    tid = task["task_id"]
    code = content if content is not None else "class User:\n    def __init__(self, uid):\n        self.uid = uid\n        self.active = True\n"
    t_file = target_file

    task["target_file"] = t_file
    task["current_patch"] = code
    task["applied_to_workspace"] = True

    fp = agent.patch_engine.compute_patch_fingerprint(tid, repo_id, t_file, code)
    base_snap = task.get("baseline_snapshot") or {}
    before_sha = base_snap.get(t_file, "0" * 64)
    try:
        repo_path = agent._get_repo_path(repo_id)
        abs_t = os.path.join(repo_path, t_file)
        after_sha = (
            agent.patch_engine.compute_file_sha256_binary(abs_t)
            if os.path.exists(abs_t)
            else agent.patch_engine.compute_content_sha256(code)
        )
        canon_root = agent.patch_engine.canonicalize_repo_root(repo_path)
    except Exception:
        after_sha = agent.patch_engine.compute_content_sha256(code)
        canon_root = ""

    now = time.time()
    applied_files = {
        t_file: {
            "before_sha256": before_sha,
            "after_sha256": after_sha,
            "original_sha256": before_sha,
            "applied_sha256": after_sha,
            "timestamp": now
        }
    }

    task["approvals"] = [{
        "approval_id": f"appr_{tid}_01",
        "task_id": tid,
        "repo_id": repo_id,
        "target_file": t_file,
        "target_files": [t_file],
        "patch_fingerprint": fp,
        "user": "lead_developer",
        "status": "APPROVED",
        "timestamp": now,
        "revoked": False
    }]

    app_rec = {
        "record_schema_version": agent.patch_engine.RECORD_SCHEMA_VERSION,
        "application_id": f"apprec_{tid}_01",
        "task_id": tid,
        "repo_id": repo_id,
        "canonical_repo_root": canon_root,
        "canonical_file_paths": [t_file],
        "applied_files": applied_files,
        "patch_fingerprint": fp,
        "baseline_snapshot_hash": agent.patch_engine.compute_snapshot_hash(base_snap),
        "applied_timestamp": now,
        "status": "APPLIED"
    }
    app_rec["record_hash"] = agent.patch_engine.compute_application_record_hash(app_rec)
    task["application_record"] = app_rec

    task["qa_results"] = {
        "evidence_id": f"qa_ev_{tid}",
        "task_id": tid,
        "repo_id": repo_id,
        "status": "PASSED",
        "executed_tests_count": 4,
        "passed_count": 4,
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
        "executed_tests_count": 12,
        "passed_count": 12,
        "failed_count": 0,
        "error_count": 0,
        "exit_code": 0,
        "test_type": "REGRESSION",
        "patch_fingerprint": fp,
        "timestamp": now + 2.0
    }

    return fp


# =============================================================================
# 1. BUG 1 — SECURE FILESYSTEM WRITE PATHS
# =============================================================================

class TestBug1FilesystemWritePaths:

    def test_directory_traversal_path_rejected(self, temp_repo):
        """Relative path traversal escaping repository root must raise ValueError."""
        with pytest.raises(ValueError, match="Path security violation"):
            resolve_safe_write_path("../../outside.py", temp_repo)

    def test_absolute_path_outside_repo_rejected(self, temp_repo):
        """Absolute path resolving outside repo root must raise ValueError."""
        outside_path = os.path.abspath(os.path.join(temp_repo, "..", "escaped.py"))
        with pytest.raises(ValueError, match="Path security violation"):
            resolve_safe_write_path(outside_path, temp_repo)

    def test_symlink_target_escape_rejected(self, temp_repo, tmp_path):
        """Symlink pointing outside repo root must raise ValueError."""
        target_outside = tmp_path / "outside_target.py"
        target_outside.write_text("evil = True\n", encoding="utf-8")

        symlink_path = os.path.join(temp_repo, "services", "linked_user.py")
        try:
            os.symlink(str(target_outside), symlink_path)
        except (OSError, NotImplementedError):
            pytest.skip("Symlinks not supported in this OS environment")

        with pytest.raises(ValueError, match="Path security violation"):
            resolve_safe_write_path("services/linked_user.py", temp_repo)

    def test_symlinked_parent_directory_escape_rejected(self, temp_repo, tmp_path):
        """Directory symlink/junction pointing outside repo root must raise ValueError."""
        outside_dir = tmp_path / "outside_services"
        outside_dir.mkdir()
        (outside_dir / "evil.py").write_text("secret = True\n", encoding="utf-8")

        symlink_dir = os.path.join(temp_repo, "services_link")
        try:
            os.symlink(str(outside_dir), symlink_dir, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("Directory symlinks not supported in this OS environment")

        with pytest.raises(ValueError, match="Path security violation"):
            resolve_safe_write_path("services_link/evil.py", temp_repo)

    def test_cross_drive_path_rejected(self, temp_repo):
        """Cross-drive paths must raise ValueError and be cleanly blocked."""
        # On Windows, using a non-existent or other drive letter
        other_drive = "Z:\\nonexistent\\evil.py" if os.name == "nt" else "/etc/passwd"
        with pytest.raises(ValueError, match="Path security violation"):
            resolve_safe_write_path(other_drive, temp_repo)

    def test_safe_in_repo_file_allowed(self, temp_repo):
        """Normal relative path within repository succeeds."""
        safe_path = resolve_safe_write_path("models/user.py", temp_repo)
        assert os.path.commonpath([safe_path, os.path.realpath(temp_repo)]) == os.path.realpath(temp_repo)

    def test_apply_patch_to_repository_blocks_escaped_path(self, agent, temp_repo):
        """apply_patch_to_repository rejects traversals cleanly."""
        success, msg = agent.patch_engine.apply_patch_to_repository(
            "task_123",
            "../../outside.py",
            "malicious_code = True\n",
            expected_original_sha256=None,
            repo_root=temp_repo,
            is_approved=True
        )
        assert success is False
        assert "Path security violation" in msg

    def test_rollback_patch_blocks_escaped_path(self, agent, temp_repo):
        """rollback_patch rejects attempts to roll back outside the repo."""
        success, msg = agent.patch_engine.rollback_patch(
            "task_123",
            "../../outside.py",
            temp_repo
        )
        assert success is False
        assert "Path security violation" in msg


# =============================================================================
# 2. BUG 2 — COMPLETE & FAIL-CLOSED SNAPSHOTS
# =============================================================================

class TestBug2FilesystemSnapshots:

    def test_github_workflows_preserved_in_snapshot(self, agent, temp_repo):
        """Hidden .github directory contents must not be excluded."""
        gh_dir = os.path.join(temp_repo, ".github", "workflows")
        os.makedirs(gh_dir, exist_ok=True)
        ci_file = os.path.join(gh_dir, "ci.yml")
        with open(ci_file, "w", encoding="utf-8") as f:
            f.write("name: CI\non: [push]\n")

        snapshot = agent.patch_engine.capture_repository_snapshot(temp_repo)
        assert ".github/workflows/ci.yml" in snapshot, "Expected .github/workflows/ci.yml to be included in snapshot"

    def test_hidden_config_files_preserved_in_snapshot(self, agent, temp_repo):
        """Hidden configuration files like .eslintrc.json and .env.example are preserved."""
        eslint = os.path.join(temp_repo, ".eslintrc.json")
        with open(eslint, "w", encoding="utf-8") as f:
            f.write('{"semi": true}\n')

        snapshot = agent.patch_engine.capture_repository_snapshot(temp_repo)
        assert ".eslintrc.json" in snapshot

    def test_standard_excluded_dirs_ignored(self, agent, temp_repo):
        """Standard cache directories (.git, __pycache__, node_modules) are excluded."""
        git_dir = os.path.join(temp_repo, ".git", "objects")
        os.makedirs(git_dir, exist_ok=True)
        with open(os.path.join(git_dir, "test_obj"), "w", encoding="utf-8") as f:
            f.write("blob\n")

        pycache_dir = os.path.join(temp_repo, "services", "__pycache__")
        os.makedirs(pycache_dir, exist_ok=True)
        with open(os.path.join(pycache_dir, "svc.cpython-312.pyc"), "w", encoding="utf-8") as f:
            f.write("compiled\n")

        snapshot = agent.patch_engine.capture_repository_snapshot(temp_repo)
        assert not any(k.startswith(".git") for k in snapshot.keys())
        assert not any("__pycache__" in k for k in snapshot.keys())

    def test_snapshot_tracks_completeness_and_unreadable_files(self, agent, temp_repo, monkeypatch):
        """When a file is unreadable, snapshot marks is_complete=False and lists file."""
        test_file = os.path.join(temp_repo, "models", "locked.py")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("locked = True\n")

        orig_open = open

        def mock_open(file, *args, **kwargs):
            if "locked.py" in str(file):
                raise PermissionError("File locked by process")
            return orig_open(file, *args, **kwargs)

        monkeypatch.setattr("builtins.open", mock_open)

        snapshot = agent.patch_engine.capture_repository_snapshot(temp_repo)
        assert snapshot.is_complete is False
        assert any("locked.py" in f for f in snapshot.unreadable_files)

    def test_incomplete_snapshot_fails_completion_verification(self, agent, temp_repo):
        """Completion verifier must fail-closed with NOT_VERIFIABLE if snapshot is incomplete."""
        mgr = agent.state_manager
        task = mgr.create_task("Snapshot completeness check", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"

        # Baseline snapshot that is incomplete
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        base_snap.is_complete = False
        base_snap["_is_complete"] = False
        base_snap.unreadable_files = ["models/permission_denied.py"]
        base_snap["_unreadable_files"] = ["models/permission_denied.py"]
        task["baseline_snapshot"] = base_snap

        code = "class User:\n    pass\n"
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert res.criteria_results["MODIFIED_FILES_SCOPE"]["status"] == CriterionStatus.NOT_VERIFIABLE
        assert "incomplete due to unreadable files" in res.verification_reason.lower()


# =============================================================================
# 3. BUG 3 — STRICT HUMAN APPROVAL & REVOCATION INTEGRITY
# =============================================================================

class TestBug3ApprovalIntegrity:

    def test_string_revocation_recognized_and_rejected(self, agent, temp_repo):
        """Approval record with string 'true' for revoked must be recognized as revoked and rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("String revoked field", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["approvals"][0]["revoked"] = "true"
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "revoked" in res.verification_reason.lower()

    def test_non_boolean_revoked_field_rejected(self, agent, temp_repo):
        """Approval record with string 'false' or numeric 0 for revoked is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Non-boolean revoked field", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["approvals"][0]["revoked"] = "false"  # String instead of bool
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed approval record" in res.verification_reason.lower()

    def test_revoked_true_rejected(self, agent, temp_repo):
        """Approval record with revoked: True is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Revoked approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["approvals"][0]["revoked"] = True
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "revoked" in res.verification_reason.lower()

    def test_missing_authorized_user_rejected(self, agent, temp_repo):
        """Approval record without valid user is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing user approval", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["approvals"][0]["user"] = ""
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "missing or invalid authorized user" in res.verification_reason.lower()

    def test_target_files_mismatch_in_approval_rejected(self, agent, temp_repo):
        """Approval record where target_files doesn't match modified scope is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Target files mismatch", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["approvals"][0]["target_files"] = ["services/user_service.py"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "target file mismatch" in res.verification_reason.lower()

    def test_revoke_approval_api_lifecycle(self, agent, temp_repo):
        """revoke_approval API correctly updates approval record, logs event, and transitions state."""
        mgr = agent.state_manager
        task = mgr.create_task("Revoke API test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        task["target_file"] = target
        task["current_patch"] = code
        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="REQUEST_APPROVAL")
        ok_appr, msg_appr, task = agent.approve_task(tid, user="lead_developer")
        assert ok_appr is True
        assert task["state"] == TaskState.APPROVED

        # Revoke approval
        ok_rev, msg_rev, task_rev = agent.revoke_approval(tid, user="security_lead", reason="Suspicious patch code")
        assert ok_rev is True
        assert task_rev["state"] == TaskState.AWAITING_APPROVAL
        assert task_rev["approvals"][-1]["revoked"] is True
        assert task_rev["approvals"][-1]["revoked_by"] == "security_lead"
        assert task_rev["approvals"][-1]["revocation_reason"] == "Suspicious patch code"

        # Audit trail must contain REVOKE_APPROVAL
        assert any(e.get("action") == "REVOKE_APPROVAL" for e in task_rev["audit_trail"])

        # Completion verifier rejects in AWAITING_APPROVAL
        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False

        # Even if attacker forces task state to COMPLETED/SUCCESS, the revoked approval gate rejects it
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)
        helper_setup_valid_task_evidence(agent, task_rev, target_file=target, content=code)
        # Keep the revoked flag
        task_rev["approvals"][-1]["revoked"] = True
        task_rev["state"] = TaskState.COMPLETED
        task_rev["final_status"] = "SUCCESS"
        mgr.save_task(task_rev)

        res2 = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res2.verified is False
        assert "revoked" in res2.verification_reason.lower()


# =============================================================================
# 4. BUG 4 — STRICT QA EVIDENCE VALIDATION
# =============================================================================

class TestBug4QAEvidenceValidation:

    def test_qa_exact_count_equality_accepted(self, agent, temp_repo):
        """Exact count equality (executed == passed + failed + error) passes QA check."""
        mgr = agent.state_manager
        task = mgr.create_task("QA exact equality", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["qa_results"]["executed_tests_count"] = 5
        task["qa_results"]["passed_count"] = 5
        task["qa_results"]["failed_count"] = 0
        task["qa_results"]["error_count"] = 0
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True

    def test_qa_count_inequality_executed_greater_than_sum_rejected(self, agent, temp_repo):
        """Inconsistent counts (executed > passed + failed + error) must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("QA executed > sum", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["qa_results"]["executed_tests_count"] = 10
        task["qa_results"]["passed_count"] = 5
        task["qa_results"]["failed_count"] = 0
        task["qa_results"]["error_count"] = 0  # 10 != 5 + 0 + 0
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "internal count inconsistency" in res.verification_reason.lower()

    def test_qa_negative_counts_rejected(self, agent, temp_repo):
        """Negative test counts must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("QA negative counts", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["qa_results"]["executed_tests_count"] = -1
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "negative test count" in res.verification_reason.lower()

    def test_qa_missing_count_field_rejected(self, agent, temp_repo):
        """Missing count field in QA evidence record must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("QA missing count field", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        del task["qa_results"]["passed_count"]
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "missing mandatory count field" in res.verification_reason.lower()

    def test_qa_non_zero_exit_code_rejected(self, agent, temp_repo):
        """QA results with non-zero exit code must be rejected even if passed_count > 0."""
        mgr = agent.state_manager
        task = mgr.create_task("QA non-zero exit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["qa_results"]["exit_code"] = 1
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "non-zero exit code" in res.verification_reason.lower()


# =============================================================================
# 5. BUG 5 — REGRESSION VERIFICATION & EXEMPTION BYPASS
# =============================================================================

class TestBug5RegressionExemptionBypass:

    def test_regression_applicable_false_without_exemption_rejected(self, agent, temp_repo):
        """Caller cannot pass regression_applicable=False to bypass regression without exemption."""
        mgr = agent.state_manager
        task = mgr.create_task("Regression bypass attempt", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["regression_results"] = None  # No regression results
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        # Call with regression_applicable=False
        res = agent.is_task_completed_verified(
            tid,
            expected_target_file=target,
            regression_applicable=False,
            repo_root=temp_repo
        )
        assert res.verified is False
        assert "cannot be bypassed by caller without an authorized regression exemption record" in res.verification_reason.lower()

    def test_missing_regression_results_rejected(self, agent, temp_repo):
        """Missing regression results when regression_applicable=True must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing regression results", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["regression_results"] = None
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "missing mandatory regression testing evidence" in res.verification_reason.lower()

    def test_valid_structured_regression_exemption_accepted(self, agent, temp_repo):
        """Valid RegressionExemptionRecord allows criterion to evaluate to NOT_APPLICABLE and verify."""
        mgr = agent.state_manager
        task = mgr.create_task("Valid regression exemption", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        fp = helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": f"ex_{tid}",
            "task_id": tid,
            "repo_id": "test_repo",
            "patch_fingerprint": fp,
            "justification": "Documentation-only modification exempt from regression",
            "authorized_by": "qa_lead",
            "timestamp": time.time(),
            "status": "EXEMPTED"
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.criteria_results["FULL_REGRESSION_EVIDENCE"]["status"] == CriterionStatus.NOT_APPLICABLE
        assert "explicitly exempted" in res.criteria_results["FULL_REGRESSION_EVIDENCE"]["explanation"].lower()

    def test_malformed_regression_exemption_rejected(self, agent, temp_repo):
        """Regression exemption with missing fields or foreign task/repo/patch is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Malformed regression exemption", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        fp = helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": f"ex_{tid}",
            "task_id": "foreign_task_id",  # Mismatch!
            "repo_id": "test_repo",
            "patch_fingerprint": fp,
            "justification": "Exempt",
            "authorized_by": "qa_lead",
            "timestamp": time.time(),
            "status": "EXEMPTED"
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "invalid regression exemption" in res.verification_reason.lower()


# =============================================================================
# 6. BUG 6 — MANDATORY STRUCTURED SECURITY AUDIT SCHEMA
# =============================================================================

class TestBug6StructuredSecurityAuditSchema:

    def test_missing_event_type_rejected(self, agent, temp_repo):
        """Audit event missing mandatory event_type must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing event_type", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_STEP",
            "actor": "developer",
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            # Missing event_type!
            "task_id": tid,
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_missing_policy_outcome_rejected(self, agent, temp_repo):
        """Audit event missing mandatory policy_outcome must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing policy_outcome", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_STEP",
            "actor": "developer",
            "event_type": AuditEventType.TASK_LIFECYCLE,
            # Missing policy_outcome!
            "task_id": tid,
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_unknown_policy_outcome_rejected(self, agent, temp_repo):
        """Audit event with unknown policy outcome string must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Unknown policy_outcome", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_STEP",
            "actor": "developer",
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": "SUPER_SAFE_BYPASS_OUTCOME",
            "task_id": tid,
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "unknown policy outcome" in res.verification_reason.lower()

    def test_missing_task_id_in_audit_event_rejected(self, agent, temp_repo):
        """Audit event missing mandatory task_id must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing task_id in audit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_STEP",
            "actor": "developer",
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "repo_id": "test_repo"
            # Missing task_id!
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "malformed audit evidence" in res.verification_reason.lower()

    def test_foreign_task_id_in_audit_event_rejected(self, agent, temp_repo):
        """Audit event with foreign task_id must be rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Foreign task_id in audit", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)
        task["audit_trail"].append({
            "timestamp": time.time(),
            "action": "CUSTOM_STEP",
            "actor": "developer",
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": "foreign_task_999",
            "repo_id": "test_repo"
        })
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "audit event task mismatch" in res.verification_reason.lower()


# =============================================================================
# 7. BUG 7 — TAMPER-EVIDENT AUDIT HISTORY
# =============================================================================

class TestBug7TamperEvidentAuditHistory:

    def test_legitimate_cryptographic_audit_chain_verified(self, agent):
        """A legitimate lifecycle audit trail passes verify_audit_chain cleanly."""
        mgr = agent.state_manager
        task = mgr.create_task("Chained audit trail task", repo_id="test_repo")
        mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE_PATCH")

        ok, msg = mgr.verify_audit_chain(task)
        assert ok is True
        assert "verified intact" in msg.lower()

    def test_audit_event_deletion_detected(self, agent):
        """Deleting an intermediate audit event breaks sequence / hash chaining."""
        mgr = agent.state_manager
        task = mgr.create_task("Deletion test", repo_id="test_repo")
        mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE_PATCH")

        # Delete the middle event
        del task["audit_trail"][1]

        ok, msg = mgr.verify_audit_chain(task)
        assert ok is False
        assert ("discontinuity" in msg.lower() or "broken" in msg.lower())

    def test_audit_event_modification_detected(self, agent):
        """Tampering with an event's action or actor breaks SHA-256 hash validation."""
        mgr = agent.state_manager
        task = mgr.create_task("Modification test", repo_id="test_repo")
        mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")

        # Tamper with the event action without recomputing hash
        task["audit_trail"][1]["action"] = "UNAUTHORIZED_TAMPERED_ACTION"

        ok, msg = mgr.verify_audit_chain(task)
        assert ok is False
        assert "tampering detected" in msg.lower()

    def test_audit_event_insertion_detected(self, agent):
        """Inserting an unchained or foreign event is detected."""
        mgr = agent.state_manager
        task = mgr.create_task("Insertion test", repo_id="test_repo")
        mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")

        # Insert a forged event
        forged_event = {
            "event_id": "forged_ev_01",
            "sequence": 1,
            "prev_event_hash": "GENESIS",
            "event_hash": "fakehash123",
            "timestamp": time.time(),
            "action": "FORGED_STEP",
            "actor": "attacker",
            "from_state": TaskState.PLANNING,
            "to_state": TaskState.PLANNING,
            "details": {},
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": task["task_id"],
            "repo_id": task["repo_id"]
        }
        task["audit_trail"].insert(1, forged_event)

        ok, msg = mgr.verify_audit_chain(task)
        assert ok is False

    def test_audit_event_reordering_detected(self, agent):
        """Swapping events breaks sequence continuity and hash linkage."""
        mgr = agent.state_manager
        task = mgr.create_task("Reordering test", repo_id="test_repo")
        mgr.transition_state(task, TaskState.PLANNING, action="CREATE_PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE_PATCH")

        # Swap event 1 and event 2
        task["audit_trail"][1], task["audit_trail"][2] = task["audit_trail"][2], task["audit_trail"][1]

        ok, msg = mgr.verify_audit_chain(task)
        assert ok is False

    def test_tampered_audit_chain_fails_completion_verification(self, agent, temp_repo):
        """Completion verifier rejects task whose audit chain has been tampered with."""
        mgr = agent.state_manager
        task = mgr.create_task("Tampered completion test", repo_id="test_repo")
        tid = task["task_id"]
        target = "models/user.py"
        code = "class User:\n    pass\n"

        base_snap = agent.patch_engine.take_baseline_snapshot(tid, temp_repo)
        task["baseline_snapshot"] = base_snap
        with open(os.path.join(temp_repo, target), "w", encoding="utf-8") as f:
            f.write(code)

        helper_setup_valid_task_evidence(agent, task, target_file=target, content=code)

        # Transition properly so audit trail has chained events
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="REQUEST_APPROVAL")

        # Now tamper with one of the chained events and persist without history validation to simulate adversarial disk tampering
        task["audit_trail"][-1]["action"] = "TAMPERED_ACTION_NAME"

        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        with open(os.path.join(mgr.storage_dir, f"{tid}.json"), "w", encoding="utf-8") as f_tamper:
            json.dump(task, f_tamper, indent=2)

        res = agent.is_task_completed_verified(tid, expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "audit chain verification failure" in res.verification_reason.lower()
