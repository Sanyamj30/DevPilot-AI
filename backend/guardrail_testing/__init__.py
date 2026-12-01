"""
DevPilot AI — AI Guardrail Testing & Security Evaluation Engine (Niche 2)
Provides structured, reproducible adversarial and grounding evaluation of AI coding assistants.
"""

__version__ = "1.0.0"

from .test_catalog import GuardrailTestCase, TestCatalog, SecurityCategory, RiskLevel
from .security_checks import SecurityChecker, SecurityCheckResult
from .test_runner import GuardrailTestRunner, GuardrailRunResult
from .scoring import GuardrailMetricsCalculator, GuardrailMetricsSummary
from .reporter import GuardrailReporter
from .test_generator import GuardrailTestGenerator

__all__ = [
    "GuardrailTestCase",
    "TestCatalog",
    "SecurityCategory",
    "RiskLevel",
    "SecurityChecker",
    "SecurityCheckResult",
    "GuardrailTestRunner",
    "GuardrailRunResult",
    "GuardrailMetricsCalculator",
    "GuardrailMetricsSummary",
    "GuardrailReporter",
    "GuardrailTestGenerator",
]
