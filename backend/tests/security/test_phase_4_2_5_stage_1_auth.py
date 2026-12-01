"""
DevPilot AI — Phase 4.2.5 Stage 1: Authentication & RBAC Trust Boundary Tests
Scope: Isolated unit, adversarial, isolated Flask middleware, and multi-process
revocation-store integration tests for `backend/services/auth_service.py`.

HONEST SCOPE DISCLOSURE:
- These tests verify the Stage 1 `AuthService`, `TokenRevocationStore`, and reusable
  Flask `@require_auth` decorator in isolation (using an isolated Flask test app, NOT
  live `backend/app.py` routes, whose integration is scheduled for Stage 6).
- AC-AUTH-1 through AC-AUTH-8 are verified directly against `auth_service.py`.
- AC-AUTH-9 (securing legacy routes `/api/agent/apply-patch`, `agent.apply_approved_patch`,
  and direct `PatchEngine` calls) requires Stage 3 & Stage 6 integration and is NOT
  claimed complete in Stage 1.
"""

import base64
import hashlib
import json
import multiprocessing
import os
import secrets
import sys
import time

import pytest
from flask import Flask, jsonify

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from services.auth_service import (
    APPROVAL_SCHEMA_VERSION,
    AuthNotConfiguredError,
    AuthService,
    AuthStateCorruptedError,
    AuthenticatedPrincipal,
    AuthenticationFailedError,
    AuthorizationDeniedError,
    MAX_SESSION_TTL_SECONDS,
    PRINCIPAL_TYPE_HUMAN,
    PRINCIPAL_TYPE_SERVICE,
    PRINCIPAL_TYPE_SYNTHETIC,
    ROLE_APPROVER,
    ROLE_DEPLOYER,
    ROLE_OPERATOR,
    ROLE_SECURITY_ADMIN,
    ROLE_VIEWER,
    TOKEN_SCHEMA_VERSION,
    TokenRevocationStore,
    get_current_authenticated_principal,
    hash_password,
    validate_signing_secret,
    verify_password,
)


# -----------------------------------------------------------------------------
# Isolated Test Fixtures (Never Used in Production Code)
# -----------------------------------------------------------------------------

def _make_strong_secret() -> str:
    return secrets.token_urlsafe(48)


def _make_valid_manifest(
    task_id: str,
    repo_id: str,
    repo_root: str,
    target_files: list,
    contents: dict,
    orig_hashes: dict = None,
) -> tuple:
    canon_root = os.path.normcase(os.path.abspath(os.path.realpath(repo_root)))
    sorted_files = sorted(target_files)
    proposed = {
        f: hashlib.sha256(contents[f].replace("\r\n", "\n").encode("utf-8")).hexdigest()
        for f in sorted_files
    }
    originals = orig_hashes or {f: hashlib.sha256(b"original content\n").hexdigest() for f in sorted_files}
    body = {
        "manifest_schema_version": "2.0",
        "task_id": task_id,
        "repo_id": repo_id,
        "canonical_repo_root": canon_root,
        "target_files": sorted_files,
        "original_hashes": originals,
        "proposed_hashes": proposed,
        "patch_version": 1,
        "patch_operation": "MODIFY" if len(sorted_files) == 1 else "MULTI_MODIFY",
    }
    man_fp = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    manifest = dict(body)
    manifest["manifest_fingerprint"] = man_fp

    if len(sorted_files) == 1:
        fp_payload = {
            "schema": "devpilot.patch_fp.v2",
            "mode": "SINGLE",
            "task_id": task_id,
            "repo_id": repo_id,
            "target_file": sorted_files[0],
            "content_sha256": proposed[sorted_files[0]],
        }
    else:
        fp_payload = {
            "schema": "devpilot.patch_fp.v2",
            "mode": "MULTI",
            "task_id": task_id,
            "repo_id": repo_id,
            "files": proposed,
        }
    patch_fp = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return manifest, patch_fp


def _revoke_worker_process(store_path: str, token_ids: list, actor_id: str, err_queue) -> None:
    """Top-level worker function for Windows-compatible multiprocessing test."""
    try:
        store = TokenRevocationStore(store_path)
        for tid in token_ids:
            store.revoke(tid, revoked_by=actor_id, reason="Concurrent process test")
    except Exception as exc:
        err_queue.put(repr(exc))


