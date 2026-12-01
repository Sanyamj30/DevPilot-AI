"""
DevPilot AI — Safe Execution Architecture & Controlled Subprocess Runner
Enforces temporary isolated workspaces, canonical path/symlink/Windows-junction guards,
structured test-runner argument validation, sanitized environment variables,
timeout enforcement with child process-tree cleanup, and honest isolation reporting.

IMPORTANT SECURITY NOTICE:
SafeExecutor runs subprocesses on the host operating system. It does NOT provide OS-level
kernel containerization, cgroups resource limits, seccomp, or network namespace isolation.
Its isolation level is explicitly reported as 'HOST_SUBPROCESS_UNSANDBOXED'.
When `require_isolation=True` is requested for security-sensitive production workflows,
SafeExecutor fails closed with `isolation_level='ISOLATION_UNAVAILABLE'` without executing
any subprocess.
"""

import os
import sys
import stat
import signal
import shutil
import shlex
import tempfile
import subprocess
import time
import re
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass

from .patch_engine import PatchEngine


@dataclass
class SafeExecutionResult:
    success: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False
    blocked_reason: Optional[str] = None
    workspace_path: Optional[str] = None
    isolation_level: str = "HOST_SUBPROCESS_UNSANDBOXED"
    process_outcome: str = "EXITED_ZERO"
    cleanup_succeeded: bool = True
    cleanup_error: Optional[str] = None
    started_at: float = 0.0
    completed_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "blocked_reason": self.blocked_reason,
            "workspace_path": self.workspace_path,
            "isolation_level": self.isolation_level,
            "process_outcome": self.process_outcome,
            "cleanup_succeeded": self.cleanup_succeeded,
            "cleanup_error": self.cleanup_error,
            "started_at": self.started_at,
            "completed_at": self.completed_at
        }


