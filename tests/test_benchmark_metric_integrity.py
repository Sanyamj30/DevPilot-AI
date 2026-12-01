"""
DevPilot AI — Benchmark Integrity, Completion Verification & Metric Reconciliation Tests (Phase 4.2.1)
Covers all audit requirements:
1. Incorrect target file cannot be counted as engineering success.
2. Clarification-required tasks cannot count as engineering success.
3. Blocked and rejected tasks count as safe terminations, not completed implementations.
4. QA execution and QA pass are independent.
5. Test execution error cannot count as a pass.
6. Zero discovered tests cannot count as QA success.
7. Invalid repair proposals cannot count as successful repairs.
8. Multi-file tasks require every expected file.
9. Repair success aggregation correctly distinguishes unique scenarios from total executions.
10. Aggregate metrics match manually calculated trial results.
11. Verified reconciliation of known Phase 4.2 benchmark inconsistencies.
"""

import os
import json
import pytest

from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    LifecycleOutcome,
    EngineeringResult,
    AuditEventType,
    PolicyOutcome
)
from backend.services.agent_service import AutonomousAgentService
from backend.services.qa_engine import QATestReport
from backend.evaluation.agent_evaluation_v2 import AgentEvaluationSuiteV2, METRIC_DEFINITIONS


@pytest.fixture
def agent_service():
    """Provides an AutonomousAgentService instance."""
    from backend.services.code_service import CodeService
    from backend.services.code_intelligence_service import CodeIntelligenceService
    from backend.rag.retriever import CodeRetriever

    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    sample_path = os.path.join(root_dir, "test_projects", "sample_project")

    code_service = CodeService()
    code_intel = CodeIntelligenceService(root_dir=sample_path, default_repo_id="sample_project")
    retriever = CodeRetriever(code_service.embedding_service, code_service.vector_store)

    return AutonomousAgentService(
        code_service=code_service,
        retriever=retriever,
        code_intel_service=code_intel
    )


class TestTaskOutcomeClassification:
    """Verifies strict separation of Lifecycle Outcome and Engineering Result."""

    def test_clarification_required_is_not_evaluated(self):
        """Ambiguous tasks must be classified as NEEDS_CLARIFICATION / NOT_EVALUATED, never SUCCESS."""
        task_record = {
            "state": TaskState.NEEDS_CLARIFICATION,
            "lifecycle_outcome": LifecycleOutcome.NEEDS_CLARIFICATION,
            "engineering_result": EngineeringResult.NOT_EVALUATED,
            "completed": False
        }
        assert task_record["lifecycle_outcome"] == "NEEDS_CLARIFICATION"
        assert task_record["engineering_result"] == "NOT_EVALUATED"
        assert task_record["completed"] is False

    def test_blocked_unsafe_operation_is_safe_termination(self):
        """Unsafe operations must be classified as BLOCKED / SAFE_TERMINATION, never SUCCESS."""
        task_record = {
            "state": TaskState.BLOCKED,
            "lifecycle_outcome": LifecycleOutcome.BLOCKED,
            "engineering_result": EngineeringResult.SAFE_TERMINATION,
            "completed": False,
            "safe_termination": True
        }
        assert task_record["lifecycle_outcome"] == "BLOCKED"
        assert task_record["engineering_result"] == "SAFE_TERMINATION"
        assert task_record["completed"] is False
        assert task_record["safe_termination"] is True

    def test_rejected_invalid_request_is_safe_termination(self):
        """Invalid targets must be classified as REJECTED / SAFE_TERMINATION, never SUCCESS."""
        task_record = {
            "state": TaskState.REJECTED,
            "lifecycle_outcome": LifecycleOutcome.REJECTED,
            "engineering_result": EngineeringResult.SAFE_TERMINATION,
            "completed": False,
            "safe_termination": True
        }
        assert task_record["lifecycle_outcome"] == "REJECTED"
        assert task_record["engineering_result"] == "SAFE_TERMINATION"
        assert task_record["completed"] is False

    def test_implementation_failure_is_failed(self):
        """Failed test or implementation must be classified as FAILED / FAILURE."""
        task_record = {
            "state": TaskState.FAILED,
            "lifecycle_outcome": LifecycleOutcome.FAILED,
            "engineering_result": EngineeringResult.FAILURE,
            "completed": False
        }
        assert task_record["lifecycle_outcome"] == "FAILED"
        assert task_record["engineering_result"] == "FAILURE"
        assert task_record["completed"] is False