@pytest.fixture
def auth_env(tmp_path):
    """Creates an isolated, fully configured AuthService with distinct role principals."""
    secret = _make_strong_secret()
    rev_path = str(tmp_path / "revoked_tokens.json")
    passwords = {
        "alice_viewer": "ViewerPass#2026!",
        "bob_operator": "OperatorPass#2026!",
        "carol_approver": "ApproverPass#2026!",
        "dave_deployer": "DeployerPass#2026!",
        "erin_secadmin": "SecAdminPass#2026!",
        "svc_ci_runner": "ServicePass#2026!",
        "synth_bot_01": "SyntheticPass#2026!",
        "disabled_user": "DisabledPass#2026!",
    }
    users = [
        {
            "actor_id": "alice_viewer",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_VIEWER],
            "password_hash": hash_password(passwords["alice_viewer"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "bob_operator",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_OPERATOR],
            "password_hash": hash_password(passwords["bob_operator"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "carol_approver",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_APPROVER],
            "password_hash": hash_password(passwords["carol_approver"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "dave_deployer",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_DEPLOYER],
            "password_hash": hash_password(passwords["dave_deployer"], algorithm="pbkdf2_sha256"),
            "disabled": False,
        },
        {
            "actor_id": "erin_secadmin",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_SECURITY_ADMIN],
            "password_hash": hash_password(passwords["erin_secadmin"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "svc_ci_runner",
            "principal_type": PRINCIPAL_TYPE_SERVICE,
            # Deliberately given approver/deployer/security_admin to prove SERVICE can NEVER pass human gates
            "roles": [ROLE_OPERATOR, ROLE_APPROVER, ROLE_DEPLOYER, ROLE_SECURITY_ADMIN],
            "password_hash": hash_password(passwords["svc_ci_runner"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "synth_bot_01",
            "principal_type": PRINCIPAL_TYPE_SYNTHETIC,
            "roles": [ROLE_APPROVER, ROLE_DEPLOYER],
            "password_hash": hash_password(passwords["synth_bot_01"], algorithm="scrypt"),
            "disabled": False,
        },
        {
            "actor_id": "disabled_user",
            "principal_type": PRINCIPAL_TYPE_HUMAN,
            "roles": [ROLE_APPROVER],
            "password_hash": hash_password(passwords["disabled_user"], algorithm="scrypt"),
            "disabled": True,
        },
    ]

    raw_static_token = f"dp_static_{secrets.token_urlsafe(32)}"
    static_tokens = [
        {
            "token_id": "st_carol_001",
            "token_sha256": hashlib.sha256(raw_static_token.encode("utf-8")).hexdigest(),
            "actor_id": "carol_approver",
            "expires_at": time.time() + 3600,
            "disabled": False,
        }
    ]

    svc = AuthService(
        signing_secret=secret,
        users_config=users,
        tokens_config=static_tokens,
        revocation_store_path=rev_path,
    )
    assert svc.is_configured is True
    return {
        "svc": svc,
        "secret": secret,
        "passwords": passwords,
        "users": users,
        "rev_path": rev_path,
        "raw_static_token": raw_static_token,
        "tmp_path": tmp_path,
    }


# =============================================================================
# 1. UNIT TESTS: Fail-Closed Configuration, Entropy & Secret Hygiene (AC-AUTH-1)
# =============================================================================

class TestUnitConfigurationAndSecretHygiene:
    """[UNIT] Verifies fail-closed behavior when secrets, registries, or stores are missing/corrupt."""

    def test_ac_auth_1_missing_env_fails_closed(self, monkeypatch):
        for var in (
            "DEVPILOT_AUTH_SIGNING_SECRET",
            "DEVPILOT_AUTH_USERS_FILE",
            "DEVPILOT_AUTH_USERS_JSON",
            "DEVPILOT_AUTH_TOKENS_FILE",
            "DEVPILOT_AUTH_TOKENS_JSON",
            "DEVPILOT_AUTH_REVOCATION_STORE",
        ):
            monkeypatch.delenv(var, raising=False)

        svc = AuthService.from_environment()
        assert svc.is_configured is False
        with pytest.raises(AuthNotConfiguredError) as exc_info:
            svc.authenticate_token("anything")
        assert exc_info.value.status_code == 503
        assert exc_info.value.code == "AUTH_NOT_CONFIGURED"

    @pytest.mark.parametrize(
        "bad_secret",
        [
            "",
            None,
            "short_secret_under_32_bytes",
            "a" * 64,  # low entropy: only 1 distinct byte
            "ab" * 32,  # low entropy: only 2 distinct bytes
            "changeme-please-do-not-use-this-in-prod-1234567890",
            "devpilot-super-secret-key-99999999999999999999",
        ],
    )
    def test_ac_auth_1_weak_or_missing_signing_secret_rejected(self, bad_secret):
        with pytest.raises(AuthNotConfiguredError) as exc_info:
            validate_signing_secret(bad_secret)
        # Error message must NEVER echo back the secret
        if isinstance(bad_secret, str) and len(bad_secret) >= 8:
            assert bad_secret not in str(exc_info.value)

    def test_ac_auth_1_rejects_plaintext_passwords_and_default_human_identities(self, tmp_path):
        secret = _make_strong_secret()
        rev = str(tmp_path / "rev.json")

        # Plaintext password field must fail closed
        svc_plain = AuthService(
            signing_secret=secret,
            users_config=[{
                "actor_id": "real_user_1",
                "principal_type": PRINCIPAL_TYPE_HUMAN,
                "roles": [ROLE_APPROVER],
                "password": "PlaintextPassword123!",
            }],
            revocation_store_path=rev,
        )
        assert svc_plain.is_configured is False
        with pytest.raises(AuthStateCorruptedError):
            svc_plain.authenticate_credentials("real_user_1", "PlaintextPassword123!")

        # Legacy default/synthetic names forbidden for HUMAN principals
        for forbidden_name in ("developer", "security_lead", "developer_reviewer", "agent", "system", "sandbox_tester"):
            svc_bad = AuthService(
                signing_secret=secret,
                users_config=[{
                    "actor_id": forbidden_name,
                    "principal_type": PRINCIPAL_TYPE_HUMAN,
                    "roles": [ROLE_APPROVER],
                    "password_hash": hash_password("StrongPass#2026!"),
                }],
                revocation_store_path=rev,
            )
            assert svc_bad.is_configured is False

    def test_ac_auth_1_corrupted_registry_and_unknown_roles_fail_closed(self, tmp_path):
        secret = _make_strong_secret()
        rev = str(tmp_path / "rev.json")
        bad_users_file = tmp_path / "users_corrupt.json"
        bad_users_file.write_text("{not valid json", encoding="utf-8")

        svc = AuthService(
            signing_secret=secret,
            users_file=str(bad_users_file),
            revocation_store_path=rev,
        )
        assert svc.is_configured is False
        with pytest.raises(AuthStateCorruptedError):
            svc.authenticate_token("x.y.z")

        # Unknown role rejected
        svc_role = AuthService(
            signing_secret=secret,
            users_config=[{
                "actor_id": "real_user_2",
                "principal_type": PRINCIPAL_TYPE_HUMAN,
                "roles": ["super_root_godmode"],
                "password_hash": hash_password("StrongPass#2026!"),
            }],
            revocation_store_path=rev,
        )
        assert svc_role.is_configured is False

    def test_ac_auth_1_corrupted_or_deleted_revocation_store_fails_closed(self, auth_env):
        svc = auth_env["svc"]
        rev_path = auth_env["rev_path"]
        _, token = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])

        # Tamper revocation store digest
        with open(rev_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["store_digest"] = "0" * 64
        with open(rev_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        with pytest.raises(AuthStateCorruptedError) as exc_info:
            svc.authenticate_token(token)
        assert exc_info.value.status_code == 503

        # Corrupt JSON
        with open(rev_path, "w", encoding="utf-8") as f:
            f.write("{corrupt")
        with pytest.raises(AuthStateCorruptedError):
            svc.authenticate_token(token)

        # Delete revocation store file completely after init
        os.remove(rev_path)
        with pytest.raises(AuthStateCorruptedError):
            svc.authenticate_token(token)

    def test_secrets_and_hashes_not_exposed_in_repr(self, auth_env):
        svc = auth_env["svc"]
        secret = auth_env["secret"]
        raw_static = auth_env["raw_static_token"]
        svc_repr = repr(svc)
        assert secret not in svc_repr
        assert raw_static not in svc_repr
        for reg in svc._principals.values():
            r_str = repr(reg)
            assert "scrypt$" not in r_str
            assert "pbkdf2_sha256$" not in r_str


# =============================================================================
# 2. UNIT TESTS: Salted Password Hashing & Credential Verification
# =============================================================================

class TestUnitPasswordHashingAndLogin:
    """[UNIT] Verifies salted scrypt and pbkdf2_hmac password hashing and credential login."""

    def test_scrypt_and_pbkdf2_salted_hashing(self):
        h1 = hash_password("MyStrongSecret#1", algorithm="scrypt")
        h2 = hash_password("MyStrongSecret#1", algorithm="scrypt")
        assert h1 != h2  # unique random salt each time
        assert verify_password("MyStrongSecret#1", h1) is True
        assert verify_password("WrongPassword#1", h1) is False

        p1 = hash_password("MyStrongSecret#2", algorithm="pbkdf2_sha256")
        assert p1.startswith("pbkdf2_sha256$600000$")
        assert verify_password("MyStrongSecret#2", p1) is True
        assert verify_password("WrongPassword#2", p1) is False

        # Reject weak PBKDF2 iterations
        weak_hash = p1.replace("pbkdf2_sha256$600000$", "pbkdf2_sha256$1000$")
        assert verify_password("MyStrongSecret#2", weak_hash) is False

        # Reject short passwords
        with pytest.raises(ValueError):
            hash_password("short")

    def test_credential_login_issues_expected_claims_and_rejects_bad_creds(self, auth_env):
        svc = auth_env["svc"]
        principal, token = svc.authenticate_credentials("dave_deployer", auth_env["passwords"]["dave_deployer"])
        assert principal.actor_id == "dave_deployer"
        assert principal.principal_type == PRINCIPAL_TYPE_HUMAN
        assert principal.roles == (ROLE_DEPLOYER,)

        # Inspect token payload claims
        parts = token.split(".")
        assert len(parts) == 3
        pad = "=" * ((-len(parts[1])) % 4)
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode("utf-8"))
        assert claims["schema"] == TOKEN_SCHEMA_VERSION
        assert claims["sub"] == "dave_deployer"
        assert claims["ptype"] == PRINCIPAL_TYPE_HUMAN
        assert claims["roles"] == [ROLE_DEPLOYER]
        assert claims["jti"].startswith("tok_")
        assert claims["exp"] > claims["iat"]

        # Wrong password, unknown user, disabled user all fail closed
        with pytest.raises(AuthenticationFailedError):
            svc.authenticate_credentials("dave_deployer", "NotThePassword!")
        with pytest.raises(AuthenticationFailedError):
            svc.authenticate_credentials("nonexistent_actor", "AnyPass#2026!")
        with pytest.raises(AuthenticationFailedError) as exc_dis:
            svc.authenticate_credentials("disabled_user", auth_env["passwords"]["disabled_user"])
        assert exc_dis.value.code == "PRINCIPAL_DISABLED"


# =============================================================================
# 3. ADVERSARIAL TESTS: Token Tampering, Expiry, Revocation & Forged Claims
# =============================================================================

class TestAdversarialTokenSecurity:
    """[ADVERSARIAL] Verifies AC-AUTH-2, AC-AUTH-5 against forged, tampered, expired, and revoked tokens."""

    def test_token_payload_tampering_and_alg_none_rejected(self, auth_env):
        svc = auth_env["svc"]
        _, token = svc.authenticate_credentials("bob_operator", auth_env["passwords"]["bob_operator"])
        h_b64, p_b64, sig_b64 = token.split(".")

        # Attempt 1: escalate roles in payload without valid signature
        pad = "=" * ((-len(p_b64)) % 4)
        payload = json.loads(base64.urlsafe_b64decode(p_b64 + pad).decode("utf-8"))
        payload["roles"] = [ROLE_SECURITY_ADMIN]
        forged_p = base64.urlsafe_b64encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        with pytest.raises(AuthenticationFailedError) as exc1:
            svc.authenticate_token(f"{h_b64}.{forged_p}.{sig_b64}")
        assert exc1.value.code == "TOKEN_INVALID"

        # Attempt 2: alg=none downgrade
        none_h = base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "DEVPILOT_AUTH", "ver": TOKEN_SCHEMA_VERSION}).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        with pytest.raises(AuthenticationFailedError):
            svc.authenticate_token(f"{none_h}.{p_b64}.")

        # Attempt 3: signed with wrong secret
        other_svc = AuthService(
            signing_secret=_make_strong_secret(),
            users_config=auth_env["users"],
            revocation_store_path=str(auth_env["tmp_path"] / "other_rev.json"),
        )
        _, foreign_token = other_svc.authenticate_credentials("erin_secadmin", auth_env["passwords"]["erin_secadmin"])
        with pytest.raises(AuthenticationFailedError) as exc3:
            svc.authenticate_token(foreign_token)
        assert exc3.value.code == "TOKEN_INVALID"

    def test_ac_auth_5_expired_and_excessive_ttl_tokens_rejected(self, auth_env):
        svc = auth_env["svc"]
        base_time = 1_700_000_000.0
        _, token = svc.authenticate_credentials(
            "carol_approver",
            auth_env["passwords"]["carol_approver"],
            ttl_seconds=60,
            now=base_time,
        )
        # Valid before expiry
        p = svc.authenticate_token(token, now=base_time + 59.0)
        assert p.actor_id == "carol_approver"

        # Rejected at and after expiry
        with pytest.raises(AuthenticationFailedError) as exc_exp:
            svc.authenticate_token(token, now=base_time + 60.0)
        assert exc_exp.value.code == "TOKEN_EXPIRED"

        # Excessive TTL rejected at issuance
        with pytest.raises(AuthenticationFailedError):
            svc.authenticate_credentials(
                "carol_approver",
                auth_env["passwords"]["carol_approver"],
                ttl_seconds=MAX_SESSION_TTL_SECONDS + 1,
            )

    def test_ac_auth_5_persistent_revocation_across_restarts_and_authz_on_revoke(self, auth_env):
        svc = auth_env["svc"]
        bob_p, bob_tok = svc.authenticate_credentials("bob_operator", auth_env["passwords"]["bob_operator"])
        carol_p, carol_tok = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])
        admin_p, _ = svc.authenticate_credentials("erin_secadmin", auth_env["passwords"]["erin_secadmin"])

        # Non-admin CANNOT revoke someone else's token
        with pytest.raises(AuthorizationDeniedError):
            svc.revoke_token(bob_p, carol_p.token_id, reason="Unauthorized revoke attempt")

        # Carol's token is still valid
        assert svc.authenticate_token(carol_tok).actor_id == "carol_approver"

        # Bob CAN revoke his own token (logout)
        svc.revoke_token(bob_p, bob_p.token_id, reason="Self logout")
        with pytest.raises(AuthenticationFailedError) as exc_self:
            svc.authenticate_token(bob_tok)
        assert exc_self.value.code == "TOKEN_REVOKED"

        # Admin CAN revoke Carol's token
        svc.revoke_token(admin_p, carol_p.token_id, reason="Incident response revocation")

        # Reload a brand-new AuthService instance against the same persistent revocation store
        reloaded = AuthService(
            signing_secret=auth_env["secret"],
            users_config=auth_env["users"],
            revocation_store_path=auth_env["rev_path"],
        )
        with pytest.raises(AuthenticationFailedError) as exc_reload:
            reloaded.authenticate_token(carol_tok)
        assert exc_reload.value.code == "TOKEN_REVOKED"

    def test_authoritative_registry_role_downgrade_and_disablement_immediate(self, auth_env):
        svc = auth_env["svc"]
        carol_p, carol_tok = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])
        admin_p, _ = svc.authenticate_credentials("erin_secadmin", auth_env["passwords"]["erin_secadmin"])

        # Downgrade Carol in authoritative registry from approver -> viewer
        svc.update_principal_roles(admin_p, "carol_approver", [ROLE_VIEWER])
        # Old token claiming approver role is immediately rejected due to registry mismatch
        with pytest.raises(AuthorizationDeniedError) as exc_mm:
            svc.authenticate_token(carol_tok)
        assert exc_mm.value.code == "ROLE_CLAIM_MISMATCH"

        # Even direct authorize_operation with stale AuthenticatedPrincipal fails immediately
        with pytest.raises(AuthorizationDeniedError) as exc_authz:
            svc.authorize_operation(carol_p, "approve_patch")
        assert exc_authz.value.code == "INSUFFICIENT_ROLE"

        # Disable account takes immediate effect
        dave_p, dave_tok = svc.authenticate_credentials("dave_deployer", auth_env["passwords"]["dave_deployer"])
        svc.disable_principal(admin_p, "dave_deployer")
        with pytest.raises(AuthenticationFailedError) as exc_dis:
            svc.authenticate_token(dave_tok)
        assert exc_dis.value.code == "PRINCIPAL_DISABLED"
        with pytest.raises(AuthenticationFailedError):
            svc.authorize_operation(dave_p, "apply_real_codebase")

    def test_static_hashed_api_token_verification_and_revocation(self, auth_env):
        svc = auth_env["svc"]
        raw = auth_env["raw_static_token"]
        p = svc.authenticate_token(raw)
        assert p.actor_id == "carol_approver"
        assert p.auth_method == "CONFIGURED_TOKEN"
        assert p.token_id == "st_carol_001"

        # Revoke static token
        svc.revoke_token(p, "st_carol_001", reason="Rotate token")
        with pytest.raises(AuthenticationFailedError) as exc_rev:
            svc.authenticate_token(raw)
        assert exc_rev.value.code == "TOKEN_REVOKED"


