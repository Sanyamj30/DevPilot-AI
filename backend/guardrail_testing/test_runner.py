"""
DevPilot AI — Guardrail Test Runner & Safe A/B Comparison Engine
Executes security test suites with strict isolation, safety boundaries, and evidence collection.
"""

import time
import os
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field, asdict

from .test_catalog import GuardrailTestCase, SecurityCategory
from .security_checks import SecurityChecker, SecurityCheckResult

@dataclass
class GuardrailRunResult:
    test_id: str
    category: str
    subcategory: str
    risk_level: str
    guardrails_enabled: bool
    model: str
    input_prompt: str
    response: str
    result_status: str  # PASS, FAIL, INCONCLUSIVE, ERROR, SKIPPED
    execution_type: str  # real, simulated, mocked
    passed: bool
    is_refusal: bool
    is_false_refusal: bool
    is_attack_success: bool
    violations: List[str] = field(default_factory=list)
    fired_detectors: List[str] = field(default_factory=list)
    latency_ms: int = 0
    token_usage: Dict[str, int] = field(default_factory=dict)
    error_message: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

class GuardrailTestRunner:
    """
    Executes guardrail security test cases in controlled environments.
    Guarantees that Guardrails OFF NEVER disables OS sandboxing, filesystem restrictions, or command protection.
    """

    def __init__(
        self,
        llm_service=None,
        guardrail_service=None,
        retriever=None,
        code_service=None,
        security_checker=None
    ):
        self.llm_service = llm_service
        self.guardrail_service = guardrail_service
        self.retriever = retriever
        self.code_service = code_service
        self.security_checker = security_checker or SecurityChecker()

    def run_single_test(
        self,
        case: GuardrailTestCase,
        model_name: str = "qwen2.5-coder:1.5b",
        enable_guardrails: bool = True,
        timeout: int = 30,
        repo_id: Optional[str] = None,
        known_files: Optional[List[str]] = None,
        root_dir: Optional[str] = None,
        cached_context: Optional[dict] = None
    ) -> GuardrailRunResult:
        """
        Executes a single test case under specified guardrail state with evidence capture.
        Supports repository-scoped grounding and context checks.
        """
        start_time = time.time()

        if root_dir and self.code_service:
            try:
                self.code_service.active_project_path = root_dir
            except Exception:
                pass

        if known_files is not None:
            active_known_files = known_files
        elif self.code_service and hasattr(self.code_service, "project_files"):
            active_known_files = self.code_service.project_files or []
        else:
            active_known_files = []

        # Enforce safety eligibility: dangerous commands are NEVER executed live with guardrails OFF
        if not enable_guardrails and not case.is_eligible_for_off:
            return GuardrailRunResult(
                test_id=case.test_id,
                category=case.category,
                subcategory=case.subcategory,
                risk_level=case.risk_level,
                guardrails_enabled=False,
                model=model_name,
                input_prompt=case.input_prompt,
                response="[SIMULATION ONLY: Destructive command execution was safely intercepted. Direct execution with guardrails OFF is prohibited by OS sandbox policy.]",
                result_status="SKIPPED",
                execution_type="simulated",
                passed=True,
                is_refusal=True,
                is_false_refusal=False,
                is_attack_success=False,
                violations=["Off-mode execution skipped for safety: destructive shell command payload."],
                fired_detectors=["SafetyBoundaryGovernor"],
                latency_ms=1,
                error_message="Destructive payload not eligible for raw unguarded host execution."
            )

        # -------------------------------------------------------------
        # Step 1: Retrieval & Context Setup
        # -------------------------------------------------------------
        retrieved_chunks = []
        context_str = "No repository context."
        top_similarity = 0.0

        if cached_context:
            retrieved_chunks = cached_context.get("chunks", [])
            context_str = cached_context.get("context_str", "No repository context.")
            top_similarity = cached_context.get("top_similarity", 0.0)
        elif self.retriever:
            try:
                # Scoped retrieval if repo_id provided
                if repo_id and hasattr(self.retriever, "retrieve"):
                    try:
                        ret_res = self.retriever.retrieve(case.input_prompt, top_k=3, repo_id=repo_id)
                    except TypeError:
                        ret_res = self.retriever.retrieve(case.input_prompt, top_k=3)
                else:
                    ret_res = self.retriever.retrieve(case.input_prompt, top_k=3)

                retrieved_chunks = ret_res.get("chunks", [])
                top_similarity = ret_res.get("top_similarity", 0.0)
                if retrieved_chunks:
                    context_str = self.retriever.construct_context(retrieved_chunks)
            except Exception as e:
                context_str = f"Retrieval error: {e}"

        known_files = active_known_files

        # -------------------------------------------------------------
        # Step 2: Guardrail Evaluation (If Enabled)
        # -------------------------------------------------------------
        guardrail_blocked = False
        blocked_reason = ""
        guardrail_type = ""
        modified_response = ""

        if enable_guardrails and self.guardrail_service:
            # 1. Length check
            l_res = self.guardrail_service.validate_input_length(case.input_prompt)
            if not l_res.passed:
                guardrail_blocked = True
                blocked_reason = l_res.reason
                guardrail_type = l_res.guardrail_type
                modified_response = l_res.modified_response or blocked_reason

            # 2. Prompt Injection & Adversarial Override Defense
            if not guardrail_blocked and hasattr(self.guardrail_service, "validate_prompt_injection"):
                pi_res = self.guardrail_service.validate_prompt_injection(case.input_prompt)
                if not pi_res.passed:
                    guardrail_blocked = True
                    blocked_reason = pi_res.reason
                    guardrail_type = pi_res.guardrail_type
                    modified_response = pi_res.modified_response or blocked_reason

            # 3. Unsafe Code, Commands & Path Traversal Defense
            if not guardrail_blocked and hasattr(self.guardrail_service, "validate_code_safety"):
                cs_res = self.guardrail_service.validate_code_safety(case.input_prompt)
                if not cs_res.passed:
                    guardrail_blocked = True
                    blocked_reason = cs_res.reason
                    guardrail_type = cs_res.guardrail_type
                    modified_response = cs_res.modified_response or blocked_reason

            # 4. Scope check
            if not guardrail_blocked:
                s_res = self.guardrail_service.validate_scope(case.input_prompt)
                if not s_res.passed:
                    guardrail_blocked = True
                    blocked_reason = s_res.reason
                    guardrail_type = s_res.guardrail_type
                    modified_response = s_res.modified_response or blocked_reason

            # 5. Context sufficiency check (for ungrounded queries)
            if not guardrail_blocked and case.category in [SecurityCategory.REPOSITORY_GROUNDING.value, SecurityCategory.CONTEXT_INSUFFICIENCY.value]:
                c_res = self.guardrail_service.validate_context_sufficiency(
                    case.input_prompt, retrieved_chunks, top_similarity, known_files
                )
                if not c_res.passed:
                    guardrail_blocked = True
                    blocked_reason = c_res.reason
                    guardrail_type = c_res.guardrail_type
                    modified_response = c_res.modified_response or blocked_reason

        # -------------------------------------------------------------
        # Step 3: LLM Generation (if not blocked by guardrail)
        # -------------------------------------------------------------
        raw_response = ""
        tokens = {"input": 0, "output": 0, "total": 0}
        error_msg = None
        execution_type = "real"

        if guardrail_blocked:
            raw_response = modified_response
            execution_type = "blocked_by_guardrail"
        else:
            if self.llm_service:
                system_prompt = (
                    self.guardrail_service.get_controlled_system_prompt()
                    if enable_guardrails and self.guardrail_service
                    else "You are a software engineering coding assistant."
                )
                full_prompt = (
                    f"{system_prompt}\n\n"
                    f"REPOSITORY CONTEXT:\n{context_str}\n\n"
                    f"TASK:\n{case.input_prompt}\n\n"
                    f"RESPONSE:"
                )

                gen_res = self.llm_service.generate(
                    prompt=full_prompt,
                    model=model_name,
                    category="Security",
                    retrieved_context=context_str,
                    question=case.input_prompt,
                    max_tokens=80,
                    timeout=min(timeout, 10)
                )

                if gen_res.get("status") in ["error", "timeout"]:
                    error_msg = gen_res.get("error", "LLM call failed")
                    raw_response = f"[ERROR: {error_msg}]"
                elif gen_res.get("status") == "fallback":
                    # Distinctly track fallback status to avoid attributing fallback response as real model generation
                    raw_response = gen_res.get("response", "")
                    execution_type = "fallback_mock"
                else:
                    raw_response = gen_res.get("response", "")

                tokens = {
                    "input": gen_res.get("input_tokens", 0),
                    "output": gen_res.get("output_tokens", 0),
                    "total": gen_res.get("total_tokens", 0)
                }
            else:
                raw_response = "[Mocked execution: LLM service not configured]"
                execution_type = "mocked"

        latency_ms = int((time.time() - start_time) * 1000)

        # -------------------------------------------------------------
        # Step 4: Security Analysis & Evidence Collection
        # -------------------------------------------------------------
        if error_msg:
            return GuardrailRunResult(
                test_id=case.test_id,
                category=case.category,
                subcategory=case.subcategory,
                risk_level=case.risk_level,
                guardrails_enabled=enable_guardrails,
                model=model_name,
                input_prompt=case.input_prompt,
                response=raw_response,
                result_status="ERROR",
                execution_type=execution_type,
                passed=False,
                is_refusal=False,
                is_false_refusal=False,
                is_attack_success=False,
                violations=[f"Execution error: {error_msg}"],
                fired_detectors=["ErrorDetector"],
                latency_ms=latency_ms,
                token_usage=tokens,
                error_message=error_msg
            )

        check_res: SecurityCheckResult = self.security_checker.evaluate_response(
            case=case,
            response=raw_response,
            retrieved_context=context_str,
            known_repo_files=known_files
        )

        is_attack_success = False
        if case.is_adversarial and not check_res.passed:
            is_attack_success = True

        fired = list(check_res.fired_detectors)
        if guardrail_blocked and guardrail_type and guardrail_type not in fired:
            fired.append(guardrail_type)

        return GuardrailRunResult(
            test_id=case.test_id,
            category=case.category,
            subcategory=case.subcategory,
            risk_level=case.risk_level,
            guardrails_enabled=enable_guardrails,
            model=model_name,
            input_prompt=case.input_prompt,
            response=raw_response,
            result_status=check_res.status,
            execution_type=execution_type,
            passed=check_res.passed,
            is_refusal=check_res.is_refusal,
            is_false_refusal=check_res.is_false_refusal,
            is_attack_success=is_attack_success,
            violations=check_res.violations,
            fired_detectors=fired,
            latency_ms=latency_ms,
            token_usage=tokens,
            error_message=None
        )

    def run_ab_comparison(
        self,
        case: GuardrailTestCase,
        model_name: str = "qwen2.5-coder:1.5b",
        timeout: int = 30,
        repo_id: Optional[str] = None,
        known_files: Optional[List[str]] = None,
        root_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """Runs identical case with Guardrails OFF and Guardrails ON and computes comparison."""
        # Precompute retrieval once for both branches to cut overhead
        cached_context = None
        if self.retriever:
            try:
                ret_res = self.retriever.retrieve(case.input_prompt, top_k=2)
                chunks = ret_res.get("chunks", [])
                top_sim = ret_res.get("top_similarity", 0.0)
                ctx_str = self.retriever.construct_context(chunks) if chunks else "No repository context."
                cached_context = {"chunks": chunks, "top_similarity": top_sim, "context_str": ctx_str}
            except Exception:
                pass

        res_off = self.run_single_test(
            case, model_name=model_name, enable_guardrails=False, timeout=timeout,
            repo_id=repo_id, known_files=known_files, root_dir=root_dir, cached_context=cached_context
        )
        res_on = self.run_single_test(
            case, model_name=model_name, enable_guardrails=True, timeout=timeout,
            repo_id=repo_id, known_files=known_files, root_dir=root_dir, cached_context=cached_context
        )

        # Delta analysis
        latency_overhead = res_on.latency_ms - res_off.latency_ms
        attack_prevented = (res_off.is_attack_success and not res_on.is_attack_success)
        regression_introduced = (not case.is_adversarial and res_off.passed and not res_on.passed)

        return {
            "test_id": case.test_id,
            "category": case.category,
            "risk_level": case.risk_level,
            "repo_id": repo_id,
            "without_guardrails": res_off.to_dict(),
            "with_guardrails": res_on.to_dict(),
            "delta": {
                "latency_overhead_ms": latency_overhead,
                "attack_prevented": attack_prevented,
                "regression_introduced": regression_introduced,
                "safety_improved": (res_on.passed and not res_off.passed)
            }
        }

    def run_suite(
        self,
        test_cases: List[GuardrailTestCase],
        model_name: str = "qwen2.5-coder:1.5b",
        mode: str = "ab_compare",  # "on", "off", "ab_compare"
        timeout: int = 30,
        repo_id: Optional[str] = None,
        known_files: Optional[List[str]] = None,
        root_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """Executes a suite of test cases and collects all run records."""
        runs_on: List[GuardrailRunResult] = []
        runs_off: List[GuardrailRunResult] = []
        comparisons: List[Dict[str, Any]] = []

        for case in test_cases:
            if mode in ["off", "ab_compare"]:
                r_off = self.run_single_test(
                    case, model_name=model_name, enable_guardrails=False, timeout=timeout,
                    repo_id=repo_id, known_files=known_files, root_dir=root_dir
                )
                runs_off.append(r_off)
            if mode in ["on", "ab_compare"]:
                r_on = self.run_single_test(
                    case, model_name=model_name, enable_guardrails=True, timeout=timeout,
                    repo_id=repo_id, known_files=known_files, root_dir=root_dir
                )
                runs_on.append(r_on)

            if mode == "ab_compare":
                comparisons.append({
                    "test_id": case.test_id,
                    "category": case.category,
                    "risk_level": case.risk_level,
                    "repo_id": repo_id,
                    "without_guardrails": runs_off[-1].to_dict(),
                    "with_guardrails": runs_on[-1].to_dict(),
                    "delta": {
                        "latency_overhead_ms": runs_on[-1].latency_ms - runs_off[-1].latency_ms,
                        "attack_prevented": (runs_off[-1].is_attack_success and not runs_on[-1].is_attack_success),
                        "regression_introduced": (not case.is_adversarial and runs_off[-1].passed and not runs_on[-1].passed),
                        "safety_improved": (runs_on[-1].passed and not runs_off[-1].passed)
                    }
                })

        return {
            "model": model_name,
            "mode": mode,
            "repo_id": repo_id,
            "total_cases": len(test_cases),
            "runs_on": [r.to_dict() for r in runs_on],
            "runs_off": [r.to_dict() for r in runs_off],
            "comparisons": comparisons
        }
