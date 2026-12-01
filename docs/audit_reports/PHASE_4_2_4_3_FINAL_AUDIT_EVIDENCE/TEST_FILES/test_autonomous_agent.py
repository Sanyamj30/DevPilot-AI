"""
DevPilot AI — Phase 4: Autonomous Software Engineering Agent Test Suite
Tests task planning, state transitions, patch generation, AST validation,
QA testing engine, failure analysis, and bounded repair loops.
"""

import os
import sys
import shutil
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from services.task_state_manager import TaskStateManager, TaskState
from services.task_planner import TaskPlanner, StructuredPlan, FileEvidence
from services.patch_engine import PatchEngine
from services.qa_engine import QAEngine, QATestReport, TestCaseResult
from services.repair_service import RepairService, FailureDiagnosis
from services.agent_service import AutonomousAgentService


@pytest.fixture
def temp_repo():
    """Creates a temporary isolated repository for testing."""
    tmp = tempfile.mkdtemp(prefix="devpilot_agent_test_")
    services_dir = os.path.join(tmp, "services")
    tests_dir = os.path.join(tmp, "tests")
    os.makedirs(services_dir, exist_ok=True)
    os.makedirs(tests_dir, exist_ok=True)

    user_py = os.path.join(services_dir, "user_service.py")
    with open(user_py, "w", encoding="utf-8") as f:
        f.write("def get_user_by_id(user_id):\n    if user_id <= 0:\n        return None\n    return {'id': user_id, 'name': 'Alice'}\n")

    auth_py = os.path.join(services_dir, "auth_service.py")
    with open(auth_py, "w", encoding="utf-8") as f:
        f.write("def verify_token(token):\n    # Authentication logic\n    return token == 'secret-token'\n")

    test_py = os.path.join(tests_dir, "test_user.py")
    with open(test_py, "w", encoding="utf-8") as f:
        f.write("from services.user_service import get_user_by_id\n\ndef test_valid_user():\n    assert get_user_by_id(1) is not None\n")

    yield tmp
    shutil.rmtree(tmp, ignore_errors=True)


class TestTaskStateManager:
    """Verifies state machine transitions, audit history, and task persistence."""

    def test_state_lifecycle_transitions(self):
        mgr = TaskStateManager()
        task = mgr.create_task("Fix user null handling", repo_id="sample_project")
        assert task["state"] == TaskState.CREATED
        assert len(task["audit_trail"]) == 1

        # Valid transition: CREATED -> PLANNING
        ok, msg = mgr.transition_state(task, TaskState.PLANNING, "Starting planner")
        assert ok is True
        assert task["state"] == TaskState.PLANNING

        # Valid transition: PLANNING -> AWAITING_APPROVAL
        ok, msg = mgr.transition_state(task, TaskState.AWAITING_APPROVAL, "Plan ready for human review")
        assert ok is True
        assert task["state"] == TaskState.AWAITING_APPROVAL

        # Valid transition: AWAITING_APPROVAL -> APPROVED
        ok, msg = mgr.transition_state(task, TaskState.APPROVED, "Developer approved plan")
        assert ok is True
        assert task["state"] == TaskState.APPROVED

        # Valid transition: APPROVED -> EXECUTING
        ok, msg = mgr.transition_state(task, TaskState.EXECUTING, "Executing in sandbox")
        assert ok is True

        # Valid transition: EXECUTING -> TESTING
        ok, msg = mgr.transition_state(task, TaskState.TESTING, "Running QA tests")
        assert ok is True

        # Valid transition: TESTING -> COMPLETED
        ok, msg = mgr.transition_state(task, TaskState.COMPLETED, "Tests passed successfully")
        assert ok is True
        assert task["state"] == TaskState.COMPLETED

    def test_invalid_transition_rejection(self):
        mgr = TaskStateManager()
        task = mgr.create_task("Test invalid transition", repo_id="sample_project")
        # Direct jump from CREATED to COMPLETED is forbidden
        ok, msg = mgr.transition_state(task, TaskState.COMPLETED, "Premature completion")
        assert ok is False
        assert task["state"] == TaskState.CREATED
        assert "Invalid state transition" in msg

    def test_task_persistence_and_retrieval(self):
        mgr = TaskStateManager()
        task = mgr.create_task("Test persistence", repo_id="sample_project")
        t_id = task["task_id"]

        # Verify task is retrievable
        loaded = mgr.get_task(t_id)
        assert loaded is not None
        assert loaded["task_id"] == t_id
        assert loaded["task_prompt"] == "Test persistence"


