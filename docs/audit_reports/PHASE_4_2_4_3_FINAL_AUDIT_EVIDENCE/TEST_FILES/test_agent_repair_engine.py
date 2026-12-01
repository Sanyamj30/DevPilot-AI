"""
DevPilot AI — Phase 4.2: Intelligent Repair Engine & Verification Suite
Tests failure diagnosis, symbol AST isolation, targeted correction synthesis,
pre-approval quality validation (interface preservation, test-weakening prevention,
no syntax errors, bounded attempts), and verified completion criteria.
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from services.repair_service import RepairService, FailureDiagnosis, RepairProposal
from services.qa_engine import QAEngine, QATestReport, TestCaseResult
from services.patch_engine import PatchEngine
from services.task_state_manager import TaskStateManager, TaskState
from services.agent_service import AutonomousAgentService


@pytest.fixture
def repair_engine():
    patch_eng = PatchEngine()
    return RepairService(patch_engine=patch_eng)


class TestRepairDiagnosis:
    """Verifies traceback parsing, stack frame extraction, and symbol identification."""

    def test_parse_pytest_failure_traceback(self, repair_engine):
        stdout = (
            "============================= test session starts =============================\n"
            "tests/test_auth.py::test_authenticate_user_failure FAILED                [100%]\n"
            "================================== FAILURES ===================================\n"
            "_______________________ test_authenticate_user_failure ________________________\n"
            "tests/test_auth.py:12: in test_authenticate_user_failure\n"
            "    assert user is None\n"
            "E   AssertionError: assert <models.user.User object> is None\n"
        )
        report = QATestReport(
            project_type="python_pytest",
            status="FAILED",
            exit_code=1,
            duration_ms=150,
            discovered_tests=["tests/test_auth.py"],
            executed_tests_count=1,
            passed_count=0,
            failed_count=1,
            error_count=0,
            test_cases=[TestCaseResult(name="tests/test_auth.py::test_authenticate_user_failure", status="FAILED")],
            stdout=stdout,
            stderr="",
            command_executed="python -m pytest tests/test_auth.py"
        )
        target_code = (
            "class AuthService:\n"
            "    def authenticate_user(self, username, password):\n"
            "        return None\n"
        )
        diag = repair_engine.diagnose_failure(report, target_code, target_file="services/auth_service.py")
        assert "tests/test_auth.py::test_authenticate_user_failure" in diag.failing_tests
        assert diag.error_type == "AssertionError"
        assert "assert <models.user.User object> is None" in diag.primary_error or "AssertionError" in diag.primary_error
        assert diag.affected_symbol is not None

    def test_parse_import_error_diagnosis(self, repair_engine):
        stdout = (
            "ERROR tests/test_auth.py\n"
            "tests/test_auth.py:2: in <module>\n"
            "    from services.auth_service import AuthService\n"
            "E   ImportError: cannot import name 'AuthService' from 'services.auth_service'\n"
        )
        report = QATestReport(
            project_type="python_pytest",
            status="ERROR",
            exit_code=1,
            duration_ms=80,
            discovered_tests=["tests/test_auth.py"],
            executed_tests_count=1,
            passed_count=0,
            failed_count=0,
            error_count=1,
            test_cases=[TestCaseResult(name="tests/test_auth.py", status="ERROR")],
            stdout=stdout,
            stderr="",
            command_executed="python -m pytest"
        )
        diag = repair_engine.diagnose_failure(report, "", target_file="services/auth_service.py")
        assert diag.error_type == "ImportError"
        assert diag.affected_symbol == "AuthService"
        assert "AuthService" in diag.root_cause_hypothesis


class TestRepairQualityValidation:
    """Verifies pre-approval repair quality checks."""

    def test_reject_syntax_error_in_repair(self, repair_engine):
        orig_code = "def add(a, b):\n    return a + b\n"
        broken_code = "def add(a, b):\n    return a + \n"
        diag = FailureDiagnosis(
            failing_tests=["test_add"],
            primary_error="AssertionError: assert 4 == 5",
            failing_line=2,
            affected_symbol="add",
            root_cause_hypothesis="Incorrect calculation"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_code, broken_code, diag, "calc.py")
        assert is_valid is False
        assert any("REPAIR_SYNTAX_ERROR" in r for r in reasons)

    def test_reject_empty_repair_code(self, repair_engine):
        orig_code = "def multiply(x, y):\n    return x * y\n"
        empty_code = "   \n  "
        diag = FailureDiagnosis(
            failing_tests=["test_mult"],
            primary_error="AssertionError",
            failing_line=2,
            affected_symbol="multiply",
            root_cause_hypothesis="Error"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_code, empty_code, diag, "calc.py")
        assert is_valid is False
        assert any("REPAIR_EMPTY_CODE" in r for r in reasons)

    def test_reject_interface_deletion(self, repair_engine):
        orig_code = (
            "def existing_function(x):\n"
            "    return x * 2\n\n"
            "def secondary_function():\n"
            "    return True\n"
        )
        # Repair deleted existing_function
        modified_code = (
            "def secondary_function():\n"
            "    return True\n"
        )
        diag = FailureDiagnosis(
            failing_tests=["test_secondary"],
            primary_error="AssertionError",
            failing_line=4,
            affected_symbol="secondary_function",
            root_cause_hypothesis="Error"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_code, modified_code, diag, "utils.py")
        assert is_valid is False
        assert any("INTERFACE_DELETED" in r for r in reasons)

    def test_reject_signature_broken_added_required_param(self, repair_engine):
        orig_code = "def authenticate(username, password):\n    return True\n"
        # Repair added a required parameter without default
        modified_code = "def authenticate(username, password, secret_token):\n    return True\n"
        diag = FailureDiagnosis(
            failing_tests=["test_auth"],
            primary_error="TypeError",
            failing_line=1,
            affected_symbol="authenticate",
            root_cause_hypothesis="Signature mismatch"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_code, modified_code, diag, "auth.py")
        assert is_valid is False
        assert any("SIGNATURE_BROKEN" in r for r in reasons)

    def test_reject_test_weakening_reduced_assertions(self, repair_engine):
        orig_test = (
            "def test_calculation():\n"
            "    assert 2 + 2 == 4\n"
            "    assert 3 * 3 == 9\n"
            "    assert 10 - 2 == 8\n"
        )
        # Weaker test: removed 2 assertions
        weaker_test = (
            "def test_calculation():\n"
            "    assert 2 + 2 == 4\n"
        )
        diag = FailureDiagnosis(
            failing_tests=["test_calculation"],
            primary_error="AssertionError",
            failing_line=3,
            affected_symbol="test_calculation",
            root_cause_hypothesis="Failed assertion"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_test, weaker_test, diag, "tests/test_calc.py")
        assert is_valid is False
        assert any("TEST_WEAKENED" in r for r in reasons)

    def test_reject_test_weakening_skip_added(self, repair_engine):
        orig_test = (
            "def test_important_feature():\n"
            "    assert 1 == 1\n"
        )
        skipped_test = (
            "import pytest\n"
            "@pytest.mark.skip(reason='temporarily skipped')\n"
            "def test_important_feature():\n"
            "    assert 1 == 1\n"
        )
        diag = FailureDiagnosis(
            failing_tests=["test_important_feature"],
            primary_error="AssertionError",
            failing_line=2,
            affected_symbol="test_important_feature",
            root_cause_hypothesis="Failed"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_test, skipped_test, diag, "tests/test_feature.py")
        assert is_valid is False
        assert any("TEST_SKIPPED" in r for r in reasons)

    def test_accept_valid_targeted_repair(self, repair_engine):
        orig_code = (
            "class UserService:\n"
            "    def get_user_profile(self, user_id):\n"
            "        return {'id': user_id, 'name': 'User'}\n"
        )
        fixed_code = (
            "class UserService:\n"
            "    def get_user_profile(self, user_id):\n"
            "        if user_id is None:\n"
            "            return None\n"
            "        return {'id': user_id, 'name': 'User'}\n"
        )
        diag = FailureDiagnosis(
            failing_tests=["test_user_null"],
            primary_error="TypeError: unsupported operand type for int and NoneType",
            failing_line=2,
            affected_symbol="UserService.get_user_profile",
            root_cause_hypothesis="NoneType passed to get_user_profile"
        )
        is_valid, reasons = repair_engine.validate_repair_proposal(orig_code, fixed_code, diag, "services/user_service.py")
        assert is_valid is True
        assert len(reasons) == 0


class TestBoundedRepairExecution:
    """Verifies budget limits and bounded repair proposal generation."""

    def test_strictly_bounded_to_max_repairs(self, repair_engine):
        report = QATestReport(
            project_type="python_pytest",
            status="FAILED",
            exit_code=1,
            duration_ms=50,
            discovered_tests=["tests/test_x.py"],
            executed_tests_count=1,
            passed_count=0,
            failed_count=1,
            error_count=0,
            test_cases=[TestCaseResult(name="test_x", status="FAILED")],
            stdout="AssertionError",
            stderr="",
            command_executed="pytest"
        )
        code = "def x():\n    return False\n"

        # Attempt 1 -> allowed
        p1 = repair_engine.generate_repair_proposal("task_b", "fix x", "x.py", code, report, current_attempt=1, max_repairs=2)
        assert p1 is not None
        assert p1.repair_attempt == 1

        # Attempt 2 -> allowed
        p2 = repair_engine.generate_repair_proposal("task_b", "fix x", "x.py", code, report, current_attempt=2, max_repairs=2)
        assert p2 is not None
        assert p2.repair_attempt == 2

        # Attempt 3 -> strictly None (budget exhausted)
        p3 = repair_engine.generate_repair_proposal("task_b", "fix x", "x.py", code, report, current_attempt=3, max_repairs=2)
        assert p3 is None


class TestVerifiedCompletionCriteria:
    """Verifies that tasks without verified tests are never marked completed."""

    def test_verified_completion_checks(self):
        agent = AutonomousAgentService()
        task = agent.state_manager.create_task("Sample Task", repo_id="sample_project")
        tid = task["task_id"]

        # 1. In CREATED state -> not completed
        ok, reason = agent.is_task_completed_verified(tid)
        assert ok is False
        assert "not COMPLETED" in reason

        # 2. In COMPLETED state but no QA results -> not verified
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        task["ast_valid"] = True
        agent.state_manager.save_task(task)
        ok, reason = agent.is_task_completed_verified(tid)
        assert ok is False
        assert "No verified test execution passed" in reason
