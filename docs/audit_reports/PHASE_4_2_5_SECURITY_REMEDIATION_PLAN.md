# PHASE 4.2.5 — SECURITY REMEDIATION & TRUST BOUNDARY HARDENING PLAN

**Project:** DevPilot AI  
**Project Directory:** `C:\Users\sanya\.gemini\antigravity-ide\scratch\DevPilot-AI`  
**Phase:** Phase 4.2.5 — Step 0 Read-Only Reconnaissance & Revised Remediation Plan (Rev. 2)  
**Status:** Plan Revision Only — Awaiting User Review & Explicit Authorization (ZERO source, test, config, CI, or benchmark modifications made)  
**Baseline Verdict:** Phase 4.2.4.3 Independent Audit Verdict = **NOT APPROVED**

> **Honesty & Capability Status Notice:** Neither OCI container isolation, server-side authentication/RBAC, nor transaction-bound `application_id` rollback is implemented or operational today. Every design described in this document is a **planned remediation specification** to be implemented and independently verified only after explicit user approval.

---

## 1. Discovered Backend, Frontend, Test & CI Architecture

### 1.1 Backend Services (`backend/`)
- **HTTP API Entrypoint:** `backend/app.py` (2,006 lines) — Flask + Flask-CORS monolith exposing ~45 routes covering RAG chat, codebase upload/inspection/saving, Sourcegraph integration, code intelligence, multi-model evaluation, adaptive adversarial evaluation, guardrail testing, and the autonomous software engineering agent (`/api/agent/*`).
- **Autonomous Agent Orchestrator:** `backend/services/agent_service.py` (3,004 lines) — `AutonomousAgentService` coordinating task lifecycle (`create_and_plan_task`, `synthesize_patch_for_task`, `approve_task`, `revoke_approval`, `execute_sandbox_and_test`, `apply_to_real_codebase`, `approve_repair`, `execute_repair_sandbox_and_test`, multi-file equivalents, `rollback_task`, `rollback_multi_file_task`, `is_task_completed_verified`, and legacy `apply_approved_patch` / `execute_task`).
- **Patch & Filesystem Engine:** `backend/services/patch_engine.py` (1,554 lines) — `PatchEngine` handling canonical JSON patch manifests/fingerprints, path/symlink/Windows-junction validation, atomic temp-file writes (`safe_write_bytes`), repository snapshots (`RepositorySnapshot`), single- and multi-file patch application, rollback, and `PatchApplicationRecord` validation.
- **Controlled Subprocess Runner:** `backend/services/safe_executor.py` (765 lines) — `SafeExecutor` managing temporary workspace clones, structured test-runner allowlisting (`python -m pytest`, `pytest`, `python -m unittest`, `node --test`), `pytest.ini`/`pyproject.toml`/`setup.cfg` `addopts` pre-scanning, sanitized environment variables, and `Popen` timeout cleanup. Currently executes directly as an unsandboxed host subprocess (`HOST_SUBPROCESS_UNSANDBOXED`).
- **QA & Verification Engine:** `backend/services/qa_engine.py` (1,041 lines) — `QAEngine` performing project-type detection, test discovery, structured runner invocation, regex-based stdout/stderr parsing, and in-memory `_authentic_evidence` tracking.
- **Task Persistence & Audit Chain:** `backend/services/task_state_manager.py` (862 lines) — `TaskStateManager` managing JSON task files under `backend/evaluation/results/agent_tasks/`, state transition table (`VALID_TRANSITIONS`), in-process `threading.Lock` + optimistic versioning, and local SHA-256 audit hash chaining.
- **Repair Engine:** `backend/services/repair_service.py` (641 lines) — `RepairService` parsing tracebacks, locating AST symbols, generating LLM or deterministic fallback repair proposals, and performing AST/test-weakening pre-validation.
- **Code Ingestion & Repository I/O:** `backend/services/code_service.py` (176 lines) — `CodeService` handling directory/ZIP ingestion, AST dependency extraction, RAG chunking/indexing into `backend/rag/vector_store.py`, and direct file read/save.
- **Supporting Modules:** `task_planner.py`, `code_intelligence_service.py`, `llm_service.py`, `guardrail_service.py`, `output_validator.py`, `sourcegraph_service.py`, `backend/rag/*`, `backend/evaluation/*`, `backend/guardrail_testing/*`.

### 1.2 Frontend (`frontend/`)
- React 18 + Vite 5 SPA (`frontend/package.json`). `frontend/src/components/AgentStudio.jsx` (1,572 lines) interacts with `/api/agent/tasks/*`. Per Phase 4.2.5 scope, **no frontend redesign or feature additions** will be made; only existing production build verification (`npm --prefix frontend run build`) will be maintained.

### 1.3 Existing Test Suite & Directory Layout
- **Root `tests/`:** 40 pytest modules covering RAG, code intelligence, retrieval metrics, adaptive evaluation, guardrail testing, autonomous agent workflows, and Phase 4.2.3–4.2.4.3 security/verification tests (586 tests in Phase 4.2.4.3 baseline).
- **`backend/tests/`:** Does **not** currently exist. Phase 4.2.5 Step 8 will create `backend/tests/security/test_phase_4_2_5_trust_boundary.py`.
- **`test_projects/sample_project/tests/` & `secondary_project/tests/`:** Target repository test fixtures used by agent workflows and CI.
- **Historical Benchmark Artifacts:** 12 JSON files under `backend/evaluation/results/agent_evaluations/` (plus `final_4model/` and `adaptive/final_experiment/`) — **STRICTLY READ-ONLY, MUST NOT BE MODIFIED OR DELETED**.

### 1.4 Existing CI Workflow (`.github/workflows/ci.yml`) & Dependencies
- **CI Jobs:** `backend-tests` (Python 3.11/3.12 running `tests/` and `sample_project/tests/`), `frontend-build` (Node 22 `npm ci` + `vite build`), `code-quality-and-security` (`flake8`, `pip-audit -r backend/requirements.txt`, `npm --prefix frontend audit --audit-level=critical`), and `pipeline-gate`.
- **Gaps in CI:** Does not run `backend/tests/security/`, does not run static security analysis (`bandit`), has no secret scanning gate, has no OS isolation capability verification job, has no test/evidence integrity gate, and `npm audit` ignores `high` vulnerabilities (`--audit-level=critical`).
- **Backend Dependencies (`backend/requirements.txt`):** `flask>=3.0.0`, `flask-cors>=4.0.0`, `requests>=2.31.0`, `numpy>=1.26.0`, `scikit-learn>=1.4.0`, `pytest>=8.0.0`.
- **Installed Local Python Packages Relevant to Hardening:** `Python 3.12.6`, `Flask 3.1.1`, `Werkzeug 3.1.3`, `flask-cors 6.0.5`, `pytest 9.1.0`, `defusedxml 0.7.1`, `cryptography 49.0.0`, `PyJWT 2.13.0`, `psutil 5.9.8`, `pywin32 306`, `requests 2.31.0`, `urllib3 2.2.1`, `Jinja2 3.1.3`.
- **Not Installed Locally:** `flake8`, `bandit`, `pip-audit`, `docker`, `podman`, `wsl` (WSL exits with code 50 — not installed).

---

## 1A. Core Trust-Boundary Architectural Specifications (Clarifications 1–3)

This section specifies the exact architecture, capability status boundaries, acceptance criteria, and verification test scenarios for the three foundational trust boundaries before implementation begins.

### Clarification 1: Container Isolation Architecture (OCI Untrusted Execution vs. Trusted Local Execution)