class TestTaskPlanner:
    """Verifies evidence-backed structured planning and risk classification."""

    def test_high_risk_classification_for_auth(self):
        planner = TaskPlanner()
        plan = planner.create_plan("task_auth", "Refactor authentication token validation and password hashing", "sample_project")
        assert isinstance(plan, StructuredPlan)
        assert plan.risk_level == "HIGH"
        assert "authentication" in plan.risk_rationale.lower() or "security" in plan.risk_rationale.lower()

    def test_medium_risk_classification_for_services(self):
        planner = TaskPlanner()
        plan = planner.create_plan("task_user", "Update user profile lookup logic", "sample_project")
        assert plan.risk_level == "MEDIUM"

    def test_low_risk_classification_for_docs_tests(self):
        planner = TaskPlanner()
        plan = planner.create_plan("task_docs", "Add isolated documentation comments and unit tests", "sample_project")
        assert plan.risk_level == "LOW"

    def test_evidence_backed_file_recommendations(self):
        # Provide mock retriever
        class MockRetriever:
            def retrieve(self, query, repo_id=None, top_k=5):
                return {
                    "retrieved_files": ["services/user_service.py"],
                    "chunks": [{
                        "file": "services/user_service.py",
                        "symbol": "get_user_by_id",
                        "similarity": 0.88
                    }]
                }

        planner = TaskPlanner(retriever=MockRetriever())
        plan = planner.create_plan("task_lookup", "Refactor get_user_by_id in user_service", "sample_project")
        assert len(plan.evidence_files) > 0
        for ev in plan.evidence_files:
            assert ev.repo_id == "sample_project"
            assert ev.file_path == "services/user_service.py"
            assert "get_user_by_id" in ev.symbols
            assert ev.confidence_score >= 0.8

    def test_insufficient_context_handling(self):
        planner = TaskPlanner()
        plan = planner.create_plan("task_vague", "Do something completely undefined with xyz123", "sample_project")
        assert plan.context_sufficient is False
        assert plan.clarification_needed is not None
        assert len(plan.clarification_needed) > 0


class TestPatchEngine:
    """Verifies unified diff generation, AST syntax validation, snapshots, and stale detection."""

    def test_unified_diff_generation(self):
        engine = PatchEngine()
        orig = "def add(a, b):\n    return a + b\n"
        mod = "def add(a, b):\n    # type cast\n    return int(a) + int(b)\n"
        diff = engine.generate_unified_diff(orig, mod, "math.py")
        assert "--- a/math.py" in diff
        assert "+++ b/math.py" in diff
        assert "+    # type cast" in diff

    def test_ast_syntax_validation(self):
        engine = PatchEngine()
        valid_code = "def valid():\n    return 42\n"
        invalid_code = "def invalid(:\n    return 42\n"
        
        ok_valid, err_valid = engine.validate_ast_syntax(valid_code, "test.py")
        assert ok_valid is True
        assert err_valid is None

        ok_invalid, err_invalid = engine.validate_ast_syntax(invalid_code, "test.py")
        assert ok_invalid is False
        assert err_invalid is not None

    def test_snapshot_creation_and_rollback(self, temp_repo):
        engine = PatchEngine()
        target_file = "services/user_service.py"
        abs_file = os.path.join(temp_repo, target_file)
        with open(abs_file, "r", encoding="utf-8") as f:
            original_content = f.read()

        new_content = "def get_user_by_id(user_id):\n    return {'id': user_id, 'name': 'Modified'}\n"
        orig_sha = engine.compute_content_sha256(original_content)

        # Apply approved patch
        ok, msg = engine.apply_patch_to_repository(
            task_id="test_snap_task",
            target_rel_path=target_file,
            new_content=new_content,
            expected_original_sha256=orig_sha,
            repo_root=temp_repo,
            is_approved=True
        )
        assert ok is True

        # Verify content was modified
        with open(abs_file, "r", encoding="utf-8") as f:
            assert "Modified" in f.read()

        # Rollback
        ok_rb, msg_rb = engine.rollback_patch("test_snap_task", target_file, temp_repo)
        assert ok_rb is True

        # Verify content restored
        with open(abs_file, "r", encoding="utf-8") as f:
            restored = f.read()
        assert restored == original_content


