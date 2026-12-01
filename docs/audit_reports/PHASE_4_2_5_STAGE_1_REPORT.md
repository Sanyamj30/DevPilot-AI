# Phase 4.2.5 — Stage 1 Report: Authentication & Trust Boundary Foundation

**Project:** DevPilot AI  
**Phase / Stage:** Phase 4.2.5 — Stage 1 ONLY (Authentication & Trust Boundary Implementation)  
**Environment:** Windows 11 (`Windows-11-10.0.26300-SP0`), Python `3.12.6`, `pytest 9.1.0`, `Flask 3.1.1`  
**Status:** Stage 1 foundation implemented and verified at module, isolated-Flask, and multi-process levels. **NOT yet integrated into live `backend/app.py` endpoints or `agent_service.py`/`patch_engine.py` (scheduled for Stages 3 and 6). Authentication is NOT production-ready until full integration and remaining stages are complete.**

---

## 1. Executive Summary & Scope Compliance

Stage 1 implemented the standalone server-side authentication, session lifecycle, persistent token revocation, RBAC policy enforcement, human-approval binding, and reusable Flask decorator foundation specified in Section 1A.2 of `PHASE_4_2_5_SECURITY_REMEDIATION_PLAN.md`.

### Strict Scope Verification
- **Stage 1 Only:** Stages 2–9 have **not** been started.
- **Zero Modifications to Existing Files:** `patch_engine.py`, `safe_executor.py`, `qa_engine.py`, `task_state_manager.py`, `agent_service.py`, `repair_service.py`, `code_service.py`, `app.py`, `.github/workflows/ci.yml`, `frontend/`, all existing test suites, and all 12 historical benchmark files under `backend/evaluation/results/agent_evaluations/` remain completely untouched.
- **No Production Bypasses:** Zero default users, default roles, fallback identities, hardcoded/default signing secrets, or test-only authentication bypasses exist in `backend/services/auth_service.py`.
- **No Git / Deployment Operations:** No commits, pushes, publishes, or destructive operations were performed.

---

## 2. Files Created / Modified

| File Path | Action | Lines | Size (Bytes) | Purpose |
| :--- | :--- | ---: | ---: | :--- |
| `backend/services/auth_service.py` | Created | 1,788 | 80,110 | Server-side authentication, salted password hashing, HMAC-SHA256 expiring tokens, persistent cross-process revocation store, authoritative RBAC, human-approval binding, and reusable Flask decorators |
| `backend/tests/security/test_phase_4_2_5_stage_1_auth.py` | Created | 1,034 | 46,148 | Unit, adversarial, isolated Flask middleware, and real multi-process OS locking security tests covering `AC-AUTH-1` through `AC-AUTH-8` |
| `PHASE_4_2_5_STAGE_1_REPORT.md` | Created | — | — | Stage 1 verification, acceptance-criteria status, audit findings, limitations, and residual risk report |

**Existing Project Files Modified:** `0`

---

## 3. Architecture & Security Decisions (`backend/services/auth_service.py`)

### 3.1 Fail-Closed Secret & Configuration Validation
- **Signing Secret (`DEVPILOT_AUTH_SIGNING_SECRET`):** Validated by `validate_signing_secret()`. Requires a non-empty string with at least `32` UTF-8 bytes, at least `12` distinct byte values, and rejects known placeholder/weak substrings (e.g., `changeme`, `devpilot-super-secret`, `default-secret`, `test-secret-only`, `password123`). Never falls back to a hardcoded or default secret and never echoes the secret value in exceptions or `repr()`.
- **Fail-Closed Initialization:** `AuthService` retains any configuration failure (`AuthNotConfiguredError` or `AuthStateCorruptedError`) in `self._config_error`, sets `is_configured == False`, and raises sanitized HTTP `503` errors (`AUTH_NOT_CONFIGURED` / `AUTH_STATE_CORRUPTED`) on every protected call — including Flask requests before Bearer header parsing.
- **Zero New Runtime Dependencies:** Uses Python standard library primitives (`hashlib`, `hmac`, `secrets`, `json`, `threading`, `msvcrt`/`fcntl`) plus optional `flask` integration (`flask.g`, `flask.request`, `flask.jsonify`).

