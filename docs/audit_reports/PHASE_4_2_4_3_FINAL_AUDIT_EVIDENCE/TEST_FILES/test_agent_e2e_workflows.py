"""
DevPilot AI — Phase 4.1: Real End-to-End Agent Workflow Demonstrations
Integration tests for the 4 core software engineering agent workflows:
A. Genuine Bug Fix Lifecycle
B. Coordinated Multi-File Feature Addition
C. Controlled Failing Test and Bounded Repair Loop
D. Explicit Rejection and Byte-for-Byte Rollback
"""

import os
import sys
import shutil
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from services.patch_engine import PatchEngine
from services.task_state_manager import TaskStateManager, TaskState
from services.qa_engine import QAEngine
from services.repair_service import RepairService
from services.agent_service import AutonomousAgentService
from services.code_service import CodeService
from services.code_intelligence_service import CodeIntelligenceService
from rag.retriever import CodeRetriever


@pytest.fixture
def sample_sandbox():
    """Creates a fresh, isolated clone of sample_project for live workflow testing."""
    tmp = tempfile.mkdtemp(prefix="devpilot_e2e_workflow_")
    src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project"))
    
    # Copy full tree excluding caches
    for item in os.listdir(src):
        s = os.path.join(src, item)
        d = os.path.join(tmp, item)
        if os.path.isdir(s):
            if item not in ("__pycache__", ".pytest_cache"):
                shutil.copytree(s, d)
        else:
            if not item.endswith(".bak"):
                shutil.copy2(s, d)

    yield tmp
    shutil.rmtree(tmp, ignore_errors=True)


class TestWorkflowABugFix:
    """Workflow A: Genuine Bug Fix Lifecycle."""

    def test_e2e_bug_fix_workflow(self, sample_sandbox):
        agent = AutonomousAgentService()
        agent._get_repo_path = lambda r_id: sample_sandbox

        task_prompt = "Fix the null-handling bug in UserService.get_user_profile"
        
        # 1. Step 1: Create & Plan
        task_rec = agent.create_and_plan_task(task_prompt, repo_id="sample_project")
        t_id = task_rec["task_id"]
        assert task_rec["state"] == TaskState.AWAITING_APPROVAL
        assert task_rec["target_file"] in ("services/user_service.py", "routes/user.py")

        # 2. Step 2: Synthesize Patch fixing the AttributeError
        fixed_code = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._user_db = {}\n\n"
            "    def register_user(self, username: str, email: str, password_hash: str) -> User:\n"
            "        if not username or not email:\n"
            "            raise ValueError('Username and email are required.')\n"
            "        user_id = len(self._user_db) + 1\n"
            "        new_user = User(user_id=user_id, username=username, email=email, password_hash=password_hash)\n"
            "        self._user_db[user_id] = new_user\n"
            "        return new_user\n\n"
            "    def get_user_profile(self, user_id: int):\n"
            "        user = self._user_db.get(user_id)\n"
            "        if not user:\n"
            "            return None\n"
            "        return {'id': user.user_id, 'username': user.username, 'email': user.email}\n\n"
            "    def update_email(self, user_id: int, new_email: str) -> bool:\n"
            "        user = self._user_db.get(user_id)\n"
            "        if not user:\n"
            "            return False\n"
            "        user.email = new_email\n"
            "        return True\n"
        )
        task_rec["target_file"] = "services/user_service.py"
        task_rec["current_patch"] = fixed_code
        agent.state_manager.save_task(task_rec)

        # 3. Step 3: Explicit Human Approval with Fingerprint Binding
        ok_app, msg_app, approved_rec = agent.approve_task(t_id, user="senior_eng")
        assert ok_app is True
        assert approved_rec["state"] == TaskState.APPROVED
        assert len(approved_rec["approvals"]) == 1

        # 4. Step 4: Execute in Sandbox (must land in SANDBOX_VALIDATED, NOT COMPLETED)
        ok_exec, qa_report, updated_task = agent.execute_sandbox_and_test(t_id)
        assert ok_exec is True
        assert qa_report.status == "PASSED"
        assert updated_task["state"] == TaskState.SANDBOX_VALIDATED

        # 5. Step 5: Verify the bug is fixed in the codebase and transitions to COMPLETED
        apply_ok, _ = agent.apply_to_real_codebase(t_id)
        assert apply_ok is True
        final_real_task = agent.state_manager.get_task(t_id)
        assert final_real_task["state"] == TaskState.COMPLETED

        user_py_abs = os.path.join(sample_sandbox, "services", "user_service.py")
        with open(user_py_abs, "r", encoding="utf-8") as f:
            code = f.read()
        assert "if not user:" in code
        assert "return None" in code