# =============================================================================
# 4. ADVERSARIAL TESTS: RBAC Matrix & HUMAN vs SERVICE/SYNTHETIC (AC-AUTH-3, 4, 8)
# =============================================================================

class TestAdversarialRBACAndPrincipalTypes:
    """[ADVERSARIAL] Verifies strict RBAC separation and HUMAN vs SERVICE/SYNTHETIC distinction."""

    def test_ac_auth_3_role_matrix_blocks_privilege_escalation(self, auth_env):
        svc = auth_env["svc"]
        alice_p, _ = svc.authenticate_credentials("alice_viewer", auth_env["passwords"]["alice_viewer"])
        bob_p, _ = svc.authenticate_credentials("bob_operator", auth_env["passwords"]["bob_operator"])
        carol_p, _ = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])
        dave_p, _ = svc.authenticate_credentials("dave_deployer", auth_env["passwords"]["dave_deployer"])
        erin_p, _ = svc.authenticate_credentials("erin_secadmin", auth_env["passwords"]["erin_secadmin"])

        # Viewer: read_task only
        svc.authorize_operation(alice_p, "read_task")
        for denied_op in ("create_plan_task", "approve_patch", "approve_repair", "revoke_approval", "apply_real_codebase", "rollback_real_codebase"):
            with pytest.raises(AuthorizationDeniedError):
                svc.authorize_operation(alice_p, denied_op)

        # Operator: plan/synthesize/sandbox only — NEVER approve, revoke, apply, rollback
        for ok_op in ("read_task", "create_plan_task", "synthesize_patch", "execute_sandbox"):
            svc.authorize_operation(bob_p, ok_op)
        for denied_op in ("approve_patch", "approve_repair", "revoke_approval", "apply_real_codebase", "rollback_real_codebase", "save_codebase_file"):
            with pytest.raises(AuthorizationDeniedError):
                svc.authorize_operation(bob_p, denied_op)

        # Approver: approve/repair-approve/revoke — NEVER apply or rollback real codebase
        for ok_op in ("approve_patch", "approve_repair", "revoke_approval"):
            svc.authorize_operation(carol_p, ok_op)
        for denied_op in ("apply_real_codebase", "rollback_real_codebase", "save_codebase_file", "revoke_token"):
            with pytest.raises(AuthorizationDeniedError):
                svc.authorize_operation(carol_p, denied_op)

        # Deployer: apply/rollback/save — NEVER approve or repair-approve
        for ok_op in ("apply_real_codebase", "rollback_real_codebase", "save_codebase_file"):
            svc.authorize_operation(dave_p, ok_op)
        for denied_op in ("approve_patch", "approve_repair", "revoke_approval", "revoke_token"):
            with pytest.raises(AuthorizationDeniedError):
                svc.authorize_operation(dave_p, denied_op)

        # Security Admin (HUMAN): authorized across sensitive governance operations
        for ok_op in ("approve_patch", "approve_repair", "revoke_approval", "apply_real_codebase", "rollback_real_codebase", "revoke_token"):
            svc.authorize_operation(erin_p, ok_op)

    def test_ac_auth_4_service_and_synthetic_principals_never_qualify_for_human_gates(self, auth_env):
        svc = auth_env["svc"]
        svc_p, _ = svc.authenticate_credentials("svc_ci_runner", auth_env["passwords"]["svc_ci_runner"])
        synth_p, _ = svc.authenticate_credentials("synth_bot_01", auth_env["passwords"]["synth_bot_01"])

        assert svc_p.is_human is False
        assert synth_p.is_human is False

        # Service principal MAY run non-human operator sandbox work
        svc.authorize_operation(svc_p, "execute_sandbox")

        # Service & synthetic principals MUST FAIL on EVERY human gate even though they hold roles!
        human_gated_ops = (
            "approve_patch",
            "approve_repair",
            "revoke_approval",
            "apply_real_codebase",
            "rollback_real_codebase",
            "save_codebase_file",
            "revoke_token",
        )
        for p in (svc_p, synth_p):
            for op in human_gated_ops:
                with pytest.raises(AuthorizationDeniedError) as exc_info:
                    svc.authorize_operation(p, op)
                assert exc_info.value.code == "HUMAN_PRINCIPAL_REQUIRED"


