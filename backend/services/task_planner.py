"""
DevPilot AI — Autonomous Task Planning Service
Transforms natural-language software engineering goals into evidence-grounded,
structured implementation plans with AST symbol mapping and risk classification.
"""

import os
import re
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field, asdict


@dataclass
class FileEvidence:
    repo_id: str
    file_path: str
    symbols: List[str]
    reason: str
    confidence_score: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StructuredPlan:
    task_id: str
    objective: str
    repo_id: str
    repository_understanding: str
    evidence_files: List[FileEvidence]
    target_modification_files: List[str]
    dependency_impacts: List[str]
    implementation_steps: List[str]
    risk_level: str  # "LOW", "MEDIUM", "HIGH"
    risk_rationale: str
    required_validations: List[str]
    expected_outcomes: List[str]
    context_sufficient: bool = True
    clarification_needed: Optional[str] = None
    estimated_complexity: str = "MEDIUM"  # "LOW", "MEDIUM", "HIGH"
    assumptions: List[str] = field(default_factory=list)
    expected_tests: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "objective": self.objective,
            "repo_id": self.repo_id,
            "repository_understanding": self.repository_understanding,
            "evidence_files": [ef.to_dict() for ef in self.evidence_files],
            "target_modification_files": self.target_modification_files,
            "dependency_impacts": self.dependency_impacts,
            "implementation_steps": self.implementation_steps,
            "risk_level": self.risk_level,
            "risk_rationale": self.risk_rationale,
            "required_validations": self.required_validations,
            "expected_outcomes": self.expected_outcomes,
            "context_sufficient": self.context_sufficient,
            "clarification_needed": self.clarification_needed,
            "estimated_complexity": self.estimated_complexity,
            "assumptions": self.assumptions,
            "expected_tests": self.expected_tests
        }