class TestWorkflowBMultiFileFeature:
    """Workflow B: Coordinated Multi-File Feature Addition."""

    def test_e2e_multi_file_feature_workflow(self, sample_sandbox):
        agent = AutonomousAgentService()
        agent._get_repo_path = lambda r_id: sample_sandbox

        task_prompt = "Add phone_number field across User model and UserService"
        task_rec = agent.create_and_plan_task(task_prompt, repo_id="sample_project")
        t_id = task_rec["task_id"]

        # Read originals for verification
        model_abs = os.path.join(sample_sandbox, "models", "user.py")
        service_abs = os.path.join(sample_sandbox, "services", "user_service.py")
        with open(model_abs, "r", encoding="utf-8") as f:
            orig_model = f.read()
        with open(service_abs, "r", encoding="utf-8") as f:
            orig_service = f.read()

        # Coordinated patch set across 2 files
        patched_model = (
            "class User:\n"
            "    def __init__(self, user_id: int, username: str, email: str, password_hash: str, is_active: bool = True, phone_number: str = ''):\n"
            "        self.user_id = user_id\n"
            "        self.username = username\n"
            "        self.email = email\n"
            "        self.password_hash = password_hash\n"
            "        self.is_active = is_active\n"
            "        self.phone_number = phone_number\n\n"
            "    def to_dict(self):\n"
            "        return {\n"
            "            'user_id': self.user_id,\n"
            "            'username': self.username,\n"
            "            'email': self.email,\n"
            "            'is_active': self.is_active,\n"
            "            'phone_number': self.phone_number\n"
            "        }\n"
        )

        patched_service = orig_service.replace(
            "def register_user(self, username: str, email: str, password_hash: str) -> User:",
            "def register_user(self, username: str, email: str, password_hash: str, phone: str = '') -> User:"
        )

        file_patches = {
            "models/user.py": patched_model,
            "services/user_service.py": patched_service
        }

        # 1. Synthesize multi-file patch set
        syn_res = agent.synthesize_multi_file_patch_for_task(t_id, file_patches)
        assert syn_res["success"] is True

        # 2. Approve combined multi-file fingerprint
        ok_app, msg_app, app_rec = agent.approve_multi_file_task(t_id, user="architect")
        assert ok_app is True
        assert app_rec["state"] == TaskState.APPROVED
        assert len(app_rec["approvals"]) == 1
        assert "multi_patch_fingerprint" in app_rec["approvals"][0]

        # 3. Execute in Sandbox
        ok_sand, qa_rep, sand_task = agent.execute_multi_file_sandbox_and_test(t_id)
        assert ok_sand is True
        assert qa_rep.status == "PASSED"

        # 4. Apply to real repo atomically
        ok_apply, msg_apply = agent.apply_multi_file_patch_to_real(t_id)
        assert ok_apply is True

        # Verify both files modified on disk
        with open(model_abs, "r", encoding="utf-8") as f:
            assert "phone_number" in f.read()
        with open(service_abs, "r", encoding="utf-8") as f:
            assert "phone: str = ''" in f.read()

        # 5. Rollback multi-file patch atomically
        ok_rb, msg_rb = agent.rollback_multi_file_task(t_id)
        assert ok_rb is True

        # Verify byte-for-byte exact restoration on both files
        with open(model_abs, "r", encoding="utf-8") as f:
            assert f.read() == orig_model
        with open(service_abs, "r", encoding="utf-8") as f:
            assert f.read() == orig_service


