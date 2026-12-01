"""
DevPilot AI — Phase 4.2.4.2 Adversarial Security Test Suite
Critical Security Hardening, Evidence Integrity & Transactional Persistence

Covers all 7 target areas:
- Area A: QA Command Execution Security & Process Isolation Transparency
- Area B: Race-Resistant Filesystem Operations & Atomic Verified Rollback
- Area C: Cryptographic Patch Application Record Validation (13 Invariants)
- Area D: Strict QA and Regression Evidence Schema & Timestamp Integrity
- Area E: Task Persistence, Path Traversal Defense & Optimistic Concurrency
- Area F: Audit Event Chain Cryptographic Integrity & Sequence Enforcement
- Area G: Multi-State Syntax Verification Accuracy (PASS / FAIL / NOT_SUPPORTED / NOT_VERIFIABLE)
"""

import os
import sys
import time
import json
import uuid
import copy
import hashlib
import pytest
from typing import Dict, Any, List

from backend.services.agent_service import AutonomousAgentService
from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    AuditEventType,
    PolicyOutcome,
    CriterionStatus,
    AuditEvent,
    VerificationResult
)
from backend.services.patch_engine import PatchEngine
from backend.services.qa_engine import QAEngine, QATestReport, TestCaseResult
from backend.services.safe_executor import SafeExecutor, SafeExecutionResult


# =============================================================================
# FIXTURES
# =============================================================================

@pytest.fixture
def temp_repo(tmp_path):
    repo_dir = tmp_path / "adversarial_repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "services").mkdir(parents=True, exist_ok=True)
    (repo_dir / "models").mkdir(parents=True, exist_ok=True)
    return str(repo_dir)


@pytest.fixture
def state_mgr(tmp_path):
    storage_dir = tmp_path / "tasks_storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    return TaskStateManager(storage_dir=str(storage_dir))


@pytest.fixture
def patch_engine(tmp_path):
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    return PatchEngine(snapshot_dir=str(snap_dir))


@pytest.fixture
def qa_engine():
    return QAEngine()


@pytest.fixture
def agent(state_mgr, patch_engine, qa_engine):
    return AutonomousAgentService(
        state_manager=state_mgr,
        patch_engine=patch_engine,
        qa_engine=qa_engine
    )


def helper_setup_complete_task(agent, task, target_file, content, repo_root):
    """Sets up a completely verified task matching all Phase 4.2.4.2 security invariants."""
    tid = task["task_id"]
    mgr = agent.state_manager
    patch_eng = agent.patch_engine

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

    now = time.time()
    fp = patch_eng.compute_patch_fingerprint(tid, "test_repo", target_file, content)

    # 1. Approval Record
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
        "timestamp": now
    }]

    # 2. Patch Application Record
    curr_sha = patch_eng.compute_file_sha256_binary(abs_target)
    base_hash = hashlib.sha256(json.dumps(base_snap, sort_keys=True).encode("utf-8")).hexdigest()
    app_rec = {
        "application_id": f"apprec_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "target_file": target_file,
        "canonical_file_paths": [target_file],
        "applied_files": {
            target_file: {
                "before_sha256": "0" * 64,
                "after_sha256": curr_sha,
                "original_sha256": "0" * 64,
                "applied_sha256": curr_sha,
                "timestamp": now + 0.1
            }
        },
        "status": "APPLIED",
        "patch_fingerprint": fp,
        "applied_fingerprint": fp,
        "applied_timestamp": now + 0.1,
        "baseline_snapshot_hash": base_hash,
        "timestamp": now + 0.1
    }
    raw_sig = f"{app_rec['application_id']}:{tid}:test_repo:{fp}:APPLIED"
    app_rec["record_hash"] = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()
    patch_eng.application_records[tid] = app_rec
    task["application_record"] = app_rec

    # 3. Targeted QA Evidence Record
    task["qa_results"] = {
        "evidence_id": f"qa_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "status": "PASSED",
        "test_type": "TARGETED",
        "patch_fingerprint": fp,
        "executed_tests_count": 5,
        "passed_count": 5,
        "failed_count": 0,
        "error_count": 0,
        "skipped_count": 0,
        "exit_code": 0,
        "test_command": "pytest tests/test_user.py -v",
        "test_framework": "pytest",
        "timestamp": now + 0.5
    }

    # 4. Regression Evidence Record
    task["regression_results"] = {
        "evidence_id": f"reg_{tid}",
        "task_id": tid,
        "repo_id": "test_repo",
        "status": "PASSED",
        "test_type": "REGRESSION",
        "patch_fingerprint": fp,
        "executed_tests_count": 12,
        "passed_count": 12,
        "failed_count": 0,
        "error_count": 0,
        "skipped_count": 0,
        "exit_code": 0,
        "test_command": "pytest tests/ -v",
        "test_framework": "pytest",
        "timestamp": now + 0.8
    }

    task["state"] = TaskState.COMPLETED
    task["final_status"] = "SUCCESS"
    mgr.save_task(task)
    return fp


# =============================================================================
# 1. AREA A: QA COMMAND EXECUTION SECURITY & PROCESS ISOLATION TRANSPARENCY
# =============================================================================