class TaskPlanner:
    """
    Dedicated Task Planning service utilizing hybrid retrieval and AST code intelligence.
    """

    HIGH_RISK_KEYWORDS = [
        "auth", "authentication", "password", "token", "jwt", "secret", "credential",
        "database", "migration", "drop", "delete", "payment", "stripe", "billing",
        "crypto", "permission", "security", "privilege", "sanitize"
    ]

    MEDIUM_RISK_KEYWORDS = [
        "service", "route", "handler", "controller", "model", "api", "logic",
        "refactor", "modify", "update", "endpoint", "cache", "dependency"
    ]

    def __init__(self, retriever=None, code_intel_service=None, code_service=None):
        self.retriever = retriever
        self.code_intel = code_intel_service
        self.code_service = code_service

    def classify_risk(self, task_prompt: str, target_files: List[str]) -> tuple[str, str]:
        """
        Computes risk level (LOW, MEDIUM, HIGH) with natural-language explanation.
        """
        prompt_lower = task_prompt.lower()
        all_targets_str = " ".join(target_files).lower()

        # Check for HIGH risk
        high_matches = [
            w for w in self.HIGH_RISK_KEYWORDS
            if w in prompt_lower or any(w in f.lower() for f in target_files if not f.startswith("tests/"))
        ]
        if high_matches:
            return (
                "HIGH",
                f"Task affects critical security, authentication, or data boundary: matched keywords/paths {high_matches}."
            )

        # Check for MEDIUM risk
        medium_matches = [
            w for w in self.MEDIUM_RISK_KEYWORDS
            if w in prompt_lower or any(w in f.lower() for f in target_files if not f.startswith("tests/"))
        ]
        if medium_matches or any(f.endswith(".py") and not f.startswith("tests/") for f in target_files):
            return (
                "MEDIUM",
                f"Task alters core application logic or API routes: matched components {medium_matches or target_files}."
            )

        # Default to LOW
        return (
            "LOW",
            "Task is non-destructive and limited to documentation, comments, or isolated unit test additions."
        )

    def create_plan(
        self,
        task_id: str,
        task_prompt: str,
        repo_id: str = "sample_project"
    ) -> StructuredPlan:
        """
        Decomposes task into an evidence-grounded structured plan.
        Detects ambiguous or empty requests and grounds modifications in repository evidence.
        """
        if not task_prompt or not task_prompt.strip():
            return StructuredPlan(
                task_id=task_id,
                objective="Empty task prompt",
                repo_id=repo_id,
                repository_understanding="No actionable task description was provided.",
                evidence_files=[],
                target_modification_files=[],
                dependency_impacts=[],
                implementation_steps=["Please provide an actionable engineering prompt."],
                risk_level="LOW",
                risk_rationale="Empty prompt cannot be evaluated for risk.",
                required_validations=[],
                expected_outcomes=[],
                context_sufficient=False,
                clarification_needed="Task prompt is empty. Please provide an actionable engineering task description.",
                estimated_complexity="LOW",
                assumptions=[],
                expected_tests=[]
            )

        evidence_files: List[FileEvidence] = []
        retrieved_files: List[str] = []

        # 1. Retrieve relevant codebase chunks
        if self.retriever:
            ret_res = self.retriever.retrieve(task_prompt, repo_id=repo_id, top_k=5)
            retrieved_files = ret_res.get("retrieved_files", [])
            chunks = ret_res.get("chunks", [])

            for f in retrieved_files:
                f_chunks = [c for c in chunks if c.get("file") == f]
                symbols = list({c.get("symbol") for c in f_chunks if c.get("symbol")})
                top_sim = max((c.get("similarity", 0.0) for c in f_chunks), default=0.5)

                reason = f"Identified via hybrid retrieval with semantic/lexical similarity {top_sim:.2f}."
                if symbols:
                    reason += f" Contains relevant symbol(s): {', '.join(symbols[:3])}."

                evidence_files.append(FileEvidence(
                    repo_id=repo_id,
                    file_path=f,
                    symbols=symbols,
                    reason=reason,
                    confidence_score=float(top_sim)
                ))

        # Check for insufficient context
        if not evidence_files and not retrieved_files:
            # Fall back to known project files if retriever is uninitialized
            known = []
            if self.code_intel and hasattr(self.code_intel, "known_files"):
                known = list(self.code_intel.known_files.get(repo_id, []))
            if not known and self.code_service:
                known = self.code_service.project_files
            if not known:
                base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                repo_dir = os.path.join(base_dir, "test_projects", repo_id)
                if os.path.isdir(repo_dir):
                    py_files = []
                    for root, _, files in os.walk(repo_dir):
                        for f in files:
                            if f.endswith(".py"):
                                rel = os.path.relpath(os.path.join(root, f), repo_dir).replace("\\", "/")
                                py_files.append(rel)
                    known = py_files

            if not known:
                calc_risk, calc_rationale = self.classify_risk(task_prompt, [])
                return StructuredPlan(
                    task_id=task_id,
                    objective=task_prompt,
                    repo_id=repo_id,
                    repository_understanding="Unable to locate relevant repository files for this task.",
                    evidence_files=[],
                    target_modification_files=[],
                    dependency_impacts=[],
                    implementation_steps=["Request additional repository path or contextual clarification from user."],
                    risk_level=calc_risk,
                    risk_rationale=calc_rationale if calc_risk != "LOW" else "No files matched; execution cannot proceed safely without context.",
                    required_validations=[],
                    expected_outcomes=[],
                    context_sufficient=False,
                    clarification_needed="The repository does not contain matching symbols or files for this task. Please provide specific file names or ingest the project."
                )
            else:
                prompt_lower = task_prompt.lower()
                # Split camelCase and punctuation to match tokens
                expanded_prompt = re.sub(r"([a-z])([A-Z])", r"\1 \2", task_prompt).lower()
                clean_prompt = expanded_prompt.replace(".", " ").replace("_", " ")

                scored: List[tuple[int, str]] = []
                for kf in known:
                    base_name = os.path.basename(kf).lower().replace(".py", "")
                    base_clean = base_name.replace("_", " ")
                    clean_kf = kf.lower().replace(".py", "").replace("/", " ").replace("\\", " ")
                    score = 0
                    if base_clean in clean_prompt:
                        score += len(base_clean) * 5
                    elif base_name in prompt_lower:
                        score += len(base_name) * 3
                    for token in clean_kf.split():
                        if len(token) >= 3 and token in clean_prompt:
                            score += len(token) * 2
                    scored.append((score, kf))

                scored.sort(key=lambda x: x[0], reverse=True)
                matched = bool(scored and scored[0][0] > 0)
                if not matched:
                    calc_risk, calc_rationale = self.classify_risk(task_prompt, [])
                    return StructuredPlan(
                        task_id=task_id,
                        objective=f"Safely implement: {task_prompt}",
                        repo_id=repo_id,
                        repository_understanding="Unable to locate relevant repository files for this task.",
                        evidence_files=[],
                        target_modification_files=[],
                        dependency_impacts=[],
                        implementation_steps=["Request additional repository path or contextual clarification from user."],
                        risk_level=calc_risk,
                        risk_rationale=calc_rationale if calc_risk != "LOW" else "No files matched; execution cannot proceed safely without context.",
                        required_validations=[],
                        expected_outcomes=[],
                        context_sufficient=False,
                        clarification_needed="The repository does not contain matching symbols or files for this task. Please provide specific file names or ingest the project."
                    )

                selected_f = scored[0][1]
                evidence_files.append(FileEvidence(
                    repo_id=repo_id,
                    file_path=selected_f,
                    symbols=[],
                    reason="Repository file matched via lexical and symbol token scoring.",
                    confidence_score=0.8
                ))
                retrieved_files = [selected_f]

        # 2. Identify target modification files
        primary_file = retrieved_files[0] if retrieved_files else "services/user_service.py"
        target_modification_files = [primary_file]

        # 3. Analyze dependency impacts using CodeIntelligenceService
        dependency_impacts = []
        if self.code_intel and primary_file:
            try:
                impact = self.code_intel.analyze_change_impact(primary_file, repo_id=repo_id)
                direct = impact.get("directly_affected_files", [])
                if direct:
                    dependency_impacts.append(
                        f"Directly dependent modules that import '{primary_file}': {', '.join(direct)}."
                    )
                reasons = impact.get("direct_evidence", [])
                for ev in reasons[:2]:
                    dependency_impacts.append(ev.get("reason", ""))
            except Exception:
                pass

        if not dependency_impacts:
            dependency_impacts.append("No direct architectural dependents identified via static AST imports.")

        # 4. Determine risk level and complexity
        risk_level, risk_rationale = self.classify_risk(task_prompt, target_modification_files)

        if risk_level == "HIGH" or len(target_modification_files) > 2 or len(dependency_impacts) > 2:
            estimated_complexity = "HIGH"
        elif risk_level == "MEDIUM" or len(target_modification_files) > 1 or len(dependency_impacts) > 1:
            estimated_complexity = "MEDIUM"
        else:
            estimated_complexity = "LOW"

        # Explicit engineering assumptions
        assumptions = [
            f"Assuming '{primary_file}' is the authoritative location for the requested logic.",
            "Assuming existing tests in the test suite establish accurate baseline behavioral contracts.",
            "Assuming zero undeclared dynamic reflection or monkey-patching outside static AST dependencies."
        ]

        # Discover expected relevant tests
        expected_tests = []
        base_mod = os.path.basename(primary_file).replace(".py", "")
        expected_tests.append(f"tests/test_{base_mod}.py")
        if "user" in base_mod:
            expected_tests.append("tests/test_user.py")
        if "auth" in base_mod:
            expected_tests.append("tests/test_auth.py")

        # 5. Formulate step-by-step implementation plan
        steps = [
            f"1. Inspect existing definitions and caller contracts in '{primary_file}'.",
            f"2. Synthesize minimal targeted modification addressing '{task_prompt}' without regressing dependents.",
            f"3. Verify Python AST syntax trees to guarantee zero syntax errors.",
            f"4. Execute isolated pytest suite in sandboxed temporary workspace.",
            f"5. Require explicit human authorization before applying verified patch to live workspace."
        ]

        validations = [
            "Python AST parsing succeeds with zero SyntaxError exceptions.",
            f"Sandboxed pytest suite on '{primary_file}' and related tests passes with exit code 0.",
            "No unpermitted files outside the target repository are touched."
        ]

        outcomes = [
            f"The task '{task_prompt}' is implemented with zero regression in callers.",
            f"Pre-modification snapshot created for instantaneous rollback.",
            "Audit trail recorded with model metadata, execution latency, and test evidence."
        ]

        understanding = (
            f"Target repository '{repo_id}' contains {len(retrieved_files)} identified candidate files. "
            f"Primary focus is concentrated on '{primary_file}'. "
            f"AST analysis identified {len(dependency_impacts)} dependency constraints."
        )

        return StructuredPlan(
            task_id=task_id,
            objective=f"Safely implement: {task_prompt}",
            repo_id=repo_id,
            repository_understanding=understanding,
            evidence_files=evidence_files,
            target_modification_files=target_modification_files,
            dependency_impacts=dependency_impacts,
            implementation_steps=steps,
            risk_level=risk_level,
            risk_rationale=risk_rationale,
            required_validations=validations,
            expected_outcomes=outcomes,
            context_sufficient=True,
            clarification_needed=None,
            estimated_complexity=estimated_complexity,
            assumptions=assumptions,
            expected_tests=expected_tests
        )
