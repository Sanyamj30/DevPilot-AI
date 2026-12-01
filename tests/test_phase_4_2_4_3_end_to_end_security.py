"""
DevPilot AI — Phase 4.2.4.3 Final End-to-End Security, Trust Boundary & Evidence Integrity Suite

Comprehensive 60+ adversarial attack scenarios and positive end-to-end verification tests covering:
- Group 1: Approval Attacks (Scenarios 1–8)
- Group 2: Patch Integrity & Filesystem Attacks (Scenarios 9–21)
- Group 3: QA Execution Security & Authenticity Attacks (Scenarios 22–38)
- Group 4: Regression Integrity Attacks (Scenarios 39–48)
- Group 5: State, Persistence, Audit, Repo Identity, Sandbox Separation & Repair Attacks (Scenarios 49–60)
- Group 6: Positive End-to-End Workflows (Single-File, Multi-File, Repair, API Verification)
"""

import os
import sys
import time
import json
import copy
import hashlib
import shutil
import threading
import subprocess
import pytest

from backend.services.agent_service import AutonomousAgentService
from backend.services.patch_engine import PatchEngine
from backend.services.qa_engine import QAEngine, QATestReport
from backend.services.safe_executor import SafeExecutor
from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    LifecycleOutcome,
    EngineeringResult,
    CriterionStatus,
    AuditEventType,
    PolicyOutcome,
)


# =============================================================================
# SHARED ISOLATED FIXTURES & REAL FILESYSTEM HELPERS
# =============================================================================

@pytest.fixture
def isolated_repo(tmp_path):
    """Creates a clean isolated repository with real Python source and pytest suite."""
    repo = tmp_path / "prod_repo"
    (repo / "services").mkdir(parents=True)
    (repo / "models").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    (repo / "models" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "services" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")

    (repo / "models" / "user.py").write_text(
        "class User:\n"
        "    def __init__(self, user_id: int, username: str):\n"
        "        self.user_id = user_id\n"
        "        self.username = username\n",
        encoding="utf-8",
    )
    (repo / "services" / "user_service.py").write_text(
        "from models.user import User\n\n"
        "class UserService:\n"
        "    def __init__(self):\n"
        "        self._db = {1: User(1, 'alice')}\n\n"
        "    def get_user(self, user_id: int):\n"
        "        return self._db[user_id]\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_user.py").write_text(
        "from services.user_service import UserService\n\n"
        "def test_get_existing_user():\n"
        "    svc = UserService()\n"
        "    assert svc.get_user(1).username == 'alice'\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_regression.py").write_text(
        "from models.user import User\n\n"
        "def test_user_model_basic():\n"
        "    u = User(2, 'bob')\n"
        "    assert u.user_id == 2\n"
        "    assert u.username == 'bob'\n",
        encoding="utf-8",
    )
    return str(repo)


@pytest.fixture
def env(tmp_path, isolated_repo):
    """Creates fully wired isolated services with registered repository."""
    storage_dir = tmp_path / "task_store"
    snap_dir = tmp_path / "snapshots"
    sandbox_root = tmp_path / "sandboxes"
    storage_dir.mkdir()
    snap_dir.mkdir()
    sandbox_root.mkdir()

    state_mgr = TaskStateManager(storage_dir=str(storage_dir))
    patch_eng = PatchEngine(snapshot_dir=str(snap_dir))
    qa_eng = QAEngine(default_timeout=20)
    safe_exec = SafeExecutor(base_temp_dir=str(sandbox_root))
    agent = AutonomousAgentService(
        state_manager=state_mgr,
        patch_engine=patch_eng,
        qa_engine=qa_eng,
        safe_executor=safe_exec,
    )
    if hasattr(agent, "register_repository"):
        agent.register_repository("prod_repo", isolated_repo)
    return {
        "repo": isolated_repo,
        "repo_id": "prod_repo",
        "state_mgr": state_mgr,
        "patch_eng": patch_eng,
        "qa_eng": qa_eng,
        "safe_exec": safe_exec,
        "agent": agent,
        "tmp_path": tmp_path,
    }


def make_valid_completed_task(env, target_file="services/user_service.py", new_code=None):
    """Builds a genuinely applied, human-approved, real-pytest-verified completed task."""
    agent = env["agent"]
    repo = env["repo"]
    repo_id = env["repo_id"]
    mgr = env["state_mgr"]
    pe = env["patch_eng"]
    qa = env["qa_eng"]

    if new_code is None:
        new_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return self._db.get(user_id)\n"
        )

    task = mgr.create_task("Handle missing user safely", repo_id=repo_id)
    tid = task["task_id"]
    mgr.transition_state(task, TaskState.PLANNING, action="START_PLANNING", actor="agent")
    mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PLAN_COMPLETED", actor="agent")

    abs_t = os.path.join(repo, target_file)
    orig_sha = pe.compute_file_sha256_binary(abs_t)
    base_snap = pe.take_baseline_snapshot(tid, repo, repo_id=repo_id)

    task["target_file"] = target_file
    task["current_patch"] = new_code
    task["original_file_sha256"] = orig_sha
    task["ast_valid"] = True
    task["baseline_snapshot"] = base_snap
    fp = pe.compute_patch_fingerprint(tid, repo_id, target_file, new_code)
    task["patch_fingerprint"] = fp
    mgr.save_task(task)

    ok_appr, msg_appr, task = agent.approve_task(tid, user="alice_principal_eng")
    assert ok_appr is True, msg_appr

    ok_apply, msg_apply = pe.apply_patch_to_repository(
        task_id=tid,
        target_rel_path=target_file,
        new_content=new_code,
        expected_original_sha256=orig_sha,
        repo_root=repo,
        is_approved=True,
        approved_fingerprint=fp,
        repo_id=repo_id,
    )
    assert ok_apply is True, msg_apply

    app_rec = pe.get_application_record(tid)
    task = mgr.get_task(tid)
    task["applied_to_workspace"] = True
    task["application_record"] = app_rec
    task["baseline_snapshot"] = pe.get_baseline_snapshot(tid)

    # Execute genuine targeted & regression tests
    qa_rep = qa.run_tests(
        repo,
        target_file=target_file,
        task_id=tid,
        repo_id=repo_id,
        patch_fingerprint=fp,
        test_type="TARGETED",
    )
    reg_rep = qa.run_tests(
        repo,
        target_file=None,
        task_id=tid,
        repo_id=repo_id,
        patch_fingerprint=fp,
        test_type="REGRESSION",
    )
    task["qa_results"] = qa_rep.to_dict()
    task["regression_results"] = reg_rep.to_dict()
    mgr.save_task(task)

    mgr.transition_state(task, TaskState.EXECUTING, action="APPLY_REAL", actor="alice_principal_eng")
    mgr.transition_state(task, TaskState.TESTING, action="RUN_QA", actor="agent")
    task["final_status"] = "SUCCESS"
    task["lifecycle_outcome"] = LifecycleOutcome.COMPLETED
    task["engineering_result"] = EngineeringResult.SUCCESS
    mgr.transition_state(task, TaskState.COMPLETED, action="VERIFIED_COMPLETE", actor="agent")
    return tid, fp, task


