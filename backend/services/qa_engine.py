"""
DevPilot AI — Automated QA and Verification Engine
Detects project test suites, executes ONLY structured test runner configurations
(python_pytest, python_unittest, node_test) with strict argument schemas,
honest isolation reporting (HOST_SUBPROCESS_UNSANDBOXED / fail-closed when OS
isolation is required), child process-tree cleanup, authentic post-execution
evidence records, and framework-specific output parsing (never inferring
passed tests from exit code 0 alone).

Count Accounting Invariant:
- `executed_tests_count = passed_count + failed_count + error_count`
  (counts tests that actually ran to completion with a pass/fail/error verdict).
- `skipped_count` is tracked explicitly and separately so skipped tests never
  inflate `executed_tests_count` or `passed_count`.
- If `executed_tests_count == 0` and `skipped_count > 0`, status is `SKIPPED` (never `PASSED`).
- If output cannot be parsed by the configured framework parser, status is `UNVERIFIED`
  (never `PASSED`).
"""

import os
import sys
import time
import uuid
import json
import hashlib
import re
import shutil
import shlex
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field, asdict

from .safe_executor import SafeExecutor
from .patch_engine import PatchEngine


@dataclass
class TestRunnerConfig:
    """
    Structured test runner configuration replacing unrestricted command strings.
    Allowed modes: 'python_pytest', 'python_unittest', 'node_test'.
    """
    __test__ = False
    mode: str
    target_path: Optional[str] = None
    extra_args: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "target_path": self.target_path,
            "extra_args": list(self.extra_args)
        }


@dataclass
class TestCaseResult:
    __test__ = False
    name: str
    status: str  # "PASSED", "FAILED", "ERROR", "SKIPPED"
    failure_message: Optional[str] = None
    line_number: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QATestReport:
    project_type: str  # "python_pytest", "python_unittest", "node_test", "unknown"
    status: str        # "PASSED", "FAILED", "ERROR", "SKIPPED", "NO_TESTS_FOUND", "UNVERIFIED", "TEST_CONFIGURATION_MISSING", "ENV_DEPENDENCY_UNAVAILABLE", "ISOLATION_UNAVAILABLE", "TIMEOUT", "NOT_CONFIGURED", "BLOCKED"
    exit_code: int
    duration_ms: int
    discovered_tests: List[str]
    executed_tests_count: int
    passed_count: int
    failed_count: int
    error_count: int
    test_cases: List[TestCaseResult]
    stdout: str
    stderr: str
    skipped_count: int = 0
    timed_out: bool = False
    command_executed: str = ""
    verification_notes: str = ""
    task_id: str = ""
    repo_id: str = ""
    patch_fingerprint: str = ""
    evidence_id: str = ""
    timestamp: float = 0.0
    started_at: float = 0.0
    completed_at: float = 0.0
    test_type: str = "TARGETED"
    isolation_level: str = "HOST_SUBPROCESS_UNSANDBOXED"
    process_outcome: str = "EXITED_ZERO"
    runner_config: Dict[str, Any] = field(default_factory=dict)
    working_directory: str = ""
    working_directory_hash: str = ""
    stdout_sha256: str = ""
    stderr_sha256: str = ""
    cleanup_succeeded: bool = True
    cleanup_error: Optional[str] = None
    evidence_schema_version: str = "2.0"
    authentic_execution: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_type": self.project_type,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "discovered_tests": self.discovered_tests,
            "discovered_tests_count": len(self.discovered_tests),
            "executed_tests_count": self.executed_tests_count,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "error_count": self.error_count,
            "skipped_count": self.skipped_count,
            "test_cases": [tc.to_dict() for tc in self.test_cases],
            "stdout": self.stdout,
            "stderr": self.stderr,
            "stdout_sha256": self.stdout_sha256,
            "stderr_sha256": self.stderr_sha256,
            "timed_out": self.timed_out,
            "command_executed": self.command_executed,
            "runner_config": self.runner_config,
            "working_directory": self.working_directory,
            "working_directory_hash": self.working_directory_hash,
            "verification_notes": self.verification_notes,
            "task_id": self.task_id,
            "repo_id": self.repo_id,
            "patch_fingerprint": self.patch_fingerprint,
            "evidence_id": self.evidence_id,
            "timestamp": self.timestamp,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "test_type": self.test_type,
            "isolation_level": self.isolation_level,
            "process_outcome": self.process_outcome,
            "cleanup_succeeded": self.cleanup_succeeded,
            "cleanup_error": self.cleanup_error,
            "evidence_schema_version": self.evidence_schema_version,
            "authentic_execution": self.authentic_execution
        }

    def to_evidence_record(self) -> Dict[str, Any]:
        ts = self.completed_at or self.timestamp or time.time()
        return {
            "evidence_schema_version": self.evidence_schema_version,
            "evidence_id": self.evidence_id or f"qaev_{self.task_id or 'anon'}_{uuid.uuid4().hex[:8]}",
            "task_id": self.task_id,
            "repo_id": self.repo_id,
            "test_type": self.test_type,
            "test_command": self.command_executed,
            "runner_config": self.runner_config,
            "test_framework": self.project_type,
            "working_directory": self.working_directory,
            "working_directory_hash": self.working_directory_hash,
            "started_at": self.started_at,
            "completed_at": self.completed_at or ts,
            "timestamp": ts,
            "discovered_tests_count": len(self.discovered_tests),
            "executed_tests_count": self.executed_tests_count,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "error_count": self.error_count,
            "skipped_count": self.skipped_count,
            "exit_code": self.exit_code,
            "process_outcome": self.process_outcome,
            "stdout_sha256": self.stdout_sha256,
            "stderr_sha256": self.stderr_sha256,
            "isolation_level": self.isolation_level,
            "status": self.status,
            "patch_fingerprint": self.patch_fingerprint,
            "authentic_execution": self.authentic_execution
        }