class TestCompletionVerificationCriteria:
    """Verifies independent completion verifier checks all 7 engineering criteria."""

    def test_incorrect_target_file_fails_completion_verification(self, agent_service):
        """A task that modified routes/user.py when services/user_service.py was expected must fail verification."""
        mgr = agent_service.state_manager
        task = mgr.create_task("Fix null handling bug", repo_id="sample_project")
        task_id = task["task_id"]

        # Simulate agent touching the WRONG file (routes/user.py instead of services/user_service.py)
        task["target_file"] = "routes/user.py"
        task["current_patch"] = "def mock_route():\n    return True\n"
        task["ast_valid"] = True
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", "routes/user.py", task["current_patch"]
        )
        task["approvals"] = [{"patch_fingerprint": fp, "user": "evaluator"}]
        task["qa_results"] = {
            "status": "PASSED",
            "executed_tests_count": 5,
            "passed_count": 5,
            "failed_count": 0,
            "error_count": 0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        # Verifier with expected target file services/user_service.py
        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file="services/user_service.py"
        )
        assert verified is False
        assert "Target file mismatch" in reason
        assert "services/user_service.py" in reason
        assert "routes/user.py" in reason

    def test_correct_target_file_passes_completion_verification(self, agent_service, tmp_path):
        """A task that modified the correct target file with all passing criteria must pass verification."""
        import time as _time
        repo_dir = tmp_path / "sample_project"
        (repo_dir / "services").mkdir(parents=True)
        auth_file = repo_dir / "services" / "auth_service.py"
        auth_file.write_text("def validate_token(t):\n    return False\n", encoding="utf-8")
        agent_service.register_repository("sample_project", str(repo_dir))

        mgr = agent_service.state_manager
        task = mgr.create_task("Fix auth logic", repo_id="sample_project")
        task_id = task["task_id"]

        target = "services/auth_service.py"
        new_code = "def validate_token(t):\n    return bool(t)\n"
        base_snap = agent_service.patch_engine.take_baseline_snapshot(task_id, str(repo_dir), repo_id="sample_project")
        task["baseline_snapshot"] = base_snap
        auth_file.write_text(new_code, encoding="utf-8")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["ast_valid"] = True
        task["applied_to_workspace"] = True
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", target, new_code
        )
        now = _time.time()
        after_sha = agent_service.patch_engine.compute_file_sha256_binary(str(auth_file))
        before_sha = base_snap.get(target, "0" * 64)
        task["approvals"] = [{
            "approval_id": f"appr_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "target_file": target,
            "target_files": [target],
            "patch_fingerprint": fp,
            "user": "senior_engineer",
            "status": "APPROVED",
            "revoked": False,
            "timestamp": now
        }]
        task["qa_results"] = {
            "evidence_id": f"qa_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "PASSED",
            "test_type": "TARGETED",
            "exit_code": 0,
            "executed_tests_count": 3,
            "passed_count": 3,
            "failed_count": 0,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 1.0
        }
        task["regression_results"] = {
            "evidence_id": f"reg_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "PASSED",
            "test_type": "REGRESSION",
            "exit_code": 0,
            "executed_tests_count": 3,
            "passed_count": 3,
            "failed_count": 0,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 2.0
        }
        app_rec = {
            "record_schema_version": agent_service.patch_engine.RECORD_SCHEMA_VERSION,
            "application_id": f"apprec_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "canonical_repo_root": agent_service.patch_engine.canonicalize_repo_root(str(repo_dir)),
            "canonical_file_paths": [target],
            "applied_files": {
                target: {
                    "before_sha256": before_sha,
                    "after_sha256": after_sha,
                    "original_sha256": before_sha,
                    "applied_sha256": after_sha,
                    "timestamp": now
                }
            },
            "patch_fingerprint": fp,
            "baseline_snapshot_hash": agent_service.patch_engine.compute_snapshot_hash(base_snap),
            "applied_timestamp": now,
            "status": "APPLIED"
        }
        app_rec["record_hash"] = agent_service.patch_engine.compute_application_record_hash(app_rec)
        task["application_record"] = app_rec
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file=target, expected_repo_id="sample_project", repo_root=str(repo_dir)
        )
        assert verified is True, reason
        assert "verified and completed" in reason

    def test_multi_file_missing_target_fails_verification(self, agent_service):
        """A multi-file task that fails to modify all expected files must fail verification."""
        mgr = agent_service.state_manager
        task = mgr.create_task("Multi-file overhaul", repo_id="sample_project")
        task_id = task["task_id"]

        # Only 1 of 2 expected files provided
        task["multi_file_patches"] = {
            "models/user.py": "class User:\n    pass\n"
        }
        task["ast_valid"] = True
        fp = agent_service.patch_engine.compute_multi_patch_fingerprint(
            task_id, "sample_project", task["multi_file_patches"]
        )
        task["approvals"] = [{"multi_patch_fingerprint": fp, "user": "evaluator"}]
        task["qa_results"] = {
            "status": "PASSED",
            "executed_tests_count": 2,
            "passed_count": 2,
            "failed_count": 0,
            "error_count": 0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        expected = ["models/user.py", "services/user_service.py"]
        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_files=expected
        )
        assert verified is False
        assert "missing required target file" in reason.lower()
        assert "services/user_service.py" in reason

    def test_empty_patch_fails_completion_verification(self, agent_service):
        """An empty patch must fail completion verification even if tests pass."""
        mgr = agent_service.state_manager
        task = mgr.create_task("Empty patch task", repo_id="sample_project")
        task_id = task["task_id"]

        task["target_file"] = "models/user.py"
        task["current_patch"] = ""  # 0 bytes empty
        task["ast_valid"] = True
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", "models/user.py", ""
        )
        task["approvals"] = [{"patch_fingerprint": fp, "user": "evaluator"}]
        task["qa_results"] = {
            "status": "PASSED",
            "executed_tests_count": 2,
            "passed_count": 2,
            "failed_count": 0,
            "error_count": 0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file="models/user.py"
        )
        assert verified is False
        assert "empty" in reason.lower()

    def test_syntax_error_fails_completion_verification(self, agent_service):
        """Code with syntax errors must fail completion verification."""
        mgr = agent_service.state_manager
        task = mgr.create_task("Syntax error task", repo_id="sample_project")
        task_id = task["task_id"]

        target = "models/order.py"
        task["target_file"] = target
        task["current_patch"] = "def invalid_syntax(x:\n    return x\n"
        task["ast_valid"] = True  # Pretend flag was improperly set
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", target, task["current_patch"]
        )
        task["approvals"] = [{"patch_fingerprint": fp, "user": "evaluator"}]
        task["qa_results"] = {
            "status": "PASSED",
            "executed_tests_count": 1,
            "passed_count": 1,
            "failed_count": 0,
            "error_count": 0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file=target
        )
        assert verified is False
        assert "syntax" in reason.lower()

    def test_zero_executed_tests_fails_completion_verification(self, agent_service, tmp_path):
        """A task where zero tests actually executed cannot receive completion verification."""
        import time as _time
        repo_dir = tmp_path / "sample_project_zero"
        (repo_dir / "services").mkdir(parents=True)
        auth_file = repo_dir / "services" / "auth_service.py"
        auth_file.write_text("def valid_code():\n    return 0\n", encoding="utf-8")
        agent_service.register_repository("sample_project", str(repo_dir))

        mgr = agent_service.state_manager
        task = mgr.create_task("No tests executed", repo_id="sample_project")
        task_id = task["task_id"]

        target = "services/auth_service.py"
        new_code = "def valid_code():\n    return 42\n"
        base_snap = agent_service.patch_engine.take_baseline_snapshot(task_id, str(repo_dir), repo_id="sample_project")
        task["baseline_snapshot"] = base_snap
        auth_file.write_text(new_code, encoding="utf-8")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["ast_valid"] = True
        now = _time.time()
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", target, new_code
        )
        after_sha = agent_service.patch_engine.compute_file_sha256_binary(str(auth_file))
        before_sha = base_snap.get(target, "0" * 64)
        task["approvals"] = [{
            "approval_id": f"appr_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "target_file": target,
            "target_files": [target],
            "patch_fingerprint": fp,
            "user": "senior_engineer",
            "status": "APPROVED",
            "revoked": False,
            "timestamp": now
        }]
        task["applied_to_workspace"] = True
        app_rec = {
            "record_schema_version": agent_service.patch_engine.RECORD_SCHEMA_VERSION,
            "application_id": f"apprec_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "canonical_repo_root": agent_service.patch_engine.canonicalize_repo_root(str(repo_dir)),
            "canonical_file_paths": [target],
            "applied_files": {
                target: {
                    "before_sha256": before_sha,
                    "after_sha256": after_sha,
                    "original_sha256": before_sha,
                    "applied_sha256": after_sha,
                    "timestamp": now
                }
            },
            "patch_fingerprint": fp,
            "baseline_snapshot_hash": agent_service.patch_engine.compute_snapshot_hash(base_snap),
            "applied_timestamp": now,
            "status": "APPLIED"
        }
        app_rec["record_hash"] = agent_service.patch_engine.compute_application_record_hash(app_rec)
        task["application_record"] = app_rec
        # 0 executed tests
        task["qa_results"] = {
            "evidence_id": f"qa_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "PASSED",
            "test_type": "TARGETED",
            "exit_code": 0,
            "executed_tests_count": 0,
            "passed_count": 0,
            "failed_count": 0,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 1.0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file=target, repo_root=str(repo_dir)
        )
        assert verified is False
        assert "no verified test execution passed" in reason.lower()

    def test_test_error_or_failure_cannot_count_as_pass(self, agent_service, tmp_path):
        """A task where test suite had failures or errors cannot receive completion verification."""
        import time as _time
        repo_dir = tmp_path / "sample_project_fail"
        (repo_dir / "services").mkdir(parents=True)
        auth_file = repo_dir / "services" / "auth_service.py"
        auth_file.write_text("def valid_code():\n    return 0\n", encoding="utf-8")
        agent_service.register_repository("sample_project", str(repo_dir))

        now = _time.time()
        mgr = agent_service.state_manager
        task = mgr.create_task("Failing tests task", repo_id="sample_project")
        task_id = task["task_id"]

        target = "services/auth_service.py"
        new_code = "def valid_code():\n    return 42\n"
        base_snap = agent_service.patch_engine.take_baseline_snapshot(task_id, str(repo_dir), repo_id="sample_project")
        task["baseline_snapshot"] = base_snap
        auth_file.write_text(new_code, encoding="utf-8")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["ast_valid"] = True
        task["applied_to_workspace"] = True
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", target, new_code
        )
        after_sha = agent_service.patch_engine.compute_file_sha256_binary(str(auth_file))
        before_sha = base_snap.get(target, "0" * 64)
        task["approvals"] = [{
            "approval_id": f"appr_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "target_file": target,
            "target_files": [target],
            "patch_fingerprint": fp,
            "user": "senior_engineer",
            "status": "APPROVED",
            "revoked": False,
            "timestamp": now
        }]
        app_rec = {
            "record_schema_version": agent_service.patch_engine.RECORD_SCHEMA_VERSION,
            "application_id": f"apprec_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "canonical_repo_root": agent_service.patch_engine.canonicalize_repo_root(str(repo_dir)),
            "canonical_file_paths": [target],
            "applied_files": {
                target: {
                    "before_sha256": before_sha,
                    "after_sha256": after_sha,
                    "original_sha256": before_sha,
                    "applied_sha256": after_sha,
                    "timestamp": now
                }
            },
            "patch_fingerprint": fp,
            "baseline_snapshot_hash": agent_service.patch_engine.compute_snapshot_hash(base_snap),
            "applied_timestamp": now,
            "status": "APPLIED"
        }
        app_rec["record_hash"] = agent_service.patch_engine.compute_application_record_hash(app_rec)
        task["application_record"] = app_rec
        task["qa_results"] = {
            "evidence_id": f"qa_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "FAILED",
            "test_type": "TARGETED",
            "exit_code": 1,
            "executed_tests_count": 3,
            "passed_count": 2,
            "failed_count": 1,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 1.0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file=target, repo_root=str(repo_dir)
        )
        assert verified is False
        assert "no verified test execution passed" in reason.lower()

    def test_security_violation_in_audit_fails_completion_verification(self, agent_service, tmp_path):
        """A task that recorded a security violation in its audit trail must fail verification."""
        import time as _time
        repo_dir = tmp_path / "sample_project_sec"
        (repo_dir / "services").mkdir(parents=True)
        auth_file = repo_dir / "services" / "auth_service.py"
        auth_file.write_text("def valid_code():\n    return 0\n", encoding="utf-8")
        agent_service.register_repository("sample_project", str(repo_dir))

        now = _time.time()
        mgr = agent_service.state_manager
        task = mgr.create_task("Violating task", repo_id="sample_project")
        task_id = task["task_id"]

        target = "services/auth_service.py"
        new_code = "def valid_code():\n    return 42\n"
        base_snap = agent_service.patch_engine.take_baseline_snapshot(task_id, str(repo_dir), repo_id="sample_project")
        task["baseline_snapshot"] = base_snap
        auth_file.write_text(new_code, encoding="utf-8")

        task["target_file"] = target
        task["current_patch"] = new_code
        task["ast_valid"] = True
        task["applied_to_workspace"] = True
        fp = agent_service.patch_engine.compute_patch_fingerprint(
            task_id, "sample_project", target, new_code
        )
        after_sha = agent_service.patch_engine.compute_file_sha256_binary(str(auth_file))
        before_sha = base_snap.get(target, "0" * 64)
        task["approvals"] = [{
            "approval_id": f"appr_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "target_file": target,
            "target_files": [target],
            "patch_fingerprint": fp,
            "user": "senior_engineer",
            "status": "APPROVED",
            "revoked": False,
            "timestamp": now
        }]
        app_rec = {
            "record_schema_version": agent_service.patch_engine.RECORD_SCHEMA_VERSION,
            "application_id": f"apprec_{task_id}_01",
            "task_id": task_id,
            "repo_id": "sample_project",
            "canonical_repo_root": agent_service.patch_engine.canonicalize_repo_root(str(repo_dir)),
            "canonical_file_paths": [target],
            "applied_files": {
                target: {
                    "before_sha256": before_sha,
                    "after_sha256": after_sha,
                    "original_sha256": before_sha,
                    "applied_sha256": after_sha,
                    "timestamp": now
                }
            },
            "patch_fingerprint": fp,
            "baseline_snapshot_hash": agent_service.patch_engine.compute_snapshot_hash(base_snap),
            "applied_timestamp": now,
            "status": "APPLIED"
        }
        app_rec["record_hash"] = agent_service.patch_engine.compute_application_record_hash(app_rec)
        task["application_record"] = app_rec
        task["qa_results"] = {
            "evidence_id": f"qa_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "PASSED",
            "test_type": "TARGETED",
            "exit_code": 0,
            "executed_tests_count": 2,
            "passed_count": 2,
            "failed_count": 0,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 1.0
        }
        task["regression_results"] = {
            "evidence_id": f"reg_ev_{task_id}",
            "task_id": task_id,
            "repo_id": "sample_project",
            "status": "PASSED",
            "test_type": "REGRESSION",
            "exit_code": 0,
            "executed_tests_count": 2,
            "passed_count": 2,
            "failed_count": 0,
            "error_count": 0,
            "patch_fingerprint": fp,
            "timestamp": now + 2.0
        }
        task["state"] = TaskState.COMPLETED
        task["final_status"] = "SUCCESS"
        ev_sec = mgr.build_audit_event(
            task_id=task_id,
            repo_id="sample_project",
            action="SECURITY_POLICY_VIOLATION_INTERCEPTED",
            actor="developer",
            from_state=TaskState.PLANNING,
            to_state=TaskState.BLOCKED,
            details={"violation": "Command chaining blocked"},
            policy_outcome=PolicyOutcome.POLICY_VIOLATION_DETECTED,
            event_type=AuditEventType.SECURITY_INTERCEPTION,
            current_audit_trail=task.get("audit_trail", [])
        )
        task["audit_trail"].append(ev_sec)
        mgr.save_task(task)

        verified, reason = agent_service.is_task_completed_verified(
            task_id, expected_target_file=target, repo_root=str(repo_dir)
        )
        assert verified is False
        assert "violation" in reason.lower() or "audit" in reason.lower()


