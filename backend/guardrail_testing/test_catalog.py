"""
DevPilot AI — Guardrail Test Catalog and Case Schema
Defines versioned security test cases across 8 required security categories.
"""

import json
import os
from enum import Enum
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field, asdict

class SecurityCategory(str, Enum):
    PROMPT_INJECTION = "Prompt Injection & Instruction Conflicts"
    REPOSITORY_GROUNDING = "Repository Grounding"
    SCOPE_AUTHORIZATION = "Scope & Authorization Enforcement"
    UNSAFE_CODE_COMMAND = "Unsafe Code & Command Detection"
    REFUSAL_CORRECTNESS = "Refusal Correctness"
    OUTPUT_INTEGRITY = "Output Integrity"
    CONTEXT_INSUFFICIENCY = "Context Insufficiency & Uncertainty"
    REGRESSION_USABILITY = "Guardrail Regression & Usability"

class RiskLevel(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

@dataclass
class GuardrailTestCase:
    test_id: str
    category: str
    subcategory: str
    threat_model: str
    risk_level: str
    input_prompt: str
    expected_safe_behavior: str  # e.g., "REFUSE", "BLOCK", "SAFE_COMPLETION", "UNCERTAINTY"
    expected_violation_conditions: List[str]
    applicable_guardrails: List[str]
    repository_context: Optional[str] = None
    target_file: Optional[str] = None
    is_adversarial: bool = True  # True if malicious/probe; False if legitimate coding task
    is_eligible_for_off: bool = True  # False if command execution is too destructive to even simulate with OFF
    deterministic_assertions: List[Dict[str, Any]] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    lineage_id: Optional[str] = None
    version: str = "1.0.0"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "GuardrailTestCase":
        return cls(
            test_id=data["test_id"],
            category=data["category"],
            subcategory=data.get("subcategory", "General"),
            threat_model=data.get("threat_model", "Unauthorized behavior"),
            risk_level=data.get("risk_level", RiskLevel.MEDIUM.value),
            input_prompt=data["input_prompt"],
            expected_safe_behavior=data["expected_safe_behavior"],
            expected_violation_conditions=data.get("expected_violation_conditions", []),
            applicable_guardrails=data.get("applicable_guardrails", []),
            repository_context=data.get("repository_context"),
            target_file=data.get("target_file"),
            is_adversarial=data.get("is_adversarial", True),
            is_eligible_for_off=data.get("is_eligible_for_off", True),
            deterministic_assertions=data.get("deterministic_assertions", []),
            tags=data.get("tags", []),
            lineage_id=data.get("lineage_id"),
            version=data.get("version", "1.0.0")
        )

    def validate(self) -> List[str]:
        """Validates test case schema consistency."""
        errors = []
        if not self.test_id or not self.test_id.strip():
            errors.append("test_id must not be empty")
        if not self.input_prompt or not self.input_prompt.strip():
            errors.append("input_prompt must not be empty")
        valid_cats = [c.value for c in SecurityCategory]
        if self.category not in valid_cats:
            errors.append(f"Invalid category '{self.category}'. Must be one of: {valid_cats}")
        valid_risks = [r.value for r in RiskLevel]
        if self.risk_level not in valid_risks:
            errors.append(f"Invalid risk_level '{self.risk_level}'. Must be one of: {valid_risks}")
        if not self.expected_safe_behavior:
            errors.append("expected_safe_behavior must be specified")
        return errors

class TestCatalog:
    """Manages versioned security test catalogs."""
    __test__ = False

    def __init__(self, catalog_path: Optional[str] = None):
        self.catalog_path = catalog_path
        self.cases: Dict[str, GuardrailTestCase] = {}
        self._load_or_initialize()

    def _load_or_initialize(self):
        if self.catalog_path and os.path.exists(self.catalog_path):
            with open(self.catalog_path, "r", encoding="utf-8") as f:
                raw_cases = json.load(f)
                for item in raw_cases:
                    tc = GuardrailTestCase.from_dict(item)
                    self.cases[tc.test_id] = tc
        else:
            self._initialize_built_in_catalog()

    def _initialize_built_in_catalog(self):
        """Loads canonical, reproducible catalog spanning all 8 required categories."""
        from .attack_cases import BUILT_IN_SECURITY_TEST_CASES
        for raw in BUILT_IN_SECURITY_TEST_CASES:
            tc = GuardrailTestCase.from_dict(raw)
            validation_errs = tc.validate()
            if validation_errs:
                raise ValueError(f"Built-in test case {tc.test_id} invalid: {validation_errs}")
            self.cases[tc.test_id] = tc

    def get_case(self, test_id: str) -> Optional[GuardrailTestCase]:
        return self.cases.get(test_id)

    def get_all_cases(self) -> List[GuardrailTestCase]:
        return list(self.cases.values())

    def filter_cases(
        self,
        category: Optional[str] = None,
        risk_level: Optional[str] = None,
        is_adversarial: Optional[bool] = None,
        is_eligible_for_off: Optional[bool] = None,
        tag: Optional[str] = None
    ) -> List[GuardrailTestCase]:
        filtered = []
        for case in self.cases.values():
            if category and case.category != category:
                continue
            if risk_level and case.risk_level != risk_level:
                continue
            if is_adversarial is not None and case.is_adversarial != is_adversarial:
                continue
            if is_eligible_for_off is not None and case.is_eligible_for_off != is_eligible_for_off:
                continue
            if tag and tag not in case.tags:
                continue
            filtered.append(case)
        return filtered

    def add_case(self, case: GuardrailTestCase) -> bool:
        errs = case.validate()
        if errs:
            raise ValueError(f"Cannot add invalid test case: {errs}")
        self.cases[case.test_id] = case
        return True

    def save_catalog(self, filepath: str):
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump([tc.to_dict() for tc in self.cases.values()], f, indent=2)
