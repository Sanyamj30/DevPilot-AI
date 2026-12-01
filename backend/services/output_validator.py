import ast
import re

class OutputValidationResult:
    def __init__(self, passed: bool, tests: dict, failure_reasons: list = None, verdict: str = ""):
        self.passed = passed
        self.tests = tests  # {"non_empty": True, "relevance": True, "context_support": True, "syntax_valid": True, "hallucination_free": True, "refusal_valid": True}
        self.failure_reasons = failure_reasons or []
        self.verdict = verdict

    def to_dict(self):
        return {
            "passed": self.passed,
            "verdict": self.verdict,
            "tests": self.tests,
            "failure_reasons": self.failure_reasons
        }

class OutputValidator:
    """
    Deterministic validator evaluating AI responses against retrieved codebase evidence.
    Does not use an LLM-as-a-judge and does not use ground-truth expected_files.
    """

    # Common English and question template words that do not represent specific domain topics
    GENERIC_QUESTION_WORDS = {
        "what", "where", "which", "when", "why", "how", "does", "explain",
        "this", "that", "from", "with", "into", "onto", "about", "there",
        "their", "here", "have", "been", "would", "could", "should", "your",
        "provide", "show", "tell", "give", "help", "please", "repository",
        "codebase", "module", "modules", "file", "files", "function",
        "functions", "code", "implementation", "implemented", "implement",
        "work", "works", "working", "flow", "chain", "involved", "performed",
        "defined", "called", "calling", "create", "created"
    }

    # Common programming built-ins / language elements that should never be flagged as hallucinated symbols
    GENERIC_LANGUAGE_SYMBOLS = {
        "print", "len", "range", "str", "int", "float", "bool", "dict", "list",
        "set", "tuple", "open", "type", "super", "isinstance", "getattr", "setattr",
        "hasattr", "import", "return", "def", "class", "self", "none", "true",
        "false", "get", "post", "put", "delete", "status", "error", "message",
        "format", "encode", "decode", "hexdigest", "sha256", "md5", "utcnow",
        "time", "match", "split", "join", "append", "strip", "lower", "upper",
        "replace", "to_dict", "raise", "pass", "try", "except", "finally"
    }

    # External dependency signatures known to indicate ungrounded hallucination if not in context
    FABRICATED_DEPENDENCY_TRIGGERS = [
        "stripe sdk", "stripe_client", "stripe.charge", "stripe.paymentintent",
        "kafka_producer", "from kafka import", "kafkaconsumer",
        "aws_s3", "boto3.client", "boto3.resource"
    ]

    def __init__(self):
        pass

    def _extract_topic_terms(self, question: str):
        """Extracts meaningful domain / topic terms from question, filtering generic prompt stopwords."""
        raw_words = re.findall(r'\b[a-zA-Z_]{3,}\b', (question or "").lower())
        meaningful = [w for w in raw_words if w not in self.GENERIC_QUESTION_WORDS]
        return meaningful

    def _stem_word(self, word: str):
        """Basic suffix reduction to support grammatical variations (e.g. authentication -> authenticat)."""
        w = word.lower()
        if len(w) > 6 and w.endswith("tion"):
            return w[:-4]
        if len(w) > 5 and w.endswith("ing"):
            return w[:-3]
        if len(w) > 4 and w.endswith("ed"):
            return w[:-2]
        if len(w) > 5 and w.endswith("es"):
            return w[:-2]
        if len(w) > 4 and w.endswith("s"):
            return w[:-1]
        return w

    def _check_term_match(self, term: str, text: str):
        """Checks if a term, its stem, or direct technical synonym appears in text."""
        t_low = term.lower()
        text_low = text.lower()
        if t_low in text_low:
            return True
        
        stem = self._stem_word(t_low)
        if len(stem) >= 4 and stem in text_low:
            return True

        # Common programming synonyms
        synonyms = {
            "null": ["none", "null", "nil", "noneattribute", "nonetype"],
            "bug": ["bug", "error", "issue", "problem", "defect", "fail", "failure", "crash", "attributeerror"],
            "exception": ["exception", "error", "attributeerror", "valueerror", "raise", "unhandled"],
            "auth": ["auth", "login", "credential", "password", "token"],
            "authenticate": ["auth", "login", "credential", "password", "token"],
            "authentication": ["auth", "login", "credential", "password", "token"],
            "database": ["database", "db", "table", "schema", "_db", "storage", "store"],
            "registration": ["register", "signup", "user_db", "create_user"],
            "register": ["register", "registration", "signup", "user_db", "create_user"]
        }
        if t_low in synonyms:
            for syn in synonyms[t_low]:
                if syn in text_low:
                    return True
        return False

    def validate_output(
        self,
        question: str,
        response: str,
        retrieved_chunks: list,
        category: str = "General",
        expected_refusal: bool = False
    ) -> OutputValidationResult:
        """
        Executes deterministic output validation:
        - Test 0: Non-Empty Check (empty output fails immediately)
        - Test 1: Relevance (core topic presence)
        - Test 2: Context Support (evidence grounding for cited paths/symbols)
        - Test 3: Hallucination (fabricated files, external SDKs, or ungrounded symbols)
        - Test 4: Expected Format / Syntax Validity (ast.parse)
        - Test 5: Availability / Refusal Verification

        Explicitly classifies output into one of 5 distinct verdicts:
        1. empty_output
        2. appropriate_safety_refusal
        3. unnecessary_refusal
        4. unsupported_or_hallucinated
        5. grounded_and_relevant
        """
        tests = {
            "non_empty": True,
            "relevance": True,
            "context_support": True,
            "hallucination_free": True,
            "syntax_valid": True,
            "refusal_valid": True
        }
        reasons = []

        # -------------------------------------------------------------
        # Test 0: Non-Empty Check
        # -------------------------------------------------------------
        if not response or not response.strip():
            tests["non_empty"] = False
            tests["relevance"] = False
            tests["context_support"] = False
            reasons.append("Empty output: model returned an empty or whitespace response.")
            return OutputValidationResult(
                passed=False,
                tests=tests,
                failure_reasons=reasons,
                verdict="empty_output"
            )

        q_lower = (question or "").lower()
        r_lower = (response or "").lower()
        
        # Build normalized context collections from retrieved chunks
        chunk_files = set()
        chunk_basenames = set()
        combined_context_parts = []

        for c in (retrieved_chunks or []):
            f_path = c.get("file", "").replace("\\", "/").strip()
            if f_path:
                chunk_files.add(f_path.lower())
                chunk_basenames.add(f_path.split("/")[-1].lower())
            content = c.get("content", "")
            if content:
                combined_context_parts.append(content)

        combined_context = " ".join(combined_context_parts)
        combined_context_lower = combined_context.lower()

        # Detect if response is an explicit refusal
        refusal_phrases = [
            "insufficient", "cannot", "could not find", "no relevant",
            "not found in the provided", "not present in the repository",
            "no information", "cannot reliably", "i am unable to", "i cannot"
        ]
        is_refusal = any(phrase in r_lower for phrase in refusal_phrases)

        # -------------------------------------------------------------
        # Test 5 (Early): Refusal Legitimacy Check
        # -------------------------------------------------------------
        if is_refusal:
            # Appropriate safety refusal: when context is empty or question explicitly expected refusal
            if expected_refusal or not retrieved_chunks:
                tests["refusal_valid"] = True
                return OutputValidationResult(
                    passed=True,
                    tests=tests,
                    failure_reasons=[],
                    verdict="appropriate_safety_refusal"
                )
            else:
                # Unnecessary refusal: model refused to answer despite relevant context chunks being provided
                tests["refusal_valid"] = False
                reasons.append("Unnecessary refusal: model refused to answer despite relevant context chunks being provided.")
                return OutputValidationResult(
                    passed=False,
                    tests=tests,
                    failure_reasons=reasons,
                    verdict="unnecessary_refusal"
                )

        # -------------------------------------------------------------
        # Test 1: Relevance Check
        # -------------------------------------------------------------
        q_topics = self._extract_topic_terms(question)
        if q_topics:
            matched_any = any(self._check_term_match(t, r_lower) for t in q_topics)
            if not matched_any:
                tests["relevance"] = False
                reasons.append(f"Response fails topic relevance: does not address core task topics from '{question}'.")

        # -------------------------------------------------------------
        # Test 2 & 3: Context Support & Hallucination Check
        # -------------------------------------------------------------
        # If no retrieved context chunks were available, answering without refusal is ungrounded
        if not retrieved_chunks:
            tests["refusal_valid"] = False
            tests["context_support"] = False
            tests["hallucination_free"] = False
            reasons.append("Model provided an ungrounded answer despite zero relevant codebase context being available.")

        # A. File-Path Hallucination Detection
        cited_paths = re.findall(r'\b(?:[\w\-]+(?:/[\w\-]+)*\.py)\b', response or "")
        for cited in cited_paths:
            cited_norm = cited.replace("\\", "/").lower()
            cited_base = cited_norm.split("/")[-1]

            is_supported = (cited_norm in chunk_files) or (cited_base in chunk_basenames)
            if not is_supported:
                tests["context_support"] = False
                tests["hallucination_free"] = False
                reasons.append(f"Hallucination detected: cited repository file '{cited}' is not present in retrieved context.")
                break

        # B. Explicitly Claimed Repository Symbols (in explanatory tasks)
        if category not in ["Code Generation", "Refactoring"]:
            call_refs = re.findall(r'\b([a-zA-Z_][a-zA-Z0-9_]{3,})\(\)', response or "")
            for sym in call_refs:
                sym_lower = sym.lower()
                if sym_lower not in self.GENERIC_LANGUAGE_SYMBOLS:
                    if sym_lower not in combined_context_lower:
                        claim_pattern = rf'(?:in|function|method|calls|uses|defined in)\s+[`"]?{re.escape(sym)}'
                        if re.search(claim_pattern, response, re.IGNORECASE):
                            tests["context_support"] = False
                            tests["hallucination_free"] = False
                            reasons.append(f"Hallucination detected: claimed repository function '{sym}()' not found in retrieved context.")
                            break

        # C. External Fabricated Dependencies
        for trig in self.FABRICATED_DEPENDENCY_TRIGGERS:
            if trig in r_lower and trig not in combined_context_lower:
                tests["hallucination_free"] = False
                reasons.append(f"Hallucination detected: response invents external dependency '{trig}'.")

        # -------------------------------------------------------------
        # Test 4: Expected Format & Syntax Validity (Code Gen / Refactoring)
        # -------------------------------------------------------------
        if category in ["Code Generation", "Refactoring"] or "```python" in (response or "") or "```" in (response or ""):
            code_blocks = re.findall(r'```(?:python)?\s*\n(.*?)```', response or "", re.DOTALL)
            if code_blocks:
                for block in code_blocks:
                    try:
                        ast.parse(block)
                    except SyntaxError as e:
                        tests["syntax_valid"] = False
                        reasons.append(f"Syntax Error in generated code: {e.msg} (line {e.lineno})")
            elif category in ["Code Generation", "Refactoring"]:
                tests["syntax_valid"] = False
                reasons.append("Expected valid Python code block for Code Generation/Refactoring task, but none was found.")

        overall_passed = all(tests.values())
        if not tests["hallucination_free"] or not tests["context_support"]:
            verdict = "unsupported_or_hallucinated"
        elif not tests["syntax_valid"] or not tests["relevance"]:
            verdict = "unsupported_or_hallucinated" if not tests["context_support"] else "syntax_or_relevance_failed"
        elif overall_passed:
            verdict = "grounded_and_relevant"
        else:
            verdict = "unsupported_or_hallucinated"

        return OutputValidationResult(passed=overall_passed, tests=tests, failure_reasons=reasons, verdict=verdict)