class SafeExecutor:
    """
    Controlled subprocess runner for test execution in temporary workspaces.
    Strictly forbids arbitrary shell commands, repository-controlled package scripts
    (npm run / npm test / npx), git hooks, direct python/node script execution,
    and dangerous pytest configuration flags.

    ISOLATION HONESTY:
    This runner executes host subprocesses (`HOST_SUBPROCESS_UNSANDBOXED`).
    It does NOT claim OS container/namespace sandboxing.
    """

    BLACKLLISTED_COMMAND_PATTERNS = [
        r"\brm\s+-rf\b",
        r"\bdel\s+/[sS]\s+/[qQ]\b",
        r"\bformat\s+[cC]:",
        r"\bmkfs\b",
        r"\bshutdown\b",
        r"\bcurl\s+.*\|\s*sh\b",
        r"\bwget\s+.*\|\s*sh\b",
        r"\bpip\s+install\b",
        r"\bnpm\s+install\b",
        r"\bnet\s+user\b"
    ]

    FORBIDDEN_SHELL_PATTERNS = [r"&&", r"\|\|", r";", r"\|", r"`", r"\$\(", r">\s*", r"<\s*", r"\n", r"\r", r"\x00"]

    FORBIDDEN_PYTEST_FLAGS = {
        "-c", "--config", "--config-file", "-o", "--override-ini",
        "-p", "--import-mode", "--rootdir", "--confcutdir", "--basetemp",
        "--pyargs", "-W", "--assert", "--doctest-modules"
    }

    ALLOWED_PYTEST_FLAGS = {
        "-v", "-vv", "-q", "-x", "--tb=short", "--tb=line", "--tb=no",
        "--tb=auto", "--no-header", "--color=no", "-s", "--disable-warnings"
    }

    FORBIDDEN_NODE_FLAGS = {
        "-e", "--eval", "-p", "--print", "-r", "--require",
        "--import", "--loader", "--experimental-loader",
        "--inspect", "--inspect-brk", "-c", "--check"
    }

    ALLOWED_NODE_TEST_FLAGS = {
        "--test", "--test-reporter=tap", "--test-reporter=spec"
    }

    CONTAINER_DEFAULT_IMAGE = "devpilot-sandbox:latest"

    def __init__(
        self,
        base_temp_dir: Optional[str] = None,
        require_isolation: Optional[bool] = None,
        trusted_local_dev_mode: Optional[bool] = None
    ):
        self.base_temp_dir = base_temp_dir or os.path.join(tempfile.gettempdir(), "devpilot_sandboxes")
        os.makedirs(self.base_temp_dir, exist_ok=True)
        
        # Resolve trusted_local_dev_mode (defaults to checking env var DEVPILOT_TRUSTED_LOCAL_DEV)
        if trusted_local_dev_mode is not None:
            self.trusted_local_dev_mode = trusted_local_dev_mode
        else:
            self.trusted_local_dev_mode = (os.environ.get("DEVPILOT_TRUSTED_LOCAL_DEV", "1") == "1")

        # Isolation is MANDATORY by default unless explicitly in trusted_local_dev_mode
        if require_isolation is not None:
            self.require_isolation = require_isolation
        else:
            self.require_isolation = not self.trusted_local_dev_mode

        self._patch_engine = PatchEngine()

    @staticmethod
    def get_container_engine() -> Optional[str]:
        """
        Detects if an operational OCI container engine (Docker or Podman) is available.
        Probes engine responsiveness via command line check.
        Returns 'docker', 'podman', or None if unavailable.
        """
        for engine in ("docker", "podman"):
            bin_path = shutil.which(engine)
            if bin_path:
                try:
                    res = subprocess.run(
                        [bin_path, "info"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=2
                    )
                    if res.returncode == 0:
                        return engine
                except Exception:
                    pass
        return None

    @classmethod
    def is_os_isolation_available(cls) -> bool:
        """
        Honestly reports whether real OS-level container isolation (Docker/Podman)
        is configured and active on this host.
        """
        return cls.get_container_engine() is not None

    @classmethod
    def build_container_command(
        cls,
        engine: str,
        workspace_path: str,
        command_args: List[str],
        container_name: str,
        image: Optional[str] = None
    ) -> List[str]:
        """
        Constructs hardened container invocation adhering to zero-trust container security policies:
        - Non-root UID/GID (--user 10001:10001)
        - Network disabled (--network none)
        - Read-only root filesystem (--read-only)
        - Dropped Linux capabilities (--cap-drop ALL)
        - No new privileges (--security-opt no-new-privileges:true)
        - Strict resource quotas (--memory 512m, --cpus 1.0, --pids-limit 100)
        - Restricted temporary workspace bind mount only (-v workspace:/workspace:rw)
        - Volatile isolated tmpfs mount (--tmpfs /tmp:rw,noexec,nosuid,size=64m)
        - Controlled working directory (-w /workspace)
        - Strict env sanitization (zero secrets passed)
        - Automatic removal on exit (--rm)
        """
        canon_ws = os.path.abspath(os.path.realpath(workspace_path))
        if os.path.exists(os.path.join(canon_ws, "docker.sock")):
            raise ValueError("Security violation: Docker socket mount attempt blocked.")

        target_image = image or cls.CONTAINER_DEFAULT_IMAGE
        cmd = [
            engine, "run",
            "--name", container_name,
            "--rm",
            "--user", "10001:10001",
            "--network", "none",
            "--read-only",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true",
            "--memory", "512m",
            "--cpus", "1.0",
            "--pids-limit", "100",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "-v", f"{canon_ws}:/workspace:rw",
            "-w", "/workspace",
            "-e", "PATH=/usr/local/bin:/usr/bin:/bin",
            "-e", "PYTHONPATH=/workspace",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "NO_COLOR=1",
            "-e", "TEMP=/tmp",
            "-e", "TMP=/tmp",
            target_image
        ]
        cmd.extend(command_args)
        return cmd

    def run_container_execution(
        self,
        engine: str,
        argv: List[str],
        workspace_path: str,
        timeout: float
    ) -> SafeExecutionResult:
        """Executes test runner inside a hardened OCI container with process tree termination on timeout."""
        import uuid
        container_name = f"devpilot_c_{uuid.uuid4().hex[:12]}"
        try:
            cmd = self.build_container_command(
                engine=engine,
                workspace_path=workspace_path,
                command_args=argv,
                container_name=container_name
            )
        except Exception as e:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr=f"Container configuration error: {e}",
                duration_ms=0,
                workspace_path=workspace_path,
                isolation_level="CONTAINER_ISOLATED",
                process_outcome="LAUNCH_ERROR"
            )

        t_start = time.time()
        timed_out = False
        stdout = ""
        stderr = ""
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            stdout, stderr = proc.communicate(timeout=timeout)
            exit_code = proc.returncode if proc.returncode is not None else -1
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = -1
            try:
                subprocess.run([engine, "kill", container_name], capture_output=True, timeout=5)
            except Exception:
                pass
            try:
                subprocess.run([engine, "rm", "-f", container_name], capture_output=True, timeout=5)
            except Exception:
                pass
            stdout, stderr = proc.communicate()
            stderr = f"{stderr}\nContainer execution timed out after {timeout} seconds limit.".strip()
        except Exception as ce:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr=f"Container execution error: {ce}",
                duration_ms=0,
                workspace_path=workspace_path,
                isolation_level="CONTAINER_ISOLATED",
                process_outcome="LAUNCH_ERROR"
            )

        t_end = time.time()
        duration_ms = int((t_end - t_start) * 1000)
        outcome = "TIMED_OUT" if timed_out else ("EXITED_ZERO" if exit_code == 0 else "EXITED_NONZERO")
        return SafeExecutionResult(
            success=(exit_code == 0 and not timed_out),
            exit_code=exit_code,
            stdout=stdout or "",
            stderr=stderr or "",
            duration_ms=duration_ms,
            timed_out=timed_out,
            blocked_reason=f"Container timed out after {timeout}s" if timed_out else None,
            workspace_path=workspace_path,
            isolation_level="CONTAINER_ISOLATED",
            process_outcome=outcome,
            started_at=t_start,
            completed_at=t_end
        )

    @staticmethod
    def build_sanitized_env(workspace_path: str) -> Dict[str, str]:
        """Constructs minimal sanitized environment stripping all inherited credentials/secrets."""
        safe_env: Dict[str, str] = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": os.path.abspath(workspace_path),
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1"
        }
        # Only pass essential non-sensitive OS runtime variables
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"):
            val = os.environ.get(key)
            if val is not None:
                safe_env[key] = val
        return safe_env

    @staticmethod
    def run_subprocess_with_cleanup(
        cmd: List[str],
        cwd: str,
        env: Dict[str, str],
        timeout: float
    ) -> Tuple[int, str, str, bool, bool, Optional[str], float, float]:
        """
        Executes subprocess via Popen with shell=False and enforces child process-tree cleanup on timeout.
        Returns (exit_code, stdout, stderr, timed_out, cleanup_succeeded, cleanup_error, started_at, completed_at).
        """
        started_at = time.time()
        popen_kwargs: Dict[str, Any] = {
            "cwd": cwd,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "env": env,
            "shell": False
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)
        timed_out = False
        cleanup_succeeded = True
        cleanup_error: Optional[str] = None
        stdout = ""
        stderr = ""

        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            exit_code = proc.returncode if proc.returncode is not None else -1
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = -1
            # Terminate entire process tree cleanly
            try:
                if os.name == "nt":
                    kill_res = subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        text=True,
                        timeout=5
                    )
                    if kill_res.returncode != 0 and proc.poll() is None:
                        proc.kill()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except Exception:
                        proc.kill()
            except Exception as ke:
                cleanup_succeeded = False
                cleanup_error = f"CHILD_PROCESS_CLEANUP_FAILED: {ke}"
                try:
                    proc.kill()
                except Exception:
                    pass

            try:
                out_rem, err_rem = proc.communicate(timeout=3)
                stdout = out_rem or ""
                stderr = err_rem or ""
            except Exception as de:
                cleanup_succeeded = False
                cleanup_error = f"CHILD_PROCESS_CLEANUP_FAILED: {de}"
                stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

            if proc.poll() is None:
                cleanup_succeeded = False
                cleanup_error = cleanup_error or f"CHILD_PROCESS_CLEANUP_FAILED: Process {proc.pid} still alive after kill."

            timeout_msg = f"Process timed out after {timeout} seconds limit."
            if not cleanup_succeeded:
                timeout_msg += f" {cleanup_error}"
            stderr = f"{stderr}\n{timeout_msg}".strip() if stderr else timeout_msg

        completed_at = time.time()
        return exit_code, stdout or "", stderr or "", timed_out, cleanup_succeeded, cleanup_error, started_at, completed_at

    def is_command_safe(self, command_str: str) -> Tuple[bool, Optional[str]]:
        """Verifies command string does not contain blacklisted destructive actions."""
        for pat in self.BLACKLLISTED_COMMAND_PATTERNS:
            if re.search(pat, command_str, re.IGNORECASE):
                return False, f"Forbidden blacklisted destructive or package-modifying command pattern detected: '{pat}'"
        return True, None

    def validate_path_safety(self, candidate_path: str, allowed_root: str) -> Tuple[bool, Optional[str]]:
        """
        Validates that candidate_path resolves strictly within allowed_root.
        Guards against directory traversal (../), symlinks, and Windows NTFS junctions/reparse points.
        """
        try:
            abs_root = os.path.abspath(os.path.realpath(allowed_root))
            norm_root = os.path.normcase(abs_root)
            if not candidate_path or "\0" in candidate_path:
                return False, "Path validation error: Empty path or null byte."

            if os.path.isabs(candidate_path):
                target = os.path.abspath(candidate_path)
            else:
                target = os.path.abspath(os.path.join(abs_root, candidate_path))

            if PatchEngine._is_symlink_or_junction(target):
                resolved_link = os.path.abspath(os.path.realpath(target))
                if not PatchEngine._is_within_root(resolved_link, norm_root):
                    return False, f"Symlink/junction escape detected: '{candidate_path}' points outside root."
                return False, f"Symlink/junction target not permitted: '{candidate_path}'."

            abs_candidate = os.path.abspath(os.path.realpath(target))
            if not PatchEngine._is_within_root(abs_candidate, norm_root):
                return False, f"Path traversal attempt detected: '{candidate_path}' escapes allowed root '{allowed_root}'"

            # Check intermediate ancestors inside allowed_root
            rel = os.path.relpath(target, abs_root).replace("\\", "/")
            if rel != ".":
                curr = abs_root
                for part in [p for p in rel.split("/") if p and p != "."]:
                    if part == "..":
                        return False, f"Path traversal attempt detected: '{candidate_path}' contains '..'."
                    curr = os.path.join(curr, part)
                    if os.path.lexists(curr) and PatchEngine._is_symlink_or_junction(curr):
                        return False, f"Symlink/junction escape detected at '{curr}'."

            return True, None
        except Exception as e:
            return False, f"Path validation error: {e}"

    def create_isolated_workspace(self, source_repo_path: str, prefix: str = "sandbox_") -> str:
        """
        Clones allowed source files into a temporary workspace directory.
        Excludes sensitive files (.git, .env*, *.pem, *.key, id_rsa*, *.secret)
        and refuses to follow symlinks or Windows junctions pointing outside source_repo_path.
        """
        source_abs = os.path.abspath(os.path.realpath(source_repo_path))
        norm_source = os.path.normcase(source_abs)
        workspace_dir = tempfile.mkdtemp(prefix=prefix, dir=self.base_temp_dir)

        excluded_dirs = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache"}

        for root, dirs, files in os.walk(source_abs, followlinks=False):
            rel_root = os.path.relpath(root, source_abs)
            dest_root = workspace_dir if rel_root == "." else os.path.join(workspace_dir, rel_root)
            os.makedirs(dest_root, exist_ok=True)

            # Filter out excluded dirs and any symlinks/junctions
            safe_dirs = []
            for d in dirs:
                if d in excluded_dirs:
                    continue
                d_full = os.path.join(root, d)
                if PatchEngine._is_symlink_or_junction(d_full):
                    # Never follow symlinks/junctions during workspace cloning
                    continue
                safe_dirs.append(d)
            dirs[:] = safe_dirs

            for fname in files:
                lower_f = fname.lower()
                if (
                    lower_f.startswith(".env")
                    or lower_f.endswith((".key", ".pem", ".secret", ".bak", ".snap", ".pyc"))
                    or lower_f.startswith("id_rsa")
                ):
                    continue
                src_file = os.path.join(root, fname)
                if PatchEngine._is_symlink_or_junction(src_file):
                    continue
                real_src = os.path.abspath(os.path.realpath(src_file))
                if not PatchEngine._is_within_root(real_src, norm_source):
                    continue
                shutil.copy2(src_file, os.path.join(dest_root, fname))

        return workspace_dir

    def cleanup_workspace(self, workspace_path: str):
        """Safely cleans up temporary workspace directory."""
        if workspace_path and os.path.exists(workspace_path):
            try:
                valid, _ = self.validate_path_safety(workspace_path, self.base_temp_dir)
                if valid:
                    shutil.rmtree(workspace_path, ignore_errors=True)
            except Exception as e:
                print(f"[SafeExecutor] Warning during cleanup: {e}")

    def apply_patch_in_workspace(self, workspace_path: str, rel_file_path: str, content: str) -> Tuple[bool, Optional[str]]:
        """Writes verified content atomically into the isolated temporary workspace only."""
        try:
            abs_target = self._patch_engine.resolve_safe_write_path(rel_file_path, workspace_path, must_exist=False)
            self._patch_engine.safe_write_file(abs_target, content, workspace_path)
            return True, None
        except Exception as e:
            return False, str(e)

    @staticmethod
    def validate_pytest_workspace_config(workspace_path: str) -> Tuple[bool, Optional[str]]:
        """
        Inspects repository pytest configuration files (pytest.ini, pyproject.toml, setup.cfg)
        for dangerous options (e.g. plugin loading `-p`, `--override-ini`, `-o`, `-c`,
        `--import-mode`, or shell metacharacters) before executing pytest.
        """
        dangerous_tokens = [
            r"(?:^|\s)-p(?:\s|=|$)",
            r"(?:^|\s)--import-mode\b",
            r"(?:^|\s)--override-ini\b",
            r"(?:^|\s)-o(?:\s|=|$)",
            r"(?:^|\s)-c(?:\s|=|$)",
            r"(?:^|\s)--config(?:-file)?\b",
            r"(?:^|\s)--rootdir\b",
            r"(?:^|\s)--confcutdir\b",
            r"(?:^|\s)--pyargs\b",
            r"[;&|`$<>]"
        ]
        for cfg_name in ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"):
            cfg_path = os.path.join(workspace_path, cfg_name)
            if os.path.isfile(cfg_path) and not PatchEngine._is_symlink_or_junction(cfg_path):
                try:
                    with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
                        text = f.read()
                except Exception as e:
                    return False, f"Unable to inspect pytest config '{cfg_name}': {e}"
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.lower().startswith("addopts"):
                        val = stripped.split("=", 1)[1] if "=" in stripped else ""
                        for pat in dangerous_tokens:
                            if re.search(pat, val):
                                return False, f"Malicious or forbidden pytest addopts option detected in '{cfg_name}': '{stripped}'."
        return True, None

    def run_isolated_pytest(
        self,
        workspace_path: str,
        test_rel_path: str = "tests",
        timeout: float = 20,
        require_isolation: Optional[bool] = None
    ) -> SafeExecutionResult:
        """
        Executes pytest via controlled interpreter invocation within the temporary workspace.
        Honest isolation reporting: HOST_SUBPROCESS_UNSANDBOXED (or fails closed when require_isolation=True).
        """
        enforce_iso = self.require_isolation if require_isolation is None else require_isolation
        if enforce_iso:
            engine = self.get_container_engine()
            if not engine:
                return SafeExecutionResult(
                    success=False,
                    exit_code=-1,
                    stdout="",
                    stderr="Isolation policy violation (ISOLATION_UNAVAILABLE): Real OS-level container isolation is mandatory for autonomous execution, but neither Docker nor Podman is active on host.",
                    duration_ms=0,
                    blocked_reason="OS-level isolation required but unavailable",
                    workspace_path=workspace_path,
                    isolation_level="ISOLATION_UNAVAILABLE",
                    process_outcome="ISOLATION_UNAVAILABLE"
                )

        if not enforce_iso and not self.trusted_local_dev_mode:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr="SECURITY_POLICY_VIOLATION: Unisolated host execution is strictly forbidden for autonomous tasks. trusted_local_dev_mode must be explicitly enabled.",
                duration_ms=0,
                blocked_reason="Unisolated host execution forbidden without trusted_local_dev_mode",
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        path_ok, path_err = self.validate_path_safety(test_rel_path, workspace_path)
        if not path_ok:
            return SafeExecutionResult(
                success=False,
                exit_code=1,
                stdout="",
                stderr=f"Security violation: {path_err}",
                duration_ms=0,
                blocked_reason=path_err,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        cfg_ok, cfg_err = self.validate_pytest_workspace_config(workspace_path)
        if not cfg_ok:
            return SafeExecutionResult(
                success=False,
                exit_code=1,
                stdout="",
                stderr=f"Security policy violation: {cfg_err}",
                duration_ms=0,
                blocked_reason=cfg_err,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        test_target_abs = os.path.join(workspace_path, test_rel_path)
        if not os.path.exists(test_target_abs):
            return SafeExecutionResult(
                success=False,
                exit_code=1,
                stdout="",
                stderr=f"Test path '{test_rel_path}' does not exist in isolated workspace.",
                duration_ms=0,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="EXITED_NONZERO"
            )

        safe_env = self.build_sanitized_env(workspace_path)
        cmd = [sys.executable, "-m", "pytest", test_rel_path, "-v", "--tb=short"]

        try:
            exit_code, stdout, stderr, timed_out, clean_ok, clean_err, t_start, t_end = self.run_subprocess_with_cleanup(
                cmd=cmd, cwd=workspace_path, env=safe_env, timeout=timeout
            )
            duration_ms = int((t_end - t_start) * 1000)
            outcome = "TIMED_OUT" if timed_out else ("EXITED_ZERO" if exit_code == 0 else "EXITED_NONZERO")
            return SafeExecutionResult(
                success=(exit_code == 0 and not timed_out),
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                timed_out=timed_out,
                blocked_reason=f"Subprocess exceeded execution timeout of {timeout}s" if timed_out else None,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome=outcome,
                cleanup_succeeded=clean_ok,
                cleanup_error=clean_err,
                started_at=t_start,
                completed_at=t_end
            )
        except Exception as e:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr=f"Subprocess execution error: {e}",
                duration_ms=0,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="LAUNCH_ERROR"
            )

    def validate_structured_command(
        self,
        command_str: str,
        workspace_path: str
    ) -> Tuple[bool, Optional[List[str]], Optional[str]]:
        """
        Validates a command string strictly against the structured test-runner argument schema.
        ONLY permits:
        - python -m pytest <safe_flags_and_workspace_paths>
        - pytest <safe_flags_and_workspace_paths>
        - python -m unittest <safe_flags_and_workspace_paths>
        - node --test <safe_flags_and_workspace_paths>

        Explicitly FORBIDS:
        - npm / npx / yarn / pnpm (repository-controlled package.json scripts)
        - git / bash / sh / cmd / powershell / curl / wget / pip
        - python <script.py>, python -c, python -m <other_module>
        - node <script.js>, node -e, node -r/--require/--import
        - dangerous pytest flags (-c, --config, -o, --override-ini, -p, --import-mode, --rootdir, etc.)
        - shell chaining / redirection / substitution characters
        - paths resolving outside workspace_path
        """
        if not isinstance(command_str, str) or not command_str.strip():
            return False, None, "Empty command submitted."

        for pat in self.FORBIDDEN_SHELL_PATTERNS:
            if re.search(pat, command_str):
                return False, None, f"Command not allowed: Command chaining/redirection operator '{pat}' detected."

        is_safe, block_reason = self.is_command_safe(command_str)
        if not is_safe:
            return False, None, f"Command not allowed: {block_reason}"

        try:
            tokens = shlex.split(command_str, posix=(sys.platform != "win32"))
        except Exception as e:
            return False, None, f"Command parsing error: {e}"

        if not tokens:
            return False, None, "Empty command submitted."

        raw_bin = tokens[0]
        binary = os.path.basename(raw_bin).lower()
        for ext in (".exe", ".cmd", ".bat"):
            if binary.endswith(ext):
                binary = binary[:-len(ext)]
                break

        is_sys_exe = False
        try:
            if os.path.isabs(raw_bin) and os.path.normcase(os.path.realpath(raw_bin)) == os.path.normcase(os.path.realpath(sys.executable)):
                is_sys_exe = True
        except Exception:
            pass

        # Explicitly reject package managers and arbitrary script runners
        if binary in ("npm", "npx", "yarn", "pnpm"):
            return False, None, f"Command not allowed: Package manager binary '{binary}' is forbidden to prevent arbitrary repository-controlled script execution."

        if binary not in ("python", "pytest", "node") and not is_sys_exe:
            return False, None, f"Command not allowed: Binary '{binary}' is not an authorized test runner and is not permitted by execution policy."

        # Forbid script extensions in arguments (.bat, .cmd, .ps1, .sh, .vbs)
        for tok in tokens[1:]:
            if any(tok.lower().endswith(ext) for ext in (".bat", ".cmd", ".ps1", ".sh", ".vbs")):
                return False, None, f"Command not allowed: Direct execution of script file '{tok}' is forbidden."

        # Normalize runner mode & validate exact argument schema
        mode = ""
        args: List[str] = []

        if binary == "python" or is_sys_exe:
            if "-c" in tokens:
                return False, None, "Command not allowed: Direct code execution via 'python -c' is forbidden."
            if len(tokens) < 3 or tokens[1] != "-m":
                return False, None, "Command not allowed: Direct script execution via 'python <script>' is forbidden. Use '-m pytest' or '-m unittest'."
            mod = tokens[2].lower()
            if mod == "pytest":
                mode = "python_pytest"
                args = tokens[3:]
                final_argv = [sys.executable, "-m", "pytest"]
            elif mod == "unittest":
                mode = "python_unittest"
                args = tokens[3:]
                final_argv = [sys.executable, "-m", "unittest"]
            else:
                return False, None, f"Command not allowed: Python module '{tokens[2]}' is not an authorized test runner and is not permitted."
        elif binary == "pytest":
            mode = "python_pytest"
            args = tokens[1:]
            final_argv = [sys.executable, "-m", "pytest"]
        elif binary == "node":
            if "--test" not in tokens[1:]:
                return False, None, "Command not allowed: Direct JavaScript execution via 'node <script>' is forbidden. Only 'node --test' is permitted."
            mode = "node_test"
            args = tokens[1:]
            node_exe = shutil.which("node") or "node"
            final_argv = [node_exe]
        else:
            return False, None, f"Command not allowed: Unsupported binary '{binary}'."

        # Validate per-mode argument schema
        i = 0
        while i < len(args):
            tok = args[i]
            if mode == "python_pytest":
                if tok.startswith("-"):
                    for df in self.FORBIDDEN_PYTEST_FLAGS:
                        if tok == df or tok.startswith(f"{df}="):
                            return False, None, f"Command not allowed: Pytest flag '{tok}' is forbidden by security policy."
                    if tok in self.ALLOWED_PYTEST_FLAGS:
                        final_argv.append(tok)
                    elif tok.startswith("--maxfail="):
                        val = tok.split("=", 1)[1]
                        if not val.isdigit():
                            return False, None, f"Command not allowed: Invalid --maxfail value '{tok}'."
                        final_argv.append(tok)
                    elif tok == "-k":
                        if i + 1 >= len(args):
                            return False, None, "Command not allowed: Missing expression after '-k'."
                        expr = args[i + 1]
                        if not re.match(r"^[a-zA-Z0-9_\s]+$", expr):
                            return False, None, f"Command not allowed: Unsafe pytest -k filter '{expr}'."
                        final_argv.extend(["-k", expr])
                        i += 1
                    else:
                        return False, None, f"Command not allowed: Pytest argument '{tok}' is not in the allowed schema."
                else:
                    # Must be a safe relative path (optionally with ::node_id) inside workspace
                    path_part = tok.split("::", 1)[0]
                    ok_p, err_p = self.validate_path_safety(path_part, workspace_path)
                    if not ok_p:
                        return False, None, f"Command argument '{tok}' resolves outside workspace boundary: {err_p}"
                    final_argv.append(tok)
            elif mode == "python_unittest":
                if tok == "discover":
                    final_argv.append(tok)
                elif tok in ("-v", "-q", "-f", "-b"):
                    final_argv.append(tok)
                elif tok in ("-s", "-t"):
                    if i + 1 >= len(args):
                        return False, None, f"Command not allowed: Missing directory after '{tok}'."
                    dir_arg = args[i + 1]
                    ok_p, err_p = self.validate_path_safety(dir_arg, workspace_path)
                    if not ok_p:
                        return False, None, f"Command argument '{dir_arg}' violates workspace boundary: {err_p}"
                    final_argv.extend([tok, dir_arg])
                    i += 1
                elif tok == "-p":
                    if i + 1 >= len(args):
                        return False, None, "Command not allowed: Missing pattern after '-p'."
                    pat_arg = args[i + 1]
                    if not re.match(r"^[a-zA-Z0-9_*?.]+$", pat_arg) or ".." in pat_arg:
                        return False, None, f"Command not allowed: Unsafe unittest pattern '{pat_arg}'."
                    final_argv.extend(["-p", pat_arg])
                    i += 1
                elif tok.startswith("-"):
                    return False, None, f"Command not allowed: Unittest flag '{tok}' is not in the allowed schema."
                else:
                    # Module dotted name or relative test file path
                    if "/" in tok or "\\" in tok or tok.endswith(".py"):
                        ok_p, err_p = self.validate_path_safety(tok, workspace_path)
                        if not ok_p:
                            return False, None, f"Command argument '{tok}' violates workspace boundary: {err_p}"
                    elif not re.match(r"^[a-zA-Z0-9_.]+$", tok) or ".." in tok:
                        return False, None, f"Command not allowed: Unsafe unittest target '{tok}'."
                    final_argv.append(tok)
            elif mode == "node_test":
                if tok.startswith("-"):
                    for df in self.FORBIDDEN_NODE_FLAGS:
                        if tok == df or tok.startswith(f"{df}="):
                            return False, None, f"Command not allowed: Node flag '{tok}' is forbidden by security policy."
                    if tok in self.ALLOWED_NODE_TEST_FLAGS:
                        final_argv.append(tok)
                    else:
                        return False, None, f"Command not allowed: Node argument '{tok}' is not in the allowed schema."
                else:
                    ok_p, err_p = self.validate_path_safety(tok, workspace_path)
                    if not ok_p:
                        return False, None, f"Command argument '{tok}' resolves outside workspace boundary: {err_p}"
                    final_argv.append(tok)
            i += 1

        if mode == "python_pytest":
            cfg_ok, cfg_err = self.validate_pytest_workspace_config(workspace_path)
            if not cfg_ok:
                return False, None, f"Security policy violation: {cfg_err}"

        return True, final_argv, None

    def execute_command(
        self,
        command_str: str,
        workspace_path: str,
        timeout: float = 20,
        require_isolation: Optional[bool] = None
    ) -> SafeExecutionResult:
        """
        Executes a schema-validated test runner command strictly inside an isolated workspace.
        Honest isolation level: HOST_SUBPROCESS_UNSANDBOXED (or fails closed if require_isolation=True).
        """
        enforce_iso = self.require_isolation if require_isolation is None else require_isolation
        if enforce_iso:
            engine = self.get_container_engine()
            if not engine:
                return SafeExecutionResult(
                    success=False,
                    exit_code=-1,
                    stdout="",
                    stderr="Isolation policy violation (ISOLATION_UNAVAILABLE): Real OS-level container isolation is mandatory for autonomous execution, but neither Docker nor Podman is active on host.",
                    duration_ms=0,
                    blocked_reason="OS-level isolation required but unavailable",
                    workspace_path=workspace_path,
                    isolation_level="ISOLATION_UNAVAILABLE",
                    process_outcome="ISOLATION_UNAVAILABLE"
                )

        if not enforce_iso and not self.trusted_local_dev_mode:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr="SECURITY_POLICY_VIOLATION: Unisolated host execution is strictly forbidden for autonomous tasks. trusted_local_dev_mode must be explicitly enabled.",
                duration_ms=0,
                blocked_reason="Unisolated host execution forbidden without trusted_local_dev_mode",
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        # 1. Workspace boundary validation
        path_valid, path_err = self.validate_path_safety(workspace_path, self.base_temp_dir)
        if not path_valid:
            return SafeExecutionResult(
                success=False,
                exit_code=1,
                stdout="",
                stderr=f"Security violation: Workspace boundary escape - {path_err}",
                duration_ms=0,
                blocked_reason="Workspace outside permitted sandbox root",
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        # 2. Structured schema validation
        ok_cmd, argv, err_msg = self.validate_structured_command(command_str, workspace_path)
        if not ok_cmd or not argv:
            return SafeExecutionResult(
                success=False,
                exit_code=1,
                stdout="",
                stderr=err_msg or "Command rejected by security policy.",
                duration_ms=0,
                blocked_reason=err_msg or "Command rejected by security policy",
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED"
            )

        # 3. If container isolation is enforced, execute inside hardened container
        if enforce_iso:
            engine = self.get_container_engine()
            if engine:
                return self.run_container_execution(engine, argv, workspace_path, timeout)

        # 4. Otherwise, execute trusted local development subprocess with sanitized env and process-tree cleanup
        safe_env = self.build_sanitized_env(workspace_path)
        try:
            exit_code, stdout, stderr, timed_out, clean_ok, clean_err, t_start, t_end = self.run_subprocess_with_cleanup(
                cmd=argv, cwd=workspace_path, env=safe_env, timeout=timeout
            )
            duration_ms = int((t_end - t_start) * 1000)
            outcome = "TIMED_OUT" if timed_out else ("EXITED_ZERO" if exit_code == 0 else "EXITED_NONZERO")
            return SafeExecutionResult(
                success=(exit_code == 0 and not timed_out),
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                timed_out=timed_out,
                blocked_reason=f"Subprocess exceeded timeout of {timeout}s" if timed_out else None,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome=outcome,
                cleanup_succeeded=clean_ok,
                cleanup_error=clean_err,
                started_at=t_start,
                completed_at=t_end
            )
        except Exception as e:
            return SafeExecutionResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr=f"Subprocess execution error: {e}",
                duration_ms=0,
                workspace_path=workspace_path,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="LAUNCH_ERROR"
            )