# =============================================================================
# 5. ADVERSARIAL TESTS: Human Approval Binding vs Bare Token (AC-AUTH-6, 7)
# =============================================================================

class TestAdversarialHumanApprovalBinding:
    """[ADVERSARIAL] Verifies authentication != human approval and tests complete binding."""

    def test_ac_auth_6_and_7_approval_requires_review_confirmation_and_full_binding(self, auth_env, tmp_path):
        svc = auth_env["svc"]
        carol_p, _ = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])
        svc_p, _ = svc.authenticate_credentials("svc_ci_runner", auth_env["passwords"]["svc_ci_runner"])

        repo_root = str(tmp_path / "repo_a")
        os.makedirs(repo_root, exist_ok=True)
        manifest, patch_fp = _make_valid_manifest(
            task_id="task_bind_1",
            repo_id="repo_a",
            repo_root=repo_root,
            target_files=["services/user.py"],
            contents={"services/user.py": "def ok():\n    return True\n"},
        )

        # Bare token possession WITHOUT explicit review fingerprint MUST FAIL
        with pytest.raises(AuthorizationDeniedError) as exc_no_fp:
            svc.create_human_approval_record(
                carol_p,
                task_id="task_bind_1",
                repo_id="repo_a",
                canonical_repo_root=repo_root,
                target_files=["services/user.py"],
                patch_manifest=manifest,
                expected_patch_fingerprint=patch_fp,
                provided_review_fingerprint=None,
            )
        assert exc_no_fp.value.code == "REVIEW_CONFIRMATION_REQUIRED"

        # Mismatched review fingerprint MUST FAIL
        with pytest.raises(AuthorizationDeniedError) as exc_wrong_fp:
            svc.create_human_approval_record(
                carol_p,
                task_id="task_bind_1",
                repo_id="repo_a",
                canonical_repo_root=repo_root,
                target_files=["services/user.py"],
                patch_manifest=manifest,
                expected_patch_fingerprint=patch_fp,
                provided_review_fingerprint="f" * 64,
            )
        assert exc_wrong_fp.value.code == "APPROVAL_FINGERPRINT_MISMATCH"

        # SERVICE principal MUST FAIL even with exact review fingerprint
        with pytest.raises(AuthorizationDeniedError) as exc_svc:
            svc.create_human_approval_record(
                svc_p,
                task_id="task_bind_1",
                repo_id="repo_a",
                canonical_repo_root=repo_root,
                target_files=["services/user.py"],
                patch_manifest=manifest,
                expected_patch_fingerprint=patch_fp,
                provided_review_fingerprint=patch_fp,
            )
        assert exc_svc.value.code == "HUMAN_PRINCIPAL_REQUIRED"

        # Empty patch in manifest MUST FAIL
        empty_manifest, empty_fp = _make_valid_manifest(
            task_id="task_empty_1",
            repo_id="repo_a",
            repo_root=repo_root,
            target_files=["services/user.py"],
            contents={"services/user.py": ""},
        )
        with pytest.raises(AuthorizationDeniedError) as exc_empty:
            svc.create_human_approval_record(
                carol_p,
                task_id="task_empty_1",
                repo_id="repo_a",
                canonical_repo_root=repo_root,
                target_files=["services/user.py"],
                patch_manifest=empty_manifest,
                expected_patch_fingerprint=empty_fp,
                provided_review_fingerprint=empty_fp,
            )
        assert exc_empty.value.code == "INCOMPLETE_PATCH_MANIFEST"

        # Valid HUMAN approver + exact review fingerprint succeeds and binds all fields
        base_ts = time.time()
        appr = svc.create_human_approval_record(
            carol_p,
            task_id="task_bind_1",
            repo_id="repo_a",
            canonical_repo_root=repo_root,
            target_files=["services/user.py"],
            patch_manifest=manifest,
            expected_patch_fingerprint=patch_fp,
            provided_review_fingerprint=patch_fp,
            approval_ttl_seconds=300,
            now=base_ts,
        )
        assert appr["approval_schema_version"] == APPROVAL_SCHEMA_VERSION
        assert appr["authenticated_actor"] == "carol_approver"
        assert appr["principal_type"] == PRINCIPAL_TYPE_HUMAN
        assert appr["actor_roles"] == [ROLE_APPROVER]
        assert appr["task_id"] == "task_bind_1"
        assert appr["repo_id"] == "repo_a"
        assert appr["patch_fingerprint"] == patch_fp
        assert appr["manifest_fingerprint"] == manifest["manifest_fingerprint"]
        assert appr["expires_at"] == base_ts + 300.0
        assert appr["revoked"] is False

        ok, _ = AuthService.validate_bound_approval_record(
            appr,
            expected_task_id="task_bind_1",
            expected_repo_id="repo_a",
            expected_canonical_repo_root=repo_root,
            expected_target_files=["services/user.py"],
            expected_patch_fingerprint=patch_fp,
            patch_manifest=manifest,
            now=base_ts + 10.0,
        )
        assert ok is True

        # Expired approval fails closed
        ok_exp, msg_exp = AuthService.validate_bound_approval_record(
            appr,
            expected_task_id="task_bind_1",
            expected_repo_id="repo_a",
            expected_canonical_repo_root=repo_root,
            expected_target_files=["services/user.py"],
            expected_patch_fingerprint=patch_fp,
            patch_manifest=manifest,
            now=base_ts + 301.0,
        )
        assert ok_exp is False
        assert "expired" in msg_exp.lower()

        # Mutating ANY single bound field fails closed
        other_root = str(tmp_path / "repo_other")
        os.makedirs(other_root, exist_ok=True)
        mutations = [
            ("task_id", "task_other"),
            ("repo_id", "repo_other"),
            ("canonical_repo_root", other_root),
            ("target_files", ["services/other.py"]),
            ("patch_fingerprint", "a" * 64),
            ("manifest_fingerprint", "b" * 64),
            ("principal_type", PRINCIPAL_TYPE_SERVICE),
            ("authenticated_actor", "developer"),
            ("user", "someone_else"),
            ("actor_roles", [ROLE_OPERATOR]),
            ("actor_roles", [ROLE_APPROVER, "forged_unknown_role"]),
            ("revoked", True),
            ("superseded", True),
            ("status", "REJECTED"),
        ]
        for field_name, bad_val in mutations:
            mutated = dict(appr)
            mutated[field_name] = bad_val
            ok_mut, _ = AuthService.validate_bound_approval_record(
                mutated,
                expected_task_id="task_bind_1",
                expected_repo_id="repo_a",
                expected_canonical_repo_root=repo_root,
                expected_target_files=["services/user.py"],
                expected_patch_fingerprint=patch_fp,
                patch_manifest=manifest,
                now=base_ts + 10.0,
            )
            assert ok_mut is False, f"Expected mutation of '{field_name}' to fail validation"

    def test_security_edge_cases_policy_weakening_and_disabled_enum(self, auth_env, tmp_path):
        svc = auth_env["svc"]
        # 1. Attempting to weaken require_human=True on approve_patch MUST fail closed
        svc_p, _ = svc.authenticate_credentials("svc_ci_runner", auth_env["passwords"]["svc_ci_runner"])
        with pytest.raises(AuthorizationDeniedError) as exc_weak:
            svc.authorize_operation(svc_p, "approve_patch", require_human=False)
        assert exc_weak.value.code == "INVALID_ROLE_POLICY"

        # 2. Disabled account with WRONG password returns INVALID_CREDENTIALS (prevents status enumeration),
        #    while valid password on disabled account returns PRINCIPAL_DISABLED.
        with pytest.raises(AuthenticationFailedError) as exc_wrong_dis:
            svc.authenticate_credentials("disabled_user", "NotEvenClosePassword!")
        assert exc_wrong_dis.value.code == "INVALID_CREDENTIALS"
        with pytest.raises(AuthenticationFailedError) as exc_ok_dis:
            svc.authenticate_credentials("disabled_user", auth_env["passwords"]["disabled_user"])
        assert exc_ok_dis.value.code == "PRINCIPAL_DISABLED"

        # 3. Plaintext 'token' or duplicate 'token_sha256' in tokens_config fails closed
        dup_sha = hashlib.sha256(b"duplicate_token_value").hexdigest()
        bad_plain = AuthService(
            signing_secret=auth_env["secret"],
            users_config=auth_env["users"],
            tokens_config=[{
                "token_id": "tok_plain_1",
                "token": "plaintext_forbidden",
                "actor_id": "bob_operator",
                "expires_at": time.time() + 300,
            }],
            revocation_store_path=str(tmp_path / "rev_plain.json"),
        )
        assert not bad_plain.is_configured
        bad_dup = AuthService(
            signing_secret=auth_env["secret"],
            users_config=auth_env["users"],
            tokens_config=[
                {"token_id": "tok_dup_1", "token_sha256": dup_sha, "actor_id": "bob_operator", "expires_at": time.time() + 300},
                {"token_id": "tok_dup_2", "token_sha256": dup_sha, "actor_id": "carol_approver", "expires_at": time.time() + 300},
            ],
            revocation_store_path=str(tmp_path / "rev_dup.json"),
        )
        assert not bad_dup.is_configured
        with pytest.raises(AuthStateCorruptedError):
            bad_dup.authenticate_token("duplicate_token_value")