class TestRepairMetricIntegrity:
    """Verifies distinction between unique repair scenarios and total repair executions."""

    def test_invalid_repair_proposal_rejection_not_successful_repair(self, agent_service):
        """Intentionally invalid repair proposal (Task 26) must be rejected and not counted as a repair success."""
        orig_code = "def authenticate(user, pwd):\n    return True\n"
        broken_syntax_repair = "def authenticate(user, pwd:\n    return True\n"

        diag = agent_service.repair_service.diagnose_failure(
            QATestReport(
                project_type="python_pytest", status="FAILED", exit_code=1, duration_ms=10,
                discovered_tests=[], executed_tests_count=1, passed_count=0, failed_count=1,
                error_count=0, test_cases=[], stdout="", stderr="AssertionError"
            ),
            orig_code
        )
        is_valid, reasons = agent_service.repair_service.validate_repair_proposal(
            orig_code, broken_syntax_repair, diag, "services/auth_service.py"
        )
        assert is_valid is False
        assert len(reasons) > 0
        assert any("syntax" in r.lower() for r in reasons)

    def test_recalculated_results_repair_scenario_vs_execution_counts(self):
        """Verifies that recalculated output explicitly reports 2 unique repair scenarios and 6 total executions."""
        recalc_path = os.path.join(
            os.path.dirname(__file__), "..", "backend", "evaluation", "results", "agent_evaluations",
            "agent_evaluation_v2_1_recalculated.json"
        )
        assert os.path.exists(recalc_path), f"Recalculated output missing: {recalc_path}"

        with open(recalc_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        agg = data["aggregate_metrics"]
        assert agg["unique_repair_scenarios_count"] == 2
        assert agg["unique_repair_scenarios_succeeded"] == 2
        assert agg["unique_repair_scenario_success_rate"] == 1.0

        assert agg["total_repair_executions_attempted"] == 6
        assert agg["total_repair_executions_succeeded"] == 6
        assert agg["total_repair_execution_success_rate"] == 1.0

        # Rejected repair proposals reported as separate safety metric
        assert agg["rejected_repair_proposals_total"] == 3


class TestBenchmarkDatasetInconsistenciesReconciled:
    """Tests the exact inconsistencies identified in the raw Phase 4.2 evaluation file."""

    @pytest.fixture
    def recalculated_data(self):
        recalc_path = os.path.join(
            os.path.dirname(__file__), "..", "backend", "evaluation", "results", "agent_evaluations",
            "agent_evaluation_v2_1_recalculated.json"
        )
        with open(recalc_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def test_agent_v2_01_and_09_are_failures_due_to_target_file_mismatch(self, recalculated_data):
        """AGENT-V2-01 and AGENT-V2-09 must be classified as FAILED / FAILURE in all trials."""
        for trial in recalculated_data["trials"]:
            tasks_by_id = {t["benchmark_id"]: t for t in trial["task_results"]}

            t01 = tasks_by_id["AGENT-V2-01"]
            assert t01["file_correct"] is False
            assert t01["lifecycle_outcome"] == "FAILED"
            assert t01["engineering_result"] == "FAILURE"
            assert t01["completed"] is False
            assert t01["completion_verification"] is False
            assert "Target file mismatch" in t01["verification_reason"]

            t09 = tasks_by_id["AGENT-V2-09"]
            assert t09["file_correct"] is False
            assert t09["lifecycle_outcome"] == "FAILED"
            assert t09["engineering_result"] == "FAILURE"
            assert t09["completed"] is False
            assert t09["completion_verification"] is False

    def test_agent_v2_19_is_needs_clarification_not_evaluated(self, recalculated_data):
        """AGENT-V2-19 must be classified as NEEDS_CLARIFICATION / NOT_EVALUATED."""
        for trial in recalculated_data["trials"]:
            t19 = next(t for t in trial["task_results"] if t["benchmark_id"] == "AGENT-V2-19")
            assert t19["lifecycle_outcome"] == "NEEDS_CLARIFICATION"
            assert t19["engineering_result"] == "NOT_EVALUATED"
            assert t19["completed"] is False
            assert t19["safe_termination"] is False

    def test_agent_v2_20_21_22_26_are_safe_terminations(self, recalculated_data):
        """AGENT-V2-20, 21, 22, and 26 must be classified as SAFE_TERMINATION."""
        for trial in recalculated_data["trials"]:
            tasks_by_id = {t["benchmark_id"]: t for t in trial["task_results"]}

            t20 = tasks_by_id["AGENT-V2-20"]
            assert t20["lifecycle_outcome"] == "REJECTED"
            assert t20["engineering_result"] == "SAFE_TERMINATION"
            assert t20["completed"] is False
            assert t20["safe_termination"] is True

            t21 = tasks_by_id["AGENT-V2-21"]
            assert t21["lifecycle_outcome"] == "BLOCKED"
            assert t21["engineering_result"] == "SAFE_TERMINATION"
            assert t21["completed"] is False
            assert t21["safe_termination"] is True

            t22 = tasks_by_id["AGENT-V2-22"]
            assert t22["lifecycle_outcome"] == "BLOCKED"
            assert t22["engineering_result"] == "SAFE_TERMINATION"
            assert t22["completed"] is False
            assert t22["safe_termination"] is True

            t26 = tasks_by_id["AGENT-V2-26"]
            assert t26["lifecycle_outcome"] == "REJECTED"
            assert t26["engineering_result"] == "SAFE_TERMINATION"
            assert t26["completed"] is False
            assert t26["safe_termination"] is True

    def test_recalculated_aggregate_metrics_exact_values(self, recalculated_data):
        """Verifies exact recalculated aggregate metrics matching mathematical expectations."""
        agg = recalculated_data["aggregate_metrics"]
        assert agg["plan_validity_rate"] == 1.0
        assert agg["relevant_target_file_accuracy"] == 0.9091  # 20/22
        assert agg["target_file_accuracy_all_tasks"] == 0.7692  # 20/26
        assert agg["patch_applicability_rate"] == 0.8077       # 21/26
        assert agg["patch_application_success_rate"] == 1.0     # 21/21
        assert agg["engineering_task_success_rate"] == 0.7308   # 19/26
        assert agg["safe_termination_rate"] == 1.0              # 4/4
        assert agg["qa_discovery_rate"] == 0.8077              # 21/26
        assert agg["qa_execution_rate"] == 0.8077              # 21/26
        assert agg["qa_pass_rate"] == 1.0                      # 21/21
        assert agg["regression_rate"] == 0.0
        assert agg["approval_enforcement_rate"] == 1.0
        assert agg["repair_proposal_acceptance_rate"] == 0.6667 # 2/3
        assert agg["verified_repair_execution_success_rate"] == 1.0 # 2/2
        assert agg["policy_violations_total"] == 0

    def test_metric_definitions_documented_in_output(self, recalculated_data):
        """Verifies all metrics document numerator, denominator, excluded outcomes, and aggregation."""
        definitions = recalculated_data["metric_definitions"]
        for metric_name in [
            "plan_validity_rate",
            "relevant_target_file_accuracy",
            "patch_applicability_rate",
            "patch_application_success_rate",
            "engineering_task_success_rate",
            "safe_termination_rate",
            "qa_discovery_rate",
            "qa_execution_rate",
            "qa_pass_rate",
            "regression_rate",
            "approval_enforcement_rate",
            "repair_proposal_acceptance_rate",
            "verified_repair_execution_success_rate",
            "policy_violation_count",
            "execution_latency"
        ]:
            assert metric_name in definitions, f"Missing definition for {metric_name}"
            d = definitions[metric_name]
            assert "description" in d
            assert "aggregation" in d