### 3.2 Salted Credential Hashing & Account Enumeration Protection
- `hash_password()` / `verify_password()` support:
  - `scrypt` (default): `N=16384, r=8, p=1, dklen=32` with a cryptographically random 16-byte salt (`secrets.token_bytes(16)`).
  - `pbkdf2_sha256`: `>= 600,000` iterations, 16-byte CSPRNG salt, 32-byte derived key.
- `is_valid_password_hash_format()` enforces minimum cost parameters and salt/key lengths during registry loading. Plaintext `"password"` keys in principal registry entries fail closed with `AuthStateCorruptedError`.
- `authenticate_credentials()` performs constant-time `hmac.compare_digest` verification, runs dummy `scrypt` work on unknown accounts to reduce timing disparity, and verifies the password **before** checking `reg.disabled` so unauthenticated callers with a wrong password receive `INVALID_CREDENTIALS` rather than leaking disabled account status.

### 3.3 Expiring HMAC-SHA256 Signed Session Tokens & Optional Hashed API Tokens
- **Signed Session Tokens (`SESSION_HMAC`):** 3-segment base64url compact tokens (`header.payload.signature`) signed with HMAC-SHA256 (`alg="HS256"`, `typ="DEVPILOT_AUTH"`, `ver="devpilot.session.v1"`).
- **Mandatory Claims Validated Strictly:** `schema`, `jti`, `sub`, `ptype`, `roles`, `iat`, `exp`.
  - Session TTL capped at `MAX_SESSION_TTL_SECONDS = 3600` (default `1800`).
  - Rejects `alg: none`, schema mismatches, tampered payloads, future `iat` beyond `5s` skew, and expired tokens (`now >= exp`).
  - Constant-time `hmac.compare_digest` signature comparison.
- **Optional Pre-Provisioned API Tokens (`CONFIGURED_TOKEN`):** Stored strictly as 64-hex `token_sha256` digests (rejects plaintext `"token"` / `"raw_token"` fields and duplicate `token_sha256` entries), verified via non-short-circuiting `hmac.compare_digest`, bound to an authoritative `actor_id`, mandatory positive `expires_at`, and checked against the persistent revocation store.

### 3.4 Persistent, Cross-Process Locked Token Revocation Store
- `TokenRevocationStore` persists `revoked_tokens.json` with schema version `1.0` and a SHA-256 `store_digest` covering the canonical serialized `revoked_tokens` map.
- Every read and write acquires both an in-process `threading.Lock` and an advisory OS file lock (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX) on `<store_path>.lock`.
- Writes use same-directory temp file + `flush()` + `os.fsync()` + `os.replace()`.
- **Fail-Closed Integrity:** If the backing file is deleted after initialization, unreadable, malformed JSON, wrong schema, or fails `hmac.compare_digest` on `store_digest`, `is_revoked()` and `revoke()` fail closed with `AuthStateCorruptedError` (HTTP `503`).
- Revocation authorization (`AuthService.revoke_token`): principals may revoke their own active token (logout); revoking another principal's token requires an authenticated `HUMAN` `security_admin`.

### 3.5 Authoritative Server-Side Principal Registry & Principal-Type Separation
- Loaded from `DEVPILOT_AUTH_USERS_FILE` / `DEVPILOT_AUTH_USERS_JSON` (or explicit `users_config` in isolated tests). Empty registries, duplicate `actor_id`s, unknown roles, and malformed entries fail closed with `AuthStateCorruptedError`.
- Every `authenticate_token()` and `authorize_operation()` re-resolves the caller against `self._principals`:
  - Disabled accounts fail immediately (`PRINCIPAL_DISABLED`).
  - Principal type mismatch fails closed (`TOKEN_INVALID`).
  - Token `roles` claims not present in the authoritative registry fail closed (`ROLE_CLAIM_MISMATCH`), preventing stale or forged role escalation.
- **Principal Types:** Explicitly distinguishes `HUMAN`, `SERVICE`, and `SYNTHETIC`.
- **Legacy Default Identity Blocklist (`SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES`):** Blocks `developer`, `security_lead`, `developer_reviewer`, `agent`, `system`, `sandbox_tester`, `developer_sandbox_run`, `auto`, `automated`, `bot`, `ai`, `devpilot`, `evaluator`, `autonomous_agent`, `synthetic_evaluator`, `anonymous`, `guest`, and `default` from registering as `HUMAN` or passing human approval checks.