#### 1A.1.1 Capability Status Distinction
| Capability | Implemented Today (Baseline) | Planned for Phase 4.2.5 | Platform-Dependent Limitation |
|---|---|---|---|
| OCI Container Runner (`docker` / `podman`) | **No** (`is_os_isolation_available()` hardcoded `False`) | **Yes** — full `OCIContainerBackend` in `safe_executor.py` | Requires an installed, reachable Docker or Podman daemon and pre-provisioned runner image. **Not available on this local Windows 11 host** (`docker=None`, `podman=None`, `wsl` exit code `50`); verifiable live on Linux CI (`ubuntu-latest`) or Docker-enabled hosts. |
| Untrusted Repo Fail-Closed Gate | **Partial** (only when caller passes `require_isolation=True`; default is `False`) | **Yes** — untrusted repos default to `require_isolation=True` and return `ISOLATION_UNAVAILABLE` whenever OCI controls cannot be enforced | On hosts without Docker/Podman (including this local Windows host), untrusted repository test execution is **refused** (`ISOLATION_UNAVAILABLE`), never silently run on host. |
| Trusted Local Process Containment | **Partial** (`shell=False`, sanitized env, `taskkill /F /T` / `killpg`; no Job Objects, no `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, non-absolute `node` fallback) | **Yes** — explicit `TRUSTED_LOCAL` opt-in with Win32 Job Objects (`KILL_ON_JOB_CLOSE` + memory/process limits) on Windows, `rlimit` + `SIGKILL` pgroup on POSIX, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, verified absolute executables | Win32 Job Objects enforce process-tree teardown and memory/process caps **only**; they do **NOT** isolate host filesystem reads or outbound network access. Always reported as `HOST_SUBPROCESS_UNSANDBOXED` (never "sandboxed"). |

#### 1A.1.2 Genuine OCI Isolation Configuration (Planned for Untrusted Repositories)
When executing tests for any untrusted repository (or whenever `require_isolation=True`), `SafeExecutor` will invoke a verified OCI runtime (`docker` or `podman`) resolved to an absolute executable path (`os.path.realpath(shutil.which(...))`). Before launch, the backend performs a mandatory capability & readiness check:
1. Verify runtime binary exists as a real executable file (not relative PATH lookup).
2. Verify daemon health (`<runtime> info --format '{{.ServerVersion}}'` exits `0` within 5s).
3. Verify the configured test runner image (`DEVPILOT_OCI_IMAGE`, e.g. `devpilot-test-runner@sha256:...` or pinned tag) already exists locally (`<runtime> image inspect <image>` exits `0`; **never** pulls arbitrary images over the network during test execution).
4. Verify all mandatory security flags are constructed and non-overridable.

**Mandatory Non-Overridable OCI Launch Configuration:**
```text
<abs_docker_or_podman_path> run
  --rm
  --name <unique_ephemeral_container_name>
  --user 65534:65534
  --network=none
  --read-only
  --cap-drop=ALL
  --security-opt=no-new-privileges:true
  --cpus=<DEVPILOT_OCI_CPUS, default 1.0>
  --memory=<DEVPILOT_OCI_MEMORY, default 512m>
  --memory-swap=<same as --memory, disables swap escape>
  --pids-limit=<DEVPILOT_OCI_PIDS_LIMIT, default 64>
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m
  --tmpfs /var/tmp:rw,noexec,nosuid,nodev,size=32m
  --workdir /workspace
  --mount type=bind,src=<isolated_temp_workspace>,dst=/workspace,readonly
  --mount type=bind,src=<runner_private_output_dir>,dst=/qa_out,rw
  --env PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
  --env PYTHONDONTWRITEBYTECODE=1
  --env HOME=/tmp
  --env TMPDIR=/tmp
  --env NO_COLOR=1
  --env PYTHONPATH=/workspace
  <pinned_runner_image>
  <validated_structured_runner_argv>
```

**Explicitly Prohibited OCI Controls (Fail-Closed Policy Assertion Before Launch):**
- **NEVER** pass `--privileged`.
- **NEVER** pass `--cap-add`.
- **NEVER** pass `--network=host`, `--network=bridge`, or `--add-host` (network is disabled by default via `--network=none`).
- **NEVER** mount a Docker/Podman control socket (`/var/run/docker.sock`, `//./pipe/docker_engine`, `podman.sock`).
- **NEVER** mount host root (`/` or `C:\`), user profile (`$HOME` / `C:\Users\*`), `.ssh`, `.aws`, `.git`, `.env*`, or backend storage/secret directories.
- **NEVER** forward host environment variables (`os.environ`) into the container.
- **Temporary workspace hygiene before mounting:** `create_isolated_workspace()` clones only allowed repository files, excluding `.git`, `.env*`, `*.key`, `*.pem`, `id_rsa*`, `*.secret`, `.bak`, `.snap`, and refusing all symlinks/Windows NTFS junctions.
- **Execution-time limit & verifiable teardown:** Wall-clock timeout is enforced by the host runner; on timeout (or any error), the runner executes `<runtime> rm -f <container_name>` and verifies via `<runtime> inspect <container_name>` that the container is completely gone (recording `cleanup_succeeded=False` and `CHILD_PROCESS_CLEANUP_FAILED` if teardown cannot be verified).
- **Explicit `ISOLATION_UNAVAILABLE` failure:** If the OCI runtime is missing, daemon is unreachable, pinned runner image is missing, or the runtime rejects/cannot enforce any mandatory control (e.g., `--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--pids-limit`, non-root `--user`), `SafeExecutor` and `QAEngine` **fail closed immediately** without executing any host subprocess, returning:
  - `status = "ISOLATION_UNAVAILABLE"`
  - `isolation_level = "ISOLATION_UNAVAILABLE"`
  - `exit_code = -1`
  - `authentic_execution = False`
  - `blocked_reason = "<exact missing/unenforceable isolation control>"`

#### 1A.1.3 Separate Handling for Trusted Local Execution
- Repositories carry an explicit `trust_level`: default `"UNTRUSTED"`. Only explicitly pre-registered local repositories opted in with `trust_level="TRUSTED_LOCAL"` and explicit caller/config opt-in (`allow_unsandboxed_trusted_local=True` / `require_isolation=False`) may run as host subprocesses.
- Trusted local execution is **NEVER** labeled or described as "sandboxed" or "isolated". Its reported fields are strictly:
  - `isolation_level = "HOST_SUBPROCESS_UNSANDBOXED"`
  - `execution_trust_mode = "TRUSTED_LOCAL_HOST_SUBPROCESS"`
  - `process_control = "WIN32_JOB_OBJECT"` (Windows) or `"POSIX_PGROUP_RLIMIT"` (POSIX)
- Even for trusted local execution, `SafeExecutor` enforces: `shell=False`, verified absolute executable paths (`os.path.realpath(sys.executable)` and verified absolute `node` path — fail closed if unresolvable), `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, minimal sanitized env (stripping all host secrets), structured runner allowlist, and Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_ACTIVE_PROCESS | JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION`) / POSIX `rlimit` + process-group `SIGKILL` with verified teardown.

#### 1A.1.4 Acceptance Criteria & Test Scenarios (Isolation)
- **AC-ISO-1:** Generated OCI command arguments always include `--user 65534:65534`, `--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--cpus`, `--memory`, `--memory-swap`, `--pids-limit`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, read-only `/workspace` mount, and separate `/qa_out` mount.
- **AC-ISO-2:** Any OCI command config containing `--privileged`, `--cap-add`, `--network=host`, Docker socket mounts, or host-root/home mounts is rejected pre-launch by a built-in OCI policy validator.
- **AC-ISO-3:** Untrusted repository execution on a host without a healthy OCI runtime/image (including this Windows host) fails closed with `ISOLATION_UNAVAILABLE`, `exit_code=-1`, `authentic_execution=False`, and zero subprocesses spawned.
- **AC-ISO-4:** Runtime capability probe failure (e.g., mocked runtime failing `--network=none` or `--read-only` or daemon down) returns `ISOLATION_UNAVAILABLE` with zero host fallback.
- **AC-ISO-5:** Trusted-local execution reports `isolation_level="HOST_SUBPROCESS_UNSANDBOXED"`, never `"SANDBOXED"` or `"CONTAINER_ISOLATED"`, sets `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, strips host env secrets, and verifies absolute executable paths.
- **AC-ISO-6:** On Windows (trusted-local) and POSIX, a test spawning a detached child process attempting to survive timeout is terminated by the Win32 Job Object / process group, verified dead via PID inspection after timeout cleanup.
- **AC-ISO-7:** On Docker-enabled hosts / GitHub Actions `ubuntu-latest` CI, live container execution proves untrusted test code cannot read a host secret file outside `/workspace` and cannot open an outbound network socket (`--network=none`). On hosts without Docker, this live container test is explicitly marked skipped with `"Docker/OCI runtime unavailable"` and never counted as passed.

---

### Clarification 2: Authentication and Approval Design (Server-Side Auth, RBAC & Human-Approval Binding)

#### 1A.2.1 Capability Status Distinction
| Capability | Implemented Today (Baseline) | Planned for Phase 4.2.5 | Platform-Dependent Limitation |
|---|---|---|---|
| Server-side Authentication (`AuthService`) | **No** — zero auth on Flask routes; `agent_service.py` / `app.py` default to `"developer"` / `"security_lead"` | **Yes** — `backend/services/auth_service.py` with salted credential verification, HMAC-SHA256 signed expiring sessions/tokens, server-side revocation store, fail-closed config | Local secret/user configuration relies on host environment/file ACLs; does not replace enterprise OIDC/SAML/mTLS or protect against a root host compromise reading backend memory/env. |
| Server-side RBAC Enforcement | **No** — client JSON `"user"` string trusted; UI-only button gating | **Yes** — `@require_auth(required_role=...)` on Flask routes + principal/role enforcement inside `AutonomousAgentService` | None (pure Python stdlib, cross-platform). |
| Human vs. Token Distinction & Complete Approval Binding | **Partial** — synthetic blocklist exists, but lacks `principal_type`, session/token proof, expiry TTL, `canonical_repo_root`, manifest completeness check, and explicit review confirmation | **Yes** — explicit `HUMAN` principal verification + role check + explicit review fingerprint confirmation + full 16-field binding + approval expiry & revocation | Expiration relies on host system clock (`time.time()`). |

#### 1A.2.2 Server-Side Authentication, Session Lifecycle & Secret Configuration (Planned)
1. **No Trust in Caller-Provided Identity/Roles or Default Identities:**
   - Remove ALL default identity values (`"developer"`, `"security_lead"`, `"developer_reviewer"`) from `agent_service.py` and `app.py`.
   - Never read identity or roles from request JSON body (`user`, `role`, `roles`) or unverified custom headers (`X-User`, `X-Role`) for authentication or authorization. Caller-supplied display text may only be stored separately as an untrusted descriptive `actor_label`.
2. **Fail-Closed Secret & User Store Configuration:**
   - Server signing key configured via `DEVPILOT_AUTH_SIGNING_SECRET` (minimum 32 bytes / 256 bits of entropy; **never** hardcoded, **never** auto-generated silently as a static fallback).
   - Authoritative principal registry configured via `DEVPILOT_AUTH_USERS_FILE` (restricted JSON file) or `DEVPILOT_AUTH_USERS_JSON`:
     - Each entry defines: `actor_id` (unique immutable ID), `principal_type` (`"HUMAN"` or `"SERVICE"`), `roles` (subset of allowed roles), `password_hash` (salted `scrypt` or `pbkdf2_hmac("sha256", ..., iterations>=600000)`), `disabled` (bool).
   - Optional pre-provisioned API tokens (`DEVPILOT_AUTH_TOKENS_JSON`) store **SHA-256 hashes of tokens** (never plaintext in memory/logs), each with mandatory `token_id`, `actor_id`, `principal_type`, `roles`, and `expires_at` — still strictly fail-closed when unset.
   - **Fail-closed startup/request behavior:** If auth configuration is missing, malformed, or signing secret is weak (<32 bytes), every protected endpoint fails closed with HTTP `503` / `401` (`AUTH_NOT_CONFIGURED` / `AUTHENTICATION_REQUIRED`).
3. **Credential Login, Token Expiry & Server-Side Revocation:**
   - `POST /api/auth/login` verifies `(actor_id, password)` against salted `scrypt`/`pbkdf2_hmac` hash using `hmac.compare_digest` (constant-time) and issues an HMAC-SHA256 signed session token (`schema: "devpilot.session.v1"`) containing:
     `jti` (unique session/token ID), `sub` (`actor_id`), `ptype` (`principal_type`), `roles`, `iat`, `exp` (bounded TTL: default 1,800s, hard cap 3,600s).
   - `POST /api/auth/logout` (caller revoking own token) and `POST /api/auth/revoke` (`security_admin` revoking any `jti` or disabling an `actor_id`) persist the revoked `jti` to a durable server-side revocation store (`<auth_state_dir>/revoked_tokens.json`, locked & atomically replaced via `os.replace`).
   - On every protected request, `AuthService.authenticate_request()` verifies:
     1. Auth configuration is valid (fail closed otherwise).
     2. Bearer token (`Authorization: Bearer <token>`) is present and well-formed.
     3. HMAC-SHA256 signature matches via `hmac.compare_digest`.
     4. `iat <= now < exp` (strict expiration, zero grace bypass).
     5. `jti` is NOT in the persistent server-side revocation store.
     6. `sub` (`actor_id`) exists in the authoritative registry, is NOT `disabled`, and effective roles are intersected with/sourced from the authoritative registry (so role downgrades or user disablement take effect immediately!).
4. **Why a Token or Identity String Alone Is NEVER Proof of Human Approval:**
   - Possession of a valid token proves **authentication** (who is calling), NOT **human approval** of a specific code change.
   - Approval requires ALL of the following server-verified checks:
     1. **Authenticated `HUMAN` Principal:** `principal.principal_type == "HUMAN"` (any `"SERVICE"` or `"SYNTHETIC"` token/principal is unconditionally rejected from approving patches, approving repairs, granting regression exemptions, or satisfying completion verification).
     2. **Authoritative Role Check (RBAC):** Server enforces least-privilege roles per operation:
        | Sensitive Operation | Required Server-Side Role(s) | Requires `principal_type == "HUMAN"`? |
        |---|---|---|
        | Read task / verification status | `viewer`, `operator`, `approver`, `deployer`, `security_admin` | No |
        | Create/plan task, synthesize patch, run sandbox | `operator`, `approver`, `deployer`, `security_admin` | No |
        | Approve patch (`approve_task`, `approve_multi_file_task`) | `approver` or `security_admin` | **Yes (mandatory)** |
        | Approve repair (`approve_repair`) | `approver` or `security_admin` | **Yes (mandatory)** |
        | Revoke approval (`revoke_approval`) | `approver` or `security_admin` | **Yes (mandatory)** |
        | Apply to real codebase (`apply_to_real_codebase`, `apply_multi_file_patch_to_real`) | `deployer` or `security_admin` | **Yes (mandatory)** |
        | Rollback real codebase (`rollback_task`, `rollback_multi_file_task`) | `deployer` or `security_admin` | **Yes (mandatory)** |
        | Upload / save codebase file / heavy eval runs | `operator` or `security_admin` (save-file: `deployer`/`security_admin`) | Yes for mutating repo writes |
     3. **Explicit Review-Confirmation Binding:** Approval requests MUST explicitly supply the exact `approved_fingerprint` (64-hex SHA-256 of the reviewed patch) matching the server's recomputed patch fingerprint (and `manifest_fingerprint` when present). Empty patches and missing fingerprints are unconditionally rejected.
5. **Complete Approval Record Binding (Mandatory Fields):**
   Every approval record persisted by `approve_task`, `approve_multi_file_task`, and `approve_repair` binds:
   - `approval_id`, `status="APPROVED"`, `timestamp`, `timestamp_iso`, `expires_at` (approval TTL, default 3,600s, configurable)
   - `authenticated_actor` (`principal.actor_id`), `principal_type` (`"HUMAN"`), `actor_roles` (sorted list), `auth_method` (`"SESSION_HMAC"` / `"CONFIGURED_TOKEN"`), `session_id` (`principal.token_id`), `actor_label` (optional display string, never authoritative)
   - `task_id`, `repo_id`, `canonical_repo_root`
   - Complete `patch_manifest` reference (`manifest_fingerprint`, exact sorted `target_files`, `original_hashes`, `proposed_hashes`, `patch_version`, `patch_operation`)
   - Exact `patch_fingerprint` (and `multi_patch_fingerprint` for multi-file)
   - `revoked=False`, `superseded=False`, `is_synthetic=False`, `approval_source="HUMAN"`
   - `validate_approval()` validates ALL fields above and fails closed on: missing/unauthenticated principal, non-`HUMAN` principal, expired approval (`now > expires_at`), revoked or superseded approval, missing/incomplete manifest, mismatched `canonical_repo_root`/`repo_id`/`task_id`/`target_files`/`patch_fingerprint`/`manifest_fingerprint`.

#### 1A.2.3 Acceptance Criteria & Test Scenarios (Auth & Approval)
- **AC-AUTH-1:** With auth unconfigured (or weak signing secret <32 bytes), every protected endpoint fails closed (`503`/`401`) with zero state/disk changes.
- **AC-AUTH-2:** Unauthenticated caller (or caller sending `{"user": "admin", "roles": ["approver", "deployer"]}` without a valid credential) receives HTTP `401` on approval, repair approval, revocation, real apply, and rollback.
- **AC-AUTH-3:** Authenticated `viewer` or `operator` attempting approval, repair approval, revocation, real apply, or rollback receives HTTP `403` with zero state/disk changes.
- **AC-AUTH-4:** Authenticated `SERVICE` principal (even if given an `approver` role tag) is rejected on human approval and completion verification because `principal_type != "HUMAN"`.
- **AC-AUTH-5:** Expired session token (`exp < now`) and server-revoked token (`jti` revoked via logout/revoke) are immediately rejected with HTTP `401`.
- **AC-AUTH-6:** Approval without matching explicit `approved_fingerprint`, or against an empty patch, or against a `PENDING`/`REJECTED`/unknown repair proposal fails closed.
- **AC-AUTH-7:** Approval record contains `authenticated_actor`, `principal_type`, `actor_roles`, `task_id`, `repo_id`, `canonical_repo_root`, `manifest_fingerprint`, `target_files`, `patch_fingerprint`, and `expires_at`; mutating any one of these or letting `expires_at` elapse fails `validate_approval()` and blocks sandbox/real apply/completion verification.
- **AC-AUTH-8:** Revocation and rollback require verified `approver`/`deployer`/`security_admin` authorization and record `authenticated_actor` in the audit trail (never `"developer"` or `"security_lead"`).
- **AC-AUTH-9:** Legacy bypass paths (`apply_approved_patch` without `task_id`, `/api/agent/apply-patch` without auth/approved `SANDBOX_VALIDATED` task, direct `PatchEngine` without validated fingerprint/manifest) fail closed with zero disk modification.

---

### Clarification 3: Transactional Rollback Guarantees

#### 1A.3.1 Capability Status Distinction
| Capability | Implemented Today (Baseline) | Planned for Phase 4.2.5 | Platform-Dependent Limitation |
|---|---|---|---|
| Pre-Write Unique `application_id` | **No** — generated *after* writes at `patch_engine.py:936,1127` | **Yes** — generated before snapshot creation; bound across snapshots, manifests, `PatchApplicationRecord`, and post-apply QA/regression evidence | None. |
| Transaction-Bound Snapshots (`transaction_manifest.json`) | **No** — `rollback_patch()` picks newest mtime matching `task_id` prefix or `.bak` (`L1211–1233`) | **Yes** — `<snapshot_dir>/<application_id>/transaction_manifest.json` sealed with digest; rollback uses ONLY exact transaction's verified snapshots | Local storage durability depends on `snapshot_dir` surviving intact. |
| Pre-Replacement `touched_files` Tracking | **No** — `applied_files.append()` runs *after* `safe_write_file()` (`L1105`); single-file `except` (`L962`) omits rollback | **Yes** — every file tracked in `touched_files` immediately BEFORE attempting replacement (`safe_write_bytes`/`os.replace`), covering failures during or after replacement and during post-write verification | Non-transactional filesystems (NTFS/ext4) cannot provide kernel-level multi-file atomic commit across sudden power loss; recovery after hard crash uses the persisted transaction manifest. |
| Post-Apply QA Failure Auto-Rollback | **No** — `apply_to_real_codebase()` (`L1250`) and `apply_multi_file_patch_to_real()` (`L2749`) return `(True, msg)` without rollback | **Yes** — automatic transaction-bound rollback verified against original binary SHA-256; incomplete/unverifiable rollback treated as critical failure (`PARTIALLY_APPLIED` / `FAILED`, `success=False`) | Sub-millisecond TOCTOU window between Python check and `os.replace()` remains on standard filesystems without kernel compare-and-swap rename. |

#### 1A.3.2 Transaction-Bound Application & Recovery Specification (Planned)
1. **Unique Pre-Write Transaction Identity (`application_id`):**
   - At the start of `apply_patch_to_repository()` and `apply_multi_file_patch()`, **before any snapshot or disk write**, validate `task_id`, `repo_id`, all expected 64-hex SHA-256 hashes, `approved_fingerprint`, and `approved_manifest`, then generate a unique `application_id = f"apprec_{task_id}_{int(time.time()*1000)}_{uuid.uuid4().hex[:12]}"`.
2. **End-to-End Binding Across Artifacts:**
   - **Transaction Directory & Manifest:** Create `<snapshot_dir>/<application_id>/` (validating `application_id` contains zero path separators/`..`) and capture byte-exact binary snapshots for EVERY target file before writing any target file. Persist `<snapshot_dir>/<application_id>/transaction_manifest.json` atomically (`flush` + `fsync` + `os.replace`) containing:
     - `schema_version: "3.0"`, `application_id`, `task_id`, `repo_id`, `canonical_repo_root`
     - `approval_id`, `approved_by`, `patch_fingerprint`, `manifest_fingerprint`, `baseline_snapshot_hash`
     - `target_files` (sorted list), `files` map (`rel_path -> {snapshot_filename, original_binary_sha256, expected_after_content_sha256}`)
     - `transaction_status` (`PREPARED -> WRITING -> APPLIED -> VERIFIED` or `ROLLING_BACK -> ROLLED_BACK` / `ROLLBACK_FAILED`)
     - `manifest_digest` (canonical SHA-256 over the manifest fields).
   - **PatchApplicationRecord:** Binds the exact `application_id`, `approval_id`, `patch_fingerprint`, `manifest_fingerprint`, `canonical_repo_root`, `baseline_snapshot_hash`, `applied_files` (`before_sha256`, `after_sha256`, `snapshot_filename`), and full `record_hash`.
   - **Post-Apply QA & Regression Evidence:** Both targeted QA and full regression runs triggered after real application receive `application_id` and embed it inside their durable `evidence_digest` and persisted evidence store record. `is_task_completed_verified()` verifies `qa["application_id"] == app_rec["application_id"]` and `reg["application_id"] == app_rec["application_id"]`.
3. **Pre-Replacement File Tracking (`touched_files`):**
   - Maintain an ordered `touched_files: List[str]` list initialized empty before the write loop.
   - For each target file `rel_path`:
     1. Re-verify canonical path containment, symlink/junction checks, and live binary SHA-256 == `original_binary_sha256` (fail closed if target file disappeared or changed!).
     2. **Append `rel_path` to `touched_files` IMMEDIATELY BEFORE calling `safe_write_bytes()` / `os.replace()`** (as soon as the write operation may mutate the filesystem).
     3. Execute atomic write (`temp file -> flush -> fsync -> pre-replace symlink/ancestor check -> os.replace()`) and post-write binary read-back verification against the approved manifest proposed hash.
   - If ANY exception occurs during write, immediately after `os.replace()`, during post-write verification, on file 2+ of a multi-file patch, or during post-modification repository snapshot comparison, the exception handler rolls back **EVERY file in `touched_files`** (including the file that failed mid- or post-replacement!).
4. **Exact-Transaction Verified Rollback ONLY:**
   - Implement `rollback_application(application_id, repo_root, expected_task_id=..., expected_repo_id=...)` as the canonical rollback primitive (and bind `rollback_patch` / `rollback_multi_file_patch` to require an explicit `application_id`).
   - **Strictly remove/ban:**
     - Scanning `snapshot_dir` by `f.startswith(f"{task_id}_...")` sorted by newest mtime.
     - Falling back to unverified in-repo `.bak` files.
   - For each file to restore (in reverse write order):
     1. Load its entry from `<snapshot_dir>/<application_id>/transaction_manifest.json` after verifying `manifest_digest`, `task_id`, `repo_id`, and `canonical_repo_root`.
     2. Read raw snapshot bytes from `<snapshot_dir>/<application_id>/<snapshot_filename>`.
     3. Verify `sha256(snapshot_bytes) == original_binary_sha256` BEFORE restoring (reject corrupted/tampered snapshot).
     4. Restore atomically via `safe_write_bytes(abs_target, snapshot_bytes, repo_root)`.
     5. Read back resulting disk bytes via `compute_file_sha256_binary(abs_target)` and verify `actual_restored_sha == original_binary_sha256` AFTER restoring.
5. **Critical Failure Semantics on Incomplete or Unverifiable Rollback:**
   - If rollback of ANY file fails, any snapshot is missing/corrupted, or post-restore binary SHA-256 mismatches `original_binary_sha256`:
     - `PatchEngine` returns `(False, "ATOMIC_ROLLBACK_FAILED: ...")` and marks `transaction_manifest.json` as `ROLLBACK_FAILED` with exact `restored_files` and `failed_files`.
     - `AutonomousAgentService` records `rollback_record` with `verified_byte_exact=False`, sets `rollback_failed=True`, `final_status="PARTIALLY_APPLIED"`, `lifecycle_outcome=LifecycleOutcome.FAILED`, transitions task to `TaskState.PARTIALLY_APPLIED` (or `TaskState.FAILED` with explicit `PARTIALLY_APPLIED` critical state), appends a chained audit event, and returns `(False, ...)`.
     - Flask API returns HTTP `500`/`409` with `{"success": false, "rollback_failed": true, ...}` — **NEVER returns `success: true`**.

#### 1A.3.3 Acceptance Criteria & Fault-Injection Test Scenarios (Transactional Rollback)
- **AC-TX-1:** Unique `application_id` is generated before any snapshot or file write, and matches across `transaction_manifest.json`, `PatchApplicationRecord`, `task_record`, and post-apply QA/regression evidence records.
- **AC-TX-2:** Failure **before writing** (e.g., stale hash, disappeared target file, malformed SHA-256, invalid `task_id`) leaves all repository files untouched and writes zero temp/target changes.
- **AC-TX-3:** Failure **immediately before `os.replace()`** (fault injected after temp-file fsync, right before `os.replace`) leaves target file unmodified byte-for-byte and removes the orphan `.devpilot_tmp_*` file.
- **AC-TX-4:** Failure **immediately after `os.replace()`** (fault injected right after replacement succeeds, before loop completes) triggers rollback of that file (because it was tracked in `touched_files` pre-replacement) and restores original binary SHA-256 byte-for-byte.
- **AC-TX-5:** Failure **during post-write verification** (fault injected causing disk read-back or manifest hash mismatch after write) rolls back the written file to its exact original binary SHA-256.
- **AC-TX-6:** Failure **on file 2 of a multi-file patch** (tested both before replacement and immediately after replacement of file 2) rolls back BOTH file 1 and file 2 to exact original binary SHA-256 hashes.
- **AC-TX-7:** Failure **during multi-file rollback itself** (e.g., snapshot corrupted or I/O error injected on file 1 during rollback) returns `ATOMIC_ROLLBACK_FAILED`, sets `rollback_failed=True` and `PARTIALLY_APPLIED`/`FAILED`, records rollback failure evidence, and NEVER returns success.
- **AC-TX-8:** Rollback strictly refuses mtime/prefix guessing or unverified `.bak` fallback; running two consecutive transactions on the same task and rolling back transaction 1 restores transaction 1's exact snapshot, never transaction 2's.

---

## 2. Detailed Security Findings & Remediation Design

---

### STEP 1 — Approval & Authorization Trust Boundary (CRITICAL)

#### Finding 1.1: Default Approver/Revoker Identities & Unauthenticated Caller-Asserted Usernames
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `approve_task()` (L680–695, default `user="developer"`), `revoke_approval()` (L782–795, default `user="security_lead"`), `approve_repair()` (L1255–1268, default `user="developer"`), `approve_multi_file_task()` (L2379–2391, default `user="developer"`), `apply_to_real_codebase()` (L1179, L1189 fallback `"developer"`), `apply_multi_file_patch_to_real()` (L2681, L2691 fallback `"developer"`), `rollback_multi_file_task()` (L2782 hardcoded `actor="developer"`), `rollback_task()` (L2824 hardcoded `actor="developer"`).
  - `backend/app.py`: `approve_agent_task()` (L1805 default `"developer"`), `revoke_agent_task_approval()` (L1824 default `"developer_reviewer"`), `approve_multi_patch()` (L1903 default `"developer"`), `approve_repair_proposal()` (L1964 default `"developer"`).
- **Existing Vulnerability:** Security-sensitive operations default to fabricated identities (`"developer"`, `"security_lead"`) or trust an arbitrary JSON body string `data.get("user")` as proof of identity. There is no server-side authentication or authorization boundary.
- **Exploitation Scenario:** Any unauthenticated HTTP client on the network (or a malicious webpage via wildcard CORS) sends `POST /api/agent/tasks/<id>/approve` with `{}` or `{"user": "alice"}`, followed by `POST /api/agent/tasks/<id>/apply-real`, writing attacker-controlled code directly into the live repository under a forged human identity.
- **Proposed Remediation:** Implement the full server-side `AuthService` and RBAC boundary defined in **Section 1A.2**:
  1. Create `backend/services/auth_service.py` with salted credential authentication (`scrypt`/`pbkdf2_hmac`), HMAC-SHA256 signed expiring session tokens (`jti`, `sub`, `ptype`, `roles`, `iat`, `exp`), persistent server-side token/session revocation, authoritative role resolution, constant-time checks (`hmac.compare_digest`), and fail-closed behavior when unconfigured or misconfigured.
  2. Enforce `@require_auth(required_role=..., require_human=...)` server-side on all sensitive Flask endpoints (`approve`, `approve-multi`, `approve-repair`, `revoke-approval`, `apply-real`, `apply-multi-real`, `apply-patch`, `rollback`, `rollback-multi`, `execute-sandbox`, `execute-multi-sandbox`, `execute-repair-sandbox`, `save-file`, `upload`, `agent/run`, `adaptive/start`, `guardrails/run-*`, `evaluate`).
  3. Remove ALL default identity strings (`"developer"`, `"security_lead"`, `"developer_reviewer"`) from `agent_service.py` and `app.py`. Require verified `AuthenticatedPrincipal` on all approval, repair approval, revocation, real application, and rollback methods, never treating caller-supplied usernames, role strings, or a bare token string as proof of human approval.
- **Tests Required:** See **AC-AUTH-1 through AC-AUTH-9** (Section 1A.2.3).
- **Residual Limitations:** Local session/token auth protects the API trust boundary when signing secrets and credential stores are kept confidential, but does not replace enterprise OIDC/SSO/mTLS or defend against a root host attacker reading process environment/memory.

#### Finding 1.2: Incomplete Approval Binding (Missing TTL, Canonical Repo Root, Manifest Check & Empty Patch Approval)
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `validate_approval()` (L187–310), `approve_task()` (L680–780), `approve_multi_file_task()` (L2379–2463), `approve_repair()` (L1255–1354).
- **Existing Vulnerability:**
  1. `approve_task()` (L705–718) allows approving an empty or whitespace-only `current_patch` (`curr_patch = task_record.get("current_patch") or ""`).
  2. `approve_task()` / `approve_multi_file_task()` / `approve_repair()` do not store `canonical_repo_root`, `principal_type`, `actor_roles`, `session_id`, or an approval expiration timestamp (`expires_at`) on the approval record.
  3. `validate_approval()` does not check approval expiration (`expires_at`), does not verify `canonical_repo_root` against the registered repository canonical root, does not validate `manifest_fingerprint` against `task_record["patch_manifest"]`, and does not reject empty/malformed 64-hex fingerprints.
- **Exploitation Scenario:** An attacker approves a task before any patch is synthesized (empty patch), reuses an old approval indefinitely without expiration, or swaps repository roots while keeping the same `repo_id` label.
- **Proposed Remediation:**
  1. Reject empty or whitespace-only patches at approval time in `approve_task()`, `approve_multi_file_task()`, and `approve_repair()`, and in `apply_to_real_codebase()` / `apply_multi_file_patch_to_real()`.
  2. Require explicit `approved_fingerprint` review confirmation on approval API calls and bind every approval record to all mandatory fields in **Section 1A.2.2** (`approval_id`, `authenticated_actor`, `principal_type`, `actor_roles`, `auth_method`, `session_id`, `task_id`, `repo_id`, `canonical_repo_root`, complete `patch_manifest` / `manifest_fingerprint`, exact `target_files`, exact `patch_fingerprint`, `status="APPROVED"`, `timestamp`, `expires_at`, `revoked=False`, `superseded=False`).
  3. Extend `validate_approval()` to reject missing/malformed fingerprints, incomplete/mismatched `patch_manifest`, expired approvals (`time.time() > expires_at`), revoked/superseded approvals, missing/mismatched `canonical_repo_root`, mismatched `repo_id`/`task_id`/`target_files`, non-`HUMAN` or synthetic principals, and unauthenticated approvals.
- **Tests Required:** Empty patch approval rejected; missing/mismatched review fingerprint rejected; expired approval rejected on sandbox/real apply/completion verification; mismatched `canonical_repo_root` rejected; incomplete manifest rejected.
- **Residual Limitations:** Expiration relies on host system clock (`time.time()`); clock manipulation by a privileged host user is outside application scope.

#### Finding 1.3: Legacy Approval Bypass Path (`apply_approved_patch`) & Direct `PatchEngine(..., is_approved=True)`
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `apply_approved_patch()` (L2856–2871).
  - `backend/services/patch_engine.py`: `apply_patch_to_repository()` (L809–844), `apply_multi_file_patch()` (L1012–1054).
- **Existing Vulnerability:** Calling `agent.apply_approved_patch(repo_path, target_file, code)` without `task_id` bypasses `AutonomousAgentService` approval validation completely and invokes `patch_engine.apply_patch_to_repository(task_id="legacy_approval", ..., expected_original_sha256=None, is_approved=True)`. Furthermore, `PatchEngine` accepts `is_approved=True` with `approved_fingerprint=None`, skipping fingerprint verification entirely.
- **Exploitation Scenario:** Any internal code path or legacy caller invoking `apply_approved_patch` without a `task_id` overwrites live repository files with zero human approval, zero sandbox validation, zero stale-file hash check, and zero audit trail.
- **Proposed Remediation:**
  1. Secure `apply_approved_patch()` so it **ALWAYS** requires a valid `task_id` and verified `principal` and routes exclusively through `apply_to_real_codebase(task_id, principal=principal)` (rejecting calls without `task_id` or `principal` with `Approval enforcement violation: Legacy direct patch application without verified task approval is prohibited.`).
  2. Harden `PatchEngine.apply_patch_to_repository()` and `apply_multi_file_patch()` to require a verified, non-empty 64-hex `approved_fingerprint` AND a validated `approved_manifest` + `approval_context` bound to `(task_id, repo_id, canonical_repo_root, target_files, content)`. Never allow bare `is_approved=True` with missing fingerprint/manifest to write to a real repository.
- **Tests Required:** Legacy `apply_approved_patch` without `task_id` fails closed and leaves disk untouched; `PatchEngine` call with `is_approved=True` and missing/mismatched `approved_fingerprint` or invalid `approved_manifest` fails closed.
- **Residual Limitations:** In-process Python callers with arbitrary code execution inside the backend process can always write files directly via Python `open()`; trust-boundary enforcement governs API/service call paths.

#### Finding 1.4: `approve_repair()` Permits `PENDING`, Missing, or Unknown Validation Statuses
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `approve_repair()` (L1281–1284).
- **Existing Vulnerability:** `val_status = proposal_dict.get("validation_status", "PENDING")`; the check only blocks `if val_status == "REJECTED":`. Any repair proposal with `PENDING`, `None`, empty string, or unknown status is permitted to be approved.
- **Exploitation Scenario:** A repair proposal that failed to run pre-validation or had its status cleared/set to `"PENDING"` or `"CUSTOM"` bypasses quality/security validation and gets approved.
- **Proposed Remediation:** Change to a strict allowlist check: `if val_status != "VALIDATED": return False, ...`. Also verify `proposal_dict.get("ast_valid") is True` and verify `proposal_dict.get("patch_fingerprint") == expected_fp` before granting repair approval.
- **Tests Required:** `approve_repair()` rejects `PENDING`, `None`, missing, `"UNKNOWN"`, and `REJECTED` statuses, and rejects proposals whose `proposed_code` does not match `proposal_dict["patch_fingerprint"]`.
- **Residual Limitations:** Relies on `RepairService.validate_repair_proposal()` strength (hardened in Step 7).

---

### STEP 2 — Sandbox Validation Before Real Application (CRITICAL)

#### Finding 2.1: Real Repository Application Does Not Require `SANDBOX_VALIDATED` State or Sandbox Fingerprint Binding
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `apply_to_real_codebase()` (L1125–1162), `apply_multi_file_patch_to_real()` (L2630–2664).
  - `backend/services/task_state_manager.py`: `VALID_TRANSITIONS` (L255–271).
- **Existing Vulnerability:** Both `apply_to_real_codebase()` and `apply_multi_file_patch_to_real()` only reject `BLOCKED`, `REJECTED`, `CANCELLED`, and `NEEDS_CLARIFICATION`. A task in `APPROVED` (never executed in sandbox!) can be applied straight to the real repository. Moreover, `task_record["sandbox_validated"]` is a bare boolean not bound to the approved `patch_fingerprint` or `manifest_fingerprint`.
- **Exploitation Scenario:** An operator approves a broken or untested patch and immediately calls `/apply-real` (skipping sandbox execution), or modifies the patch after sandbox validation and re-approves without re-running sandbox validation, pushing untested code to the live codebase.
- **Proposed Remediation:**
  1. Enforce exact lifecycle sequence:
     `CREATED -> PLANNING -> AWAITING_APPROVAL (PATCH_SYNTHESIZED) -> APPROVED -> EXECUTING -> TESTING -> SANDBOX_VALIDATED -> REPOSITORY_PATCH_APPLIED -> COMPLETED` (or `FAILED` / `PARTIALLY_APPLIED` / `ROLLED_BACK`).
  2. Tighten `VALID_TRANSITIONS` in `task_state_manager.py` to remove bypass edges (`TESTING -> COMPLETED`, `SANDBOX_VALIDATED -> COMPLETED`, `EXECUTING -> REPOSITORY_PATCH_APPLIED`, `FAILED -> APPROVED`) and add explicit `TaskState.PARTIALLY_APPLIED` if rollback cannot be verified.
  3. Record a structured `sandbox_validation_record` during `execute_sandbox_and_test()`, `execute_repair_sandbox_and_test()`, and `execute_multi_file_sandbox_and_test()` bound to `task_id`, `repo_id`, `canonical_repo_root`, `target_files`, `patch_fingerprint`, `manifest_fingerprint`, `qa_evidence_id`, `regression_evidence_id`, `validated_at`, and `status="PASSED"`.
  4. In BOTH `apply_to_real_codebase()` and `apply_multi_file_patch_to_real()`:
     - Require `task_record["state"] == TaskState.SANDBOX_VALIDATED`.
     - Validate `sandbox_validation_record` matches current `task_id`, `repo_id`, `canonical_repo_root`, `target_files`, `patch_fingerprint`, and `manifest_fingerprint`, and that its sandbox QA & regression evidence records are intact and passing.
     - Revalidate human approval (`validate_approval(..., allow_synthetic=False)`), target-file manifest, and original file binary hashes immediately before calling `PatchEngine`.
     - Clear/invalidate `sandbox_validation_record` whenever a patch or repair is synthesized or modified.
- **Tests Required:** Calling `apply_to_real_codebase` or `apply_multi_file_patch_to_real` from `APPROVED` (without sandbox validation) is rejected; modifying patch after sandbox validation invalidates sandbox proof and blocks real application; real repo files remain untouched on rejection.
- **Residual Limitations:** Existing legacy tests (e.g., `tests/test_agent_e2e_workflows.py:333-334`) that called `approve_task` -> `apply_to_real_codebase` without sandbox validation will be updated to run the full required lifecycle (`execute_sandbox_and_test` before `apply_to_real_codebase`) without weakening any assertion.

#### Finding 2.2: Post-Application QA/Regression Failure Returns Success Without Automatic Rollback
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `apply_to_real_codebase()` (L1200–1253), `apply_multi_file_patch_to_real()` (L2702–2752).
- **Existing Vulnerability:** When post-application targeted QA or full regression fails (or throws an exception), `apply_to_real_codebase()` and `apply_multi_file_patch_to_real()` merely save `task_record` at L1251 / L2750 and execute `return True, msg`! The broken patch remains on disk in the live repository while the API reports `"success": true`!
- **Exploitation Scenario:** A patch passes stale sandbox checks or regresses against the live repository state; post-apply QA fails, yet DevPilot returns HTTP 200 `success: true` and leaves the live repository broken.
- **Proposed Remediation:** Enforce the transaction-bound recovery contract in **Section 1A.3**:
  1. Whenever `run_post_apply_verification` is enabled (always enabled on production API routes) and either post-apply targeted QA or full regression fails (or raises an exception):
     - Immediately invoke transaction-bound rollback via `patch_engine.rollback_application(application_id, base_repo, expected_task_id=task_id, expected_repo_id=repo_id)`.
     - Verify byte-exact restoration of EVERY modified file against its pre-application binary SHA-256 hash.
     - Persist a structured `rollback_record` (including `application_id`, `reason`, `verified_restored_files`, `failed_files`, `timestamp`, `verified_byte_exact`) and chained audit event.
     - If rollback succeeds byte-for-byte: set `applied_to_workspace = False`, `application_record["status"] = "ROLLED_BACK"`, `final_status = "FAILED"`, `lifecycle_outcome = LifecycleOutcome.FAILED`, transition to `TaskState.FAILED`, and return `(False, "POST_APPLY_VERIFICATION_FAILED_ROLLED_BACK: ...")`.
     - If rollback fails or cannot prove byte-exact restoration: set `final_status = "PARTIALLY_APPLIED"`, `lifecycle_outcome = LifecycleOutcome.FAILED`, `rollback_failed = True`, transition to `TaskState.PARTIALLY_APPLIED`, and return `(False, "POST_APPLY_VERIFICATION_FAILED_ROLLBACK_FAILED: ...")`.
     - **NEVER return `True`** when post-application verification fails!
- **Tests Required:** Inject post-apply QA failure -> verify live repo is restored byte-for-byte, `rollback_record` recorded, task state is `FAILED`, and `apply_to_real_codebase` returns `(False, ...)`. Inject rollback failure after post-apply QA failure -> verify task is marked `PARTIALLY_APPLIED` with `rollback_failed=True` and returns `(False, ...)`.
- **Residual Limitations:** If the host process crashes violently (`SIGKILL`/power loss) between real disk write and post-apply rollback, recovery requires invoking `rollback_application(application_id, ...)` using the persisted `<snapshot_dir>/<application_id>/transaction_manifest.json`.

---

### STEP 3 — Transactional Patch Application and Rollback (CRITICAL)

#### Finding 3.1: `safe_write_bytes()` Skips Expected Original Hash Check When Target File Disappears
- **Exact Source File & Functions:**
  - `backend/services/patch_engine.py`: `safe_write_bytes()` (L659–679).
- **Existing Vulnerability:** `if expected_before_sha256:` is nested inside `if os.path.lexists(abs_target):`. If the target file is deleted concurrently between planning/snapshot and `safe_write_bytes()`, the check is silently skipped and `safe_write_bytes()` creates a brand-new file instead of detecting the race!
- **Exploitation Scenario:** Another developer or process deletes a file during patch planning/execution; `safe_write_bytes()` silently resurrects the file with stale changes instead of raising `STALE_CHANGE_DETECTED` / `FILESYSTEM_RACE_DETECTED`.
- **Proposed Remediation:** When `expected_before_sha256` is provided, explicitly validate it as a 64-char hex string and check `if not os.path.lexists(abs_target): raise ValueError("STALE_CHANGE_DETECTED: Expected existing target file disappeared before write.")`.
- **Tests Required:** Delete target file between planning and `safe_write_bytes()` / `apply_patch_to_repository()` -> fails closed with `STALE_CHANGE_DETECTED` and does not recreate the file.
- **Residual Limitations:** Sub-millisecond kernel TOCTOU window between Python check and `os.replace()` remains on non-transactional filesystems (documented honestly).

#### Finding 3.2: Snapshots Not Bound to Unique Transaction/Application ID & Unsafe Newest-Mtime Rollback Selection
- **Exact Source File & Functions:**
  - `backend/services/patch_engine.py`: `create_snapshot()` (L744–787), `apply_patch_to_repository()` (L886, L936), `apply_multi_file_patch()` (L1076, L1127), `rollback_patch()` (L1192–1263), `rollback_multi_file_patch()` (L1265–1291).
- **Existing Vulnerability:**
  1. `application_id` is generated AFTER writes succeed (L936, L1127), so pre-write snapshots have no transaction binding.
  2. `rollback_patch()` finds snapshots by `f.startswith(f"{task_id}_{clean_name}")` sorted by newest mtime (`L1211–1221`) and falls back to in-repo `.bak` files (`L1231–1233`). Two tasks sharing a prefix (`task_1` vs `task_10`) or multiple applications/retries on the same task can cause rollback to pick the wrong snapshot!
  3. `task_id` is not validated inside `PatchEngine` (`create_snapshot`, `rollback_patch`, `apply_*`), allowing unsafe `task_id` strings (`../escape`) to escape `snapshot_dir`.
  4. Expected SHA-256 hashes are not validated for 64-character hexadecimal format.
- **Exploitation Scenario:** A malicious or malformed `task_id` escapes `snapshot_dir`; or a retry/prefix-colliding task restores a stale or tampered `.bak`/`.snap` file from a different application transaction.
- **Proposed Remediation:** Implement the full transaction-bound snapshot & manifest design specified in **Section 1A.3.2**:
  1. Enforce strict `validate_task_id()`, `validate_application_id()`, and `validate_sha256_hex()` (`^[0-9a-fA-F]{64}$`) across all `PatchEngine` entrypoints.
  2. Generate unique `application_id` **BEFORE** creating any snapshot or modifying any file.
  3. Store snapshots inside `<snapshot_dir>/<application_id>/` with canonical `transaction_manifest.json` binding `application_id`, `task_id`, `repo_id`, `canonical_repo_root`, `approval_id`, `patch_fingerprint`, `manifest_fingerprint`, `target_files`, and per-file `{snapshot_filename, original_binary_sha256}`, sealed with `manifest_digest`.
  4. Implement `rollback_application(application_id, repo_root, expected_task_id=..., expected_repo_id=...)` and bind `rollback_patch()` / `rollback_multi_file_patch()` strictly to explicit `application_id` (NEVER selecting by newest matching `task_id` prefix or falling back to unverified `.bak` files), verifying both snapshot bytes AND post-restore disk bytes against `original_binary_sha256`.
- **Tests Required:** See **AC-TX-1 and AC-TX-8** (Section 1A.3.3).
- **Residual Limitations:** Rollback durability depends on `snapshot_dir` surviving intact on local storage.

#### Finding 3.3: Incomplete Failure Tracking Leaves Partially Written Files Outside Rollback
- **Exact Source File & Functions:**
  - `backend/services/patch_engine.py`: `apply_patch_to_repository()` (L902–963), `apply_multi_file_patch()` (L1093–1190).
- **Existing Vulnerability:**
  1. In `apply_multi_file_patch()` (L1104–1105), `applied_files.append(rel_path)` executes **after** `self.safe_write_file(...)` returns. If `safe_write_file` replaces the target file via `os.replace()` and then raises an exception during post-write read-back verification (`L711–717`), `rel_path` has already been modified on disk, yet is missing from `applied_files` and skipped by rollback!
  2. In `apply_patch_to_repository()` (L902–963), if an exception is raised during/after `safe_write_file()`, the `except Exception` at L962 returns an error WITHOUT attempting rollback!
- **Exploitation Scenario:** A write succeeds at `os.replace()` on file 2 of a multi-file patch (or on a single-file patch), then post-write verification or snapshot capture throws an exception; file 2 remains mutated on disk while file 1 is rolled back, violating all-or-nothing integrity.
- **Proposed Remediation:** Implement the pre-replacement `touched_files` tracking and compensating rollback contract specified in **Section 1A.3.2**:
  1. Append every file to `touched_files` **immediately before** calling `safe_write_file()` / `os.replace()`.
  2. In both `apply_patch_to_repository()` and `apply_multi_file_patch()`, catch ANY exception occurring after write initiation, roll back EVERY file in `touched_files` using the transaction's `application_id` manifest, verify every restored file's live disk binary SHA-256 against `original_binary_sha256`, and explicitly report `ATOMIC_ROLLBACK_EXECUTED` or `ATOMIC_ROLLBACK_FAILED` (recording explicit rollback evidence).
  3. Treat any incomplete or unverifiable rollback as a critical failure — never as success.
- **Tests Required:** See full fault-injection matrix **AC-TX-2 through AC-TX-7** (Section 1A.3.3).
- **Residual Limitations:** Non-transactional OS filesystems cannot make multi-file `os.replace()` atomic across abrupt power loss; crash recovery requires replaying the persisted transaction manifest.

---

### STEP 4 — Real OS Isolation for Untrusted Test Execution (CRITICAL)

#### Finding 4.1: No Real OS-Level Isolation Backend & Detached Child Processes Can Survive Cleanup
- **Exact Source File & Functions:**
  - `backend/services/safe_executor.py`: `is_os_isolation_available()` (L123–129), `build_sanitized_env()` (L132–145), `run_subprocess_with_cleanup()` (L148–231), `validate_structured_command()` (L577–584), `run_isolated_pytest()` (L383–484), `execute_command()` (L676–765).
  - `backend/services/qa_engine.py`: `run_tests()` (L515–1041).
- **Existing Vulnerability:**
  1. `SafeExecutor` has no OS/container isolation backend (`is_os_isolation_available()` is hardcoded `False`); untrusted repository test code runs with full host-user filesystem read/write and network privileges whenever `require_isolation=False` (the default!).
  2. `build_sanitized_env()` does NOT set `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, allowing globally installed pytest plugins to auto-load and execute arbitrary hooks.
  3. `validate_structured_command()` falls back to bare `"node"` (`shutil.which("node") or "node"`, L582) instead of strictly requiring verified absolute executable paths.
  4. On Windows, `run_subprocess_with_cleanup()` relies on `taskkill /F /T /PID`, which can miss detached grandchild processes that break out of the parent PID tree (`CREATE_NEW_PROCESS_GROUP` / `DETACHED_PROCESS`), and sets no memory or active-process limits.
  5. `QAEngine` / `AutonomousAgentService` do not distinguish trusted local repositories from untrusted repositories when deciding whether OS isolation is mandatory.
- **Exploitation Scenario:** An untrusted repository uploaded via ZIP or registered externally contains a `test_steal.py` or `conftest.py` that reads `C:\Users\<user>\.ssh\id_rsa` or sends host data over HTTP, or spawns a detached background process (`CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS`) that survives timeout and persists after cleanup.
- **Proposed Remediation:** Implement the full OCI container isolation architecture and separate trusted-local handling specified in **Section 1A.1**:
  1. Add `OCIContainerBackend` enforcing non-root `--user 65534:65534`, `--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--cpus`, `--memory`/`--memory-swap`, `--pids-limit`, bounded `/tmp` tmpfs, workspace-only read-only bind mount + separate `/qa_out` mount, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, zero `--privileged`/socket/host mounts, and verifiable forced container teardown on timeout.
  2. Fail closed with explicit `ISOLATION_UNAVAILABLE` whenever an untrusted repository is executed and required OCI controls cannot be verified or enforced.
  3. Segregate explicitly opted-in `TRUSTED_LOCAL` execution with honest `HOST_SUBPROCESS_UNSANDBOXED` labeling, Win32 Job Object (`KILL_ON_JOB_CLOSE`, active process & memory limits) / POSIX `rlimit` + process-group `SIGKILL`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, sanitized env, and verified absolute executable paths.
- **Tests Required:** See **AC-ISO-1 through AC-ISO-7** (Section 1A.1.4).
- **Residual Limitations (Windows-Specific, Documented Honestly):**
  - On this local Windows 11 machine, neither Docker, Podman, nor WSL is installed (`docker=None`, `podman=None`, `wsl --status` exit code `50`).
  - Windows Job Objects enforce process-tree termination and memory/process limits, NOT filesystem or network isolation. True OS isolation requires Docker/Podman (or a Linux/container host); untrusted repository execution fails closed with `ISOLATION_UNAVAILABLE` on Windows hosts without Docker.

---

### STEP 5 — Durable QA and Regression Evidence (HIGH)

#### Finding 5.1: Regex-Only Stdout Parsing Allows Spoofing Test Success
- **Exact Source File & Functions:**
  - `backend/services/qa_engine.py`: `_parse_pytest_detailed()` (L367–428), `_parse_unittest_detailed()` (L434–464), `parse_node_test_output()` (L466–513), `run_tests()` (L884–919).
- **Existing Vulnerability:** `QAEngine` parses test counts solely by regex-scanning raw `stdout`/`stderr` (`r"(\S+::\S+)\s+PASSED"`, `r"(\d+)\s+passed"`). A test file that prints `"test_fake.py::test_x PASSED\n=== 5 passed in 0.01s ==="` to stdout (or a crashing/empty test printing fake summary lines) can forge passing test counts or inflate `passed_count`.
- **Exploitation Scenario:** Malicious or broken test code prints spoofed pytest summary text to stdout while skipping or not running actual assertions; regex parser accepts the spoofed counts as `PASSED`.
- **Proposed Remediation:**
  1. For `python_pytest`: Always pass `--junitxml=<runner_controlled_temp_xml>` (placed in a private runner temp directory OUTSIDE the repository workspace, mapped to `/qa_out` in OCI mode, never writable by relative workspace paths and cleaned up after parsing). Parse the JUnit XML using `defusedxml.ElementTree` to obtain authoritative `tests`, `failures`, `errors`, `skipped`, and individual `<testcase>` outcomes! Ignore spoofed `PASSED`/`passed` lines printed into `<system-out>` or stdout. If JUnit XML is missing/malformed or disagrees with `exit_code`, fail closed as `UNVERIFIED` / `ERROR`.
  2. For `python_unittest` and `node_test`: Parse structured TAP / runner output strictly (`node --test --test-reporter=tap` checking TAP version header and plan `1..N` + top-level `# tests` summary; for `unittest`, use strict stderr-only summary verification with `stdout` separation / structured runner result) so stdout `print()` inside test bodies cannot spoof test counts!
  3. Enforce `executed_tests_count == passed_count + failed_count + error_count`, `executed_tests_count > 0`, `exit_code == 0`, `failed_count == 0`, `error_count == 0`, and reject zero-executed / all-skipped runs.
- **Tests Required:** Test file that prints `"tests/test_spoof.py::test_fake PASSED\n10 passed in 0.01s"` inside a failing or 0-test run cannot forge `PASSED` or inflate `passed_count`; JUnit XML authoritative counts match actual executed test cases.
- **Residual Limitations:** Cannot semantically verify assertion quality of an adversarial test that executes a valid passing `assert True` without external mutation testing.

#### Finding 5.2: Non-Durable In-Memory Evidence Authenticity & Missing Binding Fields
- **Exact Source File & Functions:**
  - `backend/services/qa_engine.py`: `_authentic_evidence` (L192, L215–222), `QATestReport.to_evidence_record()` (L145–175), `run_tests()` (L542 `ws_hash` hashes directory *path* string, NOT workspace *contents*!).
  - `backend/services/agent_service.py`: `is_task_completed_verified()` (L1986–2203).
- **Existing Vulnerability:**
  1. `QAEngine._authentic_evidence` lives only in RAM and is never persisted or consulted across process restarts; `is_task_completed_verified()` never verifies a persisted evidence digest or durable evidence store!
  2. `working_directory_hash` hashes the *path string* (`abs_ws`), NOT the actual *content digest* of workspace files tested!
  3. Evidence records lack `application_id`, `workspace_content_digest`, `structured_report_sha256`, and persisted `evidence_digest`.
- **Exploitation Scenario:** An attacker mutates persisted `qa_results` or `regression_results` inside the task JSON (changing `failed_count: 1` to `0`, `passed_count: 1`, `status: "PASSED"`), reloads the task, and passes `is_task_completed_verified()` because no persisted `evidence_digest` or durable evidence store record is verified!
- **Proposed Remediation:**
  1. Compute real `workspace_content_digest` (SHA-256 over canonical snapshot of all workspace files before test execution) and bind every QA & regression evidence record to:
     `evidence_schema_version ("3.0")`, `evidence_id`, `task_id`, `repo_id`, `application_id`, `patch_fingerprint`, `test_type` (`"TARGETED"` vs `"REGRESSION"`), `test_command`, `runner_config`, `workspace_content_digest`, `isolation_level`, `authentic_execution`, `started_at`, `completed_at`, `timestamp`, `exit_code`, `executed_tests_count`, `passed_count`, `failed_count`, `skipped_count`, `error_count`, `stdout_sha256`, `stderr_sha256`, `structured_report_sha256`, `status`.
  2. Compute canonical `evidence_digest` (SHA-256 over all fields above, optionally HMAC-signed when `DEVPILOT_EVIDENCE_HMAC_KEY` is configured) and persist the complete evidence record durably to `<evidence_store_dir>/<evidence_id>.json` via atomic write + `fsync` + `os.replace()`.
  3. In `is_task_completed_verified()`:
     - Require BOTH separate `qa_results` (`test_type == "TARGETED"`) and `regression_results` (`test_type == "REGRESSION"`) with distinct `evidence_id`s.
     - Recompute `evidence_digest` on the reloaded task record AND verify against the durably persisted evidence file in `QAEngine`'s evidence store (checking exact digest, `authentic_execution is True`, `application_id` matching `application_record["application_id"]`, `patch_fingerprint`, counts, exit code, and timestamps).
     - Fail closed (`NOT_VERIFIABLE` / `FAIL`) if evidence is missing, incomplete, tampered after persistence/reload, or lacks durable provenance.
- **Tests Required:** Tamper with persisted QA or regression evidence fields (status, counts, exit_code, digest) after save and reload -> `is_task_completed_verified()` fails closed; delete durable evidence store file -> fails closed; verify QA and regression are separate durable evidence records bound to `application_id` and `workspace_content_digest`.
- **Residual Limitations:** Without an external KMS/HSM or remote append-only log, a privileged host attacker with access to both the task JSON, evidence store, and HMAC key (if local) could forge consistent records; HMAC key separation raises the bar above unkeyed local SHA-256.

---

### STEP 6 — Audit Chain and Task State Integrity (HIGH)

#### Finding 6.1: `timestamp_iso` Excluded from Audit Hash & Missing Schema Versioning / Actor Separation
- **Exact Source File & Functions:**
  - `backend/services/task_state_manager.py`: `compute_event_hash()` (L330–351), `build_audit_event()` (L353–405), `verify_audit_chain()` (L407–527).
- **Existing Vulnerability:** `compute_event_hash()` omits `timestamp_iso` completely (L335–349), rounds `timestamp` to 4 decimal places (`round(float(...), 4)`), has no explicit `audit_schema_version`, and conflates `actor` (which could be an unverified label) with an authenticated identity. Modifying `timestamp_iso` in persisted task JSON goes completely undetected by `verify_audit_chain()`!
- **Exploitation Scenario:** An attacker alters `timestamp_iso` across audit events in a task JSON file to falsify compliance/forensic timelines; `verify_audit_chain()` reports `"Audit chain verified intact"`.
- **Proposed Remediation:**
  1. Introduce `AUDIT_SCHEMA_VERSION = "2.0"` on all new audit events.
  2. Include EVERY security-relevant field in canonical `compute_event_hash()` serialization (`sort_keys=True, separators=(",", ":"), ensure_ascii=False`): `audit_schema_version`, `event_id`, `sequence`, `timestamp` (exact canonical float/number without lossy rounding on v2), `timestamp_iso`, `action`, `actor`, `authenticated_actor`, `actor_label`, `auth_method`, `from_state`, `to_state`, `event_type`, `policy_outcome`, `task_id`, `repo_id`, `prev_event_hash`, `details`.
  3. Enforce `timestamp_iso` consistency with `timestamp` (rejecting forged/inconsistent ISO timestamps), reject missing fields, sequence gaps, duplicate/invalid event IDs, and broken prev-hash links.
  4. Preserve historical v1 audit records read-only (verify v1 events with v1 canonical hash ONLY when `audit_schema_version` is absent/`"1.0"`, never silently rewriting historical records; all newly appended events use `"2.0"`).
- **Tests Required:** Mutating `timestamp_iso` on any event is detected and rejected by `verify_audit_chain()`, `get_task()`, and `is_task_completed_verified()`; modifying `authenticated_actor` or `actor_label` breaks the chain; sequence gaps and duplicate `event_id`s fail closed; existing historical records remain readable without silent rewriting.
- **Residual Limitations:** Local hash chain without external ledger/HSM detects tampering/corruption, not full-file regeneration from genesis by a privileged host attacker.

#### Finding 6.2: Cross-Process Concurrency Race, Version Jumps, Public `validate_history=False` Bypass & Unverified Reads
- **Exact Source File & Functions:**
  - `backend/services/task_state_manager.py`: `_get_task_lock()` (L323–327), `save_task()` (L669–783), `get_task()` (L784–814), `list_tasks()` (L816–862).
- **Existing Vulnerability:**
  1. `save_task()` exposes public `validate_history: bool = True`, enabling any caller to pass `validate_history=False` and overwrite or truncate audit trails!
  2. `_locks` is an in-process `threading.Lock` — two separate OS processes writing to the same task file simultaneously can race between reading `existing` and `os.replace()`, losing updates or corrupting state.
  3. Optimistic version check `if rec_version < disk_version:` (L708) accepts jumped versions (`rec_version > disk_version`, e.g., `version=99` over `disk_version=2`)!
  4. `get_task()` defaults `validate_integrity=False` and `list_tasks()` reports task `state` and `success` without verifying the audit chain.
- **Exploitation Scenario:** Two worker processes concurrently update the same task (one revoking approval, one applying patch) and overwrite each other due to missing OS file locks; or a caller invokes `save_task(task, validate_history=False)` to erase a `POLICY_VIOLATION` event; or `GET /api/agent/tasks/<id>` serves a tampered task as trustworthy.
- **Proposed Remediation:**
  1. **Remove public `validate_history` bypass** from `save_task()` (always enforce full audit-chain and historical-event preservation unconditionally!).
  2. **Implement cross-process OS file locking** via a per-task `.lock` file using `msvcrt.locking` on Windows and `fcntl.flock` on POSIX (wrapped in a context manager with retry/timeout, paired with the in-process `threading.Lock`).
  3. **Reject BOTH stale writes AND version jumps:** Require `rec_version == disk_version` (raise `ValueError("Concurrency conflict: Version mismatch ...")` whenever `rec_version != disk_version`).
  4. **Verify audit chain before reporting task state as trustworthy:** Default `get_task(task_id, validate_integrity=True)` (providing an internal/forensic inspection path only where needed to produce structured verification failure reports without crashing, and marking tampered records explicitly with `_integrity_verified=False` / `CORRUPTED` in `list_tasks()` so `success` is NEVER `True` on a tampered task!).
- **Tests Required:** Multi-process concurrency test (`multiprocessing` spawning two independent Python processes updating the same task concurrently — verifies lock serialization and strict optimistic version rejection, zero lost updates or corrupted JSON); version jump (`version = disk_version + 5`) rejected; `save_task` has no public `validate_history=False` bypass; tampered task on disk rejected by `get_task()` and flagged untrustworthy in `list_tasks()`.
- **Residual Limitations:** Advisory file locks (`msvcrt.locking` / `fcntl.flock`) protect cooperating DevPilot processes on local filesystems; NFS or non-cooperating external editors are outside advisory-lock guarantees.

---

### STEP 7 — Additional Security Fixes (HIGH)

#### Finding 7.1: Unsafe ZIP Extraction (Zip Slip / Symlinks / Premature Deletion) & Stale Index in `code_service.py`
- **Exact Source File & Functions:**
  - `backend/services/code_service.py`: `ingest_zip()` (L111–126), `save_file_content()` (L156–175).
  - `backend/rag/vector_store.py`: lacks per-file chunk replacement helper.
- **Existing Vulnerability:**
  1. `ingest_zip()` joins raw `extract_folder_name` directly into `self.upload_dir` without validation, deletes existing `dest_dir` (`shutil.rmtree(dest_dir)`) **before** validating the ZIP archive, and calls `zip_ref.extractall(dest_dir)` — directly vulnerable to **Zip Slip** (`../../evil.py`), absolute archive entries (`/etc/evil`), ZIP symlink entries (`(info.external_attr >> 16) & 0o170000 == 0o120000`), and decompression bombs.
  2. `save_file_content()` writes to disk and updates `self.dependencies[rel_path]` only if `.py`, but NEVER updates `self.vector_store` embeddings or `self.project_files`, leaving stale chunks and stale dependency metadata!
- **Exploitation Scenario:** An attacker uploads a crafted `.zip` containing `../../backend/app.py` (overwriting server code) or a ZIP symlink pointing to host files, OR uploads a corrupt/malicious ZIP with an existing folder name to wipe out an existing ingested repository before extraction fails.
- **Proposed Remediation:**
  1. Validate `extract_folder_name` strictly (`^[a-zA-Z0-9_\-]+$`, no traversal/separators).
  2. Validate EVERY `ZipInfo` entry BEFORE creating or touching `dest_dir`:
     - Reject empty names, null bytes, absolute/drive/UNC paths, `..` traversal segments, Windows reserved filenames, ZIP symlinks (`stat.S_ISLNK(info.external_attr >> 16)`), encrypted entries if unsupported, excessive file count (e.g., max 2,000 files), excessive total uncompressed size (e.g., max 50 MB), and extreme compression ratios (zip-bomb guard).
     - Verify canonical target path stays strictly inside staging directory via `PatchEngine.resolve_safe_write_path()`.
  3. Extract entries manually file-by-file (streaming with byte-count cap — NEVER `extractall()`) into a fresh temporary staging directory inside `upload_dir`; ONLY after complete extraction & verification, perform controlled replacement of `dest_dir` (backup/swap so an invalid archive NEVER deletes an existing repository!).
  4. Add per-file re-indexing to `VectorStore` (`remove_file_chunks(repo_id, rel_path)`) and invoke it inside `CodeService.save_file_content()` so modified files remove stale chunks, re-chunk/re-embed updated content, update `self.project_files`, and refresh/clear `self.dependencies[rel_path]` cleanly (even when imports are removed or syntax changes).
- **Tests Required:** Crafted ZIP with `../evil.py`, absolute path, and ZIP symlink rejected with zero files written outside staging and existing repository folder preserved untouched; `save_file_content()` updates embeddings and removes stale vector chunks and stale dependency entries.
- **Residual Limitations:** Compression-ratio heuristics guard against standard zip bombs; arbitrary valid source files up to size limits remain permitted for ingestion.

#### Finding 7.2: Hardcoded Secrets, MD5 Auth Tokens & Weak Repair Validation in `repair_service.py`
- **Exact Source File & Functions:**
  - `backend/services/repair_service.py`: `synthesize_deterministic_targeted_correction()` (L324–429, specifically L366–374 and L390–398), `validate_repair_proposal()` (L558–641).
- **Existing Vulnerability:**
  1. L370 and L394 hardcode `"devpilot-super-secret-key"` and generate authentication tokens using deterministic `hashlib.md5(f"{username}:{int(time.time())}:devpilot-super-secret-key")`.
  2. L353 generates empty pass-only class stubs and L426 silently falls back to unmodified `original_base_code`.
  3. `validate_repair_proposal()` only checks non-empty, AST syntax, top-level function-name preservation, basic arg count, and simple test assertion counts; it accepts hardcoded secrets, MD5/SHA1 auth crypto, authentication bypasses (`return True` / `return len(token) > 0`), `eval()`/`exec()`/`shell=True`, no-op diffs, class deletions, and `assert True` test weakening.
- **Exploitation Scenario:** During a repair loop on `services/auth_service.py`, `RepairService` injects a hardcoded secret key and predictable MD5 token generator (or an LLM proposes `def verify_token(t): return bool(t)`), passes `validate_repair_proposal()` with `VALIDATED`, and weakens production authentication.
- **Proposed Remediation:**
  1. **Remove ALL hardcoded secret keys, MD5-based token logic, deterministic security-token generation, empty class stubs, and insecure fallbacks** from `synthesize_deterministic_targeted_correction()`. If an LLM/repair engine cannot produce a valid secure repair for a security-sensitive or unknown failure, fail closed (return empty / `REJECTED` proposal rather than synthesizing insecure auth fallback code!).
  2. **Strengthen `validate_repair_proposal()` with AST security & semantic checks:**
     - Reject hardcoded secret assignments/literals (`SECRET_KEY = "..."`, `"devpilot-super-secret-key"`, high-risk literal secrets in auth/security code).
     - Reject weak cryptographic hashes (`hashlib.md5`, `hashlib.sha1`) in security/auth/token/password contexts and reject deterministic token generation (`hashlib.*(f"{username}...")` without CSPRNG `secrets.token_*`).
     - Reject insecure authentication bypass patterns in auth/verify/validate/check functions (e.g., `return True`, `return bool(token)`, `return isinstance(token, str) and len(token) > 0`, `return token is not None`).
     - Reject dangerous code execution primitives introduced by repair (`eval`, `exec`, `os.system`, `subprocess.*(..., shell=True)`, `pickle.loads`, `__import__`).
     - Reject no-op repairs (where proposed code is identical to failing code), class deletions, and method deletions (using qualified `ClassName.method_name` AST tracking instead of flat `node.name`).
     - Strengthen test-weakening detection: reject `assert True` / constant-truthy assertions, early `return` before assertions, removal of `pytest.raises`, deletion of `test_*` functions, or assertion-count reduction.
     - Require security-sensitive target files (`auth`, `security`, `token`, `password`, `crypto`, `permission`, `session`) to carry explicit `requires_security_regression_tests = True` and verify security regression test coverage before accepting completion.
- **Tests Required:** Repair proposal containing hardcoded secret, MD5 token logic, `return len(token) > 0` auth bypass, `eval()`, `assert True` test weakening, or no-op code is strictly `REJECTED` by `validate_repair_proposal()` and cannot be approved by `approve_repair()`.
- **Residual Limitations:** Static AST pattern analysis catches known insecure auth/crypto anti-patterns, not arbitrary subtle business-logic flaws in novel LLM-generated code (which is why human review + regression tests remain mandatory).

#### Finding 7.3: Insecure Fallback Patches & Multi-File Lifecycle Gaps in `agent_service.py`
- **Exact Source File & Functions:**
  - `backend/services/agent_service.py`: `_synthesize_grounded_fallback_patch()` (L360–504, specifically L427–463), `apply_multi_file_patch_to_real()` (L2617–2752), `approve_repair()` (L1255–1354), `execute_task()` (L2873–2958).
- **Existing Vulnerability:**
  1. `_synthesize_grounded_fallback_patch()` Case 6 (L428–434) generates deterministic password-reset tokens (`raw = f"{username}:reset:{SECRET_KEY}"`, `hashlib.sha256(...)`), and Case 8 (L454–462) generates `validate_token_signature` returning `isinstance(token, str) and len(token) > 0` (accepting ANY non-empty string as a valid token!).
  2. Multi-file workflow lacks `SANDBOX_VALIDATED` gating, sandbox fingerprint binding, and automatic post-apply failure rollback.
  3. Failure paths can leave ambiguous states (`REPOSITORY_PATCH_APPLIED` with `final_status` not updated to `FAILED` / `PARTIALLY_APPLIED`).
- **Exploitation Scenario:** When LLM is unavailable during an auth task, `_synthesize_grounded_fallback_patch()` synthesizes an authentication bypass accepting any non-empty token string or a predictable password reset token.
- **Proposed Remediation:**
  1. Remove insecure fallback implementations from `_synthesize_grounded_fallback_patch()` (specifically remove deterministic password-reset tokens, any-nonempty-token validation, and dummy `pass` logic; fail closed when secure synthesis cannot be performed).
  2. Ensure multi-file application (`apply_multi_file_patch_to_real`) shares the exact same security lifecycle as single-file (`SANDBOX_VALIDATED` state + sandbox fingerprint binding + authenticated human approval + transaction-bound `PatchEngine` + post-apply QA/regression + automatic verified rollback on failure).
  3. Fail closed when repository registration is missing across ALL paths (`create_and_plan_task`, `synthesize_*`, `approve_*`, `execute_*`, `apply_*`, `rollback_*`, `is_task_completed_verified`).
  4. Ensure every failure path writes an accurate terminal/failure state (`FAILED`, `PARTIALLY_APPLIED`, `BLOCKED`, `REJECTED`).
- **Tests Required:** Unknown/unregistered repository rejected at every stage including completion verification; multi-file lifecycle enforces identical security gates as single-file; insecure auth fallback code is never synthesized.
- **Residual Limitations:** Without a live LLM service, legitimate patch synthesis for arbitrary new prompts requires caller-provided patches or configured Ollama model.

#### Finding 7.4: API Hardening Gaps in `backend/app.py`
- **Exact Source File & Functions:**
  - `backend/app.py`: L38 (`CORS(app)`), L178–201 (`/api/upload`), L294–306 (`/api/codebase/save-file`), L623–655 (`/api/evaluation/*`), L756–812 (`/api/evaluate/output-testing`), L832–1231 (`/api/adaptive/*`), L1648–1679 (`/api/guardrails/*`), L1684–2006 (`/api/agent/*`, `app.run(host="0.0.0.0")`).
- **Existing Vulnerability:**
  1. Wildcard `CORS(app)` allows any origin to make cross-origin API calls.
  2. Sensitive mutating & execution endpoints lack authentication/authorization.
  3. `/api/upload` saves `file.filename` without sanitization, accepts arbitrary host `dir_path` outside approved repository roots, and has no request size limit.
  4. `/api/agent/tasks/<task_id>/*` silently strips invalid characters via `re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)` instead of rejecting invalid IDs with HTTP 400; `/api/adaptive/*` and `/api/guardrails/*` join unvalidated `run_id` directly into filesystem paths (path traversal!); `/api/evaluation/ground-truth-audit` accepts arbitrary `repo_root`.
  5. No request size limit (`MAX_CONTENT_LENGTH`), no concurrency semaphore for expensive LLM/agent/evaluation jobs, no upper bounds on `max_rounds`, `max_repairs`, `max_questions`, `limit`.
  6. Multiple error handlers return raw `str(e)` internal exception messages (stack/path disclosure).
  7. Server defaults to `host="0.0.0.0"` instead of `127.0.0.1`.
- **Exploitation Scenario:** Cross-origin attacker triggers `/api/codebase/save-file` or `/api/upload` with `dir_path: "C:\\Users\\sanya"` or `file.filename: "../../app.py"`; attacker reads arbitrary JSON files via `/api/adaptive/status/..%2F..%2F...` or exhausts server CPU/disk via unbounded concurrent `/api/adaptive/start` or huge uploads.
- **Proposed Remediation:**
  1. Restrict `CORS(app, resources={r"/api/*": {"origins": allowed_origins}})` from `DEVPILOT_CORS_ORIGINS` (defaulting to `["http://localhost:5173", "http://127.0.0.1:5173"]`, never wildcard `*`).
  2. Expose `POST /api/auth/login`, `POST /api/auth/logout`, `POST /api/auth/revoke` and enforce `@require_auth(...)` on all sensitive endpoints (`/api/upload`, `/api/codebase/save-file`, `/api/agent/*` mutating/execution/approval/apply/rollback routes, `/api/adaptive/start`, `/api/guardrails/run-*`, `/api/evaluate`).
  3. Harden `/api/upload`: sanitize uploaded filename (`os.path.basename` + strict regex, `.zip` only, safe temp filename), validate canonical containment inside `code_service.upload_dir`, restrict `dir_path` strictly to explicitly approved repository roots (`DEVPILOT_ALLOWED_REPO_ROOTS` or registered `test_projects/`).
  4. Replace all silent `re.sub(...)` normalizations with strict validation helpers (`validate_task_id`, `validate_run_id`, `validate_repo_id`, `validate_model_filename`) returning HTTP `400` on invalid characters or traversal attempts, plus canonical `os.path.commonpath` containment checks on all file reads/downloads.
  5. Configure Flask `MAX_CONTENT_LENGTH` (e.g., 16 MB default, configurable via `DEVPILOT_MAX_UPLOAD_BYTES`), bounded concurrency semaphores (`threading.BoundedSemaphore`) for heavy execution endpoints, and strict numeric bounds (`max_rounds <= 5`, `max_repairs <= 3`, `max_questions <= 50`, `limit <= 200`).
  6. Sanitize all HTTP 500 error responses (log full error server-side, return generic safe error code/message to client without internal paths or exception traces).
  7. Default `HOST` to `127.0.0.1` (`os.environ.get("HOST", "127.0.0.1")`).
- **Tests Required:** Invalid `task_id`/`run_id` returns HTTP 400 (never silently normalized); upload traversal filename & unapproved `dir_path` rejected; oversized payload returns HTTP 413; disallowed CORS origin omitted; internal exceptions do not leak host paths; unauthenticated/unauthorized calls to protected endpoints return 401/403.
- **Residual Limitations:** Rate/concurrency limiting is in-memory per process (suitable for single-instance deployment; multi-worker production deployments should place an API gateway/reverse proxy in front).

---

### STEP 8 — Production-Workflow Security Tests (`backend/tests/security/test_phase_4_2_5_trust_boundary.py`)

Create an independent test suite at `backend/tests/security/test_phase_4_2_5_trust_boundary.py` executing genuine production service methods and Flask API routes (NO synthetic helper forging successful approval/application/QA/regression records), with explicit test-category markers/classes:
- **Unit Tests** (isolated auth/token expiry & revocation/RBAC/OCI command policy/hash/manifest/validator checks)
- **Mocked Integration Tests** (fault injection immediately before `os.replace()`, immediately after `os.replace()`, during post-write verification, during multi-file rollback, and mocked OCI daemon failure returning `ISOLATION_UNAVAILABLE`)
- **Real Integration Tests** (cross-process locking via `multiprocessing`, JUnit XML parsing via `defusedxml`, real ZIP extraction, real Windows Job Object / POSIX child & detached-child termination)
- **Adversarial Security Tests** (spoofing, tampering, traversal, privilege escalation, service-principal approval attempt, secret/network probes)
- **Production Workflow E2E Tests** (complete Flask API login -> plan -> synthesize -> approve -> sandbox -> apply-real -> completion verification lifecycle)

Covering all **19 mandatory workflows (A–S)** plus the explicit fault-injection, auth/RBAC, and OCI isolation acceptance criteria:
- **A.** Unauthenticated caller attempts approval (including spoofed `{"user": "admin"}` body) -> `401` + task remains unapproved on disk.
- **B.** Unauthorized caller (`operator`/`viewer` role, or `SERVICE` principal) attempts real patch application or human approval -> `403` + live repository file unchanged.
- **C.** Approved patch is modified after approval -> fingerprint mismatch invalidates approval, blocks sandbox & real apply, disk unchanged.
- **D.** Approved patch is modified after sandbox validation -> sandbox binding mismatch blocks real apply, disk unchanged.
- **E.** Real application attempted without `SANDBOX_VALIDATED` -> rejected, live repository untouched.
- **F.** Multi-file patch partially writes and then fails (fault-injected immediately before replacement, immediately after `os.replace()`, during post-write verification, and on file 2) -> all touched files restored byte-for-byte via exact `application_id` transaction manifest, verified via original binary SHA-256.
- **G.** Post-application QA fails -> automatic transaction-bound rollback via `application_id` restores live repository byte-for-byte, rollback evidence recorded, task marked `FAILED`, endpoint returns failure (never `success: True`).
- **H.** Rollback itself fails (fault-injected corrupted snapshot or I/O error during multi-file rollback) -> returns `ATOMIC_ROLLBACK_FAILED`, task marked `PARTIALLY_APPLIED` with `rollback_failed=True`, API returns critical failure (never `success: True`).
- **I.** QA output attempts to spoof a successful test summary (`print("test_x::test_y PASSED\n5 passed")`) -> JUnit XML authoritative parsing rejects spoof, reports real failure/unverified status.
- **J.** Evidence tampered after persistence and reload -> `evidence_digest`, `application_id`, & durable evidence store check fail closed in `is_task_completed_verified()`.
- **K.** Audit `timestamp_iso` modified on disk -> `verify_audit_chain()`, `get_task()`, and completion verifier fail closed.
- **L.** Two independent OS processes (`multiprocessing`) attempt concurrent task updates -> cross-process OS file lock + exact version check reject stale/raced write without JSON corruption or lost history.
- **M.** Untrusted test code attempts to read a host secret -> fails closed with `ISOLATION_UNAVAILABLE` when OCI container runtime unavailable (host env-var secret stripped on trusted-local; live OCI container mount test verifies host secret unreadable when Docker is available).
- **N.** Untrusted test code attempts network access -> fails closed with `ISOLATION_UNAVAILABLE` when OCI container runtime unavailable (live OCI `--network=none` test verifies network blocked when Docker is available).
- **O.** Child and detached child process attempts to survive execution timeout -> Win32 Job Object / POSIX process-group kill terminates parent and detached child, verified dead via PID check.
- **P.** ZIP archive attempts path traversal (`../`) and symlink escape -> rejected before extraction; no files written outside target; existing repo directory preserved intact.
- **Q.** Unknown or unregistered repository attempts completion verification -> fails closed (`REPOSITORY_IDENTITY` failure).
- **R.** Repair proposal attempts to introduce insecure authentication logic (hardcoded secret / MD5 / accept-any-nonempty-token) -> `validate_repair_proposal()` rejects it and `approve_repair()` blocks approval.
- **S.** Legacy application routes (`/api/agent/apply-patch`, `agent.apply_approved_patch` without task approval, `/api/codebase/save-file`) attempt to bypass auth/approval -> blocked with 401/403/rejection and zero disk writes.

---

### STEP 9 — CI/CD Security Gates (`.github/workflows/ci.yml`)

Update `.github/workflows/ci.yml` to add/strengthen all 9 gates:
1. **Backend tests:** Run `tests/`, `test_projects/sample_project/tests/`, AND `backend/tests/security/`.
2. **Frontend production build:** `npm --prefix frontend ci` + `npm --prefix frontend run build` + artifact verification.
3. **Python dependency vulnerability audit:** `pip-audit -r backend/requirements.txt` (reporting exact CVEs without silently ignoring).
4. **npm dependency vulnerability audit:** `npm --prefix frontend audit --audit-level=high` (documenting any moderate/high findings transparently rather than hiding behind `--audit-level=critical`).
5. **Static security checks:** `bandit -r backend/ -ll -ii` + `flake8` syntax/undefined checks.
6. **Secret scanning:** Dedicated secret scanning step checking backend, frontend, and configs for hardcoded keys/tokens/credentials.
7. **Security-specific test gate:** Dedicated job/step executing `pytest backend/tests/security/ tests/test_phase_4_2_4_3_end_to_end_security.py tests/test_phase_4_2_4_2_adversarial_security.py -v` with zero skips on required trust-boundary assertions.
8. **Isolation capability verification:** Job/step verifying Docker availability on `ubuntu-latest` (`docker info`) and running live OCI container isolation verification (`--network=none`, `--read-only`, `--cap-drop=ALL`, non-root user, host secret blocked, network blocked, resource limits enforced).
9. **Test & evidence integrity checks:** Script/step verifying historical benchmark JSON SHA-256 digests remain unchanged and no security bypasses (`validate_history=False`, wildcard CORS, `extractall`) exist in production code.

---

## 3. Files Requiring Modification or Creation

### New Files to Create
1. `backend/services/auth_service.py` — Planned server-side authentication (salted `scrypt`/`pbkdf2_hmac` credentials, HMAC-SHA256 expiring sessions/tokens, persistent server-side revocation store), RBAC policy engine, `HUMAN` vs `SERVICE` principal separation, Flask route guards, fail-closed config validation.
2. `backend/tests/security/test_phase_4_2_5_trust_boundary.py` — Independent production-workflow security test suite covering Workflows A–S, auth/RBAC, OCI isolation policy & fail-closed checks, and all transactional rollback fault-injection scenarios across all 5 test categories.
3. `PHASE_4_2_5_SECURITY_REMEDIATION_REPORT.md` — Final honest metrics, audit traceability, and reproducible evidence report (Step 10).

### Production Backend Files to Modify
4. `backend/services/task_state_manager.py` — Versioned canonical audit hashing including `timestamp_iso` & `authenticated_actor`, cross-process OS file locking (`msvcrt`/`fcntl`), strict version equality (reject jumps & stale writes), removal of public `validate_history=False`, strict `VALID_TRANSITIONS` + `TaskState.PARTIALLY_APPLIED`, verified-by-default `get_task()` & `list_tasks()`.
5. `backend/services/patch_engine.py` — Pre-write unique `application_id`, per-transaction `<snapshot_dir>/<application_id>/transaction_manifest.json`, fail-closed `expected_before_sha256` when target file disappears, pre-replacement `touched_files` tracking for single/multi-file rollback, strict `task_id`/`application_id`/64-hex SHA-256 validation, removal of mtime-based/unverified `.bak` rollback selection, mandatory fingerprint + manifest authorization binding.
6. `backend/services/safe_executor.py` — Planned `OCIContainerBackend` with all mandatory container flags & prohibited-flag policy checks, fail-closed `ISOLATION_UNAVAILABLE` for untrusted repos, segregated `TRUSTED_LOCAL` handling labeled `HOST_SUBPROCESS_UNSANDBOXED` with Win32 Job Object (`KILL_ON_JOB_CLOSE` + memory/process limits) & POSIX `rlimit`/`killpg`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, verified absolute executable paths, verifiable teardown checks.
7. `backend/services/qa_engine.py` — Structured JUnit XML (`defusedxml`) & strict TAP/structured parsing (immune to stdout spoofing), real `workspace_content_digest`, `application_id` binding, durable persisted evidence store + canonical `evidence_digest` verification across reload, fail-closed untrusted isolation enforcement.
8. `backend/services/repair_service.py` — Removal of hardcoded `"devpilot-super-secret-key"`, MD5 token logic, deterministic security tokens, empty stubs, and silent no-op fallbacks; strengthened AST security & semantic validation (hardcoded secrets, weak crypto, auth bypasses, dangerous calls, qualified class/method preservation, stronger test-weakening checks, security-sensitive regression requirement).
9. `backend/services/code_service.py` — Safe ZIP validation & manual streaming extraction to staging dir before controlled replacement (blocking Zip Slip, symlinks, zip bombs, premature deletion), plus `save_file_content()` re-indexing of vector embeddings and dependency metadata.
10. `backend/rag/vector_store.py` — Add per-file chunk removal/replacement (`remove_file_chunks(repo_id, rel_path)`) to prevent stale embeddings after file edits.
11. `backend/services/agent_service.py` — Remove all default identities (`"developer"`, `"security_lead"`), enforce `AuthenticatedPrincipal` (`HUMAN` + role + explicit review fingerprint) & expiration TTL & `canonical_repo_root` & manifest binding in `validate_approval()`, reject empty patches, require `validation_status == "VALIDATED"` in `approve_repair()`, require `SANDBOX_VALIDATED` + `sandbox_validation_record` binding in both single-file and multi-file real apply, automatic transaction-bound verified rollback (`rollback_application`) on post-apply QA/regression failure, secure `apply_approved_patch()`, remove insecure auth fallback code from `_synthesize_grounded_fallback_patch()`, verify durable QA/regression `evidence_digest` & `application_id` in `is_task_completed_verified()`.
12. `backend/app.py` — Explicit CORS origin allowlist, auth endpoints (`/api/auth/login`, `/api/auth/logout`, `/api/auth/revoke`), server-side `@require_auth` on all sensitive endpoints, strict ID validation (`task_id`, `run_id`, `repo_id`, `model`) returning 400 (no silent `re.sub` stripping), hardened `/api/upload` (filename sanitization + approved repo roots + size limits), concurrency & workload caps, sanitized error responses, `HOST` default `127.0.0.1`.
13. `.env.example` — Document authentication secret/user-store config, CORS origins, upload/repo-root allowlist, and OCI container isolation configuration variables cleanly.

### CI & Legacy Test Alignment Files to Modify (Zero Weakening of Security Checks)
14. `.github/workflows/ci.yml` — Add all 9 security/quality/isolation/integrity CI gates.
15. Existing legacy test fixtures in `tests/` that rely on removed insecure bypasses (specifically: tests calling `save_task(..., validate_history=False)` to create negative tampered fixtures -> switch to direct disk JSON tampering; `tests/test_safe_executor_and_agent.py` calling legacy `apply_approved_patch` without `task_id` -> update to assert bypass rejection and test real workflow; tests calling `approve_task` / `apply_to_real_codebase` without `SANDBOX_VALIDATED` or `AuthenticatedPrincipal` -> supply explicit test `AuthenticatedPrincipal` / run sandbox validation first, preserving 100% of security assertions).

---

## 4. Dependencies & Platform Limitations

### 4.1 Dependencies
- **Minimal, explicitly documented dependencies:**
  - `defusedxml 0.7.1` is already installed locally and will be documented and added to `backend/requirements.txt` for safe JUnit XML parsing (with safe stdlib DTD/entity rejection fallback guard if needed).
  - Cross-process locking uses Python stdlib (`msvcrt` on Windows, `fcntl` on POSIX).
  - Windows Job Objects use Python stdlib `ctypes` (`kernel32.dll`), requiring no extra dependency.
  - Authentication, salted password hashing (`scrypt`/`pbkdf2_hmac`), HMAC-SHA256 tokens, and constant-time comparison use Python stdlib (`hmac`, `hashlib`, `secrets`, `base64`, `json`).
- **CI Security Tooling (installed in CI job only, not runtime):** `flake8`, `pip-audit`, `bandit`.
- **Known Local Dependency Audit Notes:** Local environment has `requests 2.31.0`, `urllib3 2.2.1`, `Jinja2 3.1.3`, and `frontend` uses `vite ^5.4.2`. During Step 9 we will run real vulnerability audits (or document exact offline/tool availability honestly) without blindly upgrading dependencies if upgrades risk breaking changes.

### 4.2 Honest Distinction: Implemented Today vs. Planned vs. Platform-Dependent Limitations
1. **Nothing in this plan is implemented or operational yet:** OCI container isolation, server-side authentication/RBAC, and transaction-bound `application_id` rollback are **planned for Phase 4.2.5** and will NOT be claimed operational until implemented and verified by real test execution.
2. **No Local Container Runtime on Windows Dev Host:** `docker`, `podman`, and `wsl` are NOT installed on this Windows 11 host (`docker=None`, `podman=None`, `wsl --status` exit code `50`). Therefore, once implemented:
   - Live OCI container isolation (`CONTAINER_ISOLATED`) can only execute on hosts with Docker/Podman installed (e.g., GitHub Actions `ubuntu-latest` CI or Docker-enabled workstations).
   - On this Windows 11 host without Docker/Podman, untrusted repository test execution **will fail closed with `ISOLATION_UNAVAILABLE`** — it will never silently fall back to host execution or claim sandboxing.
   - Native Win32 Job Objects (`CreateJobObjectW` + `KILL_ON_JOB_CLOSE`) **will** run locally on this Windows host for explicitly opted-in `TRUSTED_LOCAL` repositories, enforcing detached-child termination and resource limits while honestly reporting `HOST_SUBPROCESS_UNSANDBOXED`.
3. **Non-Transactional OS Filesystem:** Multi-file patching provides pre-write `application_id` transaction manifests, pre-replacement `touched_files` tracking, and byte-verified compensating rollback; it cannot provide kernel-level multi-file atomic commit across abrupt power loss (post-crash recovery uses the persisted transaction manifest).
4. **Local-Host Threat Model:** Local HMAC/SHA-256 digests and server-side local auth enforce strong API/service trust boundaries, but cannot defend against a root/administrator attacker who already has unrestricted read/write access to host memory, environment variables, and disk.
5. **No Git Repository Initialized:** The workspace has no `.git` directory; per strict execution rules, Git history will NOT be created or altered.

---

## 5. Exact Implementation Sequence (Pending Approval)

1. **Stage 1 (Step 1 Foundation):** Create `backend/services/auth_service.py` (fail-closed credential/session auth, salted password hashing, HMAC-SHA256 expiring tokens, persistent server-side revocation store, RBAC engine, `HUMAN` vs `SERVICE` separation, Flask decorators).
2. **Stage 2 (Step 6):** Harden `backend/services/task_state_manager.py` (v2 audit hash with `timestamp_iso` + `authenticated_actor`, cross-process `msvcrt`/`fcntl` file locking, strict version equality, remove public `validate_history=False`, tighten `VALID_TRANSITIONS` + `PARTIALLY_APPLIED`, verified reads).
3. **Stage 3 (Step 3):** Harden `backend/services/patch_engine.py` (pre-write `application_id` + `<snapshot_dir>/<application_id>/transaction_manifest.json`, fail-closed `expected_before_sha256` on disappeared files, pre-replacement `touched_files` rollback tracking, exact-transaction verified rollback only, strict `task_id`/`application_id`/SHA-256 validation, mandatory fingerprint/manifest authorization).
4. **Stage 4 (Step 4 & Step 5):** Harden `backend/services/safe_executor.py` (`OCIContainerBackend` + mandatory flag policy + fail-closed `ISOLATION_UNAVAILABLE` + segregated `TRUSTED_LOCAL` Win32 Job Objects / POSIX `rlimit` + `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` + verified absolute executables) and `backend/services/qa_engine.py` (JUnit XML via `defusedxml` + strict structured parsing + real `workspace_content_digest` + `application_id` binding + durable evidence store & `evidence_digest` verification).
5. **Stage 5 (Step 7 — Supporting Services):** Harden `backend/rag/vector_store.py`, `backend/services/code_service.py` (safe ZIP validation/staging/replacement + save re-indexing), and `backend/services/repair_service.py` (remove hardcoded secrets/MD5/insecure fallbacks + deep AST security & semantic validation).
6. **Stage 6 (Step 1, Step 2, Step 7 — Orchestrator & API):** Harden `backend/services/agent_service.py` (remove default identities, enforce `AuthenticatedPrincipal` `HUMAN` + RBAC + explicit review fingerprint + TTL + `canonical_repo_root` + manifest + non-empty patch, strict `VALIDATED` repair approval, strict `SANDBOX_VALIDATED` + sandbox fingerprint binding for single & multi-file real apply, automatic `application_id`-bound byte-verified rollback on post-apply QA/regression failure, critical `PARTIALLY_APPLIED` handling on rollback failure, secure `apply_approved_patch()`, durable evidence + `application_id` verification) and `backend/app.py` (CORS allowlist, `/api/auth/*`, `@require_auth`, strict ID validation, hardened `/api/upload`, concurrency/size/workload limits, sanitized errors, `127.0.0.1` default host) + `.env.example`.
7. **Stage 7 (Step 8 & Legacy Alignment):** Create `backend/tests/security/test_phase_4_2_5_trust_boundary.py` (all 19 Workflows A–S + full auth/OCI/fault-injection matrices, accurately labeled by test category) and align legacy test fixtures in `tests/` (without weakening any security check).
8. **Stage 8 (Step 9):** Update `.github/workflows/ci.yml` with all 9 security/quality/isolation/integrity gates and update `backend/requirements.txt` (`defusedxml`, plus audit check).
9. **Stage 9 (Step 10 Verification & Reporting):** Run full backend pytest suite, new Phase 4.2.5 trust-boundary suite, sample project tests, frontend production build, local secret/static/dependency checks, verify historical benchmark SHA-256 integrity, and produce honest `PHASE_4_2_5_SECURITY_REMEDIATION_REPORT.md`.