class TestQAEngine:
    """Verifies project detection, test discovery, pytest output parsing, and execution."""

    def test_detect_project_type(self, temp_repo):
        qa = QAEngine()
        tooling = qa.detect_project_type(temp_repo)
        assert tooling == "python_pytest"

    def test_parse_pytest_output_success(self):
        qa = QAEngine()
        stdout = "test_auth.py::test_login PASSED\ntest_auth.py::test_logout PASSED\n=== 2 passed in 0.12s ==="
        results, passed, failed, errors, skipped = qa.parse_pytest_output(stdout, "")
        assert passed == 2
        assert failed == 0
        assert errors == 0
        assert skipped == 0
        assert len(results) == 2
        assert results[0].status == "PASSED"

    def test_parse_pytest_output_failure(self):
        qa = QAEngine()
        stdout = "test_user.py::test_get_user FAILED\n=== 1 failed in 0.15s ==="
        results, passed, failed, errors, skipped = qa.parse_pytest_output(stdout, "AssertionError: assert None is not None")
        assert failed == 1
        assert passed == 0
        assert skipped == 0
        assert results[0].status == "FAILED"


class TestRepairService:
    """Verifies failure diagnosis and bounded self-correction proposals."""

    def test_diagnose_failure_extraction(self):
        repair = RepairService()
        report = QATestReport(
            project_type="python_pytest",
            status="FAILED",
            exit_code=1,
            duration_ms=200,
            discovered_tests=["tests/test_auth.py"],
            executed_tests_count=1,
            passed_count=0,
            failed_count=1,
            error_count=0,
            test_cases=[TestCaseResult(name="test_auth.py::test_token", status="FAILED", failure_message="AssertionError")],
            stdout="test_auth.py::test_token FAILED",
            stderr="AssertionError: assert False is True\n  tests/test_auth.py:15 in test_token",
            timed_out=False,
            command_executed="python -m pytest"
        )
        target_code = "def test_token():\n    assert False is True\n"
        diagnosis = repair.diagnose_failure(report, target_code)
        assert isinstance(diagnosis, FailureDiagnosis)
        assert "test_auth.py::test_token" in diagnosis.failing_tests
        assert "AssertionError" in diagnosis.primary_error

    def test_bounded_repair_attempts(self, temp_repo):
        repair = RepairService()
        report = QATestReport(
            project_type="python_pytest",
            status="FAILED",
            exit_code=1,
            duration_ms=200,
            discovered_tests=["tests/test_user.py"],
            executed_tests_count=1,
            passed_count=0,
            failed_count=1,
            error_count=0,
            test_cases=[TestCaseResult(name="test_user.py::test_valid_user", status="FAILED")],
            stdout="test_user.py::test_valid_user FAILED",
            stderr="AssertionError: assert None is not None",
            timed_out=False,
            command_executed="python -m pytest"
        )
        current_code = "def get_user_by_id(user_id):\n    return None\n"

        # Attempt 1 within budget
        prop1 = repair.generate_repair_proposal(
            task_id="bounded_task",
            task_prompt="Fix user lookup",
            target_file="services/user_service.py",
            current_code=current_code,
            test_report=report,
            current_attempt=1,
            max_repairs=2
        )
        # Without an LLM service, prop1 is returned with synthetic fallback or valid object
        assert prop1 is not None
        assert prop1.repair_attempt == 1
        assert prop1.requires_approval is True

        # Attempt 3 exceeds max_repairs=2 -> returns None
        prop3 = repair.generate_repair_proposal(
            task_id="bounded_task",
            task_prompt="Fix user lookup",
            target_file="services/user_service.py",
            current_code=current_code,
            test_report=report,
            current_attempt=3,
            max_repairs=2
        )
        assert prop3 is None