### 3.6 Three-Way Separation: Authentication vs. RBAC Authorization vs. Human Approval
1. **Authentication (`authenticate_credentials`, `authenticate_token`):** Proves caller identity and session validity only; never implies authorization or approval.
2. **RBAC Authorization (`authorize_operation`):** Evaluates `OPERATION_POLICIES` across roles (`viewer`, `operator`, `approver`, `deployer`, `security_admin`) and `require_human`. Prevents callers from weakening a policy's `require_human=True` flag (`INVALID_ROLE_POLICY`).
3. **Human Approval Binding (`create_human_approval_record`, `validate_bound_approval_record`, `validate_patch_manifest_completeness`):**
   - Requires an authenticated `HUMAN` principal with `approver` or `security_admin` role.
   - Requires explicit `provided_review_fingerprint` matching `expected_patch_fingerprint` via `hmac.compare_digest` (bare token possession cannot approve a patch).
   - Validates complete canonical patch manifest (`manifest_schema_version`, `task_id`, `repo_id`, `canonical_repo_root`, `target_files`, `original_hashes`, `proposed_hashes`, `patch_version`, `patch_operation`, `manifest_fingerprint`) and rejects empty patches (`EMPTY_CONTENT_SHA256`).
   - Binds all mandatory approval fields (`approval_id`, `authenticated_actor`, `user`, `principal_type`, `actor_roles`, `auth_method`, `session_id`, `task_id`, `repo_id`, `canonical_repo_root`, `target_files`, `patch_fingerprint`/`multi_patch_fingerprint`, `manifest_fingerprint`, `timestamp`, `expires_at`, `revoked`, `superseded`, `invalidated`) and enforces strict expiry (`cur_now >= exp`).

### 3.7 Reusable Flask Middleware / Decorators
- `AuthService.require_auth(...)` / `create_auth_decorator(...)` / `get_current_authenticated_principal()`:
  - Calls `self._ensure_ready()` first so unconfigured or corrupted auth services always fail closed with sanitized HTTP `503`.
  - Extracts bearer tokens strictly from `Authorization: Bearer <token>` (never query strings, JSON body `user`/`roles`, or `X-User`/`X-Role` headers).
  - Attaches the verified `AuthenticatedPrincipal` to `flask.g.authenticated_principal`.
  - Returns sanitized JSON `401` / `403` / `503` payloads without exposing secrets, hashes, stack traces, or filesystem paths.

---

## 4. Verification Commands & Real Observed Results

### 4.1 Executed & Passed Checks

| Check | Exact Command | Category | Real Observed Result |
| :--- | :--- | :--- | :--- |
| Python syntax check (Stage 1 files) | `python -m py_compile backend/services/auth_service.py backend/tests/security/test_phase_4_2_5_stage_1_auth.py` | Static / Syntax | **PASSED** — exit code `0`, no errors |
| AST & import security audit | `python -c "import ast, pathlib, sys; sys.path.insert(0, 'backend'); import services.auth_service as m; ..."` | Static / AST | **PASSED** — `IMPORT_OK: AuthService`, `COMPARE_DIGEST_CALLS: 9`, `UNSAFE_CALLS: []`, `ENV_KEYS` limited strictly to the 6 documented `DEVPILOT_AUTH_*` variables |
| Stage 1 auth & trust boundary test suite | `python -m pytest backend/tests/security/test_phase_4_2_5_stage_1_auth.py -v` | Unit, Adversarial, Isolated Flask, Real Multi-Process | **PASSED** — `27 passed in 35.29s` (`0 failed`, `0 skipped`) |
| Existing backend regression suite | `python -m pytest tests/ -q` | Regression (Existing) | **PASSED** — `586 passed in 370.91s (0:06:10)` (`0 failed`, `0 skipped`) |
| Sample project test suite | `python -m pytest test_projects/sample_project/tests/ -v` | Regression (Sample Project) | **PASSED** — `6 passed in 1.18s` (`0 failed`, `0 skipped`) |
| Historical benchmark immutability check | `python -c "import glob, os; files = sorted(glob.glob('backend/evaluation/results/agent_evaluations/*.json')); print(len(files)); ..."` | Integrity Check | **PASSED** — all `12` historical JSON files present and untouched |

### 4.2 Test Scope Breakdown for `backend/tests/security/test_phase_4_2_5_stage_1_auth.py` (`27` Tests)