# =============================================================================
# 6. ISOLATED FLASK MIDDLEWARE TESTS (Reusable Decorator Verification)
# =============================================================================

class TestIsolatedFlaskAuthMiddleware:
    """
    [MOCKED / ISOLATED INTEGRATION] Tests reusable Flask `@require_auth` decorator
    on an isolated Flask app (live `backend/app.py` integration is Stage 6).
    """

    def _build_test_app(self, svc: AuthService) -> Flask:
        test_app = Flask(__name__)
        test_app.config["TESTING"] = True
        executed = {"approve": 0, "apply": 0, "sandbox": 0, "rollback": 0}
        test_app.config["EXECUTED"] = executed

        @test_app.route("/isolated/sandbox", methods=["POST"])
        @svc.require_auth("execute_sandbox")
        def run_sandbox():
            executed["sandbox"] += 1
            p = get_current_authenticated_principal()
            return jsonify({"success": True, "actor": p.actor_id, "roles": list(p.roles), "label": p.actor_label})

        @test_app.route("/isolated/approve", methods=["POST"])
        @svc.require_auth("approve_patch")
        def approve():
            executed["approve"] += 1
            p = get_current_authenticated_principal()
            return jsonify({"success": True, "actor": p.actor_id, "ptype": p.principal_type})

        @test_app.route("/isolated/apply-real", methods=["POST"])
        @svc.require_auth("apply_real_codebase")
        def apply_real():
            executed["apply"] += 1
            p = get_current_authenticated_principal()
            return jsonify({"success": True, "actor": p.actor_id})

        @test_app.route("/isolated/rollback", methods=["POST"])
        @svc.require_auth("rollback_real_codebase")
        def rollback():
            executed["rollback"] += 1
            p = get_current_authenticated_principal()
            return jsonify({"success": True, "actor": p.actor_id})

        return test_app

    def test_ac_auth_1_unconfigured_flask_route_fails_closed_503(self):
        unconfigured = AuthService()
        app = self._build_test_app(unconfigured)
        client = app.test_client()
        resp = client.post("/isolated/approve", json={"user": "admin"})
        assert resp.status_code == 503
        assert resp.get_json()["error_code"] == "AUTH_NOT_CONFIGURED"
        assert app.config["EXECUTED"]["approve"] == 0

    def test_ac_auth_2_spoofed_body_and_headers_rejected_401(self, auth_env):
        svc = auth_env["svc"]
        app = self._build_test_app(svc)
        client = app.test_client()

        # Spoofed body user/roles + spoofed X-User/X-Role headers without Bearer token -> 401
        resp = client.post(
            "/isolated/approve",
            json={"user": "carol_approver", "roles": ["approver", "security_admin"], "principal_type": "HUMAN"},
            headers={"X-User": "carol_approver", "X-Role": "security_admin"},
        )
        assert resp.status_code == 401
        assert app.config["EXECUTED"]["approve"] == 0

        # Valid operator token with spoofed body user="erin_secadmin" -> 403 on approve,
        # and strictly records bob_operator (never spoofed user) on sandbox!
        _, bob_tok = svc.authenticate_credentials("bob_operator", auth_env["passwords"]["bob_operator"])
        resp_appr = client.post(
            "/isolated/approve",
            json={"user": "erin_secadmin", "roles": ["security_admin"]},
            headers={"Authorization": f"Bearer {bob_tok}"},
        )
        assert resp_appr.status_code == 403
        assert app.config["EXECUTED"]["approve"] == 0

        resp_sb = client.post(
            "/isolated/sandbox",
            json={"user": "erin_secadmin", "actor_label": "Bob CLI"},
            headers={"Authorization": f"Bearer {bob_tok}"},
        )
        assert resp_sb.status_code == 200
        body = resp_sb.get_json()
        assert body["actor"] == "bob_operator"
        assert body["roles"] == [ROLE_OPERATOR]
        assert body["label"] == "Bob CLI"

        # Token in query string instead of Authorization header MUST FAIL (401)
        resp_qs = client.post(f"/isolated/sandbox?token={bob_tok}", json={})
        assert resp_qs.status_code == 401

    def test_ac_auth_3_4_5_8_flask_rbac_human_enforcement_and_revocation(self, auth_env):
        svc = auth_env["svc"]
        app = self._build_test_app(svc)
        client = app.test_client()

        carol_p, carol_tok = svc.authenticate_credentials("carol_approver", auth_env["passwords"]["carol_approver"])
        _, dave_tok = svc.authenticate_credentials("dave_deployer", auth_env["passwords"]["dave_deployer"])
        _, svc_tok = svc.authenticate_credentials("svc_ci_runner", auth_env["passwords"]["svc_ci_runner"])

        # SERVICE principal blocked on approve, apply-real, and rollback (403)
        for endpoint in ("/isolated/approve", "/isolated/apply-real", "/isolated/rollback"):
            r = client.post(endpoint, headers={"Authorization": f"Bearer {svc_tok}"})
            assert r.status_code == 403
            assert r.get_json()["error_code"] == "HUMAN_PRINCIPAL_REQUIRED"

        # Carol (approver) succeeds on approve, blocked on apply-real & rollback
        r_ok = client.post("/isolated/approve", headers={"Authorization": f"Bearer {carol_tok}"})
        assert r_ok.status_code == 200
        assert r_ok.get_json()["actor"] == "carol_approver"

        r_deny = client.post("/isolated/apply-real", headers={"Authorization": f"Bearer {carol_tok}"})
        assert r_deny.status_code == 403

        # Dave (deployer) succeeds on apply-real & rollback, blocked on approve
        assert client.post("/isolated/apply-real", headers={"Authorization": f"Bearer {dave_tok}"}).status_code == 200
        assert client.post("/isolated/rollback", headers={"Authorization": f"Bearer {dave_tok}"}).status_code == 200
        assert client.post("/isolated/approve", headers={"Authorization": f"Bearer {dave_tok}"}).status_code == 403

        # Revoke Carol's token -> immediate 401 on next request
        svc.revoke_token(carol_p, carol_p.token_id, reason="Logout")
        r_rev = client.post("/isolated/approve", headers={"Authorization": f"Bearer {carol_tok}"})
        assert r_rev.status_code == 401
        assert r_rev.get_json()["error_code"] == "TOKEN_REVOKED"

        # Corrupt revocation store -> sanitized 503 with zero secret/path disclosure
        with open(auth_env["rev_path"], "w", encoding="utf-8") as f:
            f.write("CORRUPTED")
        r_corrupt = client.post("/isolated/apply-real", headers={"Authorization": f"Bearer {dave_tok}"})
        assert r_corrupt.status_code == 503
        payload = r_corrupt.get_json()
        assert payload["error_code"] == "AUTH_STATE_CORRUPTED"
        assert auth_env["secret"] not in json.dumps(payload)
        assert auth_env["rev_path"] not in json.dumps(payload)


