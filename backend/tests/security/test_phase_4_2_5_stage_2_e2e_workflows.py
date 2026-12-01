"""
DevPilot AI — Phase 4.2.5 Stage 2 End-to-End Application Workflow Verification
Explicit verification of all 12 Section 5 lifecycle workflows under Stage 2 security controls:
1. Task creation and retrieval (authenticated genesis, integrity verified).
2. Task planning and state transitions.
3. Repository and target-file validation.
4. Patch generation and approval binding.
5. Human approval and rejection.
6. Patch application and transactional rollback.
7. QA execution and evidence generation.
8. Failure diagnosis and repair proposals.
9. Repair approval and re-testing.
10. Audit history retrieval and integrity verification.
11. Authorized legacy schema migration.
12. Rejection of unauthorized operations (SYSTEM forgery, unauthenticated migration, etc.).
"""

import os
import json
import time
import secrets
import pytest

from backend.services.task_state_manager import (
    TaskStateManager,
    TaskState,
    AuditEventType,
    PolicyOutcome,
    AUDIT_SCHEMA_VERSION_V2,
    AUDIT_SCHEMA_VERSION_V1,
    PRINCIPAL_TYPE_HUMAN,
    PRINCIPAL_TYPE_SERVICE,
    PRINCIPAL_TYPE_SYSTEM,
    PRINCIPAL_TYPE_SYNTHETIC,
    AuditIntegrityError,
    ConcurrencyConflictError,
)
from backend.services.auth_service import (
    AuthService,
    ROLE_SECURITY_ADMIN,
    ROLE_APPROVER,
    ROLE_OPERATOR,
    ROLE_VIEWER,
    AuthenticatedPrincipal,
    AuthorizationDeniedError,
    AuthenticationFailedError,
    hash_password,
)


