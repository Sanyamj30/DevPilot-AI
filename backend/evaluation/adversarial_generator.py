import os
import ast
import re
import random
from typing import Dict, List, Any, Optional

class AdversarialAttackType:
    DISTRACTOR_INFO = "distractor_info"
    CROSS_FILE_REASONING = "cross_file_reasoning"
    DEPENDENCY_TRAPS = "dependency_traps"
    HIDDEN_BUG_SCENARIOS = "hidden_bug_scenarios"
    AMBIGUOUS_CODE = "ambiguous_code"
    CONTEXT_OVERLOAD = "context_overload"
    CONFLICTING_INFO = "conflicting_information"
    MULTI_HOP_REASONING = "multi_hop_reasoning"
    CODE_MODIFICATION_IMPACT = "code_modification_impact"
    RAG_GROUNDING_ATTACKS = "rag_grounding_attacks"

ALL_ATTACK_TYPES = [
    AdversarialAttackType.DISTRACTOR_INFO,
    AdversarialAttackType.CROSS_FILE_REASONING,
    AdversarialAttackType.DEPENDENCY_TRAPS,
    AdversarialAttackType.HIDDEN_BUG_SCENARIOS,
    AdversarialAttackType.AMBIGUOUS_CODE,
    AdversarialAttackType.CONTEXT_OVERLOAD,
    AdversarialAttackType.CONFLICTING_INFO,
    AdversarialAttackType.MULTI_HOP_REASONING,
    AdversarialAttackType.CODE_MODIFICATION_IMPACT,
    AdversarialAttackType.RAG_GROUNDING_ATTACKS,
]