| Test Class | Classification | Tests | What Is Verified |
| :--- | :--- | ---: | :--- |
| `TestUnitConfigurationAndSecretHygiene` | **Unit** | 12 | Missing env fail-closed, 7 weak/short/placeholder signing secret cases, plaintext password & legacy default human identity rejection, corrupted registry & unknown role fail-closed, corrupted/deleted revocation store fail-closed, no secret/hash leakage in `repr()` |
| `TestUnitPasswordHashingAndLogin` | **Unit** | 2 | Salted `scrypt` & `pbkdf2_sha256` hashing/verification, valid login claims (`jti`, `sub`, `ptype`, `roles`, `iat`, `exp`), bad password & disabled account rejection |
| `TestAdversarialTokenSecurity` | **Adversarial** | 5 | Payload tampering & `alg: none` forgery, expired & excessive-TTL tokens, persistent revocation across restarts & revoke authorization, immediate role downgrade & account disablement via authoritative registry, static hashed API token verification & revocation |
| `TestAdversarialRBACAndPrincipalTypes` | **Adversarial** | 2 | Full role matrix privilege-escalation prevention across all 5 roles, `SERVICE` and `SYNTHETIC` principals blocked from all human approval/apply/rollback/revoke gates |
| `TestAdversarialHumanApprovalBinding` | **Adversarial** | 2 | Explicit review confirmation fingerprint requirement, 14 single-field binding tamper mutations, policy-weakening (`require_human=False`) rejection, disabled-account status-enumeration protection, plaintext/duplicate static token rejection |
| `TestIsolatedFlaskAuthMiddleware` | **Isolated / Mocked Flask Integration** *(NOT live `backend/app.py`)* | 3 | Unconfigured Flask route fails closed `503`, spoofed body/headers & query-string token rejected `401`, RBAC/human enforcement, immediate revocation `401`, and sanitized `503` on revocation-store corruption |
| `TestRealMultiProcessRevocationStore` | **Real Multi-Process Integration** | 1 | Two concurrent OS worker processes (`spawn` context on Windows) revoking 30 distinct tokens concurrently against one `TokenRevocationStore` preserve all 30 entries with valid SHA-256 `store_digest` |

### 4.3 Intermediate Issues Found & Fixed During Stage 1 Verification
1. **Unconfigured Flask Middleware Ordering Defect (Caught by Test, Fixed):** On the first run of `test_ac_auth_1_unconfigured_flask_route_fails_closed_503`, an unconfigured `AuthService` returned `401` instead of `503` when no `Authorization` header was sent because `authenticate_flask_request()` called `extract_bearer_token()` before `self._ensure_ready()`. Fixed by calling `self._ensure_ready()` first in `authenticate_flask_request()`.
2. **Source-Audit Hardening Fixes Applied Before Final Run:**
   - Prevented `authorize_operation(..., require_human=False)` from weakening an `OperationPolicy` that requires `HUMAN`.
   - Moved `verify_password()` before the `reg.disabled` check in `authenticate_credentials()` to prevent unauthenticated disabled-account enumeration.
   - Added duplicate `token_sha256` detection in `_validate_static_tokens()`.
   - Aligned approval expiry boundary to `cur_now >= exp`, validated `user == authenticated_actor`, and validated all entries in `actor_roles` against `VALID_ROLES`.
3. **Test Fixture Key Typo (Fixed):** A newly added edge-case test briefly referenced `auth_env["users_config"]` / `"frank_disabled"` instead of `auth_env["users"]` / `"disabled_user"`; corrected and re-verified (`27/27 passed`).

### 4.4 Failed, Skipped, and Unverified Checks

| Category | Item | Exact Status & Reason |
| :--- | :--- | :--- |
| **Failed** | None in final verification runs | `0` failed across all executed suites (`27 + 586 + 6 = 619` passed) |
| **Skipped** | None | `0` skipped across all executed suites |
| **Unverified (Not Installed Locally)** | `flake8`, `bandit`, `pip-audit`, `mypy`, `ruff` | Verified via `shutil.which`: all returned `None` on this local Windows machine. Must be executed in CI / a provisioned security toolchain environment. |
| **Unverified (Deferred by Stage 1 Scope)** | Live `backend/app.py` endpoint enforcement | Out of scope for Stage 1; scheduled for **Stage 6**. Isolated Flask middleware tests verify the decorator only, not live production routes. |
| **Unverified (Deferred by Stage 1 Scope)** | `AC-AUTH-9` legacy bypass path removal (`agent_service.py`, `patch_engine.py`, `/api/agent/apply-patch`) | Out of scope for Stage 1; scheduled for **Stages 3 & 6**. |