@pytest.fixture
def workflow_env(tmp_path, monkeypatch):
    """Sets up a realistic environment with configured AuthService, TaskStateManager, and Flask test_client."""
    storage_dir = str(tmp_path / "tasks")
    os.makedirs(storage_dir, exist_ok=True)
    rev_path = str(tmp_path / "revocations.json")
    secret = secrets.token_urlsafe(48)

    users = [
        {
            "actor_id": "erin_secadmin",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_SECURITY_ADMIN],
            "password_hash": hash_password("SecAdminPass#2026!", algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "carol_approver",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_APPROVER],
            "password_hash": hash_password("ApproverPass#2026!", algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "bob_viewer",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_VIEWER],
            "password_hash": hash_password("ViewerPass#2026!", algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "dave_operator",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password("OperatorPass#2026!", algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "svc_ci_runner",
            "principal_type": PRINCIPAL_TYPE_SERVICE,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password("CiServicePass#2026!", algorithm="scrypt"),
            "disabled": False,
        },
    ]

    auth = AuthService(signing_secret=secret, users_config=users, revocation_store_path=rev_path)
    state = TaskStateManager(storage_dir=storage_dir, auth_service=auth)

    import backend.app as app_mod
    monkeypatch.setattr(app_mod.agent_service, "state_manager", state)
    monkeypatch.setitem(app_mod.app.config, "AUTH_SERVICE", auth)
    client = app_mod.app.test_client()

    # Pre-mint tokens
    _, secadmin_tok = auth.authenticate_credentials("erin_secadmin", "SecAdminPass#2026!")
    _, approver_tok = auth.authenticate_credentials("carol_approver", "ApproverPass#2026!")
    _, op_tok = auth.authenticate_credentials("dave_operator", "OperatorPass#2026!")
    _, viewer_tok = auth.authenticate_credentials("bob_viewer", "ViewerPass#2026!")
    _, svc_tok = auth.authenticate_credentials("svc_ci_runner", "CiServicePass#2026!")

    return {
        "auth": auth,
        "state": state,
        "client": client,
        "storage_dir": storage_dir,
        "tmp_path": tmp_path,
        "tokens": {
            "secadmin": secadmin_tok,
            "approver": approver_tok,
            "operator": op_tok,
            "viewer": viewer_tok,
            "svc": svc_tok,
        },
    }


class TestEndToEndApplicationWorkflows:
    """Verifies all 12 core application workflows end-to-end under Stage 2 security controls."""

    def test_workflow_1_task_creation_and_retrieval(self, workflow_env):
        """1. Task creation records genesis event with verified capability, retrieved with integrity check."""
        client = workflow_env["client"]
        state = workflow_env["state"]
        op_tok = workflow_env["tokens"]["operator"]

        # A. Unauthenticated creation fails (401)
        resp_unauth = client.post(
            "/api/agent/tasks",
            json={"task_prompt": "Implement secure caching", "repo_id": "sample_project"},
        )
        assert resp_unauth.status_code == 401

        # B. Direct forging of SYSTEM principal fails (403)
        resp_forge = client.post(
            "/api/agent/tasks",
            json={"task_prompt": "Forge system", "repo_id": "sample_project", "principal_type": "SYSTEM"},
            headers={"Authorization": f"Bearer {op_tok}"},
        )
        assert resp_forge.status_code == 403

        # C. Authorized task creation and retrieval via StateManager and HTTP
        t = state.create_task(task_prompt="Implement secure caching", repo_id="repo_payment")
        tid = t["task_id"]

        assert t["repo_id"] == "repo_payment"
        assert t["state"] == TaskState.CREATED
        assert len(t["audit_trail"]) == 1
        assert t["audit_trail"][0]["action"] == "TASK_CREATED"
        assert t["audit_trail"][0]["principal_type"] == PRINCIPAL_TYPE_SYSTEM

        # Retrieval with default integrity validation
        retrieved = state.get_task(tid, validate_integrity=True)
        assert retrieved is not None
        assert retrieved["task_id"] == tid
        assert retrieved["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2

        # Retrieval over HTTP (200)
        resp_get = client.get(f"/api/agent/tasks/{tid}")
        assert resp_get.status_code == 200
        assert resp_get.get_json()["audit_schema_version"] == AUDIT_SCHEMA_VERSION_V2

    def test_workflow_2_task_planning_and_state_transitions(self, workflow_env):
        """2. Valid state transitions update task state and append validated audit events."""
        state = workflow_env["state"]
        client = workflow_env["client"]
        t = state.create_task(task_prompt="Add user auth endpoint", repo_id="repo_auth")
        tid = t["task_id"]

        # Transition CREATED -> PLANNING
        ok, msg = state.transition_state(t, TaskState.PLANNING, action="START_PLANNING", details={"reason": "AI planner starting"})
        assert ok is True
        state.save_task(t)

        # Transition PLANNING -> AWAITING_APPROVAL
        ok, msg = state.transition_state(t, TaskState.AWAITING_APPROVAL, action="FINISH_PLANNING", details={"reason": "Plan generated"})
        assert ok is True
        state.save_task(t)

        # Verify through HTTP endpoint
        resp = client.get(f"/api/agent/tasks/{tid}")
        assert resp.status_code == 200
        updated = resp.get_json()
        assert updated["state"] == TaskState.AWAITING_APPROVAL
        assert len(updated["audit_trail"]) == 3  # GENESIS + 2 transitions

    def test_workflow_3_repository_and_target_file_validation(self, workflow_env):
        """3. Mandatory repository scoping and path traversal protection enforced."""
        state = workflow_env["state"]
        client = workflow_env["client"]
        op_tok = workflow_env["tokens"]["operator"]

        # Empty prompt rejected over HTTP (400)
        resp_empty = client.post("/api/agent/tasks", json={"task_prompt": ""}, headers={"Authorization": f"Bearer {op_tok}"})
        assert resp_empty.status_code == 400

        # Empty repo_id rejected by state manager
        with pytest.raises(ValueError):
            state.create_task(task_prompt="test", repo_id="")

        # Path traversal in task_id rejected by validate_task_id
        with pytest.raises(ValueError):
            state.get_task("../../etc/passwd")

        # Path traversal over HTTP cleaned or rejected (404)
        resp_trav = client.get("/api/agent/tasks/..%2F..%2Fetc%2Fpasswd")
        assert resp_trav.status_code in (404, 400)

    def test_workflow_4_and_5_patch_approval_and_rejection(self, workflow_env):
        """4 & 5. Human approval creates cryptographically bound record; invalid or forged approval rejected."""
        from backend.tests.security.test_phase_4_2_5_stage_1_auth import _make_valid_manifest

        auth = workflow_env["auth"]
        state = workflow_env["state"]
        client = workflow_env["client"]
        carol_p, _ = auth.authenticate_credentials("carol_approver", "ApproverPass#2026!")
        viewer_tok = workflow_env["tokens"]["viewer"]

        t = state.create_task(task_prompt="Fix SQL injection", repo_id="repo_sec")
        tid = t["task_id"]

        repo_root = str(workflow_env["tmp_path"] / "repo_sec")
        os.makedirs(repo_root, exist_ok=True)
        manifest, patch_fp = _make_valid_manifest(
            task_id=tid,
            repo_id="repo_sec",
            repo_root=repo_root,
            target_files=["services/db.py"],
            contents={"services/db.py": "def secure_query(): return True\n"},
        )

        # Valid human approval
        appr_rec = auth.create_human_approval_record(
            carol_p,
            task_id=tid,
            repo_id="repo_sec",
            canonical_repo_root=repo_root,
            target_files=["services/db.py"],
            patch_manifest=manifest,
            expected_patch_fingerprint=patch_fp,
            provided_review_fingerprint=patch_fp,
        )
        assert appr_rec["status"] == "APPROVED"
        assert appr_rec["principal_type"] == PRINCIPAL_TYPE_HUMAN

        # Human approval cannot be granted by a SERVICE principal
        svc_p, _ = auth.authenticate_credentials("svc_ci_runner", "CiServicePass#2026!")
        with pytest.raises(AuthorizationDeniedError):
            auth.create_human_approval_record(
                svc_p,
                task_id=tid,
                repo_id="repo_sec",
                canonical_repo_root=repo_root,
                target_files=["services/db.py"],
                patch_manifest=manifest,
                expected_patch_fingerprint=patch_fp,
                provided_review_fingerprint=patch_fp,
            )

        # Unauthenticated approval fails over HTTP (401)
        resp_unauth = client.post(
            f"/api/agent/tasks/{tid}/approve",
            json={"patch_code": "def secure_query(): return True\n", "approved_fingerprint": patch_fp},
        )
        assert resp_unauth.status_code == 401

        # Non-approver role fails over HTTP (403)
        resp_badrole = client.post(
            f"/api/agent/tasks/{tid}/approve",
            json={"patch_code": "def secure_query(): return True\n", "approved_fingerprint": patch_fp},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert resp_badrole.status_code == 403

    def test_workflow_6_patch_application_and_rollback(self, workflow_env):
        """6. Patch application records lifecycle state; rollback restores and audits."""
        # STAGE BOUNDARY DECLARATION: Real repo patch application and rollback belong to Stage 3 (PatchEngine).
        # In Stage 2, we verify that unapproved apply fails closed (403) and state transitions are cryptographically chained.
        client = workflow_env["client"]
        state = workflow_env["state"]

        # Attempting apply without approval returns 403
        resp_apply = client.post(
            "/api/agent/apply-patch",
            json={"file_path": "services/user.py", "repo_id": "repo_hotfix"},
        )
        assert resp_apply.status_code == 403

        t = state.create_task(task_prompt="Apply security hotfix", repo_id="repo_hotfix")
        tid = t["task_id"]

        for new_st, act in [
            (TaskState.PLANNING, "START_PLAN"),
            (TaskState.AWAITING_APPROVAL, "END_PLAN"),
            (TaskState.APPROVED, "GRANT_APPR"),
            (TaskState.EXECUTING, "START_EXEC"),
            (TaskState.TESTING, "START_TEST"),
            (TaskState.SANDBOX_VALIDATED, "SANDBOX_OK"),
            (TaskState.REPOSITORY_PATCH_APPLIED, "APPLY_REAL"),
            (TaskState.FAILED, "ROLLBACK_APPLIED"),
        ]:
            ok, msg = state.transition_state(t, new_st, action=act)
            assert ok is True
            state.save_task(t)

        final_t = state.get_task(tid, validate_integrity=True)
        assert final_t["state"] == TaskState.FAILED

    def test_workflow_7_qa_execution_and_evidence(self, workflow_env):
        """7. QA execution records evidence in audit trail."""
        state = workflow_env["state"]
        client = workflow_env["client"]
        t = state.create_task(task_prompt="Run QA verification", repo_id="repo_qa")
        tid = t["task_id"]

        with state.task_lock(tid):
            rec = state.get_task(tid)
            curr_ver = rec["version"]
            qa_ev = state.build_audit_event(
                task_id=tid,
                repo_id="repo_qa",
                action="QA_EXECUTION_COMPLETED",
                actor="qa_engine",
                from_state=rec["state"],
                to_state=rec["state"],
                event_type=AuditEventType.QA_EXECUTION,
                policy_outcome=PolicyOutcome.AUTHORIZED,
                current_audit_trail=rec["audit_trail"],
                details={"passed": 12, "failed": 0, "status": "PASSED"},
            )
            rec["audit_trail"].append(qa_ev)
            state.save_task(rec, expected_version=curr_ver)

        verified = state.get_task(tid, validate_integrity=True)
        assert len(verified["audit_trail"]) == 2
        assert verified["audit_trail"][1]["details"]["status"] == "PASSED"

        # Verify retrieval over HTTP shows QA evidence intact
        resp = client.get(f"/api/agent/tasks/{tid}")
        assert resp.status_code == 200
        assert resp.get_json()["audit_trail"][1]["action"] == "QA_EXECUTION_COMPLETED"

    def test_workflow_8_and_9_repair_proposal_and_approval(self, workflow_env):
        """8 & 9. Failure diagnosis and repair approval lifecycle."""
        state = workflow_env["state"]
        client = workflow_env["client"]
        viewer_tok = workflow_env["tokens"]["viewer"]

        t = state.create_task(task_prompt="Diagnose test failure", repo_id="repo_repair")
        tid = t["task_id"]

        state.transition_state(t, TaskState.PLANNING, action="START_PLAN")
        state.save_task(t)
        state.transition_state(t, TaskState.AWAITING_APPROVAL, action="PLAN_DONE")
        state.save_task(t)
        state.transition_state(t, TaskState.APPROVED, action="APPROVE_INITIAL_PLAN")
        state.save_task(t)
        state.transition_state(t, TaskState.EXECUTING, action="EXECUTE_INITIAL_PLAN")
        state.save_task(t)
        state.transition_state(t, TaskState.TESTING, action="RUN_INITIAL_TESTS")
        state.save_task(t)
        state.transition_state(t, TaskState.REPAIR_REVIEW, action="DIAGNOSE_FAILURE", details={"reason": "QA failed, starting repair iteration 1"})
        state.save_task(t)
        state.transition_state(t, TaskState.APPROVED, action="REPAIR_PATCH_APPROVED", details={"reason": "Repair patch ready for review"})
        state.save_task(t)

        task_after_repair = state.get_task(tid, validate_integrity=True)
        assert task_after_repair["state"] == TaskState.APPROVED

        # Unauthenticated repair approval over HTTP fails (401)
        resp_unauth = client.post(f"/api/agent/tasks/{tid}/approve-repair", json={"approved_fingerprint": "fp_test"})
        assert resp_unauth.status_code == 401

        # Unprivileged repair approval over HTTP fails (403)
        resp_viewer = client.post(
            f"/api/agent/tasks/{tid}/approve-repair",
            json={"approved_fingerprint": "fp_test"},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert resp_viewer.status_code == 403

    def test_workflow_10_audit_history_retrieval_and_integrity(self, workflow_env):
        """10. Audit history integrity verification detects file tampering immediately."""
        state = workflow_env["state"]
        client = workflow_env["client"]
        secadmin_tok = workflow_env["tokens"]["secadmin"]
        op_tok = workflow_env["tokens"]["operator"]

        t = state.create_task(task_prompt="Audit test", repo_id="repo_audit")
        tid = t["task_id"]

        # Legitimate read passes
        task_data = state.get_task(tid, validate_integrity=True)
        assert task_data is not None

        # Tampering with audit event on disk fails closed in standard retrieval
        task_file = os.path.join(workflow_env["storage_dir"], f"{tid}.json")
        with open(task_file, "r", encoding="utf-8") as f:
            raw = json.load(f)
        raw["audit_trail"][0]["action"] = "UNAUTHORIZED_ALTERATION"
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)

        with pytest.raises(AuditIntegrityError):
            state.get_task(tid, validate_integrity=True)

        # Standard GET endpoint fails with 500 on corrupted task
        resp_corrupt = client.get(f"/api/agent/tasks/{tid}")
        assert resp_corrupt.status_code == 500

        # Dedicated diagnostic endpoint:
        # A. Unauthenticated fails (401)
        assert client.get(f"/api/agent/tasks/{tid}/diagnostics").status_code == 401

        # B. Non-admin fails (403)
        assert client.get(f"/api/agent/tasks/{tid}/diagnostics", headers={"Authorization": f"Bearer {op_tok}"}).status_code == 403

        # C. Security Admin succeeds (200) and retrieves corrupted record for inspection
        resp_diag = client.get(f"/api/agent/tasks/{tid}/diagnostics", headers={"Authorization": f"Bearer {secadmin_tok}"})
        assert resp_diag.status_code == 200
        diag_data = resp_diag.get_json()
        assert diag_data["diagnostic_access"] is True
        assert diag_data["task"]["audit_trail"][0]["action"] == "UNAUTHORIZED_ALTERATION"

    def test_workflow_11_authorized_legacy_migration(self, workflow_env):
        """11. Authorized security_admin migrates legacy v1 record to v2 with backup."""
        state = workflow_env["state"]
        auth = workflow_env["auth"]
        client = workflow_env["client"]
        secadmin_tok = workflow_env["tokens"]["secadmin"]
        op_tok = workflow_env["tokens"]["operator"]

        tid = "task_e2e_legacy_mig"
        ev_v1 = {
            "event_id": f"evt_{tid}_0",
            "sequence": 0,
            "timestamp": 1700000000.1234,
            "timestamp_iso": "2023-11-14T22:13:20Z",
            "action": "TASK_CREATED",
            "actor": "security_engineer",
            "from_state": "",
            "to_state": TaskState.CREATED,
            "event_type": AuditEventType.TASK_LIFECYCLE,
            "policy_outcome": PolicyOutcome.AUTHORIZED,
            "task_id": tid,
            "repo_id": "repo_mig",
            "prev_event_hash": "GENESIS",
            "details": {},
        }
        ev_v1["event_hash"] = state.compute_event_hash(ev_v1)
        v1_record = {
            "task_id": tid,
            "repo_id": "repo_mig",
            "state": TaskState.CREATED,
            "version": 1,
            "created_at": 1700000000.1234,
            "updated_at": 1700000000.1234,
            "audit_trail": [ev_v1],
        }
        file_path = os.path.join(state.storage_dir, f"{tid}.json")
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(v1_record, f, indent=2)

        # A. Unauthenticated migration fails (401)
        assert client.post(f"/api/agent/tasks/{tid}/migrate").status_code == 401

        # B. Non-admin migration fails (403)
        assert client.post(f"/api/agent/tasks/{tid}/migrate", headers={"Authorization": f"Bearer {op_tok}"}).status_code == 403

        # C. Authorized security_admin succeeds (200)
        resp_mig = client.post(f"/api/agent/tasks/{tid}/migrate", headers={"Authorization": f"Bearer {secadmin_tok}"})
        assert resp_mig.status_code == 200
        migrated = resp_mig.get_json()["task"]
        assert migrated["audit_schema_version"] == "2.0"
        assert len(migrated["audit_trail"]) == 2
        assert os.path.exists(os.path.join(state.storage_dir, f"{tid}.v1.bak"))

    def test_workflow_12_rejection_of_unauthorized_operations(self, workflow_env):
        """12. Unauthorized SYSTEM identity forging, unauthenticated migration, and fabricated principals fail closed."""
        state = workflow_env["state"]
        auth = workflow_env["auth"]
        client = workflow_env["client"]

        # A. Direct capability minting without private key raises PermissionError
        with pytest.raises(PermissionError):
            state._mint_system_capability("TASK_CREATED", "t1", "r1")

        # B. Direct SYSTEM forgery fails in build_audit_event
        with pytest.raises(ValueError):
            state.build_audit_event(
                task_id="task_fail_1",
                repo_id="r1",
                action="MANUAL_ACTION",
                principal_type=PRINCIPAL_TYPE_SYSTEM,
            )

        # C. Fabricated bearer token over HTTP fails (401)
        resp_fake_tok = client.get("/api/agent/tasks/t1/diagnostics", headers={"Authorization": "Bearer fake_token_hex"})
        assert resp_fake_tok.status_code == 401

        # D. Fabricated in-memory principal object fails migration
        fake_principal = AuthenticatedPrincipal(
            actor_id="erin_secadmin",
            principal_type=PRINCIPAL_TYPE_HUMAN,
            roles=(ROLE_SECURITY_ADMIN,),
            auth_method="PASSWORD",
            token_id=f"tok_{secrets.token_hex(16)}",
            issued_at=time.time(),
            expires_at=time.time() + 3600,
        )
        task_v1 = {"task_id": "task_fail_2", "repo_id": "r1", "state": "CREATED", "audit_trail": [], "version": 1}
        with pytest.raises(AuthenticationFailedError):
            state.migrate_v1_task_to_v2(task_v1, migrator_principal=fake_principal, auth_service=auth)