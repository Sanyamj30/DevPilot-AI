"""
DevPilot AI — Phase 4: Agent Security, Approval Enforcement & Safety Safeguards
Tests:
1. Approval gating (unapproved patches blocked from writing).
2. Path traversal rejection (cannot write outside repo root).
3. Stale patch rejection (target file modified between planning and execution).
4. Command allowlist and execution timeout safeguards.
5. Snapshot integrity and 1-click rollback restoration.
"""

import os
import sys
import shutil
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from services.patch_engine import PatchEngine
from services.task_state_manager import TaskStateManager, TaskState
from services.safe_executor import SafeExecutor
from services.qa_engine import QAEngine


@pytest.fixture
def sandbox_repo():
    """Creates a temporary repository root for security validation."""
    tmp = tempfile.mkdtemp(prefix="devpilot_sec_test_")
    src_dir = os.path.join(tmp, "src")
    tests_dir = os.path.join(tmp, "tests")
    os.makedirs(src_dir, exist_ok=True)
    os.makedirs(tests_dir, exist_ok=True)

    main_py = os.path.join(src_dir, "main.py")
    with open(main_py, "w", encoding="utf-8") as f:
        f.write("# Main entrypoint\nDEFAULT_PORT = 8080\n")

    test_main = os.path.join(tests_dir, "test_main.py")
    with open(test_main, "w", encoding="utf-8") as f:
        f.write("def test_dummy():\n    assert True\n")

    yield tmp
    shutil.rmtree(tmp, ignore_errors=True)


class TestApprovalEnforcement:
    """Verifies that code cannot be applied to the repository without explicit approval."""

    def test_unapproved_patch_is_rejected(self, sandbox_repo):
        engine = PatchEngine()
        target = "src/main.py"
        new_code = "# Main entrypoint\nDEFAULT_PORT = 9000\n"

        ok, err = engine.apply_patch_to_repository(
            task_id="sec_task_1",
            target_rel_path=target,
            new_content=new_code,
            expected_original_sha256=None,
            repo_root=sandbox_repo,
            is_approved=False  # Unapproved!
        )

        assert ok is False
        assert "Approval enforcement violation" in err

        # Verify real file was NOT changed
        with open(os.path.join(sandbox_repo, target), "r", encoding="utf-8") as f:
            assert "DEFAULT_PORT = 8080" in f.read()

    def test_approved_patch_succeeds(self, sandbox_repo):
        engine = PatchEngine()
        target = "src/main.py"
        new_code = "# Main entrypoint\nDEFAULT_PORT = 9000\n"

        ok, msg = engine.apply_patch_to_repository(
            task_id="sec_task_2",
            target_rel_path=target,
            new_content=new_code,
            expected_original_sha256=None,
            repo_root=sandbox_repo,
            is_approved=True  # Approved!
        )

        assert ok is True
        with open(os.path.join(sandbox_repo, target), "r", encoding="utf-8") as f:
            assert "DEFAULT_PORT = 9000" in f.read()


class TestPathTraversalPrevention:
    """Verifies that patch modifications outside repo root are strictly blocked."""

    def test_relative_path_traversal_blocked(self, sandbox_repo):
        engine = PatchEngine()
        ok, err = engine.apply_patch_to_repository(
            task_id="sec_task_3",
            target_rel_path="../../outside_secret.py",
            new_content="MALICIOUS = True\n",
            expected_original_sha256=None,
            repo_root=sandbox_repo,
            is_approved=True
        )
        assert ok is False
        assert "Path security violation" in err

    def test_absolute_path_outside_repo_blocked(self, sandbox_repo):
        engine = PatchEngine()
        outside_path = os.path.abspath(os.path.join(sandbox_repo, "..", "forbidden.py"))
        ok, err = engine.apply_patch_to_repository(
            task_id="sec_task_4",
            target_rel_path=outside_path,
            new_content="MALICIOUS = True\n",
            expected_original_sha256=None,
            repo_root=sandbox_repo,
            is_approved=True
        )
        assert ok is False
        assert "Path security violation" in err


class TestStalePatchDetection:
    """Verifies that race conditions or concurrent file modifications are detected."""

    def test_stale_patch_rejected_on_hash_mismatch(self, sandbox_repo):
        engine = PatchEngine()
        target = "src/main.py"
        
        # Original plan expected SHA from a previous version
        stale_sha = "1111222233334444555566667777888899990000aaaabbbbccccddddeeeeffff"
        new_code = "# Main entrypoint\nDEFAULT_PORT = 9999\n"

        ok, err = engine.apply_patch_to_repository(
            task_id="sec_task_5",
            target_rel_path=target,
            new_content=new_code,
            expected_original_sha256=stale_sha,
            repo_root=sandbox_repo,
            is_approved=True
        )

        assert ok is False
        assert "STALE_CHANGE_DETECTED" in err

        # Verify real file was not modified
        with open(os.path.join(sandbox_repo, target), "r", encoding="utf-8") as f:
            assert "DEFAULT_PORT = 8080" in f.read()


class TestSafeExecutionSafeguards:
    """Verifies command allowlisting and process timeout termination."""

    def test_blacklisted_destructive_command_is_blocked(self):
        executor = SafeExecutor()
        is_safe, reason = executor.is_command_safe("rm -rf /")
        assert is_safe is False
        assert "blacklisted" in reason.lower()

        is_safe2, _ = executor.is_command_safe("del /s /q C:\\")
        assert is_safe2 is False

    def test_timeout_enforcement(self, sandbox_repo):
        executor = SafeExecutor()
        ws = executor.create_isolated_workspace(sandbox_repo)
        try:
            # 0.0001s timeout forces timeout condition
            res = executor.run_isolated_pytest(ws, timeout=0.0001)
            assert res.timed_out is True
            assert "timed out" in res.stderr.lower()
        finally:
            executor.cleanup_workspace(ws)


class TestRollbackRestorationIntegrity:
    """Verifies that rollback creates a byte-for-byte exact restoration of the original code."""

    def test_complete_rollback_cycle(self, sandbox_repo):
        engine = PatchEngine()
        target = "src/main.py"
        abs_target = os.path.join(sandbox_repo, target)
        
        with open(abs_target, "r", encoding="utf-8") as f:
            original_code = f.read()
        orig_sha = engine.compute_content_sha256(original_code)

        # 1. Apply approved patch
        ok_apply, _ = engine.apply_patch_to_repository(
            task_id="sec_task_rollback",
            target_rel_path=target,
            new_content="# Altered content\nDEFAULT_PORT = 7777\n",
            expected_original_sha256=orig_sha,
            repo_root=sandbox_repo,
            is_approved=True
        )
        assert ok_apply is True

        # Verify change occurred
        with open(abs_target, "r", encoding="utf-8") as f:
            assert "7777" in f.read()

        # 2. Rollback
        ok_rb, msg_rb = engine.rollback_patch("sec_task_rollback", target, sandbox_repo)
        assert ok_rb is True

        # 3. Verify exact byte-for-byte restoration
        with open(abs_target, "r", encoding="utf-8") as f:
            restored_code = f.read()

        assert restored_code == original_code
        assert engine.compute_content_sha256(restored_code) == orig_sha