class TestWorkflowCFailedTestAndRepair:
    """Workflow C: Controlled Failing Test and Bounded Self-Correction Loop."""

    def test_e2e_failed_test_and_repair(self, sample_sandbox):
        agent = AutonomousAgentService()
        agent._get_repo_path = lambda r_id: sample_sandbox

        task_prompt = "Refactor user service and ensure zero errors"
        task_rec = agent.create_and_plan_task(task_prompt, repo_id="sample_project")
        t_id = task_rec["task_id"]

        # Introduce a broken patch that induces a test failure
        broken_patch = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._user_db = {}\n"
            "    def register_user(self, username, email, pwd):\n"
            "        raise RuntimeError('Controlled Intentional Test Failure')\n"
        )
        task_rec["target_file"] = "services/user_service.py"
        task_rec["current_patch"] = broken_patch
        agent.state_manager.save_task(task_rec)

        # Approve broken patch
        agent.approve_task(t_id, user="tester")

        # Execute sandbox -> must fail and initiate repair proposal
        ok_exec, qa_report, rep_task = agent.execute_sandbox_and_test(t_id)
        assert ok_exec is False
        assert qa_report.status in ("FAILED", "ERROR")
        assert rep_task["state"] in (TaskState.REPAIR_REVIEW, TaskState.FAILED)
        assert rep_task["repair_attempts"] >= 1

        # Check that failure was diagnosed
        if rep_task.get("repair_proposal"):
            diagnosis = rep_task["repair_proposal"]["diagnosis"]
            assert diagnosis is not None
            assert len(diagnosis["failing_tests"]) > 0

        # Now apply the proper correction
        working_patch = (
            "from models.user import User\n\n"
            "class UserService:\n"
            "    def __init__(self):\n"
            "        self._user_db = {}\n\n"
            "    def register_user(self, username: str, email: str, password_hash: str) -> User:\n"
            "        if not username or not email:\n"
            "            raise ValueError('Username and email are required.')\n"
            "        user_id = len(self._user_db) + 1\n"
            "        new_user = User(user_id=user_id, username=username, email=email, password_hash=password_hash)\n"
            "        self._user_db[user_id] = new_user\n"
            "        return new_user\n\n"
            "    def get_user_profile(self, user_id: int):\n"
            "        user = self._user_db.get(user_id)\n"
            "        if not user:\n"
            "            return None\n"
            "        return {'id': user.user_id, 'username': user.username, 'email': user.email}\n\n"
            "    def update_email(self, user_id: int, new_email: str) -> bool:\n"
            "        user = self._user_db.get(user_id)\n"
            "        if not user:\n"
            "            return False\n"
            "        user.email = new_email\n"
            "        return True\n"
        )
        rep_task["current_patch"] = working_patch
        agent.state_manager.save_task(rep_task)

        # Approve the repair
        ok_app, _, app_task = agent.approve_task(t_id, user="lead_developer")
        assert ok_app is True

        # Re-run sandbox tests (lands in SANDBOX_VALIDATED until applied to real codebase)
        ok_retest, qa_retest, final_task = agent.execute_sandbox_and_test(t_id)
        assert ok_retest is True
        assert qa_retest.status == "PASSED"
        assert final_task["state"] == TaskState.SANDBOX_VALIDATED
        assert final_task["repair_attempts"] >= 1


class TestWorkflowDRejectionAndRollback:
    """Workflow D: Explicit Rejection and Byte-for-Byte Rollback."""

    def test_e2e_rejection_prevents_writes(self, sample_sandbox):
        agent = AutonomousAgentService()
        agent._get_repo_path = lambda r_id: sample_sandbox

        task_prompt = "Refactor auth token verification"
        task_rec = agent.create_and_plan_task(task_prompt, repo_id="sample_project")
        t_id = task_rec["task_id"]

        user_py = os.path.join(sample_sandbox, "services", "user_service.py")
        with open(user_py, "r", encoding="utf-8") as f:
            original_code = f.read()

        # Reject task (do not approve)
        task_rec["current_patch"] = "# Untrusted patch code\n"
        agent.state_manager.save_task(task_rec)

        # Attempt to apply unapproved patch to real repo
        ok_apply, err_apply = agent.apply_to_real_codebase(t_id)
        assert ok_apply is False
        assert "Approval enforcement violation" in err_apply

        # Verify real file was untouched
        with open(user_py, "r", encoding="utf-8") as f:
            assert f.read() == original_code

    def test_e2e_apply_and_byte_for_byte_rollback(self, sample_sandbox):
        agent = AutonomousAgentService()
        agent._get_repo_path = lambda r_id: sample_sandbox
        engine = PatchEngine()

        user_py = os.path.join(sample_sandbox, "services", "user_service.py")
        with open(user_py, "r", encoding="utf-8") as f:
            original_code = f.read()
        orig_sha = engine.compute_content_sha256(original_code)

        task_prompt = "Update user email verification"
        task_rec = agent.create_and_plan_task(task_prompt, repo_id="sample_project")
        t_id = task_rec["task_id"]

        new_code = "# Tested Code Modification\nVERSION = '2.0.0'\n"
        task_rec["target_file"] = "services/user_service.py"
        task_rec["current_patch"] = new_code
        task_rec["original_file_sha256"] = orig_sha
        agent.state_manager.save_task(task_rec)

        # Approve and apply
        agent.approve_task(t_id, user="dev_admin")
        ok_apply, _ = agent.apply_to_real_codebase(t_id)
        assert ok_apply is True

        # Verify change on disk
        with open(user_py, "r", encoding="utf-8") as f:
            assert "VERSION = '2.0.0'" in f.read()

        # Execute rollback
        ok_rb, msg_rb = agent.rollback_task(t_id)
        assert ok_rb is True

        # Verify exact byte-for-byte SHA-256 match
        with open(user_py, "r", encoding="utf-8") as f:
            restored_code = f.read()

        assert restored_code == original_code
        assert engine.compute_content_sha256(restored_code) == orig_sha