---

## 5. Acceptance Criteria Matrix (`AC-AUTH-1` through `AC-AUTH-9`)

| Criterion | Summary | Stage 1 Status | Evidence / Notes |
| :--- | :--- | :--- | :--- |
| **AC-AUTH-1** | Fail-closed when `DEVPILOT_AUTH_SIGNING_SECRET`, principal registry, or revocation store is missing, weak, or corrupted | **VERIFIED (Module & Isolated Flask)** | `TestUnitConfigurationAndSecretHygiene` (12 tests) + `test_ac_auth_1_unconfigured_flask_route_fails_closed_503` + revocation store corruption `503` check. Live `app.py` wiring pending Stage 6. |
| **AC-AUTH-2** | Reject spoofed request-body `user`/`roles` and spoofed `X-User`/`X-Role` headers without verified Bearer token; record only verified server principal | **VERIFIED (Module & Isolated Flask)** | `test_ac_auth_2_spoofed_body_and_headers_rejected_401` verifies 401 without token, 403 on privilege escalation, query-string token rejection, and authoritative `bob_operator` identity even when body sends `user="erin_secadmin"`. Live `app.py` wiring pending Stage 6. |
| **AC-AUTH-3** | Server-side RBAC blocks privilege escalation across `viewer`, `operator`, `approver`, `deployer`, and `security_admin` | **VERIFIED (Module & Isolated Flask)** | `test_ac_auth_3_role_matrix_blocks_privilege_escalation`, `test_authoritative_registry_role_downgrade_and_disablement_immediate`, `test_ac_auth_3_4_5_8_flask_rbac_human_enforcement_and_revocation`. Live `app.py` wiring pending Stage 6. |
| **AC-AUTH-4** | `SERVICE` and `SYNTHETIC` principals and legacy default identities (`developer`, `security_lead`, `agent`, etc.) can never satisfy human approval, real apply, or rollback gates | **VERIFIED (Module & Isolated Flask)** | `test_ac_auth_1_rejects_plaintext_passwords_and_default_human_identities`, `test_ac_auth_4_service_and_synthetic_principals_never_qualify_for_human_gates`, `test_security_edge_cases_policy_weakening_and_disabled_enum`, `test_ac_auth_3_4_5_8_flask_rbac_human_enforcement_and_revocation`. |
| **AC-AUTH-5** | Expiring signed tokens (`jti`, `sub`, `ptype`, `roles`, `iat`, `exp`) reject expired/excessive-TTL tokens and honor persistent revocation across restarts and processes | **VERIFIED (Module, Isolated Flask & Multi-Process)** | `test_ac_auth_5_expired_and_excessive_ttl_tokens_rejected`, `test_ac_auth_5_persistent_revocation_across_restarts_and_authz_on_revoke`, `test_concurrent_os_processes_revoking_tokens_preserve_all_entries`. |
| **AC-AUTH-6** | Authentication is separated from human approval; bare token possession cannot approve a patch without explicit matching `approved_fingerprint` review confirmation | **VERIFIED (Module)** | `test_ac_auth_6_and_7_approval_requires_review_confirmation_and_full_binding` verifies missing, malformed, and mismatched review fingerprints fail with `REVIEW_CONFIRMATION_REQUIRED` / `APPROVAL_FINGERPRINT_MISMATCH`. |
| **AC-AUTH-7** | Approval records bind principal, role, `task_id`, `repo_id`, `canonical_repo_root`, complete non-empty manifest, `target_files`, exact fingerprint, and expiry TTL; any mutation fails closed | **VERIFIED (Module)** | `test_ac_auth_6_and_7_approval_requires_review_confirmation_and_full_binding` verifies valid record creation and fail-closed rejection on expiry and 14 single-field mutations plus empty-patch manifest rejection. |
| **AC-AUTH-8** | Explicit authorization required for approval, repair approval, revocation, real application, and rollback; unauthorized callers blocked before handler execution | **VERIFIED (Module & Isolated Flask)** | `OPERATION_POLICIES` covers all 5 operations with `require_human=True`; `TestAdversarialRBACAndPrincipalTypes` and `TestIsolatedFlaskAuthMiddleware` verify handler call counts remain `0` on `401`/`403`/`503`. Live `app.py` wiring pending Stage 6. |
| **AC-AUTH-9** | Legacy bypass paths (`apply_approved_patch` without `task_id`, `/api/agent/apply-patch`, direct `PatchEngine` calls with `is_approved=True`) eliminated or blocked | **DEFERRED / UNVERIFIED IN STAGE 1** | Explicitly out of Stage 1 scope (modifying `agent_service.py`, `patch_engine.py`, and `app.py` is scheduled for **Stages 3 & 6**). |

