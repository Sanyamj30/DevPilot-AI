"""
Tests for Safe Execution Architecture and Autonomous Software Engineering Workflow.
Verifies isolated workspaces, path traversal guards, timeouts, task planning,
unified diff generation, and human approval enforcement.
"""

import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from services.safe_executor import SafeExecutor, SafeExecutionResult
from services.agent_service import AutonomousAgentService, TaskPlan

@pytest.fixture
def temp_sample_repo():
    with tempfile.TemporaryDirectory() as temp_dir:
        # Create minimal repo structure
        services_dir = os.path.join(temp_dir, "services")
        tests_dir = os.path.join(temp_dir, "tests")
        os.makedirs(services_dir, exist_ok=True)
        os.makedirs(tests_dir, exist_ok=True)

        user_svc = os.path.join(services_dir, "user_service.py")
        with open(user_svc, "w", encoding="utf-8") as f:
            f.write("def get_user():\n    return {'id': 1, 'name': 'Alice'}\n")

        test_file = os.path.join(tests_dir, "test_user.py")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("from services.user_service import get_user\ndef test_user():\n    assert get_user()['id'] == 1\n")

        # Create sensitive files that must be excluded from sandboxes
        with open(os.path.join(temp_dir, ".env.production"), "w") as f:
            f.write("SECRET_KEY=leaked_secret\n")

        yield temp_dir

def test_safe_executor_path_safety():
    executor = SafeExecutor()
    with tempfile.TemporaryDirectory() as root_dir:
        # Valid path inside root
        valid, _ = executor.validate_path_safety("services/user.py", root_dir)
        assert valid is True

        # Path traversal attack escaping root
        valid_bad, reason = executor.validate_path_safety("../../../Windows/System32", root_dir)
        assert valid_bad is False
        assert "escapes allowed root" in reason

def test_safe_executor_command_safety():
    executor = SafeExecutor()
    safe, _ = executor.is_command_safe("pytest tests/ -v")
    assert safe is True

    unsafe, reason = executor.is_command_safe("rm -rf / --no-preserve-root")
    assert unsafe is False
    assert "blacklisted" in reason

def test_safe_executor_isolated_workspace_lifecycle(temp_sample_repo):
    executor = SafeExecutor()
    ws = executor.create_isolated_workspace(temp_sample_repo, prefix="test_ws_")
    assert os.path.exists(ws)

    # Verify sensitive files are excluded
    assert not os.path.exists(os.path.join(ws, ".env.production"))

    # Verify normal source files are copied
    assert os.path.exists(os.path.join(ws, "services", "user_service.py"))

    # Run isolated pytest
    res = executor.run_isolated_pytest(ws, test_rel_path="tests", timeout=15)
    assert res.success is True
    assert res.exit_code == 0
    assert "1 passed" in res.stdout or "passed" in res.stdout

    # Clean up
    executor.cleanup_workspace(ws)
    assert not os.path.exists(ws)

def test_agent_task_planning():
    agent = AutonomousAgentService()
    plan = agent.generate_plan("Refactor user lookup to handle None", ["services/user_service.py"])
    assert isinstance(plan, TaskPlan)
    assert plan.relevant_files == ["services/user_service.py"]
    assert len(plan.acceptance_criteria) >= 2
    assert "pytest" in plan.dependencies

def test_agent_unified_diff_generation():
    agent = AutonomousAgentService()
    orig = "def add(a, b):\n    return a + b\n"
    mod = "def add(a, b):\n    # fixed\n    return int(a) + int(b)\n"
    diff = agent.generate_unified_diff(orig, mod, "calc.py")
    assert "--- a/calc.py" in diff
    assert "+++ b/calc.py" in diff
    assert "+    # fixed" in diff

def test_agent_approval_gate_before_writing(temp_sample_repo):
    agent = AutonomousAgentService()
    target_file = "services/user_service.py"
    approved_code = "def get_user():\n    return {'id': 2, 'name': 'Bob'}\n"

    # Attempting to write to invalid path outside repo fails
    ok, err = agent.apply_approved_patch(temp_sample_repo, "../outside.py", approved_code)
    assert ok is False
    assert "Path security violation" in err

    # Applying to valid file creates backup and writes
    ok_real, msg = agent.apply_approved_patch(temp_sample_repo, target_file, approved_code)
    assert ok_real is True
    assert os.path.exists(os.path.join(temp_sample_repo, target_file + ".bak"))

    # Verify content was updated
    with open(os.path.join(temp_sample_repo, target_file), "r", encoding="utf-8") as f:
        assert "Bob" in f.read()