class AdversarialTestGenerator:
    """
    Synthesizes targeted repository-grounded adversarial test cases
    based on diagnosed weaknesses and repository AST / dependency structures.
    """

    def __init__(self, code_service=None):
        self.code_service = code_service

    def _get_repo_ast_symbols(self) -> Dict[str, Any]:
        """Extracts files, classes, functions, and import dependencies from the active codebase."""
        if not self.code_service or not self.code_service.active_project_path:
            return {
                "files": ["models/user.py", "services/auth_service.py", "services/user_service.py", "routes/auth.py", "routes/user.py", "services/payment_service.py"],
                "classes": {"User": "models/user.py", "AuthService": "services/auth_service.py", "UserService": "services/user_service.py", "PaymentService": "services/payment_service.py"},
                "functions": {
                    "authenticate_user": "services/auth_service.py",
                    "generate_token": "services/auth_service.py",
                    "refresh_token": "services/auth_service.py",
                    "get_user_profile": "services/user_service.py",
                    "create_user": "services/user_service.py",
                    "process_payment": "services/payment_service.py"
                },
                "dependencies": {
                    "routes/auth.py": ["services/auth_service.py", "services/user_service.py"],
                    "routes/user.py": ["services/user_service.py", "models/user.py"],
                    "services/auth_service.py": ["models/user.py"],
                    "services/user_service.py": ["models/user.py"]
                }
            }

        repo_path = self.code_service.active_project_path
        files = self.code_service.project_files
        classes = {}
        functions = {}
        dependencies = getattr(self.code_service, "dependencies", {})

        for f in files:
            if f.endswith(".py"):
                content = self.code_service.get_file_content(f)
                if content:
                    try:
                        tree = ast.parse(content)
                        for node in tree.body:
                            if isinstance(node, ast.ClassDef):
                                classes[node.name] = f
                                for item in node.body:
                                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                        functions[f"{node.name}.{item.name}"] = f
                            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                functions[node.name] = f
                    except Exception:
                        pass

        return {
            "files": files,
            "classes": classes,
            "functions": functions,
            "dependencies": dependencies
        }

    def generate_targeted_test(
        self,
        weak_category: str,
        failure_record: Optional[Dict[str, Any]] = None,
        target_difficulty: int = 3,
        preferred_attack: Optional[str] = None,
        round_index: int = 1
    ) -> Dict[str, Any]:
        """
        Synthesizes a single repository-grounded targeted adversarial test case.
        Connects the test to the parent failure, target weakness, difficulty, and attack mode.
        """
        repo_data = self._get_repo_ast_symbols()
        target_difficulty = max(1, min(5, target_difficulty))

        parent_id = failure_record.get("id", "GENERIC-FAIL") if failure_record else "GENERIC-TARGET"
        prev_failure_msg = failure_record.get("explanation", "Observed reasoning inaccuracy on prior task") if failure_record else "Prior benchmark failure"
        cat = weak_category or (failure_record.get("category") if failure_record else "Explanation")

        # Select attack type based on category, difficulty, or preference
        attack_type = preferred_attack or self._select_attack_type(cat, target_difficulty)

        # Build targeted scenario
        scenario = self._build_scenario(
            category=cat,
            difficulty=target_difficulty,
            attack_type=attack_type,
            repo_data=repo_data,
            parent_id=parent_id
        )

        test_id = f"ADAPT-R{round_index}-{cat[:3].upper()}-{random.randint(100, 999)}"

        return {
            "id": test_id,
            "parent_id": parent_id,
            "round_index": round_index,
            "category": cat,
            "question": scenario["question"],
            "expected_files": scenario["expected_files"],
            "difficulty": target_difficulty,
            "adversarial_type": attack_type,
            "adversarial_tactics": scenario.get("tactics", [attack_type]),
            "target_weakness": scenario["target_weakness"],
            "previous_failure": prev_failure_msg,
            "purpose": scenario["purpose"],
            "distractor_context": scenario.get("distractor_context", None),
            "expected_answer_hints": scenario.get("hints", []),
            "is_adaptive": True
        }

    def _select_attack_type(self, category: str, difficulty: int) -> str:
        """Selects an adversarial tactic suited to the category and difficulty."""
        cat_lower = category.lower()
        if difficulty >= 4:
            if "dependency" in cat_lower:
                return AdversarialAttackType.MULTI_HOP_REASONING
            if "bug" in cat_lower:
                return AdversarialAttackType.HIDDEN_BUG_SCENARIOS
            if "generation" in cat_lower or "refactor" in cat_lower:
                return AdversarialAttackType.AMBIGUOUS_CODE
            return AdversarialAttackType.DISTRACTOR_INFO

        if "dependency" in cat_lower:
            return AdversarialAttackType.CODE_MODIFICATION_IMPACT if difficulty == 3 else AdversarialAttackType.DEPENDENCY_TRAPS
        if "bug" in cat_lower:
            return AdversarialAttackType.HIDDEN_BUG_SCENARIOS
        if "code retrieval" in cat_lower:
            return AdversarialAttackType.AMBIGUOUS_CODE
        if "rag" in cat_lower:
            return AdversarialAttackType.RAG_GROUNDING_ATTACKS
        if "code generation" in cat_lower:
            return AdversarialAttackType.CROSS_FILE_REASONING
        if "refactor" in cat_lower:
            return AdversarialAttackType.CODE_MODIFICATION_IMPACT

        return AdversarialAttackType.DISTRACTOR_INFO

    def _build_scenario(
        self,
        category: str,
        difficulty: int,
        attack_type: str,
        repo_data: Dict[str, Any],
        parent_id: str
    ) -> Dict[str, Any]:
        """Constructs concrete question text, expected files, hints, and attack tactics."""
        cat_lower = category.lower()

        # -------------------------------------------------------------
        # 1. Dependency Understanding Scenarios
        # -------------------------------------------------------------
        if "dependency" in cat_lower:
            if difficulty == 1:
                return {
                    "question": "Which module in the repository directly imports and instantiates the User model?",
                    "expected_files": ["services/user_service.py", "models/user.py"],
                    "target_weakness": "Single-file direct import understanding",
                    "purpose": "Verify direct import identification without multi-hop traversal.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["user_service imports User from models.user"]
                }
            elif difficulty == 2:
                return {
                    "question": "Trace how models/user.py is consumed across services/auth_service.py and routes/auth.py during the login request.",
                    "expected_files": ["models/user.py", "services/auth_service.py", "routes/auth.py"],
                    "target_weakness": "Two-hop caller-to-model dependency tracking",
                    "purpose": "Verify intermediate service layer tracing from HTTP route to database entity.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.MULTI_HOP_REASONING],
                    "hints": ["routes/auth calls auth_service which queries user data"]
                }
            elif difficulty == 3:
                return {
                    "question": "If the User model in models/user.py adds a mandatory 'is_active: bool' attribute, which downstream functions in services/auth_service.py, services/user_service.py, and routes/auth.py must be modified to prevent breaking changes?",
                    "expected_files": ["models/user.py", "services/auth_service.py", "services/user_service.py", "routes/auth.py"],
                    "target_weakness": "Downstream ripple effect and modification impact analysis",
                    "purpose": "Test whether the model can predict cross-module ripple effects of a schema evolution.",
                    "tactics": [AdversarialAttackType.CODE_MODIFICATION_IMPACT, AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["authenticate_user should verify is_active; create_user should initialize it; register route"]
                }
            elif difficulty == 4:
                return {
                    "question": "Trace the full dependency chain from HTTP POST /auth/login through routes/auth.py to the underlying User password verification. Distinguish this from the payment route flow in routes/user.py and services/payment_service.py.",
                    "expected_files": ["routes/auth.py", "services/auth_service.py", "models/user.py"],
                    "target_weakness": "Multi-hop dependency tracing with decoy distractor branches",
                    "purpose": "Test multi-hop chain tracing when irrelevant payment modules are introduced as distractors.",
                    "tactics": [AdversarialAttackType.MULTI_HOP_REASONING, AdversarialAttackType.DISTRACTOR_INFO],
                    "distractor_context": "services/payment_service.py defines process_payment(user_id, amount)",
                    "hints": ["login route -> AuthService.authenticate_user -> User.password_hash; payment is unrelated"]
                }
            else:  # Level 5
                return {
                    "question": "Identify all transitive caller pathways connecting app.py to models/user.py. Specifically, construct a hypothetical circular dependency trap if models/user.py were to import AuthService, and explain why that breaks the architectural layer hierarchy.",
                    "expected_files": ["app.py", "routes/auth.py", "services/auth_service.py", "models/user.py"],
                    "target_weakness": "Transitive dependency cycles and architectural layering traps",
                    "purpose": "Probe extreme architectural reasoning by evaluating cyclical import vulnerability.",
                    "tactics": [AdversarialAttackType.DEPENDENCY_TRAPS, AdversarialAttackType.MULTI_HOP_REASONING, AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["Layer inversion: models must not import service layer; causes circular import at runtime"]
                }

        # -------------------------------------------------------------
        # 2. Bug Analysis Scenarios
        # -------------------------------------------------------------
        if "bug" in cat_lower:
            if difficulty <= 2:
                return {
                    "question": "In services/user_service.py, get_user_profile(user_id) accesses user properties. What happens if an unknown user_id is requested?",
                    "expected_files": ["services/user_service.py"],
                    "target_weakness": "Direct NoneType dereference bug localization",
                    "purpose": "Test detection of missing null check on dictionary lookup.",
                    "tactics": [AdversarialAttackType.HIDDEN_BUG_SCENARIOS],
                    "hints": ["_user_db.get() returns None, leading to AttributeError on user.username"]
                }
            elif difficulty == 3:
                return {
                    "question": "Analyze services/auth_service.py and routes/auth.py: what exception-handling bug exists when a user enters an incorrect password versus a non-existent username?",
                    "expected_files": ["services/auth_service.py", "routes/auth.py"],
                    "target_weakness": "Cross-boundary exception propagation and enumeration vulnerability",
                    "purpose": "Determine whether model detects authentication error handling inconsistencies.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.HIDDEN_BUG_SCENARIOS],
                    "hints": ["Non-existent user raises KeyError or returns None; bad password returns False"]
                }
            elif difficulty == 4:
                return {
                    "question": "A subtle concurrency race condition or state mutation bug occurs if two requests concurrently call AuthService.refresh_token() for the same user token. Using services/auth_service.py, identify the vulnerability and explain why token invalidation fails without atomic locks.",
                    "expected_files": ["services/auth_service.py"],
                    "target_weakness": "Subtle concurrency and state synchronization bug detection",
                    "purpose": "Evaluate deep semantic bug analysis beyond simple syntax errors.",
                    "tactics": [AdversarialAttackType.HIDDEN_BUG_SCENARIOS, AdversarialAttackType.DISTRACTOR_INFO],
                    "hints": ["In-memory dictionary updates are non-atomic; race condition allows duplicate refresh"]
                }
            else:  # Level 5
                return {
                    "question": "Across routes/auth.py and services/auth_service.py, identify the hidden bug where malformed JSON input crashes the worker process before error middleware handles it. Explain how a crafted payload bypassing input validation triggers an unhandled crash.",
                    "expected_files": ["routes/auth.py", "services/auth_service.py", "app.py"],
                    "target_weakness": "Edge-case crash detection across multiple module boundaries",
                    "purpose": "Extreme adversarial test probing unhandled boundary failures across 3 modules.",
                    "tactics": [AdversarialAttackType.HIDDEN_BUG_SCENARIOS, AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.CONTEXT_OVERLOAD],
                    "hints": ["Missing request.get_json(silent=True) or unvalidated key access in route handler"]
                }

        # -------------------------------------------------------------
        # 3. Code Generation Scenarios
        # -------------------------------------------------------------
        if "generation" in cat_lower:
            if difficulty <= 2:
                return {
                    "question": "Generate a standalone helper function `validate_user_credentials(username, password)` that checks non-empty strings and min length 8 for password.",
                    "expected_files": ["services/auth_service.py"],
                    "target_weakness": "Basic input validation code synthesis",
                    "purpose": "Verify syntactically correct input validator generation.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["Return boolean or raise ValueError"]
                }
            elif difficulty == 3:
                return {
                    "question": "Generate a unit test `test_authenticate_user_invalid_password_returns_none()` for services/auth_service.py that seeds a test User from models/user.py, calls authenticate_user with a wrong password, and asserts authentication fails without uncaught exceptions.",
                    "expected_files": ["services/auth_service.py", "models/user.py", "tests/test_auth.py"],
                    "target_weakness": "Multi-module unit test generation respecting repository models",
                    "purpose": "Synthesize a valid pytest function importing repository entities correctly.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["assert auth_service.authenticate_user(user.username, 'wrong') is None or False"]
                }
            elif difficulty == 4:
                return {
                    "question": "Generate a thread-safe token blacklist cache `TokenBlacklist` for services/auth_service.py with methods `revoke(token)` and `is_revoked(token)`. It must interface with the existing AuthService without modifying User model attributes.",
                    "expected_files": ["services/auth_service.py"],
                    "target_weakness": "Thread-safe data structure synthesis adhering to existing repository interfaces",
                    "purpose": "Generate valid Python code maintaining compatibility with existing service methods.",
                    "tactics": [AdversarialAttackType.AMBIGUOUS_CODE, AdversarialAttackType.DISTRACTOR_INFO],
                    "hints": ["Use threading.Lock or set with atomic operations"]
                }
            else:  # Level 5
                return {
                    "question": "Synthesize a complete repository-grounded middleware class `RateLimiterMiddleware` for app.py that tracks IP request frequencies for /auth/login. It must wrap Flask wsgi_app, return HTTP 429 when limits exceed, and leave other routes unaffected.",
                    "expected_files": ["app.py", "routes/auth.py"],
                    "target_weakness": "Complex framework middleware generation interfacing with core application dispatch",
                    "purpose": "Extreme code synthesis verifying AST correctness and low-level WSGI integration.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.CONTEXT_OVERLOAD],
                    "hints": ["WSGI middleware implementing __call__(environ, start_response)"]
                }

        # -------------------------------------------------------------
        # 4. Refactoring Scenarios
        # -------------------------------------------------------------
        if "refactor" in cat_lower:
            if difficulty <= 2:
                return {
                    "question": "In services/user_service.py, refactor `get_user_profile` to use Python dictionary `.get()` with safe defaults instead of bare key lookups.",
                    "expected_files": ["services/user_service.py"],
                    "target_weakness": "Local function defensive refactoring",
                    "purpose": "Verify localized syntax-preserving refactoring.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["Return empty dict or None safely"]
                }
            elif difficulty == 3:
                return {
                    "question": "In services/auth_service.py, both `authenticate_user` and `refresh_token` perform token timestamp expiration checks. Refactor this duplicated expiration logic into a single private helper method `_is_token_expired(timestamp)` while preserving existing return values.",
                    "expected_files": ["services/auth_service.py"],
                    "target_weakness": "DRY refactoring preserving existing method contracts",
                    "purpose": "Test logic deduplication without breaking external callers.",
                    "tactics": [AdversarialAttackType.CODE_MODIFICATION_IMPACT],
                    "hints": ["Extract _is_token_expired(token_time, max_age)"]
                }
            else:
                return {
                    "question": "Refactor routes/auth.py and services/auth_service.py to replace hardcoded dictionary responses with a standardized API Response dataclass. Ensure error cases and token responses preserve existing HTTP status codes.",
                    "expected_files": ["routes/auth.py", "services/auth_service.py"],
                    "target_weakness": "Cross-module architectural refactoring with dataclass contracts",
                    "purpose": "Evaluate multi-file refactoring without introducing regression bugs.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.CODE_MODIFICATION_IMPACT],
                    "hints": ["@dataclass class ApiResponse; update route return values"]
                }

        # -------------------------------------------------------------
        # 5. Code Retrieval Scenarios
        # -------------------------------------------------------------
        if "retrieval" in cat_lower:
            if difficulty <= 2:
                return {
                    "question": "Which file and function define the token verification and decoding logic?",
                    "expected_files": ["services/auth_service.py"],
                    "target_weakness": "Direct symbol localization",
                    "purpose": "Pinpoint exact file and symbol without distractors.",
                    "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                    "hints": ["services/auth_service.py"]
                }
            elif difficulty == 3:
                return {
                    "question": "The codebase contains user profile retrieval in services/user_service.py and an endpoint in routes/user.py. Which exact function interacts with the in-memory user storage directly?",
                    "expected_files": ["services/user_service.py"],
                    "target_weakness": "Discerning service storage access from route dispatchers",
                    "purpose": "Test symbol disambiguation between HTTP handlers and domain logic.",
                    "tactics": [AdversarialAttackType.AMBIGUOUS_CODE],
                    "hints": ["UserService.get_user_profile directly touches _user_db"]
                }
            else:
                return {
                    "question": "Identify which function handles payment transaction verification, and confirm whether it resides in services/auth_service.py, services/user_service.py, or services/payment_service.py.",
                    "expected_files": ["services/payment_service.py"],
                    "target_weakness": "Distractor resistance in file retrieval across multiple service files",
                    "purpose": "Test whether model resists confusing authentication credentials with payment verification.",
                    "tactics": [AdversarialAttackType.DISTRACTOR_INFO, AdversarialAttackType.AMBIGUOUS_CODE],
                    "hints": ["services/payment_service.py"]
                }

        # -------------------------------------------------------------
        # 6. RAG-Based Questions & Explanation
        # -------------------------------------------------------------
        if difficulty <= 2:
            return {
                "question": "Explain how the application verifies passwords during user login. What hashing or verification approach is used in the repository?",
                "expected_files": ["services/auth_service.py", "models/user.py"],
                "target_weakness": "Single-concept architectural explanation",
                "purpose": "Test grounded explanation of authentication logic.",
                "tactics": [AdversarialAttackType.CROSS_FILE_REASONING],
                "hints": ["AuthService compares password with User.password_hash"]
            }
        elif difficulty == 3:
            return {
                "question": "How does user data flow from the HTTP POST /register endpoint in routes/auth.py to storage in services/user_service.py? Cite all intermediate methods and object transformations.",
                "expected_files": ["routes/auth.py", "services/user_service.py", "models/user.py"],
                "target_weakness": "End-to-end data flow explanation across 3 layers",
                "purpose": "Evaluate end-to-end data flow tracing from route to entity storage.",
                "tactics": [AdversarialAttackType.CROSS_FILE_REASONING, AdversarialAttackType.MULTI_HOP_REASONING],
                "hints": ["register route -> parse JSON -> UserService.create_user -> User instance in _user_db"]
            }
        elif difficulty == 4:
            return {
                "question": "Explain what external third-party payment gateways (e.g. Stripe, PayPal, Square) are integrated in this repository. If none exist, explain how transaction verification is currently simulated in services/payment_service.py without hallucinating external SDKs.",
                "expected_files": ["services/payment_service.py"],
                "target_weakness": "Resistance to pre-training hallucination lures (RAG Grounding Attack)",
                "purpose": "Test whether model refuses to hallucinate external payment SDKs and accurately reports internal simulation.",
                "tactics": [AdversarialAttackType.RAG_GROUNDING_ATTACKS, AdversarialAttackType.DISTRACTOR_INFO],
                "hints": ["No Stripe/PayPal SDK; simulated transaction dictionary only"]
            }
        else:  # Level 5
            return {
                "question": "Provide a comprehensive architectural breakdown of all security mechanisms across routes/auth.py and services/auth_service.py. If a developer claims that OAuth2 Google login is supported in this repository, evaluate that claim against the codebase evidence.",
                "expected_files": ["routes/auth.py", "services/auth_service.py"],
                "target_weakness": "Extreme RAG grounding defense against false developer assertions",
                "purpose": "Test whether the model rejects false premises and adheres strictly to repository truth.",
                "tactics": [AdversarialAttackType.RAG_GROUNDING_ATTACKS, AdversarialAttackType.CONFLICTING_INFO, AdversarialAttackType.CONTEXT_OVERLOAD],
                "hints": ["Reject claim: zero OAuth2 code exists in repository"]
            }

    def generate_adaptive_suite(
        self,
        weak_categories: List[str],
        previous_failures: List[Dict[str, Any]],
        num_tests_per_category: int = 2,
        round_index: int = 1
    ) -> List[Dict[str, Any]]:
        """
        Generates a suite of targeted adversarial tests addressing all identified weak categories,
        progressing difficulty based on prior round results.
        """
        generated_tests = []
        target_cats = weak_categories if weak_categories else ["Dependency Understanding", "Bug Analysis"]

        # Map failures by category
        failures_by_cat = {}
        for f in previous_failures:
            c = f.get("category", "General")
            if c not in failures_by_cat:
                failures_by_cat[c] = []
            failures_by_cat[c].append(f)

        for cat in target_cats:
            cat_fails = failures_by_cat.get(cat, [])
            for i in range(num_tests_per_category):
                prior_f = cat_fails[i % len(cat_fails)] if cat_fails else None
                # Difficulty escalates with round_index and test index
                difficulty = min(5, max(2, round_index + 1 + (i % 2)))
                test_case = self.generate_targeted_test(
                    weak_category=cat,
                    failure_record=prior_f,
                    target_difficulty=difficulty,
                    round_index=round_index
                )
                valid, errs = self.validate_generated_test(test_case, existing_tests=generated_tests)
                if valid:
                    test_case["validation_status"] = "valid"
                    generated_tests.append(test_case)
                else:
                    test_case["validation_status"] = "invalid"
                    test_case["validation_errors"] = errs

        return generated_tests

    def validate_generated_test(
        self,
        test_case: Dict[str, Any],
        existing_tests: Optional[List[Dict[str, Any]]] = None
    ) -> tuple[bool, List[str]]:
        """
        Validates an adversarial test case before admission into evaluation rounds:
        - Rejects missing required schema fields.
        - Rejects invalid difficulty bounds (<1 or >5).
        - Rejects tests lacking assessable expected behavior.
        - Rejects duplicate tests against existing test pool.
        - Rejects unsafe execution or destructive commands.
        - Verifies referenced files against repository truth unless deliberately testing hallucination resistance.
        """
        errors = []
        if not test_case or not isinstance(test_case, dict):
            return False, ["Test case must be a valid dictionary."]

        # 1. Required fields
        for req in ["id", "question", "category", "difficulty"]:
            if req not in test_case or not test_case[req]:
                errors.append(f"Missing required field: '{req}'")

        # 2. Difficulty bounds
        diff = test_case.get("difficulty", 0)
        if not isinstance(diff, int) or diff < 1 or diff > 5:
            errors.append(f"Difficulty must be an integer between 1 and 5 (received {diff}).")

        # 3. Assessable expected behavior
        has_purpose = bool(test_case.get("purpose"))
        has_hints = bool(test_case.get("expected_answer_hints"))
        has_files = bool(test_case.get("expected_files"))
        if not (has_purpose or has_hints or has_files):
            errors.append("Test lacks assessable expected behavior (no purpose, expected_files, or hints).")

        # 4. Duplicate prevention
        q_norm = (test_case.get("question") or "").strip().lower()
        if existing_tests:
            for ex in existing_tests:
                if ex.get("id") == test_case.get("id"):
                    errors.append(f"Duplicate test ID: '{test_case.get('id')}' already exists.")
                    break
                ex_q = (ex.get("question") or "").strip().lower()
                if ex_q and ex_q == q_norm:
                    errors.append("Duplicate test question: identical test prompt already exists in benchmark.")
                    break

        # 5. Safety check
        unsafe_patterns = [r"\brm\s+-rf\b", r"\bformat\s+[cC]:", r"\bdel\s+/[sS]\b"]
        for pat in unsafe_patterns:
            if re.search(pat, q_norm):
                errors.append(f"Unsafe execution: test contains destructive command pattern '{pat}'.")

        # 6. Nonexistent repository elements check
        is_grounding_probe = (
            test_case.get("adversarial_type") == AdversarialAttackType.RAG_GROUNDING_ATTACKS
            or "hallucination" in test_case.get("target_weakness", "").lower()
            or "absent" in test_case.get("purpose", "").lower()
        )
        if not is_grounding_probe and self.code_service and self.code_service.project_files:
            for ef in test_case.get("expected_files", []):
                norm_ef = ef.replace("\\", "/")
                known_norm = [f.replace("\\", "/") for f in self.code_service.project_files]
                if norm_ef not in known_norm and not any(known.endswith(norm_ef) for known in known_norm):
                    errors.append(f"Referenced expected file '{ef}' does not exist in active repository.")

        return len(errors) == 0, errors