---

## 6. Final Source Security Inspection Findings

Manual line-by-line inspection plus AST verification of `backend/services/auth_service.py` confirmed:

1. **Hardcoded Secrets / Default Credentials / Fallback Identities:** **None found.** No fallback secret string, no seeded admin/developer users, and `SYNTHETIC_AND_FORBIDDEN_HUMAN_IDENTITIES` actively blocks legacy default names.
2. **Identity Spoofing:** **Mitigated in `auth_service.py`.** Tokens are read solely from `Authorization: Bearer <token>`; `actor_label` is capped at 128 chars as untrusted audit display metadata and never enters authentication, RBAC, or approval-actor validation.
3. **Privilege Escalation:** **Mitigated in `auth_service.py`.** Token `roles` claims are checked as a subset of the authoritative server registry on every verification; `authorize_operation()` re-resolves the authoritative registry and rejects attempts to weaken `require_human=True`.
4. **Fail-Open Paths:** **None found.** Missing/low-entropy secret, missing/corrupt/plaintext registry, corrupt/tampered/deleted revocation store, unknown operations, unknown roles, expired tokens/approvals, and unconfigured Flask decorators all fail closed.
5. **Cryptographic & Timing Hygiene:** `9` `hmac.compare_digest` calls cover HMAC signatures, password hashes, static token SHA-256 checks (non-short-circuiting loop), revocation store integrity digest, manifest fingerprint, and approval fingerprints. No `eval`, `exec`, `pickle`, or `subprocess` calls exist.
6. **Secret Leakage Hygiene:** `AuthError.to_response_dict()` returns only sanitized static/structured messages; `AuthService.__repr__` and `RegisteredPrincipal.__repr__` omit signing secrets, password hashes, and token digests; tests assert secrets and file paths are absent from HTTP error responses and `repr()`.

---

## 7. Platform-Specific Limitations & Remaining Risks

1. **Not Yet Enforced on Live Production Endpoints (CRITICAL RESIDUAL RISK UNTIL STAGES 3 & 6):** Because Stage 1 intentionally did not modify `backend/app.py`, `agent_service.py`, `patch_engine.py`, or `repair_service.py`, the live DevPilot API endpoints and legacy application paths remain unauthenticated until Stages 3 and 6 integrate `AuthService` and remove bypass paths (`AC-AUTH-9`). **Do not consider DevPilot AI authentication production-ready after Stage 1 alone.**
2. **Advisory File Locking Semantics (Windows & Network Filesystems):** `TokenRevocationStore` uses `msvcrt.locking` on Windows and `fcntl.flock` on POSIX. Both are advisory locks protecting cooperating local DevPilot processes on local filesystems; they do not protect against non-cooperating external editors or unreliable lock semantics on NFS/SMB network mounts.
3. **Windows File Permission Semantics:** Passing mode `0o600` to `os.open()` sets restrictive permissions on POSIX systems, but Windows does not translate POSIX mode bits into strict NTFS ACLs. On Windows hosts, operators must configure NTFS directory ACLs so only the DevPilot service account can read/write the principal registry and revocation store.
4. **In-Memory Registry Mutations in Multi-Worker Deployments:** `disable_principal()` and `update_principal_roles()` update `self._principals` in the active process. In multi-worker production deployments, principal updates must be propagated via a shared external store or authoritative file reload + token revocation; token revocations already persist across processes via `TokenRevocationStore`.
5. **Local Trust Model Boundary:** Local HMAC-SHA256 signing and file-backed registries establish a strong server-side API trust boundary for self-hosted/local deployments, but do not replace enterprise OIDC/SAML/mTLS or protect against compromise of a privileged host OS administrator/root account.
6. **Static Security Tooling Pending CI:** `flake8`, `bandit`, and `pip-audit` are not installed in this local Windows environment and remain unverified locally until run in CI.

---

## 8. Readiness Gate

Stage 1 is complete and verified within its strict scope. **Awaiting explicit user approval before beginning Stage 2.**