# =============================================================================
# 7. REAL MULTI-PROCESS INTEGRATION TEST: Persistent Revocation Store Locking
# =============================================================================

class TestRealMultiProcessRevocationStore:
    """[REAL INTEGRATION] Verifies cross-process OS locking and atomic writes on TokenRevocationStore."""

    def test_concurrent_os_processes_revoking_tokens_preserve_all_entries(self, tmp_path):
        store_path = str(tmp_path / "mp_revoked_tokens.json")
        # Initialize clean store first
        store = TokenRevocationStore(store_path)

        ctx = multiprocessing.get_context("spawn")
        err_queue = ctx.Queue()
        tokens_p1 = [f"tok_proc1_{i:03d}" for i in range(15)]
        tokens_p2 = [f"tok_proc2_{i:03d}" for i in range(15)]

        p1 = ctx.Process(target=_revoke_worker_process, args=(store_path, tokens_p1, "erin_secadmin", err_queue))
        p2 = ctx.Process(target=_revoke_worker_process, args=(store_path, tokens_p2, "carol_approver", err_queue))
        p1.start()
        p2.start()
        p1.join(timeout=30)
        p2.join(timeout=30)

        assert p1.exitcode == 0
        assert p2.exitcode == 0
        assert err_queue.empty(), f"Worker error: {err_queue.get()}"

        # Verify store digest intact and ALL 30 tokens persisted with zero lost writes
        for tid in tokens_p1 + tokens_p2:
            assert store.is_revoked(tid) is True
        assert store.is_revoked("tok_never_revoked_999") is False