class TestAreaAQACommandExecutionSecurity:
    """Tests command parsing, dangerous flag filtering, and process isolation reporting."""

    def test_a01_qa_engine_reports_host_subprocess_isolation(self, qa_engine, temp_repo):
        """QAEngine test report must explicitly declare honest unsandboxed host subprocess isolation."""
        report = qa_engine.run_tests(temp_repo, target_file="models/user.py")
        assert report.isolation_level == "HOST_SUBPROCESS_UNSANDBOXED"
        assert "HOST_SUBPROCESS_UNSANDBOXED" in report.to_dict()["isolation_level"]

    def test_a02_safe_executor_reports_host_subprocess_isolation(self, temp_repo):
        """SafeExecutor execution result must explicitly declare honest unsandboxed host subprocess isolation."""
        executor = SafeExecutor()
        res = executor.execute_command("python -m pytest --version", workspace_path=temp_repo)
        assert res.isolation_level == "HOST_SUBPROCESS_UNSANDBOXED"
        assert res.to_dict()["isolation_level"] == "HOST_SUBPROCESS_UNSANDBOXED"

    def test_a03_dangerous_pytest_config_flag_c_rejected(self, qa_engine, temp_repo):
        """Custom command with -c / --config pytest override flag must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("pytest -c /tmp/evil.ini", temp_repo)
        assert ok is False
        assert "forbidden" in err.lower() or "blocked flag" in err.lower()

    def test_a04_dangerous_pytest_override_ini_flag_o_rejected(self, qa_engine, temp_repo):
        """Custom command with -o / --override-ini pytest flag must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("pytest -o python_files=evil.py", temp_repo)
        assert ok is False
        assert "forbidden" in err.lower() or "blocked flag" in err.lower()

    def test_a05_dangerous_pytest_plugin_flag_p_rejected(self, qa_engine, temp_repo):
        """Custom command with -p / --plugin pytest flag must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("pytest -p evil_plugin", temp_repo)
        assert ok is False
        assert "forbidden" in err.lower() or "blocked flag" in err.lower()

    def test_a06_dangerous_pytest_import_mode_flag_rejected(self, qa_engine, temp_repo):
        """Custom command with --import-mode pytest flag must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("pytest --import-mode=importlib", temp_repo)
        assert ok is False
        assert "import-mode" in err.lower() or "blocked flag" in err.lower() or "forbidden" in err.lower()

    def test_a07_arbitrary_python_script_execution_rejected(self, qa_engine, temp_repo):
        """Executing arbitrary python scripts directly (e.g. 'python exploit.py') must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("python exploit.py", temp_repo)
        assert ok is False
        assert "-m pytest" in err or "-m unittest" in err

    def test_a08_authorized_python_module_pytest_allowed(self, qa_engine, temp_repo):
        """Structured invocation via 'python -m pytest' is allowed."""
        ok, tokens, err = qa_engine.validate_custom_command("python -m pytest tests/ -v", temp_repo)
        assert ok is True
        assert err is None
        assert tokens[:3] == ["python", "-m", "pytest"]

    def test_a09_arbitrary_node_script_execution_rejected(self, qa_engine, temp_repo):
        """Executing arbitrary node scripts directly (e.g. 'node script.js') must be rejected."""
        ok, tokens, err = qa_engine.validate_custom_command("node script.js", temp_repo)
        assert ok is False
        assert "--test" in err.lower()

    def test_a10_authorized_node_test_runner_allowed(self, qa_engine, temp_repo):
        """Node native test runner 'node --test' is authorized."""
        ok, tokens, err = qa_engine.validate_custom_command("node --test", temp_repo)
        assert ok is True
        assert err is None
        assert tokens[:2] == ["node", "--test"]

    def test_a11_npx_execution_strictly_rejected(self, qa_engine, temp_repo):
        """Invocation of npx is strictly banned due to arbitrary remote package fetching."""
        ok, tokens, err = qa_engine.validate_custom_command("npx jest", temp_repo)
        assert ok is False
        assert "npx" in err.lower()

    def test_a12_npm_install_or_modify_subcommand_rejected(self, qa_engine, temp_repo):
        """Package installation/modification subcommands via npm are rejected."""
        for subcmd in ["install", "add", "publish", "update"]:
            ok, tokens, err = qa_engine.validate_custom_command(f"npm {subcmd} malicious-pkg", temp_repo)
            assert ok is False
            assert "forbidden" in err.lower()


# =============================================================================
# 2. AREA B: RACE-RESISTANT FILESYSTEM OPERATIONS & VERIFIED ROLLBACK
# =============================================================================

class TestAreaBFilesystemSecurityAndRollback:
    """Tests canonical path enforcement, atomic file replacement, and byte-verified rollback."""

    def test_b01_resolve_safe_write_path_rejects_parent_directory_traversal(self, patch_engine, temp_repo):
        """Path traversal outside repo root via '../' must be rejected with ValueError."""
        with pytest.raises(ValueError, match="Path security violation|traversal"):
            patch_engine.resolve_safe_write_path("../../../etc/passwd", temp_repo)

    def test_b02_resolve_safe_write_path_rejects_absolute_path_outside_repo(self, patch_engine, temp_repo):
        """Absolute path outside the repository boundary must be rejected."""
        with pytest.raises(ValueError, match="Path security violation|outside"):
            patch_engine.resolve_safe_write_path("C:\\Windows\\System32\\cmd.exe", temp_repo)

    def test_b03_resolve_safe_write_path_rejects_null_byte_injection(self, patch_engine, temp_repo):
        """Null byte injection in target path must be rejected."""
        with pytest.raises(ValueError, match="null byte"):
            patch_engine.resolve_safe_write_path("services/user.py\0.evil", temp_repo)

    def test_b04_safe_write_file_creates_file_atomically_with_temp_and_fsync(self, patch_engine, temp_repo):
        """safe_write_file must atomically persist content without leaving .tmp files."""
        target = os.path.join(temp_repo, "services", "auth.py")
        content = "def authenticate():\n    return True\n"
        patch_engine.safe_write_file(target, content, temp_repo)

        assert os.path.exists(target)
        with open(target, "r", encoding="utf-8") as f:
            assert f.read() == content

        # Verify no orphaned temporary files remain
        dir_files = os.listdir(os.path.dirname(target))
        assert not any(f.startswith(".tmp_") for f in dir_files)

    def test_b05_safe_write_file_rejects_symlink_target_file(self, patch_engine, temp_repo):
        """Writing to a file that is a symlink must fail fail-closed."""
        real_file = os.path.join(temp_repo, "services", "real.py")
        symlink_file = os.path.join(temp_repo, "services", "link.py")
        with open(real_file, "w") as f:
            f.write("# real")

        try:
            os.symlink(real_file, symlink_file)
        except (OSError, NotImplementedError):
            pytest.skip("Symlink creation not permitted in this OS environment.")

        with pytest.raises(ValueError, match="symbolic link|symlink"):
            patch_engine.safe_write_file(symlink_file, "# hijacked", temp_repo)

    def test_b06_safe_write_file_rejects_symlinked_parent_directory(self, patch_engine, temp_repo, tmp_path):
        """Writing to a directory that contains a symlinked path component escaping root must be rejected."""
        outside_dir = tmp_path / "outside_dir"
        outside_dir.mkdir(parents=True, exist_ok=True)
        link_dir = os.path.join(temp_repo, "services", "link_dir")

        try:
            os.symlink(str(outside_dir), link_dir)
        except (OSError, NotImplementedError):
            pytest.skip("Symlink creation not permitted in this OS environment.")

        target = os.path.join(link_dir, "evil.py")
        with pytest.raises(ValueError, match="symbolic link|symlink|traversal"):
            patch_engine.safe_write_file(target, "# evil", temp_repo)

    def test_b07_multi_file_patch_successful_atomic_application(self, patch_engine, temp_repo):
        """Applying valid multi-file patches updates all files atomically and creates snapshots."""
        f1 = "services/service_a.py"
        f2 = "services/service_b.py"
        abs1 = os.path.join(temp_repo, f1)
        abs2 = os.path.join(temp_repo, f2)
        with open(abs1, "w") as f:
            f.write("# orig a\n")
        with open(abs2, "w") as f:
            f.write("# orig b\n")

        shas = {
            f1: patch_engine.compute_file_sha256_binary(abs1),
            f2: patch_engine.compute_file_sha256_binary(abs2)
        }
        patches = {f1: "def a(): pass\n", f2: "def b(): pass\n"}
        fp = patch_engine.compute_multi_patch_fingerprint("task_1", "test_repo", patches)
        ok, msg = patch_engine.apply_multi_file_patch(
            task_id="task_1",
            file_patches=patches,
            expected_shas=shas,
            repo_root=temp_repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="test_repo"
        )
        assert ok is True
        assert "Successfully applied" in msg

        with open(abs1, "r") as f:
            assert f.read() == "def a(): pass\n"
        with open(abs2, "r") as f:
            assert f.read() == "def b(): pass\n"

    def test_b08_multi_file_atomic_rollback_on_syntax_error(self, patch_engine, temp_repo):
        """If one file in multi-file patch has a syntax error, no files are modified."""
        f1 = "services/good.py"
        f2 = "services/broken.py"
        abs1 = os.path.join(temp_repo, f1)
        abs2 = os.path.join(temp_repo, f2)
        with open(abs1, "w") as f:
            f.write("# initial good\n")
        with open(abs2, "w") as f:
            f.write("# initial broken\n")

        shas = {
            f1: patch_engine.compute_file_sha256_binary(abs1),
            f2: patch_engine.compute_file_sha256_binary(abs2)
        }
        patches = {f1: "def good(): pass\n", f2: "def broken(:::\n"}
        fp = patch_engine.compute_multi_patch_fingerprint("task_2", "test_repo", patches)
        ok, msg = patch_engine.apply_multi_file_patch(
            task_id="task_2",
            file_patches=patches,
            expected_shas=shas,
            repo_root=temp_repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="test_repo"
        )
        assert ok is False
        assert "syntax error" in msg.lower() or "syntax" in msg.lower()

        # Both files must remain unchanged
        with open(abs1, "r") as f:
            assert f.read() == "# initial good\n"
        with open(abs2, "r") as f:
            assert f.read() == "# initial broken\n"

    def test_b09_multi_file_atomic_rollback_byte_for_byte_verification(self, patch_engine, temp_repo):
        """Rollback restores pre-modification files and verifies them byte-for-byte."""
        f1 = "services/roll1.py"
        f2 = "services/roll2.py"
        abs1 = os.path.join(temp_repo, f1)
        abs2 = os.path.join(temp_repo, f2)
        orig_content1 = "def original_one():\n    return 1\n"
        orig_content2 = "def original_two():\n    return 2\n"
        with open(abs1, "w") as f:
            f.write(orig_content1)
        with open(abs2, "w") as f:
            f.write(orig_content2)

        shas = {
            f1: patch_engine.compute_file_sha256_binary(abs1),
            f2: patch_engine.compute_file_sha256_binary(abs2)
        }
        patches = {f1: "def mod_one(): pass\n", f2: "def mod_two(): pass\n"}
        fp = patch_engine.compute_multi_patch_fingerprint("task_roll", "test_repo", patches)
        ok, _ = patch_engine.apply_multi_file_patch(
            task_id="task_roll",
            file_patches=patches,
            expected_shas=shas,
            repo_root=temp_repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="test_repo"
        )
        assert ok is True

        # Now trigger rollback
        ok_roll, msg_roll = patch_engine.rollback_multi_file_patch(
            task_id="task_roll",
            file_paths=[f1, f2],
            repo_root=temp_repo
        )
        assert ok_roll is True
        assert "Successfully rolled back" in msg_roll

        # Verify byte-for-byte restoration
        with open(abs1, "r") as f:
            assert f.read() == orig_content1
        with open(abs2, "r") as f:
            assert f.read() == orig_content2

    def test_b10_rollback_reports_atomic_rollback_failed_on_hash_mismatch(self, patch_engine, temp_repo, monkeypatch):
        """When rolled-back content fails byte-for-byte verification, ATOMIC_ROLLBACK_FAILED is reported."""
        f1 = "services/roll1.py"
        f2 = "services/roll2.py"
        abs1 = os.path.join(temp_repo, f1)
        abs2 = os.path.join(temp_repo, f2)
        with open(abs1, "w") as f:
            f.write("# orig 1\n")
        with open(abs2, "w") as f:
            f.write("# orig 2\n")

        shas = {
            f1: patch_engine.compute_file_sha256_binary(abs1),
            f2: patch_engine.compute_file_sha256_binary(abs2)
        }
        patches = {f1: "def m1(): pass\n", f2: "def m2(): pass\n"}
        fp = patch_engine.compute_multi_patch_fingerprint("task_fail_rb", "test_repo", patches)

        orig_write = patch_engine.safe_write_file
        def failing_write(target, content, root):
            if "roll2" in target and not target.endswith(".bak"):
                for snap_f in os.listdir(patch_engine.snapshot_dir):
                    if "task_fail_rb" in snap_f:
                        with open(os.path.join(patch_engine.snapshot_dir, snap_f), "w") as f_corrupt:
                            f_corrupt.write("# corrupted snapshot content\n")
                abs1_bak = abs1 + ".bak"
                if os.path.exists(abs1_bak):
                    with open(abs1_bak, "w") as f_bak:
                        f_bak.write("# corrupted bak\n")
                raise IOError("Simulated disk error on second file")
            return orig_write(target, content, root)

        monkeypatch.setattr(patch_engine, "safe_write_file", failing_write)

        ok, msg = patch_engine.apply_multi_file_patch(
            task_id="task_fail_rb",
            file_patches=patches,
            expected_shas=shas,
            repo_root=temp_repo,
            is_approved=True,
            approved_fingerprint=fp,
            repo_id="test_repo"
        )
        assert ok is False
        assert "ATOMIC_ROLLBACK_FAILED" in msg


# =============================================================================
# 3. AREA C: CRYPTOGRAPHIC PATCH APPLICATION RECORD VALIDATION (13 INVARIANTS)
# =============================================================================

class TestAreaCPatchApplicationRecordValidation:
    """Tests the 13 strict security invariants of validate_patch_application_record."""

    def test_c01_valid_application_record_passes_all_13_rules(self, patch_engine, temp_repo):
        """A complete, untampered PatchApplicationRecord passes all 13 rules cleanly."""
        t_file = "services/user_service.py"
        abs_t = os.path.join(temp_repo, t_file)
        content = "class UserService:\n    pass\n"
        with open(abs_t, "w") as f:
            f.write(content)

        base_snap = {t_file: "0" * 64}
        base_hash = hashlib.sha256(json.dumps(base_snap, sort_keys=True).encode("utf-8")).hexdigest()
        curr_sha = patch_engine.compute_file_sha256_binary(abs_t)
        fp = patch_engine.compute_patch_fingerprint("task_c1", "test_repo", t_file, content)

        app_rec = {
            "application_id": "apprec_c1_001",
            "task_id": "task_c1",
            "repo_id": "test_repo",
            "status": "APPLIED",
            "patch_fingerprint": fp,
            "applied_timestamp": time.time(),
            "baseline_snapshot_hash": base_hash,
            "canonical_file_paths": [t_file],
            "applied_files": {
                t_file: {
                    "before_sha256": "0" * 64,
                    "after_sha256": curr_sha,
                    "timestamp": time.time()
                }
            }
        }
        raw_sig = f"{app_rec['application_id']}:task_c1:test_repo:{fp}:APPLIED"
        app_rec["record_hash"] = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()

        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_c1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint=fp,
            repo_root=temp_repo,
            approved_target_files=[t_file],
            baseline_snapshot=base_snap,
            check_disk=True
        )
        assert ok is True
        assert err is None

    def test_c02_missing_application_id_rejected(self, patch_engine, temp_repo):
        """Missing or empty application_id is rejected."""
        ok, err = patch_engine.validate_patch_application_record(
            app_rec={"task_id": "task_c2"},
            expected_task_id="task_c2",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "application_id" in err.lower()

    def test_c03_mismatched_task_id_rejected(self, patch_engine, temp_repo):
        """Mismatched task_id is rejected."""
        app_rec = {"application_id": "app_1", "task_id": "foreign_task"}
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_expected",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "task_id mismatch" in err.lower()

    def test_c04_mismatched_repo_id_rejected(self, patch_engine, temp_repo):
        """Mismatched repo_id is rejected."""
        app_rec = {"application_id": "app_1", "task_id": "task_1", "repo_id": "foreign_repo"}
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "repo_id mismatch" in err.lower()

    def test_c05_mismatched_patch_fingerprint_rejected(self, patch_engine, temp_repo):
        """Mismatched patch_fingerprint is rejected."""
        app_rec = {"application_id": "app_1", "task_id": "task_1", "repo_id": "test_repo", "patch_fingerprint": "wrong_fp"}
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="correct_fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "patch fingerprint mismatch" in err.lower()

    def test_c06_invalid_baseline_snapshot_hash_length_rejected(self, patch_engine, temp_repo):
        """Invalid baseline_snapshot_hash length (< 64 chars) is rejected."""
        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "short_hash",
            "status": "APPLIED"
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "baseline_snapshot_hash" in err.lower()

    def test_c07_status_not_applied_rejected(self, patch_engine, temp_repo):
        """Status other than 'APPLIED' (e.g. 'ROLLED_BACK') is rejected."""
        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "ROLLED_BACK"
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "status is 'ROLLED_BACK'" in err

    def test_c08_missing_applied_files_dictionary_rejected(self, patch_engine, temp_repo):
        """Missing or empty applied_files dictionary is rejected."""
        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "APPLIED",
            "applied_files": {}
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo
        )
        assert ok is False
        assert "applied_files" in err.lower()

    def test_c09_missing_after_sha256_rejected(self, patch_engine, temp_repo):
        """File entry in applied_files missing after_sha256 is rejected."""
        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "APPLIED",
            "applied_files": {
                "services/user.py": {
                    "before_sha256": "0" * 64
                    # Missing after_sha256!
                }
            }
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo,
            check_disk=False
        )
        assert ok is False
        assert "after_sha256" in err.lower()

    def test_c10_live_disk_content_sha_mismatch_rejected(self, patch_engine, temp_repo):
        """When disk content binary sha does not match recorded after_sha256, verification fails."""
        t_file = "services/mismatch.py"
        abs_t = os.path.join(temp_repo, t_file)
        with open(abs_t, "w") as f:
            f.write("# current content\n")

        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "APPLIED",
            "applied_files": {
                t_file: {
                    "before_sha256": "0" * 64,
                    "after_sha256": "f" * 64  # Fabricated wrong sha!
                }
            }
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo,
            check_disk=True
        )
        assert ok is False
        assert "does not match recorded after_sha256" in err

    def test_c11_applied_files_set_mismatch_against_approved_targets_rejected(self, patch_engine, temp_repo):
        """When applied_files set does not match approved target files, verification fails."""
        t_file = "services/file_a.py"
        abs_t = os.path.join(temp_repo, t_file)
        with open(abs_t, "w") as f:
            f.write("# code\n")
        sha = patch_engine.compute_file_sha256_binary(abs_t)

        app_rec = {
            "application_id": "app_1",
            "task_id": "task_1",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "APPLIED",
            "applied_files": {
                t_file: {
                    "before_sha256": "0" * 64,
                    "after_sha256": sha
                }
            }
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_1",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo,
            approved_target_files=["services/file_b.py"],  # Mismatch!
            check_disk=True
        )
        assert ok is False
        assert "does not match approved target files" in err

    def test_c12_tampered_record_hash_rejected(self, patch_engine, temp_repo):
        """When record_hash is tampered or does not match recalculated digest, verification fails."""
        t_file = "services/user.py"
        abs_t = os.path.join(temp_repo, t_file)
        with open(abs_t, "w") as f:
            f.write("# content\n")
        sha = patch_engine.compute_file_sha256_binary(abs_t)

        app_rec = {
            "application_id": "app_tamper",
            "task_id": "task_tamper",
            "repo_id": "test_repo",
            "patch_fingerprint": "fp",
            "baseline_snapshot_hash": "0" * 64,
            "status": "APPLIED",
            "applied_files": {
                t_file: {
                    "before_sha256": "0" * 64,
                    "after_sha256": sha
                }
            },
            "record_hash": "e" * 64  # Forged record hash!
        }
        ok, err = patch_engine.validate_patch_application_record(
            app_rec=app_rec,
            expected_task_id="task_tamper",
            expected_repo_id="test_repo",
            expected_patch_fingerprint="fp",
            repo_root=temp_repo,
            approved_target_files=[t_file],
            check_disk=True
        )
        assert ok is False
        assert "tampered patch application record_hash" in err.lower()


# =============================================================================
# 4. AREA D: STRICT QA AND REGRESSION EVIDENCE SCHEMA & TIMESTAMPS
# =============================================================================

class TestAreaDQAAndRegressionEvidenceIntegrity:
    """Tests 15-field schema, strict integer count types, positive passed tests, and chronology."""

    def test_d01_valid_evidence_passes_all_checks(self, agent, temp_repo):
        """A valid task with complete QA and regression evidence passes completion verification."""
        mgr = agent.state_manager
        task = mgr.create_task("Complete evidence task", repo_id="test_repo")
        target = "services/user_service.py"
        code = "class UserService:\n    def get(self): return 1\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is True
        assert res.criteria_results["TARGETED_QA"]["status"] == CriterionStatus.PASS
        assert res.criteria_results["FULL_REGRESSION_EVIDENCE"]["status"] == CriterionStatus.PASS

    def test_d02_qa_boolean_count_rejected(self, agent, temp_repo):
        """Boolean value for executed_tests_count (True) is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Bool QA test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["executed_tests_count"] = True
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_d03_qa_float_count_rejected(self, agent, temp_repo):
        """Float value for passed_count (5.0) is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Float QA test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["passed_count"] = 5.0
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_d04_qa_string_count_rejected(self, agent, temp_repo):
        """String count ('5') in QA evidence is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("String QA test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["executed_tests_count"] = "5"
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "must be an integer" in res.verification_reason.lower()

    def test_d05_qa_boolean_exit_code_rejected(self, agent, temp_repo):
        """Boolean value for exit_code (False) is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Bool exit code test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["exit_code"] = False
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "exit_code" in res.verification_reason.lower() and "must be an integer" in res.verification_reason.lower()

    def test_d06_qa_count_sum_invariant_violation_rejected(self, agent, temp_repo):
        """Count sum invariant violation (executed != passed + failed + error) is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Count invariant test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["executed_tests_count"] = 10
        task["qa_results"]["passed_count"] = 5
        task["qa_results"]["failed_count"] = 0
        task["qa_results"]["error_count"] = 0
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "count inconsistency" in res.verification_reason.lower() or "count mismatch" in res.verification_reason.lower()

    def test_d07_qa_zero_passed_tests_rejected(self, agent, temp_repo):
        """A test suite where passed_count == 0 cannot receive completion approval."""
        mgr = agent.state_manager
        task = mgr.create_task("Zero passed test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["qa_results"]["executed_tests_count"] = 5
        task["qa_results"]["passed_count"] = 0
        task["qa_results"]["skipped_count"] = 5
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "no passing test" in res.verification_reason.lower() or "passed_count" in res.verification_reason.lower()

    def test_d08_qa_timestamp_prior_to_human_approval_rejected(self, agent, temp_repo):
        """QA results with timestamp earlier than human approval timestamp are rejected as stale."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale approval timestamp test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        appr_ts = task["approvals"][-1]["timestamp"]
        task["qa_results"]["timestamp"] = appr_ts - 50.0  # Executed BEFORE approval!
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "timestamp" in res.verification_reason.lower() or "stale" in res.verification_reason.lower()

    def test_d09_qa_timestamp_prior_to_patch_application_rejected(self, agent, temp_repo):
        """QA results with timestamp earlier than patch application timestamp are rejected as stale."""
        mgr = agent.state_manager
        task = mgr.create_task("Stale patch timestamp test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        patch_ts = task["application_record"]["applied_timestamp"]
        task["qa_results"]["timestamp"] = patch_ts - 50.0  # Executed BEFORE patch was applied!
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "timestamp" in res.verification_reason.lower() or "stale" in res.verification_reason.lower()

    def test_d10_regression_exemption_missing_mandatory_justification_rejected(self, agent, temp_repo):
        """Structured regression exemption missing authorized justification is rejected."""
        mgr = agent.state_manager
        task = mgr.create_task("Missing justification exemption test", repo_id="test_repo")
        target = "models/user.py"
        code = "class User:\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        task["regression_results"] = None
        task["regression_exemption"] = {
            "exemption_id": "ex_001",
            "task_id": task["task_id"],
            "repo_id": "test_repo",
            "status": "EXEMPTED",
            "authorized_by": "qa_director",
            "justification": ""  # Empty justification!
        }
        mgr.save_task(task, validate_history=False)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert "justification" in res.verification_reason.lower() or "exemption" in res.verification_reason.lower()


# =============================================================================
# 5. AREA E: TASK PERSISTENCE, PATH TRAVERSAL DEFENSE & CONCURRENCY
# =============================================================================

class TestAreaETaskPersistenceAndConcurrency:
    """Tests task ID path traversal validation, optimistic concurrency, and copy-on-write state transitions."""

    def test_e01_validate_task_id_rejects_parent_directory_traversal(self, state_mgr):
        """Task ID with '../' traversal pattern must raise ValueError."""
        with pytest.raises(ValueError, match="Task ID security violation"):
            state_mgr.validate_task_id("../../../etc/shadow")

    def test_e02_validate_task_id_rejects_forward_and_backward_slashes(self, state_mgr):
        """Task ID containing slashes must raise ValueError."""
        with pytest.raises(ValueError, match="Task ID security violation"):
            state_mgr.validate_task_id("sub/task_01")
        with pytest.raises(ValueError, match="Task ID security violation"):
            state_mgr.validate_task_id("sub\\task_01")

    def test_e03_validate_task_id_rejects_null_byte_injection(self, state_mgr):
        """Task ID containing null bytes must raise ValueError."""
        with pytest.raises(ValueError, match="Task ID security violation"):
            state_mgr.validate_task_id("task_01\0.json")

    def test_e04_validate_task_id_accepts_alphanumeric_with_hyphen_and_underscore(self, state_mgr):
        """Valid alphanumeric IDs with hyphens and underscores must pass validation."""
        state_mgr.validate_task_id("task_1794900000_abc123-prod_v1")

    def test_e05_optimistic_concurrency_stale_write_rejected(self, state_mgr):
        """Overwriting a task with a stale in-memory version number raises concurrency conflict."""
        task = state_mgr.create_task("Concurrency test", repo_id="test_repo")
        tid = task["task_id"]

        # Advance persisted version on disk via transition
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")

        # Now simulate a stale concurrent worker with old version 1
        stale_task = copy.deepcopy(task)
        stale_task["version"] = 1

        with pytest.raises(ValueError, match="Concurrency conflict|Stale write rejected"):
            state_mgr.save_task(stale_task)

    def test_e06_task_version_increments_monotonically(self, state_mgr):
        """Task record version number increments monotonically with each state transition."""
        task = state_mgr.create_task("Version test", repo_id="test_repo")
        assert task.get("version") == 1

        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        assert task.get("version") == 2

        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")
        assert task.get("version") == 3

    def test_e07_transactional_transition_state_preserves_memory_on_failure(self, state_mgr, monkeypatch):
        """If disk persistence fails during transition_state, the in-memory task is unchanged."""
        task = state_mgr.create_task("Transactional test", repo_id="test_repo")
        initial_state = task["state"]
        initial_audit_len = len(task["audit_trail"])

        def failing_save(*args, **kwargs):
            raise IOError("Simulated disk full error")

        monkeypatch.setattr(state_mgr, "save_task", failing_save)

        ok, msg = state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        assert ok is False
        assert "State transition persistence failed" in msg

        # Memory must remain in CREATED state with original audit length
        assert task["state"] == initial_state
        assert len(task["audit_trail"]) == initial_audit_len

    def test_e08_list_tasks_exposes_corrupted_files(self, state_mgr):
        """list_tasks() surfaces corrupted JSON files with diagnostic metadata instead of dropping them."""
        task = state_mgr.create_task("Healthy task", repo_id="test_repo")

        # Create a corrupted file directly in storage dir
        corrupted_path = os.path.join(state_mgr.storage_dir, "task_corrupted_001.json")
        with open(corrupted_path, "w", encoding="utf-8") as f:
            f.write("INVALID_JSON{content:")

        tasks = state_mgr.list_tasks()
        corrupted_entries = [t for t in tasks if t.get("_corrupted") is True]
        assert len(corrupted_entries) >= 1
        assert "task_corrupted_001" in corrupted_entries[0]["task_id"]
        assert "error" in corrupted_entries[0]

    def test_e09_get_task_surfaces_corruption_error(self, state_mgr):
        """get_task() raises ValueError when reading a corrupted JSON file."""
        corrupted_path = os.path.join(state_mgr.storage_dir, "task_broken_002.json")
        with open(corrupted_path, "w", encoding="utf-8") as f:
            f.write("{broken: true, ")

        with pytest.raises(ValueError, match="Corrupted task record|Corrupted task file"):
            state_mgr.get_task("task_broken_002")

    def test_e10_save_task_rejects_deletion_of_historical_audit_events(self, state_mgr):
        """save_task rejects an attempt to truncate or delete events from the persisted audit trail."""
        task = state_mgr.create_task("History test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")
        state_mgr.transition_state(task, TaskState.AWAITING_APPROVAL, action="PROPOSE")

        # Truncate audit trail in memory
        del task["audit_trail"][1]

        with pytest.raises(ValueError, match="Historical audit events cannot be deleted"):
            state_mgr.save_task(task)


# =============================================================================
# 6. AREA F: AUDIT EVENT INTEGRITY & SEQUENCE ENFORCEMENT
# =============================================================================

class TestAreaFAuditEventChainIntegrity:
    """Tests zero-indexed sequence starting at 0, cryptographic linkage, and fail-closed validation."""

    def test_f01_genesis_event_sequence_is_zero(self, state_mgr):
        """Genesis event created by create_task must have sequence == 0 and prev_event_hash == 'GENESIS'."""
        task = state_mgr.create_task("Genesis test", repo_id="test_repo")
        genesis = task["audit_trail"][0]
        assert genesis["sequence"] == 0
        assert type(genesis["sequence"]) is int and not isinstance(genesis["sequence"], bool)
        assert genesis["prev_event_hash"] == "GENESIS"

    def test_f02_non_integer_sequence_fails_audit_verification(self, state_mgr):
        """Boolean or float sequence fails cryptographic audit chain verification."""
        task = state_mgr.create_task("Bool seq test", repo_id="test_repo")
        ev = state_mgr.build_audit_event(
            task_id=task["task_id"],
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="dev",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev["sequence"] = False  # bool trap
        task["audit_trail"].append(ev)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "invalid sequence" in msg.lower()

    def test_f03_sequence_discontinuity_fails_audit_verification(self, state_mgr):
        """Discontinuous sequence numbers (e.g. 0 then 2) fail cryptographic audit chain verification."""
        task = state_mgr.create_task("Seq gap test", repo_id="test_repo")
        ev = state_mgr.build_audit_event(
            task_id=task["task_id"],
            repo_id="test_repo",
            action="TEST_ACTION",
            actor="dev",
            from_state="CREATED",
            to_state="PLANNING",
            current_audit_trail=task["audit_trail"]
        )
        ev["sequence"] = 5  # gap: expected 1, got 5
        task["audit_trail"].append(ev)

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "discontinuity" in msg.lower()

    def test_f04_tampered_event_hash_detected(self, state_mgr):
        """Tampering with an event's hash or content is immediately detected."""
        task = state_mgr.create_task("Tamper hash test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")

        # Tamper hash
        task["audit_trail"][1]["event_hash"] = "0" * 64
        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "tampering detected" in msg.lower() or "hash mismatch" in msg.lower()

    def test_f05_broken_prev_event_hash_linkage_detected(self, state_mgr):
        """Breaking the prev_event_hash linkage to the preceding event fails verification."""
        task = state_mgr.create_task("Broken link test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")

        task["audit_trail"][1]["prev_event_hash"] = "0" * 64
        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "audit chain broken" in msg.lower() or "prev_event_hash" in msg.lower()

    def test_f06_duplicate_event_id_detected(self, state_mgr):
        """Duplicate event_id within the same audit trail fails verification."""
        task = state_mgr.create_task("Duplicate event test", repo_id="test_repo")
        state_mgr.transition_state(task, TaskState.PLANNING, action="PLAN")

        # Duplicate event_id of index 0 in index 1
        dup_ev = copy.deepcopy(task["audit_trail"][1])
        dup_ev["event_id"] = task["audit_trail"][0]["event_id"]
        task["audit_trail"][1] = dup_ev

        ok, msg = state_mgr.verify_audit_chain(task)
        assert ok is False
        assert "duplicate event_id" in msg.lower()


# =============================================================================
# 7. AREA G: MULTI-STATE SYNTAX VERIFICATION ACCURACY
# =============================================================================

class TestAreaGSyntaxVerificationAccuracy:
    """Tests multi-state syntax criterion: PASS, FAIL, NOT_SUPPORTED, NOT_VERIFIABLE."""

    def test_g01_valid_python_syntax_passes(self, agent, temp_repo):
        """Valid Python code receives CriterionStatus.PASS."""
        task = agent.state_manager.create_task("Py valid syntax", repo_id="test_repo")
        target = "services/calc.py"
        code = "def add(a: int, b: int) -> int:\n    return a + b\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.PASS

    def test_g02_invalid_python_syntax_fails(self, agent, temp_repo):
        """Invalid Python code receives CriterionStatus.FAIL."""
        task = agent.state_manager.create_task("Py broken syntax", repo_id="test_repo")
        target = "services/broken.py"
        code = "def broken(:::\n    pass\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.FAIL
        assert "invalid syntax" in res.verification_reason.lower() or "syntax" in res.verification_reason.lower()

    def test_g03_valid_json_syntax_passes(self, agent, temp_repo):
        """Valid JSON file receives CriterionStatus.PASS."""
        task = agent.state_manager.create_task("JSON valid syntax", repo_id="test_repo")
        target = "services/config.json"
        code = '{"version": "1.0", "active": true}\n'
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.PASS

    def test_g04_invalid_json_syntax_fails(self, agent, temp_repo):
        """Invalid JSON file receives CriterionStatus.FAIL."""
        task = agent.state_manager.create_task("JSON broken syntax", repo_id="test_repo")
        target = "services/config.json"
        code = '{"version": 1.0, active: true,\n'  # Invalid JSON!
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.verified is False
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.FAIL

    def test_g05_unsupported_language_file_returns_not_supported(self, agent, temp_repo):
        """Non-Python/non-JSON file without an integrated parser returns NOT_SUPPORTED, never false PASS."""
        task = agent.state_manager.create_task("Cpp syntax test", repo_id="test_repo")
        target = "services/native.cpp"
        code = "#include <iostream>\nint main() { return 0; }\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        # Cannot falsely report PASS for unverified syntax
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.NOT_SUPPORTED
        assert "not_supported" in res.criteria_results["SYNTAX_VALIDATION"]["explanation"].lower() or "not supported" in res.criteria_results["SYNTAX_VALIDATION"]["explanation"].lower()
        # Unsupported syntax fails complete verification (fail-closed)
        assert res.verified is False

    def test_g06_unsupported_rust_file_returns_not_supported(self, agent, temp_repo):
        """Rust source file without an integrated rustc parser returns NOT_SUPPORTED."""
        task = agent.state_manager.create_task("Rust syntax test", repo_id="test_repo")
        target = "services/main.rs"
        code = "fn main() { println!(\"Hello\"); }\n"
        helper_setup_complete_task(agent, task, target, code, temp_repo)

        res = agent.is_task_completed_verified(task["task_id"], expected_target_file=target, repo_root=temp_repo)
        assert res.criteria_results["SYNTAX_VALIDATION"]["status"] == CriterionStatus.NOT_SUPPORTED
        assert res.verified is False