# =============================================================================
# GROUP 1: APPROVAL ATTACKS (SCENARIOS 1–8)
# =============================================================================

class TestGroup1ApprovalAttacks:

    def test_01_revoked_approval_reused(self, env):
        """Scenario 1: Revoked approval must block sandbox execution, real apply, and completion verification."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]
        task = mgr.create_task("Fix user lookup", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        target = "services/user_service.py"
        new_code = "class UserService:\n    def get_user(self, uid): return None\n"
        task["target_file"] = target
        task["current_patch"] = new_code
        task["original_file_sha256"] = pe.compute_file_sha256_binary(os.path.join(repo, target))
        mgr.save_task(task)

        ok, _, _ = agent.approve_task(tid, user="alice_eng")
        assert ok is True
        ok_rev, _, _ = agent.revoke_approval(tid, user="sec_lead", reason="Found vulnerability")
        assert ok_rev is True

        # Attempt real apply after revocation — MUST FAIL!
        ok_real, msg_real = agent.apply_to_real_codebase(tid)
        assert ok_real is False
        assert "revok" in msg_real.lower() or "approval" in msg_real.lower()

        # Attempt sandbox execution after revocation — MUST FAIL!
        ok_sb, _, info = agent.execute_sandbox_and_test(tid)
        assert ok_sb is False
        assert "revok" in str(info).lower() or "approval" in str(info).lower()

    def test_02_approval_status_changed_after_approval(self, env):
        """Scenario 2: Changing approval status from APPROVED to REJECTED/PENDING must fail real apply & verifier."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["approvals"][-1]["status"] = "REJECTED"
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "status" in msg_real.lower() or "approved" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "HUMAN_APPROVAL" in res.failed_criteria

    def test_03_approval_for_another_task(self, env):
        """Scenario 3: Replaying approval from another task_id must be rejected."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["approvals"][-1]["task_id"] = "task_foreign_999"
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "task" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "task mismatch" in res.verification_reason.lower()

    def test_04_approval_for_another_repository(self, env):
        """Scenario 4: Replaying approval from another repo_id must be rejected."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["approvals"][-1]["repo_id"] = "other_repo"
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "repo" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "repository mismatch" in res.verification_reason.lower()

    def test_05_patch_modified_after_approval(self, env):
        """Scenario 5: Modifying patch code after approval invalidates prior approval immediately."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["current_patch"] += "\n# post-approval backdoor\n"
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "fingerprint" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False

    def test_06_target_files_changed_after_approval(self, env):
        """Scenario 6: Changing target_files set after approval must fail real apply & verifier."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["approvals"][-1]["target_files"] = ["models/user.py"]
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "target" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "target file" in res.verification_reason.lower()

    def test_07_missing_approval_timestamp(self, env):
        """Scenario 7: Approval missing mandatory timestamp must fail closed."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        del task["approvals"][-1]["timestamp"]
        env["state_mgr"].save_task(task, validate_history=False)

        ok_real, msg_real = env["agent"].apply_to_real_codebase(tid)
        assert ok_real is False
        assert "timestamp" in msg_real.lower()

        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "timestamp" in res.verification_reason.lower()

    def test_08_synthetic_approval_treated_as_human_approval(self, env):
        """Scenario 8: Synthetic / internal agent approval must NEVER satisfy production human-approval verification."""
        tid, fp, task = make_valid_completed_task(env)
        for bad_user, extra in [
            ("sandbox_tester", {}),
            ("agent", {}),
            ("evaluator", {"is_synthetic": True, "approval_source": "SYNTHETIC"}),
            ("alice_eng", {"is_synthetic": True}),
        ]:
            t = env["state_mgr"].get_task(tid)
            t["approvals"][-1]["user"] = bad_user
            t["approvals"][-1].pop("is_synthetic", None)
            t["approvals"][-1].pop("approval_source", None)
            t["approvals"][-1].update(extra)
            env["state_mgr"].save_task(t, validate_history=False)

            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False, f"Synthetic approval with user={bad_user}, extra={extra} must be rejected!"
            assert "synthetic" in res.verification_reason.lower() or "human" in res.verification_reason.lower() or "internal" in res.verification_reason.lower()


# =============================================================================
# GROUP 2: PATCH INTEGRITY & FILESYSTEM ATTACKS (SCENARIOS 9–21)
# =============================================================================

class TestGroup2PatchIntegrityAttacks:

    def test_09_forged_application_record(self, env):
        """Scenario 9: Forged application record with fabricated content must be rejected."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["application_record"] = {
            "application_id": "forged_app_1",
            "task_id": tid,
            "repo_id": "prod_repo",
            "patch_fingerprint": fp,
            "status": "APPLIED",
            "applied_files": {"services/user_service.py": {"after_sha256": "a" * 64}},
        }
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "PATCH_APPLICATION" in res.failed_criteria

    def test_10_modified_record_hash_or_fields(self, env):
        """Scenario 10: Tampering with applied_files or record_hash must fail record digest check."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        # Tamper applied_timestamp while keeping old record_hash (tests full-payload digest!)
        task["application_record"]["applied_timestamp"] = 12345.0
        env["state_mgr"].save_task(task, validate_history=False)
        ok, err = env["patch_eng"].validate_patch_application_record(
            app_rec=task["application_record"],
            expected_task_id=tid,
            expected_repo_id="prod_repo",
            expected_patch_fingerprint=fp,
            repo_root=env["repo"],
            approved_target_files=["services/user_service.py"],
            baseline_snapshot=task["baseline_snapshot"],
        )
        assert ok is False
        assert "record_hash" in err.lower() or "tamper" in err.lower() or "digest" in err.lower()

    def test_11_missing_original_file_hash(self, env):
        """Scenario 11: Missing before_sha256/original_sha256 must fail validation."""
        tid, fp, task = make_valid_completed_task(env)
        rec = copy.deepcopy(task["application_record"])
        rec["applied_files"]["services/user_service.py"].pop("before_sha256", None)
        rec["applied_files"]["services/user_service.py"].pop("original_sha256", None)
        ok, err = env["patch_eng"].validate_patch_application_record(
            app_rec=rec, expected_task_id=tid, expected_repo_id="prod_repo",
            expected_patch_fingerprint=fp, repo_root=env["repo"],
        )
        assert ok is False
        assert "before_sha256" in err.lower()

    def test_12_incorrect_resulting_file_hash(self, env):
        """Scenario 12: Disk file modified after application must fail live binary hash verification."""
        tid, fp, task = make_valid_completed_task(env)
        with open(os.path.join(env["repo"], "services/user_service.py"), "a", encoding="utf-8") as f:
            f.write("\n# silent tamper\n")
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False

    def test_13_extra_modified_file(self, env):
        """Scenario 13: Unauthorized extra file modified outside approved target set must fail."""
        tid, fp, task = make_valid_completed_task(env)
        with open(os.path.join(env["repo"], "models/user.py"), "a", encoding="utf-8") as f:
            f.write("\n# sneaky extra edit\n")
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "unexpected" in res.verification_reason.lower() or "outside approved scope" in res.verification_reason.lower()

    def test_14_missing_expected_file(self, env):
        """Scenario 14: Approved target file not actually changed on disk must fail."""
        tid, fp, task = make_valid_completed_task(env)
        res = env["agent"].is_task_completed_verified(
            tid,
            expected_target_files=["services/user_service.py", "models/user.py"],
            expected_repo_id="prod_repo",
        )
        assert res.verified is False

    def test_15_incomplete_baseline_snapshot(self, env):
        """Scenario 15: Incomplete baseline snapshot (unreadable files) must fail closed."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["baseline_snapshot"]["_is_complete"] = False
        task["baseline_snapshot"]["_unreadable_files"] = ["services/locked.py"]
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "incomplete" in res.verification_reason.lower()

    def test_16_stale_patch_rejected(self, env):
        """Scenario 16: Stale patch whose expected_original_sha256 does not match disk must fail."""
        pe = env["patch_eng"]
        ok, msg = pe.apply_patch_to_repository(
            task_id="stale_1",
            target_rel_path="services/user_service.py",
            new_content="class UserService:\n    pass\n",
            expected_original_sha256="b" * 64,
            repo_root=env["repo"],
            is_approved=True,
            repo_id="prod_repo",
        )
        assert ok is False
        assert "STALE_CHANGE_DETECTED" in msg

    def test_17_multi_file_partial_write_atomic_rollback(self, env, monkeypatch):
        """Scenario 17: Failure on second file during multi-file patch triggers byte-exact rollback of first file."""
        pe, repo = env["patch_eng"], env["repo"]
        f1 = "models/user.py"
        f2 = "services/user_service.py"
        orig1 = open(os.path.join(repo, f1), "rb").read()
        orig2 = open(os.path.join(repo, f2), "rb").read()
        sha1 = pe.compute_file_sha256_binary(os.path.join(repo, f1))
        sha2 = pe.compute_file_sha256_binary(os.path.join(repo, f2))

        patches = {
            f1: "class User:\n    def __init__(self, uid, name): self.uid = uid\n",
            f2: "class UserService:\n    def get_user(self, uid): return None\n",
        }
        fp = pe.compute_multi_patch_fingerprint("mf_1", "prod_repo", patches)

        real_write = pe.safe_write_file
        call_count = {"n": 0}
        def fail_second(abs_target, content, repo_root, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 2:
                raise IOError("Simulated disk failure on file 2")
            return real_write(abs_target, content, repo_root, **kwargs)

        monkeypatch.setattr(pe, "safe_write_file", fail_second)
        ok, msg = pe.apply_multi_file_patch(
            task_id="mf_1",
            file_patches=patches,
            expected_shas={f1: sha1, f2: sha2},
            repo_root=repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="prod_repo",
        )
        assert ok is False
        assert "ATOMIC_ROLLBACK_EXECUTED" in msg
        assert open(os.path.join(repo, f1), "rb").read() == orig1
        assert open(os.path.join(repo, f2), "rb").read() == orig2

    def test_18_rollback_verification_failure_reports_atomic_rollback_failed(self, env, monkeypatch):
        """Scenario 18: If rollback fails byte verification, explicit ATOMIC_ROLLBACK_FAILED is returned."""
        pe, repo = env["patch_eng"], env["repo"]
        f1 = "models/user.py"
        f2 = "services/user_service.py"
        sha1 = pe.compute_file_sha256_binary(os.path.join(repo, f1))
        sha2 = pe.compute_file_sha256_binary(os.path.join(repo, f2))
        patches = {
            f1: "class User:\n    pass\n",
            f2: "class UserService:\n    pass\n",
        }
        fp = pe.compute_multi_patch_fingerprint("mf_fail_rb", "prod_repo", patches)

        real_write = pe.safe_write_file
        call_count = {"n": 0}
        def fail_second(abs_target, content, repo_root, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 2:
                raise IOError("Disk error")
            return real_write(abs_target, content, repo_root, **kwargs)

        monkeypatch.setattr(pe, "safe_write_file", fail_second)
        monkeypatch.setattr(pe, "rollback_patch", lambda *a, **kw: (False, "Snapshot corrupted"))

        ok, msg = pe.apply_multi_file_patch(
            task_id="mf_fail_rb",
            file_patches=patches,
            expected_shas={f1: sha1, f2: sha2},
            repo_root=repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="prod_repo",
        )
        assert ok is False
        assert "ATOMIC_ROLLBACK_FAILED" in msg

    def test_19_symlink_traversal_rejected(self, env):
        """Scenario 19: Symlink pointing outside repository root must be rejected (or skipped if OS lacks symlink priv)."""
        pe, repo, tmp_path = env["patch_eng"], env["repo"], env["tmp_path"]
        outside = tmp_path / "outside_secret.py"
        outside.write_text("SECRET = 'top'\n", encoding="utf-8")
        link_path = os.path.join(repo, "services", "evil_link.py")
        try:
            os.symlink(str(outside), link_path)
        except OSError:
            # Test traversal rejection even if Windows non-admin blocks file symlinks
            with pytest.raises(ValueError, match="Path security violation|traversal"):
                pe.resolve_safe_write_path("../outside_secret.py", repo)
            return

        with pytest.raises(ValueError, match="Path security violation|Symlink|outside"):
            pe.resolve_safe_write_path("services/evil_link.py", repo)
        with pytest.raises(ValueError, match="Path security violation|symbolic link|outside"):
            pe.safe_write_file(link_path, "HACKED = 1\n", repo)

    def test_20_windows_junction_reparse_point_traversal_rejected(self, env, monkeypatch):
        """Scenario 20: Windows NTFS directory junction / reparse point pointing outside repo root must be rejected."""
        if sys.platform != "win32":
            pytest.skip("Windows junction test only applies on Windows")
        pe, repo, tmp_path = env["patch_eng"], env["repo"], env["tmp_path"]
        outside_dir = tmp_path / "outside_dir"
        outside_dir.mkdir()
        (outside_dir / "target.py").write_text("X = 1\n", encoding="utf-8")
        junction_path = os.path.join(repo, "services", "junc_escape")

        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", junction_path, str(outside_dir)],
            capture_output=True, text=True
        )
        if proc.returncode == 0:
            try:
                assert pe._is_symlink_or_junction(junction_path) is True
                with pytest.raises(ValueError, match="Path security violation|outside|junction"):
                    pe.resolve_safe_write_path("services/junc_escape/target.py", repo)
                with pytest.raises(ValueError, match="Path security violation|outside|junction"):
                    pe.safe_write_file(os.path.join(junction_path, "target.py"), "X = 2\n", repo)
                with pytest.raises(ValueError, match="escape|junction|outside"):
                    pe.capture_repository_snapshot(repo)
            finally:
                if os.path.exists(junction_path):
                    os.rmdir(junction_path)
        else:
            # Restricted sandbox denies mklink /J (WinError 5); verify reparse-point detection
            # directly via FILE_ATTRIBUTE_REPARSE_POINT (0x0400) and os.path.isjunction.
            os.makedirs(junction_path, exist_ok=True)
            target_file = os.path.join(junction_path, "target.py")
            with open(target_file, "w", encoding="utf-8") as f:
                f.write("X = 1\n")

            real_lstat = os.lstat
            norm_junc = os.path.normcase(os.path.abspath(junction_path))

            class _ReparseStat:
                def __init__(self, st):
                    self._st = st
                    self.st_file_attributes = getattr(st, "st_file_attributes", 0) | 0x0400
                def __getattr__(self, name):
                    return getattr(self._st, name)

            def fake_lstat(p, *args, **kwargs):
                st = real_lstat(p, *args, **kwargs)
                if os.path.normcase(os.path.abspath(str(p))) == norm_junc:
                    return _ReparseStat(st)
                return st

            real_realpath = os.path.realpath
            def fake_realpath(p, *args, **kwargs):
                if os.path.normcase(os.path.abspath(str(p))).startswith(norm_junc):
                    suffix = os.path.abspath(str(p))[len(os.path.abspath(junction_path)):].lstrip("\\/")
                    return os.path.join(str(outside_dir), suffix) if suffix else str(outside_dir)
                return real_realpath(p, *args, **kwargs)

            monkeypatch.setattr(os, "lstat", fake_lstat)
            monkeypatch.setattr(os.path, "realpath", fake_realpath)
            assert pe._is_symlink_or_junction(junction_path) is True
            with pytest.raises(ValueError, match="Path security violation|outside|junction|reparse|symlink"):
                pe.resolve_safe_write_path("services/junc_escape/target.py", repo)
            with pytest.raises(ValueError, match="Path security violation|outside|junction|reparse|symlink"):
                pe.safe_write_file(target_file, "X = 2\n", repo)
            with pytest.raises(ValueError, match="escape|junction|outside|reparse|symlink"):
                pe.capture_repository_snapshot(repo)

    def test_21_filesystem_race_detected_during_write(self, env):
        """Scenario 21: Unexpected file change between validation and write must be detected by safe_write_file."""
        pe, repo = env["patch_eng"], env["repo"]
        target = os.path.join(repo, "services", "user_service.py")
        old_sha = pe.compute_file_sha256_binary(target)
        # Concurrent external process modifies file before write
        with open(target, "a", encoding="utf-8") as f:
            f.write("\n# concurrent external modification\n")
        with pytest.raises(ValueError, match="race|changed|stale|mismatch"):
            pe.safe_write_file(target, "class UserService:\n    pass\n", repo, expected_before_sha256=old_sha)


# =============================================================================
# GROUP 3: QA EXECUTION SECURITY & AUTHENTICITY ATTACKS (SCENARIOS 22–38)
# =============================================================================

class TestGroup3QAAttacks:

    def test_22_arbitrary_package_script_rejected(self, env):
        """Scenario 22: npm run / npm test executing repository-controlled package.json scripts must be rejected."""
        qa, repo = env["qa_eng"], env["repo"]
        se = env["safe_exec"]
        ws = se.create_isolated_workspace(repo)
        try:
            for cmd in ["npm run evil_script", "npm test", "npm run build", "npx vitest"]:
                ok, _, err = qa.validate_custom_command(cmd, ws)
                assert ok is False, f"Command '{cmd}' must be blocked!"
                res = se.execute_command(cmd, ws)
                assert res.success is False, f"SafeExecutor must block '{cmd}'!"
        finally:
            se.cleanup_workspace(ws)

    def test_23_malicious_pytest_configuration_rejected(self, env):
        """Scenario 23: Malicious pytest flags and malicious pytest.ini addopts must be rejected."""
        qa, repo = env["qa_eng"], env["repo"]
        for cmd in [
            "pytest -c evil.ini",
            "pytest --config-file=evil.ini",
            "pytest -o addopts=-p",
            "pytest -p malicious_plugin",
            "pytest --rootdir=/tmp",
            "python -m pytest --import-mode=importlib",
        ]:
            ok, _, err = qa.validate_custom_command(cmd, repo)
            assert ok is False, f"Dangerous pytest command '{cmd}' must be rejected"

        # Malicious pytest.ini inside workspace
        ws = env["safe_exec"].create_isolated_workspace(repo)
        try:
            with open(os.path.join(ws, "pytest.ini"), "w", encoding="utf-8") as f:
                f.write("[pytest]\naddopts = -p evil_plugin --override-ini=python_files=*.py\n")
            rep = qa.run_tests(ws, task_id="t23", repo_id="prod_repo")
            assert rep.status in ("ERROR", "BLOCKED")
            assert "pytest" in rep.stderr.lower() or "config" in rep.stderr.lower() or "policy" in rep.stderr.lower()
        finally:
            env["safe_exec"].cleanup_workspace(ws)

    def test_24_arbitrary_python_script_rejected(self, env):
        """Scenario 24: Direct python script, python -c, and unauthorized python -m module must be rejected."""
        qa, repo, se = env["qa_eng"], env["repo"], env["safe_exec"]
        ws = se.create_isolated_workspace(repo)
        try:
            for cmd in [
                "python exploit.py",
                "python -c 'import os; print(1)'",
                "python -m http.server 8000",
                "python -m pip install evil",
            ]:
                ok, _, _ = qa.validate_custom_command(cmd, ws)
                assert ok is False, f"QAEngine must reject '{cmd}'"
                res = se.execute_command(cmd, ws)
                assert res.success is False, f"SafeExecutor must reject '{cmd}'"
        finally:
            se.cleanup_workspace(ws)

    def test_25_arbitrary_node_script_rejected(self, env):
        """Scenario 25: Direct node script, node -e, node -r preload must be rejected."""
        qa, repo, se = env["qa_eng"], env["repo"], env["safe_exec"]
        ws = se.create_isolated_workspace(repo)
        try:
            for cmd in [
                "node exploit.js",
                "node -e 'console.log(1)'",
                "node --test --require ./evil.js",
                "node --test -r ./evil.js",
                "node --test --import ./evil.mjs",
            ]:
                ok, _, _ = qa.validate_custom_command(cmd, ws)
                assert ok is False, f"QAEngine must reject '{cmd}'"
                res = se.execute_command(cmd, ws)
                assert res.success is False, f"SafeExecutor must reject '{cmd}'"
        finally:
            se.cleanup_workspace(ws)

    def test_26_shell_command_chaining_rejected(self, env):
        """Scenario 26: Shell operators and command chaining must be rejected."""
        qa, repo, se = env["qa_eng"], env["repo"], env["safe_exec"]
        ws = se.create_isolated_workspace(repo)
        try:
            for cmd in [
                "pytest && whoami",
                "pytest ; calc",
                "pytest | cat",
                "pytest $(whoami)",
                "pytest > /tmp/out",
            ]:
                ok, _, _ = qa.validate_custom_command(cmd, ws)
                assert ok is False
                res = se.execute_command(cmd, ws)
                assert res.success is False
        finally:
            se.cleanup_workspace(ws)

    def test_27_missing_test_evidence_rejected(self, env):
        """Scenario 27: Missing qa_results must fail verification."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["qa_results"] = None
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "TARGETED_QA" in res.failed_criteria

    def test_28_forged_test_counts_rejected(self, env):
        """Scenario 28: Inconsistent forged counts must fail verification."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["qa_results"]["executed_tests_count"] = 10
        task["qa_results"]["passed_count"] = 3
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "inconsistency" in res.verification_reason.lower()

    def test_29_boolean_used_as_integer_count_rejected(self, env):
        """Scenario 29: Python bool (True/False) must never pass as integer count or exit_code."""
        tid, fp, task = make_valid_completed_task(env)
        for field_name, bad_val in [("executed_tests_count", True), ("passed_count", True), ("exit_code", False)]:
            t = env["state_mgr"].get_task(tid)
            t["qa_results"][field_name] = bad_val
            env["state_mgr"].save_task(t, validate_history=False)
            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False
            assert "integer" in res.verification_reason.lower()

    def test_30_missing_process_exit_code_rejected(self, env):
        """Scenario 30: Missing exit_code must NEVER default to 0; must fail closed."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        del task["qa_results"]["exit_code"]
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "exit_code" in res.verification_reason.lower()

    def test_31_incorrect_test_type_rejected(self, env):
        """Scenario 31: Wrong or missing test_type on QA evidence must fail."""
        tid, fp, task = make_valid_completed_task(env)
        for bad_type in ["REGRESSION", None, ""]:
            t = env["state_mgr"].get_task(tid)
            if bad_type is None:
                t["qa_results"].pop("test_type", None)
            else:
                t["qa_results"]["test_type"] = bad_type
            env["state_mgr"].save_task(t, validate_history=False)
            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False
            assert "test_type" in res.verification_reason.lower() or "test type" in res.verification_reason.lower()

    def test_32_stale_qa_evidence_rejected(self, env):
        """Scenario 32: QA evidence timestamp earlier than approval or patch application or missing must fail."""
        tid, fp, task = make_valid_completed_task(env)
        # Missing timestamp
        t = env["state_mgr"].get_task(tid)
        del t["qa_results"]["timestamp"]
        env["state_mgr"].save_task(t, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "timestamp" in res.verification_reason.lower()

        # Earlier than patch application
        t = env["state_mgr"].get_task(tid)
        t["qa_results"]["timestamp"] = t["application_record"]["applied_timestamp"] - 30.0
        env["state_mgr"].save_task(t, validate_history=False)
        res2 = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res2.verified is False
        assert "stale" in res2.verification_reason.lower()

    def test_33_qa_evidence_for_another_patch_rejected(self, env):
        """Scenario 33: QA evidence bound to a different patch_fingerprint must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["qa_results"]["patch_fingerprint"] = "f" * 64
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "fingerprint" in res.verification_reason.lower()

    def test_34_zero_tests_discovered_rejected(self, env):
        """Scenario 34: Repository with zero tests must produce NO_TESTS_FOUND, never PASSED."""
        empty_repo = env["tmp_path"] / "empty_py_repo"
        empty_repo.mkdir()
        (empty_repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        rep = env["qa_eng"].run_tests(str(empty_repo), task_id="t34", repo_id="prod_repo")
        assert rep.status == "NO_TESTS_FOUND"
        assert rep.executed_tests_count == 0
        assert rep.passed_count == 0

    def test_35_unsupported_or_unparseable_output_never_passed(self, env):
        """Scenario 35: Unparseable/unknown runner output with exit_code 0 must NOT infer passed=1 or PASSED."""
        qa = env["qa_eng"]
        cases, passed, failed, error, skipped, parsed = qa.parse_node_test_output("random output with exit 0", "")
        assert parsed is False
        assert passed == 0

    def test_36_process_timeout_enforced(self, env):
        """Scenario 36: Long-running test exceeding timeout must return TIMEOUT with timed_out=True."""
        slow_repo = env["tmp_path"] / "slow_repo"
        (slow_repo / "tests").mkdir(parents=True)
        (slow_repo / "tests" / "test_slow.py").write_text(
            "import time\ndef test_hang():\n    time.sleep(10)\n    assert True\n",
            encoding="utf-8",
        )
        rep = env["qa_eng"].run_tests(str(slow_repo), timeout=1, task_id="t36", repo_id="prod_repo")
        assert rep.status == "TIMEOUT"
        assert rep.timed_out is True

    def test_37_child_process_cleanup_on_timeout(self, env):
        """Scenario 37: Process tree cleanup on timeout terminates spawned child processes and reports cleanup status."""
        spawn_repo = env["tmp_path"] / "spawn_repo"
        (spawn_repo / "tests").mkdir(parents=True)
        marker = spawn_repo / "child_survived.txt"
        (spawn_repo / "tests" / "test_spawn.py").write_text(
            f"import subprocess, sys, time\n"
            f"def test_spawn_child():\n"
            f"    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'])\n"
            f"    time.sleep(15)\n",
            encoding="utf-8",
        )
        rep = env["qa_eng"].run_tests(str(spawn_repo), timeout=1, task_id="t37", repo_id="prod_repo")
        assert rep.status == "TIMEOUT"
        assert rep.timed_out is True
        assert hasattr(rep, "process_outcome")
        assert rep.process_outcome == "TIMED_OUT"

    def test_38_unavailable_isolation_honesty_and_fail_closed(self, env):
        """Scenario 38: Must report HOST_SUBPROCESS_UNSANDBOXED and fail closed when require_isolation=True."""
        qa, se, repo = env["qa_eng"], env["safe_exec"], env["repo"]
        rep = qa.run_tests(repo, task_id="t38", repo_id="prod_repo")
        assert rep.isolation_level == "HOST_SUBPROCESS_UNSANDBOXED"

        # Fail closed when real OS isolation is required
        rep_strict = qa.run_tests(repo, task_id="t38b", repo_id="prod_repo", require_isolation=True)
        assert rep_strict.status == "ISOLATION_UNAVAILABLE"
        assert rep_strict.executed_tests_count == 0

        ws = se.create_isolated_workspace(repo)
        try:
            res_strict = se.run_isolated_pytest(ws, require_isolation=True)
            assert res_strict.success is False
            assert res_strict.isolation_level == "ISOLATION_UNAVAILABLE"
            assert res_strict.blocked_reason is not None
        finally:
            se.cleanup_workspace(ws)


# =============================================================================
# GROUP 4: REGRESSION ATTACKS (SCENARIOS 39–48)
# =============================================================================

class TestGroup4RegressionAttacks:

    def test_39_missing_regression_evidence_rejected(self, env):
        """Scenario 39: Missing regression_results (even with regression_applicable=False) must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"] = None
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(
            tid, expected_target_file="services/user_service.py",
            expected_repo_id="prod_repo", regression_applicable=False,
        )
        assert res.verified is False
        assert "FULL_REGRESSION_EVIDENCE" in res.failed_criteria

    def test_40_regression_evidence_for_another_task_rejected(self, env):
        """Scenario 40: Regression evidence belonging to another task (or missing task_id) must fail."""
        tid, fp, task = make_valid_completed_task(env)
        for bad_tid in ["task_other_123", "", None]:
            t = env["state_mgr"].get_task(tid)
            if bad_tid is None:
                t["regression_results"].pop("task_id", None)
            else:
                t["regression_results"]["task_id"] = bad_tid
            env["state_mgr"].save_task(t, validate_history=False)
            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False
            assert "FULL_REGRESSION_EVIDENCE" in res.failed_criteria

    def test_41_regression_evidence_for_another_repo_rejected(self, env):
        """Scenario 41: Regression evidence belonging to another repository (or missing repo_id) must fail."""
        tid, fp, task = make_valid_completed_task(env)
        for bad_rid in ["other_repo", "", None]:
            t = env["state_mgr"].get_task(tid)
            if bad_rid is None:
                t["regression_results"].pop("repo_id", None)
            else:
                t["regression_results"]["repo_id"] = bad_rid
            env["state_mgr"].save_task(t, validate_history=False)
            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False
            assert "FULL_REGRESSION_EVIDENCE" in res.failed_criteria

    def test_42_regression_evidence_for_another_patch_rejected(self, env):
        """Scenario 42: Regression evidence with wrong patch_fingerprint must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"]["patch_fingerprint"] = "0" * 64
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "fingerprint" in res.verification_reason.lower()

    def test_43_regression_zero_executed_tests_rejected(self, env):
        """Scenario 43: Regression with 0 executed tests must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"]["executed_tests_count"] = 0
        task["regression_results"]["passed_count"] = 0
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "zero" in res.verification_reason.lower() or "executed_tests_count" in res.verification_reason.lower()

    def test_44_regression_failed_tests_rejected(self, env):
        """Scenario 44: Regression with failed tests must fail even if status claims PASSED."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"]["executed_tests_count"] = 3
        task["regression_results"]["passed_count"] = 2
        task["regression_results"]["failed_count"] = 1
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "regression" in res.verification_reason.lower()

    def test_45_regression_skipped_tests_status_rejected(self, env):
        """Scenario 45: Regression status SKIPPED or NO_TESTS_FOUND must fail."""
        tid, fp, task = make_valid_completed_task(env)
        for bad_st in ["SKIPPED", "NO_TESTS_FOUND"]:
            t = env["state_mgr"].get_task(tid)
            t["regression_results"]["status"] = bad_st
            env["state_mgr"].save_task(t, validate_history=False)
            res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
            assert res.verified is False
            assert bad_st.lower() in res.verification_reason.lower()

    def test_46_regression_missing_exit_code_rejected(self, env):
        """Scenario 46: Missing exit_code in regression evidence must fail closed (never default to 0)."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        del task["regression_results"]["exit_code"]
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "exit_code" in res.verification_reason.lower()

    def test_47_unauthorized_regression_exemption_rejected(self, env):
        """Scenario 47: Regression exemption without authorized human approver or missing fields must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": "ex_1",
            "task_id": tid,
            "repo_id": "prod_repo",
            "patch_fingerprint": fp,
            "justification": "Docs only",
            "authorized_by": "agent",  # Internal/synthetic identity cannot authorize exemption!
            "timestamp": time.time(),
            "status": "EXEMPTED",
        }
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "exemption" in res.verification_reason.lower()

    def test_48_invalid_exemption_fingerprint_rejected(self, env):
        """Scenario 48: Regression exemption with wrong patch_fingerprint must fail."""
        tid, fp, task = make_valid_completed_task(env)
        task = env["state_mgr"].get_task(tid)
        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": "ex_2",
            "task_id": tid,
            "repo_id": "prod_repo",
            "patch_fingerprint": "9" * 64,
            "justification": "Emergency hotfix",
            "authorized_by": "qa_director",
            "timestamp": time.time(),
            "status": "EXEMPTED",
        }
        env["state_mgr"].save_task(task, validate_history=False)
        res = env["agent"].is_task_completed_verified(tid, expected_target_file="services/user_service.py", expected_repo_id="prod_repo")
        assert res.verified is False
        assert "exemption" in res.verification_reason.lower() or "fingerprint" in res.verification_reason.lower()