class QAEngine:
    """
    Automated Testing and Verification Engine for Software Engineering Tasks.
    Supports structured invocations of python_pytest, python_unittest, and node_test ONLY.
    Forbids arbitrary package scripts (npm run / npm test / npx) and raw script execution.
    """

    ALLOWED_TEST_MODES = {"python_pytest", "python_unittest", "node_test"}
    FORBIDDEN_SHELL_CHARS = {";", "&", "|", "`", "$", "(", ")", "<", ">", "\n", "\r", "\x00"}

    def __init__(
        self,
        default_timeout: int = 25,
        require_isolation: Optional[bool] = None,
        trusted_local_dev_mode: Optional[bool] = None
    ):
        self.default_timeout = default_timeout
        if trusted_local_dev_mode is not None:
            self.trusted_local_dev_mode = trusted_local_dev_mode
        else:
            self.trusted_local_dev_mode = (os.environ.get("DEVPILOT_TRUSTED_LOCAL_DEV", "1") == "1")

        if require_isolation is not None:
            self.require_isolation = require_isolation
        else:
            self.require_isolation = not self.trusted_local_dev_mode

        self._executor = SafeExecutor(
            require_isolation=self.require_isolation,
            trusted_local_dev_mode=self.trusted_local_dev_mode
        )
        self._authentic_evidence: Dict[str, str] = {}

    @staticmethod
    def _compute_evidence_digest(ev: Dict[str, Any]) -> str:
        payload = {
            "evidence_id": ev.get("evidence_id"),
            "task_id": ev.get("task_id"),
            "repo_id": ev.get("repo_id"),
            "test_type": ev.get("test_type"),
            "patch_fingerprint": ev.get("patch_fingerprint"),
            "exit_code": ev.get("exit_code"),
            "executed_tests_count": ev.get("executed_tests_count"),
            "passed_count": ev.get("passed_count"),
            "failed_count": ev.get("failed_count"),
            "error_count": ev.get("error_count"),
            "skipped_count": ev.get("skipped_count"),
            "status": ev.get("status"),
            "stdout_sha256": ev.get("stdout_sha256"),
            "stderr_sha256": ev.get("stderr_sha256"),
            "completed_at": ev.get("completed_at")
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    def is_authentic_evidence(self, evidence: Dict[str, Any]) -> bool:
        """Checks whether an evidence dict was authentically produced by a real QAEngine subprocess execution."""
        if not isinstance(evidence, dict):
            return False
        ev_id = evidence.get("evidence_id")
        if not ev_id or ev_id not in self._authentic_evidence:
            return False
        return self._authentic_evidence[ev_id] == self._compute_evidence_digest(evidence)

    def build_runner_argv(
        self,
        runner_config: TestRunnerConfig,
        workspace_dir: str
    ) -> Tuple[bool, Optional[List[str]], Optional[str]]:
        """Builds and validates a controlled subprocess argv from a structured TestRunnerConfig."""
        if not isinstance(runner_config, TestRunnerConfig):
            return False, None, "Runner configuration must be a TestRunnerConfig instance."
        if runner_config.mode not in self.ALLOWED_TEST_MODES:
            return False, None, f"Unsupported test runner mode '{runner_config.mode}'. Allowed: {sorted(list(self.ALLOWED_TEST_MODES))}."

        parts: List[str] = []
        if runner_config.mode == "python_pytest":
            parts = ["python", "-m", "pytest"]
            if runner_config.target_path:
                parts.append(runner_config.target_path)
            parts.extend(runner_config.extra_args or ["-v", "--tb=short"])
        elif runner_config.mode == "python_unittest":
            parts = ["python", "-m", "unittest"]
            if runner_config.extra_args:
                parts.extend(runner_config.extra_args)
            elif runner_config.target_path:
                parts.extend([runner_config.target_path, "-v"])
            else:
                parts.extend(["discover", "-s", ".", "-v"])
        elif runner_config.mode == "node_test":
            parts = ["node", "--test"]
            if runner_config.extra_args:
                parts.extend(runner_config.extra_args)
            if runner_config.target_path:
                parts.append(runner_config.target_path)

        cmd_str = " ".join(shlex.quote(p) for p in parts) if os.name != "nt" else " ".join(parts)
        return self.validate_custom_command(cmd_str, workspace_dir)

    def validate_custom_command(
        self,
        custom_command: Any,
        workspace_dir: str
    ) -> Tuple[bool, Optional[List[str]], Optional[str]]:
        """
        Strictly validates custom test execution commands against the structured runner schema.
        Only allows controlled python -m pytest, python -m unittest, and node --test invocations.
        Rejects npm/npx/yarn/pnpm, git, direct python/node scripts, dangerous pytest flags,
        shell metacharacters, and path escapes outside workspace_dir.
        Returns (is_valid, parsed_tokens, error_message).
        """
        if not isinstance(custom_command, str) or not custom_command.strip():
            return False, None, "Custom command must be a non-empty string."

        for char in self.FORBIDDEN_SHELL_CHARS:
            if char in custom_command:
                return False, None, f"Command contains forbidden shell metacharacter '{char}'."

        ok, argv, err = self._executor.validate_structured_command(custom_command, workspace_dir)
        if not ok or not argv:
            return False, None, err or "Command rejected by security policy."

        # Preserve caller-visible leading token form for existing unit tests inspecting tokens[:3]
        try:
            orig_tokens = shlex.split(custom_command, posix=(os.name != "nt"))
        except Exception:
            orig_tokens = argv

        return True, orig_tokens, None

    def _resolve_exec_argv(self, custom_command: str, workspace_dir: str) -> Tuple[bool, Optional[List[str]], Optional[str]]:
        """Validates and returns concrete executable argv (e.g. sys.executable) for subprocess launch."""
        if not isinstance(custom_command, str) or not custom_command.strip():
            return False, None, "Custom command must be a non-empty string."
        for char in self.FORBIDDEN_SHELL_CHARS:
            if char in custom_command:
                return False, None, f"Command contains forbidden shell metacharacter '{char}'."
        return self._executor.validate_structured_command(custom_command, workspace_dir)

    def detect_project_type(self, root_dir: str) -> str:
        """Identifies project tooling and supported test environment."""
        if not os.path.exists(root_dir):
            return "unknown"

        has_pytest_ini = any(
            os.path.exists(os.path.join(root_dir, f))
            for f in ("pytest.ini", "pyproject.toml", "setup.cfg")
        )
        has_tests_dir = os.path.isdir(os.path.join(root_dir, "tests"))
        has_conftest = os.path.exists(os.path.join(root_dir, "conftest.py")) or os.path.exists(os.path.join(root_dir, "tests", "conftest.py"))

        has_py_files = False
        try:
            for r, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", ".venv", "venv"}]
                if any(f.endswith(".py") for f in files):
                    has_py_files = True
                    break
        except Exception:
            pass

        if has_tests_dir or has_conftest or has_pytest_ini:
            return "python_pytest"
        if has_py_files:
            return "python_unittest"

        if os.path.exists(os.path.join(root_dir, "package.json")):
            return "node_test"

        return "unknown"

    def discover_tests(self, root_dir: str) -> List[str]:
        """Discovers available test files in the repository safely without following escaping symlinks."""
        discovered = []
        if not os.path.exists(root_dir):
            return []

        abs_root = os.path.abspath(os.path.realpath(root_dir))
        ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", "dist", "build"}
        for root, dirs, files in os.walk(abs_root, followlinks=False):
            dirs[:] = [
                d for d in dirs
                if d not in ignore_dirs and not PatchEngine._is_symlink_or_junction(os.path.join(root, d))
            ]
            for f in files:
                full = os.path.join(root, f)
                if PatchEngine._is_symlink_or_junction(full):
                    continue
                if (
                    (f.startswith("test_") and f.endswith(".py"))
                    or f.endswith("_test.py")
                    or f in ("test.js", "test.mjs", "test.cjs")
                    or f.endswith((".test.js", ".test.mjs", ".spec.js"))
                ):
                    rel = os.path.relpath(full, abs_root).replace("\\", "/")
                    discovered.append(rel)

        return sorted(discovered)

    def discover_relevant_tests(
        self,
        root_dir: str,
        target_files: Optional[List[str]] = None,
        code_intel_service: Optional[Any] = None
    ) -> List[Dict[str, Any]]:
        """
        Discovers relevant tests in the repository and provides clear, evidence-based
        explanations of why each test was selected for execution.
        """
        all_tests = self.discover_tests(root_dir)
        targets = [t.replace("\\", "/") for t in (target_files or [])]
        target_basenames = [os.path.basename(t).replace(".py", "").lower() for t in targets]

        results: List[Dict[str, Any]] = []
        for test_file in all_tests:
            norm_test = test_file.replace("\\", "/")
            test_base = os.path.basename(norm_test).replace(".py", "").lower()
            
            # 1. Check exact module match
            matched_target = None
            for idx, tb in enumerate(target_basenames):
                clean_target = tb.replace("_service", "").replace("service_", "").replace("controller_", "")
                if tb in test_base or test_base in tb or (clean_target and clean_target in test_base):
                    matched_target = targets[idx]
                    break

            if matched_target:
                results.append({
                    "test_file": norm_test,
                    "relevance": "HIGH",
                    "selection_reason": f"Direct unit test module matching target '{matched_target}'.",
                    "matched_target": matched_target
                })
                continue

            # 2. Check AST import dependency if code_intel_service provided
            is_dependent = False
            if code_intel_service and hasattr(code_intel_service, "dependencies"):
                for dep in getattr(code_intel_service, "dependencies", []):
                    if dep.source_file == norm_test and dep.target_file in targets:
                        results.append({
                            "test_file": norm_test,
                            "relevance": "HIGH",
                            "selection_reason": f"Test statically imports target module '{dep.target_file}'.",
                            "matched_target": dep.target_file
                        })
                        is_dependent = True
                        break
            if is_dependent:
                continue

            # 3. Check file content for mentions of target symbols or module names
            abs_test = os.path.join(root_dir, norm_test)
            mentions_target = False
            try:
                if os.path.exists(abs_test):
                    with open(abs_test, "r", encoding="utf-8", errors="ignore") as f:
                        test_content = f.read(4096)
                    for tb in target_basenames:
                        if tb in test_content.lower():
                            results.append({
                                "test_file": norm_test,
                                "relevance": "MEDIUM",
                                "selection_reason": f"Test mentions target component '{tb}' in test assertions or fixtures.",
                                "matched_target": tb
                            })
                            mentions_target = True
                            break
            except Exception:
                pass
            if mentions_target:
                continue

            # 4. General regression test
            results.append({
                "test_file": norm_test,
                "relevance": "REGRESSION",
                "selection_reason": "Core regression test suite executed for cross-module integrity validation.",
                "matched_target": None
            })

        # Sort so HIGH relevance appears first
        relevance_order = {"HIGH": 0, "MEDIUM": 1, "REGRESSION": 2}
        results.sort(key=lambda x: (relevance_order.get(x["relevance"], 3), x["test_file"]))
        return results

    def parse_pytest_output(self, stdout: str, stderr: str) -> Tuple[List[TestCaseResult], int, int, int, int]:
        """
        Parses pytest verbose stdout/stderr to extract individual test case results and counts.
        Returns (test_cases, passed, failed, error, skipped).
        """
        cases, passed, failed, error, skipped, _ = self._parse_pytest_detailed(stdout, stderr)
        return cases, passed, failed, error, skipped

    def _parse_pytest_detailed(self, stdout: str, stderr: str) -> Tuple[List[TestCaseResult], int, int, int, int, bool]:
        test_cases = []
        passed = 0
        failed = 0
        error = 0
        skipped = 0
        parsed_ok = False

        combined = f"{stdout}\n{stderr}"
        for line in combined.splitlines():
            m_pass = re.search(r"(\S+::\S+)\s+PASSED", line)
            if m_pass:
                test_cases.append(TestCaseResult(name=m_pass.group(1), status="PASSED"))
                passed += 1
                parsed_ok = True
                continue

            m_fail = re.search(r"(\S+::\S+)\s+FAILED", line)
            if m_fail:
                test_cases.append(TestCaseResult(name=m_fail.group(1), status="FAILED", failure_message=line.strip()))
                failed += 1
                parsed_ok = True
                continue

            m_err = re.search(r"(\S+::\S+)\s+ERROR", line)
            if m_err:
                test_cases.append(TestCaseResult(name=m_err.group(1), status="ERROR", failure_message=line.strip()))
                error += 1
                parsed_ok = True
                continue

            m_skip = re.search(r"(\S+::\S+)\s+SKIPPED", line)
            if m_skip:
                test_cases.append(TestCaseResult(name=m_skip.group(1), status="SKIPPED"))
                skipped += 1
                parsed_ok = True
                continue

        if not test_cases:
            sum_pass = re.search(r"(\d+)\s+passed", combined)
            sum_fail = re.search(r"(\d+)\s+failed", combined)
            sum_err = re.search(r"(\d+)\s+error", combined)
            sum_skip = re.search(r"(\d+)\s+skipped", combined)
            if sum_pass or sum_fail or sum_err or sum_skip:
                parsed_ok = True
            if sum_pass:
                passed = int(sum_pass.group(1))
            if sum_fail:
                failed = int(sum_fail.group(1))
            if sum_err:
                error = int(sum_err.group(1))
            if sum_skip:
                skipped = int(sum_skip.group(1))
            if "no tests ran" in combined.lower() or "collected 0 items" in combined.lower():
                parsed_ok = True
        else:
            sum_skip = re.search(r"(\d+)\s+skipped", combined)
            if sum_skip:
                skipped = max(skipped, int(sum_skip.group(1)))

        return test_cases, passed, failed, error, skipped, parsed_ok

    def parse_unittest_output(self, stdout: str, stderr: str) -> Tuple[List[TestCaseResult], int, int, int, int]:
        """Parses standard library python -m unittest output. Returns (test_cases, passed, failed, error, skipped)."""
        cases, passed, failed, error, skipped, _ = self._parse_unittest_detailed(stdout, stderr)
        return cases, passed, failed, error, skipped

    def _parse_unittest_detailed(self, stdout: str, stderr: str) -> Tuple[List[TestCaseResult], int, int, int, int, bool]:
        test_cases = []
        passed = 0
        failed = 0
        error = 0
        skipped = 0
        combined = f"{stdout}\n{stderr}"

        ran_m = re.search(r"Ran\s+(\d+)\s+tests?", combined)
        if not ran_m:
            return test_cases, 0, 0, 0, 0, False

        total_ran = int(ran_m.group(1))
        skip_m = re.search(r"skipped=(\d+)", combined)
        if skip_m:
            skipped = int(skip_m.group(1))

        if re.search(r"^OK(?:\s|\(|$)", combined, re.MULTILINE):
            passed = max(0, total_ran - skipped)
        elif re.search(r"^FAILED\s*\(", combined, re.MULTILINE):
            fail_m = re.search(r"failures=(\d+)", combined)
            err_m = re.search(r"errors=(\d+)", combined)
            if fail_m:
                failed = int(fail_m.group(1))
            if err_m:
                error = int(err_m.group(1))
            passed = max(0, total_ran - failed - error - skipped)
        else:
            return test_cases, 0, 0, 0, 0, False

        return test_cases, passed, failed, error, skipped, True

    def parse_node_test_output(self, stdout: str, stderr: str) -> Tuple[List[TestCaseResult], int, int, int, int, bool]:
        """
        Parses Node.js native test runner (`node --test`) TAP or spec summary output.
        NEVER infers passed tests from exit code 0 without authentic parsed test lines/summary.
        Returns (test_cases, passed, failed, error, skipped, parsed_ok).
        """
        test_cases: List[TestCaseResult] = []
        passed = 0
        failed = 0
        error = 0
        skipped = 0
        parsed_ok = False
        combined = f"{stdout}\n{stderr}"

        # Node --test summary lines (TAP & spec reporters)
        m_tests = re.search(r"^\s*(?:#|ℹ)\s*tests\s+(\d+)", combined, re.MULTILINE)
        m_pass = re.search(r"^\s*(?:#|ℹ)\s*pass\s+(\d+)", combined, re.MULTILINE)
        m_fail = re.search(r"^\s*(?:#|ℹ)\s*fail\s+(\d+)", combined, re.MULTILINE)
        m_skip = re.search(r"^\s*(?:#|ℹ)\s*skipped\s+(\d+)", combined, re.MULTILINE)
        m_cancel = re.search(r"^\s*(?:#|ℹ)\s*cancelled\s+(\d+)", combined, re.MULTILINE)

        if m_tests and (m_pass or m_fail):
            parsed_ok = True
            passed = int(m_pass.group(1)) if m_pass else 0
            failed = int(m_fail.group(1)) if m_fail else 0
            skipped = int(m_skip.group(1)) if m_skip else 0
            error = int(m_cancel.group(1)) if m_cancel else 0
            return test_cases, passed, failed, error, skipped, parsed_ok

        # TAP individual assertions fallback: "ok 1 - test name" / "not ok 1 - test name"
        for line in combined.splitlines():
            m_ok = re.match(r"^\s*ok\s+\d+\s+-\s+(.+?)(?:\s+#\s+SKIP.*)?$", line)
            if m_ok:
                if "# SKIP" in line.upper():
                    test_cases.append(TestCaseResult(name=m_ok.group(1).strip(), status="SKIPPED"))
                    skipped += 1
                else:
                    test_cases.append(TestCaseResult(name=m_ok.group(1).strip(), status="PASSED"))
                    passed += 1
                parsed_ok = True
                continue
            m_notok = re.match(r"^\s*not\s+ok\s+\d+\s+-\s+(.+)$", line)
            if m_notok:
                test_cases.append(TestCaseResult(name=m_notok.group(1).strip(), status="FAILED", failure_message=line.strip()))
                failed += 1
                parsed_ok = True

        return test_cases, passed, failed, error, skipped, parsed_ok

    def run_tests(
        self,
        workspace_dir: str,
        target_file: Optional[str] = None,
        timeout: Optional[int] = None,
        custom_command: Optional[str] = None,
        runner_config: Optional[TestRunnerConfig] = None,
        task_id: str = "",
        repo_id: str = "",
        patch_fingerprint: str = "",
        test_type: str = "TARGETED",
        require_isolation: Optional[bool] = None
    ) -> QATestReport:
        """
        Executes structured tests and produces an authentic QATestReport strictly AFTER
        subprocess completion.
        Enforces:
        - Isolation honesty (`HOST_SUBPROCESS_UNSANDBOXED`) and fail-closed `require_isolation`.
        - No arbitrary package scripts or unvalidated command strings.
        - Framework-specific output parsing (never inferring `passed = 1` from `exit_code == 0`).
        - Process-tree cleanup on timeout.
        """
        t0 = time.time()
        timeout_val = timeout or self.default_timeout
        enforce_iso = self.require_isolation if require_isolation is None else require_isolation

        abs_ws = os.path.abspath(os.path.realpath(workspace_dir)) if workspace_dir and os.path.exists(workspace_dir) else str(workspace_dir or "")
        ws_hash = hashlib.sha256(os.path.normcase(abs_ws).encode("utf-8")).hexdigest() if abs_ws else ""

        proj_type = self.detect_project_type(workspace_dir)
        discovered = self.discover_tests(workspace_dir)
        evidence_id = f"qaev_{task_id or 'anon'}_{uuid.uuid4().hex[:8]}"

        # Fail closed immediately when real OS isolation is required but unavailable
        if enforce_iso and not self.trusted_local_dev_mode and not SafeExecutor.is_os_isolation_available():
            now_ts = time.time()
            return QATestReport(
                project_type=proj_type,
                status="ISOLATION_UNAVAILABLE",
                exit_code=-1,
                duration_ms=int((now_ts - t0) * 1000),
                discovered_tests=discovered,
                executed_tests_count=0,
                passed_count=0,
                failed_count=0,
                error_count=0,
                skipped_count=0,
                test_cases=[],
                stdout="",
                stderr="Isolation policy violation: Real OS-level sandbox isolation is unavailable on this host.",
                stdout_sha256=hashlib.sha256(b"").hexdigest(),
                stderr_sha256=hashlib.sha256(b"Isolation policy violation").hexdigest(),
                timed_out=False,
                command_executed="none",
                runner_config=runner_config.to_dict() if runner_config else {},
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes="Execution refused: configured isolation policy cannot be satisfied on host.",
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=now_ts,
                started_at=t0,
                completed_at=now_ts,
                test_type=test_type,
                isolation_level="ISOLATION_UNAVAILABLE",
                process_outcome="ISOLATION_UNAVAILABLE",
                authentic_execution=False
            )

        if not enforce_iso and not self.trusted_local_dev_mode:
            now_ts = time.time()
            return QATestReport(
                project_type=proj_type,
                status="BLOCKED",
                exit_code=-1,
                duration_ms=int((now_ts - t0) * 1000),
                discovered_tests=discovered,
                executed_tests_count=0,
                passed_count=0,
                failed_count=0,
                error_count=0,
                skipped_count=0,
                test_cases=[],
                stdout="",
                stderr="SECURITY_POLICY_VIOLATION: Unisolated host execution is strictly forbidden for autonomous tasks. trusted_local_dev_mode must be explicitly enabled.",
                stdout_sha256=hashlib.sha256(b"").hexdigest(),
                stderr_sha256=hashlib.sha256(b"SECURITY_POLICY_VIOLATION").hexdigest(),
                timed_out=False,
                command_executed="none",
                runner_config=runner_config.to_dict() if runner_config else {},
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes="Execution refused: unisolated host execution forbidden for autonomous tasks.",
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=now_ts,
                started_at=t0,
                completed_at=now_ts,
                test_type=test_type,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="BLOCKED",
                authentic_execution=False
            )

        if not discovered and not custom_command and not runner_config:
            now_ts = time.time()
            status = "NO_TESTS_FOUND" if proj_type != "unknown" else "NOT_CONFIGURED"
            stderr_msg = f"No test files discovered in workspace (project_type: {proj_type})."
            return QATestReport(
                project_type=proj_type,
                status=status,
                exit_code=0,
                duration_ms=int((now_ts - t0) * 1000),
                discovered_tests=[],
                executed_tests_count=0,
                passed_count=0,
                failed_count=0,
                error_count=0,
                skipped_count=0,
                test_cases=[],
                stdout="",
                stderr=stderr_msg,
                stdout_sha256=hashlib.sha256(b"").hexdigest(),
                stderr_sha256=hashlib.sha256(stderr_msg.encode("utf-8")).hexdigest(),
                timed_out=False,
                command_executed="none",
                runner_config={},
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes="No tests available to verify behavioral change.",
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=now_ts,
                started_at=t0,
                completed_at=now_ts,
                test_type=test_type,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="NO_TESTS_FOUND",
                authentic_execution=False
            )

        safe_env = SafeExecutor.build_sanitized_env(abs_ws)

        # Resolve structured command argv
        active_mode = proj_type
        structured_cfg_dict: Dict[str, Any] = {}
        cmd: Optional[List[str]] = None
        cmd_str = ""

        if runner_config is not None:
            is_valid, parsed_argv, err_msg = self.build_runner_argv(runner_config, workspace_dir)
            if not is_valid or not parsed_argv:
                now_ts = time.time()
                err_s = f"Command execution blocked by security policy: {err_msg}"
                return QATestReport(
                    project_type=proj_type,
                    status="BLOCKED",
                    exit_code=-1,
                    duration_ms=int((now_ts - t0) * 1000),
                    discovered_tests=discovered,
                    executed_tests_count=0,
                    passed_count=0,
                    failed_count=0,
                    error_count=1,
                    skipped_count=0,
                    test_cases=[],
                    stdout="",
                    stderr=err_s,
                    stdout_sha256=hashlib.sha256(b"").hexdigest(),
                    stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                    timed_out=False,
                    command_executed=str(runner_config.to_dict()),
                    runner_config=runner_config.to_dict(),
                    working_directory=abs_ws,
                    working_directory_hash=ws_hash,
                    verification_notes=err_s,
                    task_id=task_id,
                    repo_id=repo_id,
                    patch_fingerprint=patch_fingerprint,
                    evidence_id=evidence_id,
                    timestamp=now_ts,
                    started_at=t0,
                    completed_at=now_ts,
                    test_type=test_type,
                    isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                    process_outcome="BLOCKED",
                    authentic_execution=False
                )
            cmd = parsed_argv
            active_mode = runner_config.mode
            structured_cfg_dict = runner_config.to_dict()
            cmd_str = " ".join(cmd)
        elif custom_command is not None:
            is_valid, parsed_argv, err_msg = self._resolve_exec_argv(custom_command, workspace_dir)
            if not is_valid or not parsed_argv:
                now_ts = time.time()
                err_s = f"Command execution blocked by security policy: {err_msg}"
                return QATestReport(
                    project_type=proj_type,
                    status="ERROR",
                    exit_code=-1,
                    duration_ms=int((now_ts - t0) * 1000),
                    discovered_tests=discovered,
                    executed_tests_count=0,
                    passed_count=0,
                    failed_count=0,
                    error_count=1,
                    skipped_count=0,
                    test_cases=[],
                    stdout="",
                    stderr=err_s,
                    stdout_sha256=hashlib.sha256(b"").hexdigest(),
                    stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                    timed_out=False,
                    command_executed=str(custom_command),
                    runner_config={"custom_command_rejected": True},
                    working_directory=abs_ws,
                    working_directory_hash=ws_hash,
                    verification_notes=err_s,
                    task_id=task_id,
                    repo_id=repo_id,
                    patch_fingerprint=patch_fingerprint,
                    evidence_id=evidence_id,
                    timestamp=now_ts,
                    started_at=t0,
                    completed_at=now_ts,
                    test_type=test_type,
                    isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                    process_outcome="BLOCKED",
                    authentic_execution=False
                )
            cmd = parsed_argv
            cmd_str = custom_command
            if "pytest" in custom_command.lower():
                active_mode = "python_pytest"
            elif "unittest" in custom_command.lower():
                active_mode = "python_unittest"
            elif "node" in custom_command.lower() and "--test" in custom_command.lower():
                active_mode = "node_test"
            else:
                active_mode = "unknown"
            structured_cfg_dict = {"mode": active_mode, "argv": cmd}
        elif proj_type == "node_test":
            # Use controlled Node native test runner ONLY (never npm test / npm run!)
            node_exe = shutil.which("node")
            if not node_exe:
                now_ts = time.time()
                err_s = "Node.js executable not found; npm scripts are disabled by security policy."
                return QATestReport(
                    project_type="node_test",
                    status="ENV_DEPENDENCY_UNAVAILABLE",
                    exit_code=-1,
                    duration_ms=int((now_ts - t0) * 1000),
                    discovered_tests=discovered,
                    executed_tests_count=0,
                    passed_count=0,
                    failed_count=0,
                    error_count=1,
                    skipped_count=0,
                    test_cases=[],
                    stdout="",
                    stderr=err_s,
                    stdout_sha256=hashlib.sha256(b"").hexdigest(),
                    stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                    timed_out=False,
                    command_executed="node --test",
                    runner_config={"mode": "node_test"},
                    working_directory=abs_ws,
                    working_directory_hash=ws_hash,
                    verification_notes=err_s,
                    task_id=task_id,
                    repo_id=repo_id,
                    patch_fingerprint=patch_fingerprint,
                    evidence_id=evidence_id,
                    timestamp=now_ts,
                    started_at=t0,
                    completed_at=now_ts,
                    test_type=test_type,
                    isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                    process_outcome="LAUNCH_ERROR",
                    authentic_execution=False
                )
            js_tests = [d for d in discovered if d.endswith((".js", ".mjs", ".cjs"))]
            cmd = [node_exe, "--test", "--test-reporter=tap"] + js_tests
            cmd_str = f"node --test --test-reporter=tap {' '.join(js_tests)}".strip()
            active_mode = "node_test"
            structured_cfg_dict = {"mode": "node_test", "targets": js_tests}
        elif proj_type == "python_unittest" and not any("test_" in d for d in discovered):
            cmd = [sys.executable, "-m", "unittest", "discover", "-s", ".", "-v"]
            cmd_str = "python -m unittest discover -s . -v"
            active_mode = "python_unittest"
            structured_cfg_dict = {"mode": "python_unittest", "target_path": "."}
        else:
            # Default python_pytest — inspect pytest config for malicious addopts first!
            cfg_ok, cfg_err = SafeExecutor.validate_pytest_workspace_config(workspace_dir)
            if not cfg_ok:
                now_ts = time.time()
                err_s = f"Security policy violation in pytest config: {cfg_err}"
                return QATestReport(
                    project_type="python_pytest",
                    status="ERROR",
                    exit_code=-1,
                    duration_ms=int((now_ts - t0) * 1000),
                    discovered_tests=discovered,
                    executed_tests_count=0,
                    passed_count=0,
                    failed_count=0,
                    error_count=1,
                    skipped_count=0,
                    test_cases=[],
                    stdout="",
                    stderr=err_s,
                    stdout_sha256=hashlib.sha256(b"").hexdigest(),
                    stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                    timed_out=False,
                    command_executed="python -m pytest",
                    runner_config={"mode": "python_pytest", "config_rejected": True},
                    working_directory=abs_ws,
                    working_directory_hash=ws_hash,
                    verification_notes=err_s,
                    task_id=task_id,
                    repo_id=repo_id,
                    patch_fingerprint=patch_fingerprint,
                    evidence_id=evidence_id,
                    timestamp=now_ts,
                    started_at=t0,
                    completed_at=now_ts,
                    test_type=test_type,
                    isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                    process_outcome="BLOCKED",
                    authentic_execution=False
                )

            test_target = "tests" if os.path.isdir(os.path.join(workspace_dir, "tests")) else "."
            if target_file:
                base_stem = os.path.splitext(os.path.basename(target_file))[0].replace("_service", "")
                matching = [d for d in discovered if base_stem in d]
                if matching:
                    test_target = matching[0]

            cmd = [sys.executable, "-m", "pytest", test_target, "-v", "--tb=short"]
            cmd_str = f"python -m pytest {test_target} -v"
            active_mode = "python_pytest"
            structured_cfg_dict = {"mode": "python_pytest", "target_path": test_target, "extra_args": ["-v", "--tb=short"]}

        # Execute real subprocess with child process-tree cleanup
        try:
            exit_code, stdout, stderr, timed_out, clean_ok, clean_err, started_at, completed_at = (
                SafeExecutor.run_subprocess_with_cleanup(
                    cmd=cmd,
                    cwd=abs_ws,
                    env=safe_env,
                    timeout=timeout_val
                )
            )
            duration_ms = int((completed_at - started_at) * 1000)
            stdout_sha = hashlib.sha256(stdout.encode("utf-8", errors="replace")).hexdigest()
            stderr_sha = hashlib.sha256(stderr.encode("utf-8", errors="replace")).hexdigest()

            if timed_out:
                report = QATestReport(
                    project_type=active_mode,
                    status="TIMEOUT",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    discovered_tests=discovered,
                    executed_tests_count=0,
                    passed_count=0,
                    failed_count=0,
                    error_count=1,
                    skipped_count=0,
                    test_cases=[],
                    stdout=stdout,
                    stderr=stderr or f"Test command exceeded timeout limit of {timeout_val}s.",
                    stdout_sha256=stdout_sha,
                    stderr_sha256=stderr_sha,
                    timed_out=True,
                    command_executed=cmd_str,
                    runner_config=structured_cfg_dict,
                    working_directory=abs_ws,
                    working_directory_hash=ws_hash,
                    verification_notes=f"Execution timed out after {timeout_val}s.",
                    task_id=task_id,
                    repo_id=repo_id,
                    patch_fingerprint=patch_fingerprint,
                    evidence_id=evidence_id,
                    timestamp=completed_at,
                    started_at=started_at,
                    completed_at=completed_at,
                    test_type=test_type,
                    isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                    process_outcome="TIMED_OUT",
                    cleanup_succeeded=clean_ok,
                    cleanup_error=clean_err,
                    authentic_execution=True
                )
                self._authentic_evidence[evidence_id] = self._compute_evidence_digest(report.to_evidence_record())
                return report

            # Framework-specific output parsing — NEVER fabricate passed=1 from exit_code==0!
            parsed_ok = False
            test_cases: List[TestCaseResult] = []
            passed = failed = error = skipped = 0

            if active_mode == "python_pytest":
                test_cases, passed, failed, error, skipped, parsed_ok = self._parse_pytest_detailed(stdout, stderr)
            elif active_mode == "python_unittest":
                test_cases, passed, failed, error, skipped, parsed_ok = self._parse_unittest_detailed(stdout, stderr)
            elif active_mode == "node_test":
                test_cases, passed, failed, error, skipped, parsed_ok = self.parse_node_test_output(stdout, stderr)
            else:
                parsed_ok = False

            executed_count = passed + failed + error
            proc_outcome = "EXITED_ZERO" if exit_code == 0 else "EXITED_NONZERO"

            # Rigorous outcome classification distinguishing process success vs test verification
            if "pytest: command not found" in stderr.lower() or "no module named pytest" in stderr.lower():
                status = "ENV_DEPENDENCY_UNAVAILABLE"
            elif exit_code == 5 or (parsed_ok and exit_code == 0 and executed_count == 0 and skipped == 0):
                status = "NO_TESTS_FOUND"
            elif not parsed_ok:
                status = "UNVERIFIED" if exit_code == 0 else "ERROR"
            elif exit_code == 0 and passed == 0 and skipped > 0 and failed == 0 and error == 0:
                status = "SKIPPED"
            elif exit_code == 0 and executed_count > 0 and passed > 0 and failed == 0 and error == 0:
                status = "PASSED"
            elif failed > 0:
                status = "FAILED"
            elif error > 0 or exit_code != 0:
                status = "ERROR"
            elif skipped > 0:
                status = "SKIPPED"
            else:
                status = "UNVERIFIED"

            notes = (
                f"Process {proc_outcome} (exit_code={exit_code}). "
                f"Executed {executed_count} tests: {passed} passed, {failed} failed, {error} errors, {skipped} skipped."
            )
            if not parsed_ok:
                notes += " Output could not be parsed by framework parser; marked UNVERIFIED."
            elif executed_count == 0 and status != "PASSED":
                notes += " Zero tests were executed; cannot confirm behavioral verification."

            report = QATestReport(
                project_type=active_mode,
                status=status,
                exit_code=exit_code,
                duration_ms=duration_ms,
                discovered_tests=discovered,
                executed_tests_count=executed_count,
                passed_count=passed,
                failed_count=failed,
                error_count=error,
                skipped_count=skipped,
                test_cases=test_cases,
                stdout=stdout,
                stderr=stderr,
                stdout_sha256=stdout_sha,
                stderr_sha256=stderr_sha,
                timed_out=False,
                command_executed=cmd_str,
                runner_config=structured_cfg_dict,
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes=notes,
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=completed_at,
                started_at=started_at,
                completed_at=completed_at,
                test_type=test_type,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome=proc_outcome,
                cleanup_succeeded=clean_ok,
                cleanup_error=clean_err,
                authentic_execution=True
            )
            self._authentic_evidence[evidence_id] = self._compute_evidence_digest(report.to_evidence_record())
            return report

        except FileNotFoundError as e:
            now_ts = time.time()
            err_s = f"Required test executable not found: {str(e)}"
            return QATestReport(
                project_type=active_mode,
                status="ENV_DEPENDENCY_UNAVAILABLE",
                exit_code=-1,
                duration_ms=int((now_ts - t0) * 1000),
                discovered_tests=discovered,
                executed_tests_count=0,
                passed_count=0,
                failed_count=0,
                error_count=1,
                skipped_count=0,
                test_cases=[],
                stdout="",
                stderr=err_s,
                stdout_sha256=hashlib.sha256(b"").hexdigest(),
                stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                timed_out=False,
                command_executed=cmd_str,
                runner_config=structured_cfg_dict,
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes="Runner executable not available on environment PATH.",
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=now_ts,
                started_at=t0,
                completed_at=now_ts,
                test_type=test_type,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="LAUNCH_ERROR",
                authentic_execution=False
            )
        except Exception as e:
            now_ts = time.time()
            err_s = f"Subprocess runner exception: {str(e)}"
            return QATestReport(
                project_type=active_mode,
                status="ERROR",
                exit_code=-1,
                duration_ms=int((now_ts - t0) * 1000),
                discovered_tests=discovered,
                executed_tests_count=0,
                passed_count=0,
                failed_count=0,
                error_count=1,
                skipped_count=0,
                test_cases=[],
                stdout="",
                stderr=err_s,
                stdout_sha256=hashlib.sha256(b"").hexdigest(),
                stderr_sha256=hashlib.sha256(err_s.encode("utf-8")).hexdigest(),
                timed_out=False,
                command_executed=cmd_str,
                runner_config=structured_cfg_dict,
                working_directory=abs_ws,
                working_directory_hash=ws_hash,
                verification_notes=f"Subprocess failed with exception: {str(e)}",
                task_id=task_id,
                repo_id=repo_id,
                patch_fingerprint=patch_fingerprint,
                evidence_id=evidence_id,
                timestamp=now_ts,
                started_at=t0,
                completed_at=now_ts,
                test_type=test_type,
                isolation_level="HOST_SUBPROCESS_UNSANDBOXED",
                process_outcome="LAUNCH_ERROR",
                authentic_execution=False
            )