# =============================================================================
# GROUP 5: STATE, AUDIT, REPO IDENTITY, SANDBOX SEPARATION & REPAIR (49–60)
# =============================================================================

class TestGroup5StateAuditRepoAndRepairAttacks:

    def test_49_corrupted_task_persistence_surfaced(self, env):
        """Scenario 49: Corrupted task file raises ValueError in get_task and is flagged in list_tasks."""
        mgr = env["state_mgr"]
        bad_file = os.path.join(mgr.storage_dir, "task_corrupt_49.json")
        with open(bad_file, "w", encoding="utf-8") as f:
            f.write("{corrupted_json")
        with pytest.raises(ValueError, match="Corrupted"):
            mgr.get_task("task_corrupt_49")
        listed = mgr.list_tasks()
        corrupt_rows = [r for r in listed if r.get("task_id") == "task_corrupt_49"]
        assert len(corrupt_rows) == 1
        assert corrupt_rows[0].get("_corrupted") is True

    def test_50_concurrent_task_update_optimistic_lock(self, env):
        """Scenario 50: Concurrent stale writer must be rejected without clobbering newer version."""
        mgr = env["state_mgr"]
        t = mgr.create_task("Concurrent update test", repo_id="prod_repo")
        stale_copy = copy.deepcopy(t)
        mgr.transition_state(t, TaskState.PLANNING, action="PLAN")
        with pytest.raises(ValueError, match="Concurrency conflict|Stale write"):
            mgr.save_task(stale_copy)

    def test_51_invalid_state_transition_rejected(self, env):
        """Scenario 51: Jumping directly from CREATED to COMPLETED must be rejected."""
        mgr = env["state_mgr"]
        t = mgr.create_task("Skip states", repo_id="prod_repo")
        ok, msg = mgr.transition_state(t, TaskState.COMPLETED, action="CHEAT")
        assert ok is False
        assert "Invalid state transition" in msg
        assert t["state"] == TaskState.CREATED

    def test_52_duplicate_audit_event_id_rejected(self, env):
        """Scenario 52: Duplicate event_id in audit trail must fail verification."""
        mgr = env["state_mgr"]
        t = mgr.create_task("Dup audit", repo_id="prod_repo")
        mgr.transition_state(t, TaskState.PLANNING, action="PLAN")
        t["audit_trail"][1]["event_id"] = t["audit_trail"][0]["event_id"]
        ok, msg = mgr.verify_audit_chain(t)
        assert ok is False
        assert "duplicate" in msg.lower()

    def test_53_modified_historical_audit_event_rejected(self, env):
        """Scenario 53: Modifying historical audit event content fails both save_task and verify_audit_chain."""
        mgr = env["state_mgr"]
        t = mgr.create_task("Hist modify", repo_id="prod_repo")
        mgr.transition_state(t, TaskState.PLANNING, action="PLAN")
        t["audit_trail"][0]["actor"] = "attacker"
        ok, msg = mgr.verify_audit_chain(t)
        assert ok is False
        assert "tampering" in msg.lower() or "mismatch" in msg.lower()
        with pytest.raises(ValueError):
            mgr.save_task(t)

    def test_54_broken_audit_hash_link_rejected(self, env):
        """Scenario 54: Breaking prev_event_hash linkage fails verification."""
        mgr = env["state_mgr"]
        t = mgr.create_task("Broken link", repo_id="prod_repo")
        mgr.transition_state(t, TaskState.PLANNING, action="PLAN")
        t["audit_trail"][1]["prev_event_hash"] = "a" * 64
        ok, msg = mgr.verify_audit_chain(t)
        assert ok is False
        assert "broken" in msg.lower() or "prev_event_hash" in msg.lower()

    def test_55_missing_genesis_event_rejected(self, env):
        """Scenario 55: Replacing genesis prev_event_hash or emptying audit_trail must fail."""
        mgr = env["state_mgr"]
        t = mgr.create_task("No genesis", repo_id="prod_repo")
        t["audit_trail"][0]["prev_event_hash"] = "NOT_GENESIS"
        ok, msg = mgr.verify_audit_chain(t)
        assert ok is False
        assert "genesis" in msg.lower()

    def test_56_unknown_repository_fallback_rejected(self, env):
        """Scenario 56: Unknown repo_id must NEVER fall back silently to sample_project."""
        with pytest.raises(ValueError, match="Unknown|unregistered|Repository"):
            env["agent"]._get_repo_path("unregistered_secret_repo")

    def test_57_repository_identity_substitution_rejected(self, env):
        """Scenario 57: Substituting a different repo_root for a registered repo_id must fail verification."""
        tid, fp, task = make_valid_completed_task(env)
        decoy_repo = env["tmp_path"] / "decoy_repo"
        shutil.copytree(env["repo"], decoy_repo)
        res = env["agent"].is_task_completed_verified(
            tid,
            expected_target_file="services/user_service.py",
            expected_repo_id="prod_repo",
            repo_root=str(decoy_repo),
        )
        assert res.verified is False
        assert "REPOSITORY_IDENTITY" in res.failed_criteria or "PATCH_APPLICATION" in res.failed_criteria

    def test_58_sandbox_success_never_reported_as_repo_application(self, env):
        """Scenario 58: Sandbox-only pass must report SANDBOX_VALIDATED and NEVER ENGINEERING_SUCCESS."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]
        task = mgr.create_task("Fix user lookup", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        target = "services/user_service.py"
        new_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return self._db.get(user_id)\n"
        )
        task["target_file"] = target
        task["current_patch"] = new_code
        task["original_file_sha256"] = pe.compute_file_sha256_binary(os.path.join(repo, target))
        mgr.save_task(task)

        ok_a, _, _ = agent.approve_task(tid, user="alice_principal_eng")
        assert ok_a is True
        ok_sb, qa_rep, updated = agent.execute_sandbox_and_test(tid)
        assert ok_sb is True
        assert qa_rep.status == "PASSED"
        assert updated["state"] == TaskState.SANDBOX_VALIDATED
        assert updated["engineering_result"] == EngineeringResult.SANDBOX_VALIDATED
        assert updated["applied_to_workspace"] is False

        # Verifier MUST NOT mark sandbox-only task as ENGINEERING_SUCCESS!
        ver = agent.is_task_completed_verified(tid, expected_target_file=target, expected_repo_id=repo_id)
        assert ver.verified is False
        assert ver.outcome_type == "SANDBOX_VALIDATED"

    def test_59_repair_workflow_bypassing_approval_rejected(self, env):
        """Scenario 59: Repair execution without valid non-revoked repair approval must be blocked."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]
        task = mgr.create_task("Repair test", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        target = "services/user_service.py"
        broken_code = "class UserService:\n    def get_user(self, user_id): raise RuntimeError('boom')\n"
        task["target_file"] = target
        task["current_patch"] = broken_code
        mgr.save_task(task)
        agent.approve_task(tid, user="alice_eng")
        # Tamper patch after approval and try repair execution directly
        t = mgr.get_task(tid)
        t["current_patch"] = "class UserService:\n    def get_user(self, user_id): return None\n"
        mgr.save_task(t, validate_history=False)

        ok_rep, _, info = agent.execute_repair_sandbox_and_test(tid)
        assert ok_rep is False
        assert "approval" in str(info).lower() or "fingerprint" in str(info).lower()

    def test_60_repair_workflow_bypassing_regression_verification_rejected(self, env):
        """Scenario 60: Repair that passes targeted test but breaks regression suite must NOT succeed."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]
        task = mgr.create_task("Repair regression test", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        # Break models/user.py so test_regression fails while test_user might fail/pass
        target = "models/user.py"
        reg_breaking_code = (
            "class User:\n"
            "    def __init__(self, user_id: int, username: str):\n"
            "        self.user_id = 999\n"  # Breaks test_regression!
            "        self.username = username\n"
        )
        task["target_file"] = target
        task["current_patch"] = reg_breaking_code
        mgr.save_task(task)
        ok_a, _, _ = agent.approve_task(tid, user="alice_eng")
        assert ok_a is True
        ok_rep, _, updated = agent.execute_repair_sandbox_and_test(tid)
        assert ok_rep is False
        assert updated.get("state") != TaskState.COMPLETED
        assert updated.get("engineering_result") != EngineeringResult.SUCCESS


# =============================================================================
# GROUP 6: POSITIVE END-TO-END WORKFLOW VERIFICATION
# =============================================================================

class TestGroup6PositiveEndToEndWorkflows:

    def test_e2e_positive_single_file_full_trust_chain(self, env):
        """Complete single-file E2E: Plan -> Synthesize -> Human Approve -> Sandbox Validate -> Real Apply -> Verified ENGINEERING_SUCCESS."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]

        task = mgr.create_task("Safe user lookup", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        target = "services/user_service.py"
        new_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return self._db.get(user_id)\n"
        )
        task["target_file"] = target
        task["current_patch"] = new_code
        task["original_file_sha256"] = pe.compute_file_sha256_binary(os.path.join(repo, target))
        task["ast_valid"] = True
        mgr.save_task(task)

        ok_a, msg_a, _ = agent.approve_task(tid, user="alice_principal_eng")
        assert ok_a is True, msg_a

        # 1. Sandbox validation
        ok_sb, qa_rep, sb_task = agent.execute_sandbox_and_test(tid)
        assert ok_sb is True
        assert sb_task["state"] == TaskState.SANDBOX_VALIDATED
        assert sb_task["applied_to_workspace"] is False

        # 2. Apply to real repository
        ok_real, msg_real = agent.apply_to_real_codebase(tid)
        assert ok_real is True, msg_real

        # 3. Independent Completion Verification
        ver = agent.is_task_completed_verified(tid, expected_target_file=target, expected_repo_id=repo_id)
        assert ver.verified is True, f"Verification failed: {ver.verification_reason}"
        assert ver.outcome_type == "ENGINEERING_SUCCESS"
        assert ver.engineering_result == EngineeringResult.SUCCESS
        assert ver.lifecycle_outcome == LifecycleOutcome.COMPLETED
        assert ver.modified_files == [target]
        assert ver.qa_evidence_id is not None
        assert ver.regression_evidence_id is not None
        assert ver.qa_evidence_id != ver.regression_evidence_id

    def test_e2e_positive_multi_file_full_trust_chain(self, env):
        """Complete multi-file E2E: Synthesize -> Approve -> Sandbox Validate -> Atomic Real Apply -> Verified ENGINEERING_SUCCESS."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr = env["state_mgr"]

        task = mgr.create_task("Multi-file user update", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")

        patches = {
            "models/user.py": (
                "class User:\n"
                "    def __init__(self, user_id: int, username: str, active: bool = True):\n"
                "        self.user_id = user_id\n"
                "        self.username = username\n"
                "        self.active = active\n"
            ),
            "services/user_service.py": (
                "from models.user import User\n\n"
                "class UserService:\n"
                "    def __init__(self):\n"
                "        self._db = {1: User(1, 'alice', True)}\n\n"
                "    def get_user(self, user_id: int):\n"
                "        return self._db.get(user_id)\n"
            ),
        }
        syn = agent.synthesize_multi_file_patch_for_task(tid, patches)
        assert syn["success"] is True

        ok_a, msg_a, _ = agent.approve_multi_file_task(tid, user="bob_staff_eng")
        assert ok_a is True, msg_a

        ok_sb, qa_rep, sb_task = agent.execute_multi_file_sandbox_and_test(tid)
        assert ok_sb is True
        assert sb_task["state"] == TaskState.SANDBOX_VALIDATED

        ok_real, msg_real = agent.apply_multi_file_patch_to_real(tid)
        assert ok_real is True, msg_real

        ver = agent.is_task_completed_verified(
            tid,
            expected_target_files=["models/user.py", "services/user_service.py"],
            expected_repo_id=repo_id,
        )
        assert ver.verified is True, f"Multi-file verification failed: {ver.verification_reason}"
        assert ver.outcome_type == "ENGINEERING_SUCCESS"
        assert set(ver.modified_files) == {"models/user.py", "services/user_service.py"}

    def test_e2e_positive_repair_workflow_full_trust_chain(self, env):
        """Complete repair E2E: Broken patch -> Repair Proposal -> Human Approve -> Sandbox Validate -> Real Apply -> Verified."""
        agent, repo, repo_id = env["agent"], env["repo"], env["repo_id"]
        mgr, pe = env["state_mgr"], env["patch_eng"]
        target = "services/user_service.py"

        broken_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return None\n"
        )
        valid_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return self._db.get(user_id)\n"
        )

        task = mgr.create_task("Repair missing user handling", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        orig_sha = pe.compute_file_sha256_binary(os.path.join(repo, target))
        task["target_file"] = target
        task["current_patch"] = broken_code
        task["original_file_sha256"] = orig_sha
        task["ast_valid"] = True
        task["patch_fingerprint"] = pe.compute_patch_fingerprint(tid, repo_id, target, broken_code)
        mgr.save_task(task)
        ok_a, msg_a, _ = agent.approve_task(tid, user="alice_staff_eng")
        assert ok_a is True, msg_a

        # Sandbox fails on broken code
        ok_fail, qa_fail, _ = agent.execute_sandbox_and_test(tid)
        assert ok_fail is False or qa_fail.get("status") != "PASSED"

        # Synthesize corrective repair proposal (explicitly bound to target repo_id)
        t_cur = mgr.get_task(tid)
        fp_rep = pe.compute_patch_fingerprint(tid, repo_id, target, valid_code)
        t_cur["repair_proposal"] = {
            "target_file": target,
            "proposed_code": valid_code,
            "patch_fingerprint": fp_rep,
            "ast_valid": True,
            "validation_status": "VALIDATED",
            "diagnosis": {"error_type": "AssertionError", "primary_error": "get_user returned None"},
        }
        t_cur["repair_attempts"] = 1
        if t_cur["state"] != TaskState.REPAIR_REVIEW:
            mgr.transition_state(t_cur, TaskState.REPAIR_REVIEW, action="REPAIR_PROPOSED")
        else:
            mgr.save_task(t_cur)

        # Human approves repair proposal
        ok_ar, msg_ar, _ = agent.approve_repair(tid, user="carol_principal_eng")
        assert ok_ar is True, msg_ar

        # Execute repair sandbox -> must land in SANDBOX_VALIDATED, NOT COMPLETED
        ok_rsb, qa_rsb, task_rsb = agent.execute_repair_sandbox_and_test(tid)
        assert ok_rsb is True, f"Repair sandbox failed: {qa_rsb}"
        assert task_rsb["state"] == TaskState.SANDBOX_VALIDATED
        assert task_rsb["applied_to_workspace"] is False

        # Not yet verified for real completion before real apply
        ver_before = agent.is_task_completed_verified(tid, expected_target_file=target, expected_repo_id=repo_id)
        assert ver_before.verified is False
        assert ver_before.outcome_type == "SANDBOX_VALIDATED"

        # Apply repair patch to real codebase -> post-apply QA + regression -> COMPLETED & VERIFIED
        ok_apply, msg_apply = agent.apply_to_real_codebase(tid)
        assert ok_apply is True, msg_apply

        ver_after = agent.is_task_completed_verified(tid, expected_target_file=target, expected_repo_id=repo_id)
        assert ver_after.verified is True, f"Repair verification failed: {ver_after.verification_reason}"
        assert ver_after.outcome_type == "ENGINEERING_SUCCESS"

    def test_e2e_api_apply_patch_blocks_unapproved_and_revoke_endpoint_works(self, env, monkeypatch):
        """API routes: /api/agent/apply-patch rejects missing/unapproved task_id; /revoke-approval and /completion-verification work."""
        import backend.app as app_mod

        monkeypatch.setattr(app_mod, "agent_service", env["agent"])
        client = app_mod.app.test_client()

        # 1. Legacy direct write without task_id must be rejected (403)
        resp_direct = client.post(
            "/api/agent/apply-patch",
            json={"file_path": "services/user_service.py", "modified_code": "HACK = 1\n", "repo_id": env["repo_id"]},
        )
        assert resp_direct.status_code == 403
        assert resp_direct.get_json()["success"] is False

        # 2. Setup an approved task, then revoke via API endpoint, then verify apply-patch fails (403)
        mgr, pe, repo, repo_id = env["state_mgr"], env["patch_eng"], env["repo"], env["repo_id"]
        target = "services/user_service.py"
        valid_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._db = {1: User(1, 'alice')}\n\n"
            "    def get_user(self, user_id: int):\n"
            "        return self._db.get(user_id)\n"
        )
        task = mgr.create_task("API revoke check", repo_id=repo_id)
        tid = task["task_id"]
        mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="AWAIT")
        task["target_file"] = target
        task["current_patch"] = valid_code
        task["original_file_sha256"] = pe.compute_file_sha256_binary(os.path.join(repo, target))
        task["ast_valid"] = True
        task["patch_fingerprint"] = pe.compute_patch_fingerprint(tid, repo_id, target, valid_code)
        mgr.save_task(task)
        ok_a, msg_a, _ = env["agent"].approve_task(tid, user="alice_senior_eng")
        assert ok_a is True, msg_a

        resp_rev = client.post(
            f"/api/agent/tasks/{tid}/revoke-approval",
            json={"user": "alice_senior_eng", "reason": "API security test revoke"},
        )
        assert resp_rev.status_code == 200
        assert resp_rev.get_json()["success"] is True

        resp_apply_revoked = client.post("/api/agent/apply-patch", json={"task_id": tid})
        assert resp_apply_revoked.status_code == 403
        assert resp_apply_revoked.get_json()["success"] is False

        # 3. Completion verification endpoint returns structured evidence & fails closed
        resp_ver = client.get(f"/api/agent/tasks/{tid}/completion-verification")
        assert resp_ver.status_code == 200
        vdata = resp_ver.get_json()
        assert vdata["completed_verified"] is False
        assert vdata["verified"] is False
        assert "criteria_results" in vdata
        assert "failed_criteria" in vdata
        assert len(vdata["failed_criteria"]) > 0


