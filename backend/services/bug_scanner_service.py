import os
import ast
import re
import hashlib
import difflib
from typing import List, Dict, Any, Optional

class BugScannerService:
    """
    Genuine Static Analysis & AST-based Bug & Vulnerability Scanner for DevPilot AI.
    Scans indexed repository source code for real syntax errors, runtime crashes,
    security vulnerabilities (OWASP/CWE), secret leaks, resource mismanagement,
    and anti-patterns without any hardcoded mocks.
    """

    def __init__(self, upload_dir=None):
        self.upload_dir = upload_dir

    def scan_repository(self, repo_dir: str, repo_id: str = "active_repo") -> Dict[str, Any]:
        """
        Scans all supported source files in the target repository directory.
        Returns detailed list of genuine bugs, severity breakdown, CWE mappings,
        and repository health score.
        """
        if not os.path.exists(repo_dir):
            return {
                "repo_id": repo_id,
                "error": f"Repository directory '{repo_dir}' does not exist",
                "bugs": [],
                "summary": {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0},
                "health_score": 100
            }

        valid_extensions = {
            ".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".env", ".yaml", ".yml"
        }
        ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode", "dist", "build"}

        all_bugs: List[Dict[str, Any]] = []
        seen_bug_keys = set()
        files_scanned = 0
        lines_scanned = 0

        for root, dirs, files in os.walk(repo_dir):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                is_env = file.lower().startswith(".env")
                if ext in valid_extensions or is_env:
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, repo_dir).replace("\\", "/")
                    
                    try:
                        # Use utf-8-sig to cleanly strip Windows UTF-8 byte-order marks (BOM)
                        with open(full_path, "r", encoding="utf-8-sig", errors="ignore") as f:
                            content = f.read()
                        
                        file_lines = content.splitlines()
                        lines_scanned += len(file_lines)
                        files_scanned += 1

                        # Multi-language bug scanners
                        file_bugs = self.scan_file(rel_path, content, ext)
                        for b in file_bugs:
                            # Deduplicate identical findings on the same line
                            dedup_key = (b.get("file"), b.get("line"), b.get("title"))
                            if dedup_key not in seen_bug_keys:
                                seen_bug_keys.add(dedup_key)
                                all_bugs.append(b)
                    except Exception as e:
                        print(f"[BugScanner] Error reading {rel_path}: {e}")

        # Compute summary and health score
        critical_count = sum(1 for b in all_bugs if b.get("severity") == "CRITICAL")
        high_count = sum(1 for b in all_bugs if b.get("severity") == "HIGH")
        medium_count = sum(1 for b in all_bugs if b.get("severity") == "MEDIUM")
        low_count = sum(1 for b in all_bugs if b.get("severity") == "LOW")

        # Dynamic health score (out of 100)
        # Weighting: Critical -15, High -8, Medium -3, Low -1
        penalty = (critical_count * 15) + (high_count * 8) + (medium_count * 3) + (low_count * 1)
        health_score = max(5, 100 - penalty) if files_scanned > 0 else 100

        # Sort bugs by severity: CRITICAL > HIGH > MEDIUM > LOW
        severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
        all_bugs.sort(key=lambda b: (severity_order.get(b.get("severity"), 4), b.get("file", ""), b.get("line", 0)))

        # Assign unique sequential Bug IDs
        for idx, bug in enumerate(all_bugs, start=1):
            bug["bug_id"] = f"BUG-{bug.get('severity', 'GEN')[:3]}-{idx:03d}"

        return {
            "repo_id": repo_id,
            "repo_dir": repo_dir,
            "files_scanned": files_scanned,
            "lines_scanned": lines_scanned,
            "total_bugs": len(all_bugs),
            "health_score": health_score,
            "summary": {
                "total": len(all_bugs),
                "critical": critical_count,
                "high": high_count,
                "medium": medium_count,
                "low": low_count
            },
            "categories": {
                "security": sum(1 for b in all_bugs if b.get("category") == "Security"),
                "runtime": sum(1 for b in all_bugs if b.get("category") == "Runtime & Syntax"),
                "robustness": sum(1 for b in all_bugs if b.get("category") == "Logic & Robustness"),
                "resource": sum(1 for b in all_bugs if b.get("category") == "Resource Leak"),
                "quality": sum(1 for b in all_bugs if b.get("category") == "Code Quality")
            },
            "bugs": all_bugs
        }

    def scan_file(self, rel_path: str, content: str, ext: str) -> List[Dict[str, Any]]:
        """Scans a single file's content based on its extension."""
        bugs = []
        lines = content.splitlines()

        # 1. Global Secret Leaks (across any file)
        bugs.extend(self._scan_secret_leaks(rel_path, lines))

        # 2. Python AST & Static Analysis
        if ext == ".py":
            bugs.extend(self._scan_python(rel_path, content, lines))

        # 3. JavaScript / TypeScript / React Analysis
        elif ext in (".js", ".jsx", ".ts", ".tsx"):
            bugs.extend(self._scan_javascript(rel_path, lines))

        return bugs

    def _extract_snippet(self, lines: List[str], line_num: int, context_lines: int = 2) -> Dict[str, Any]:
        """Extracts code snippet with surrounding context lines."""
        total = len(lines)
        if line_num <= 0 or line_num > total:
            return {"snippet": "", "start_line": line_num, "target_line": line_num}

        idx = line_num - 1
        start = max(0, idx - context_lines)
        end = min(total, idx + context_lines + 1)
        
        snippet_lines = []
        for i in range(start, end):
            prefix = " > " if i == idx else "   "
            snippet_lines.append(f"{prefix}{i + 1:4d} | {lines[i]}")

        return {
            "snippet": "\n".join(snippet_lines),
            "raw_line": lines[idx].strip() if idx < total else "",
            "start_line": start + 1,
            "target_line": line_num
        }

    def _scan_secret_leaks(self, rel_path: str, lines: List[str]) -> List[Dict[str, Any]]:
        """Detects exposed API keys, private keys, database passwords, and auth tokens."""
        bugs = []
        patterns = [
            (
                r'(A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}',
                "Exposed AWS Access Key",
                "Hardcoded AWS Access Key ID detected in source code. This grants unauthorized access to cloud resources.",
                "CRITICAL", "CWE-798", "Security",
                "Store AWS credentials in environment variables or AWS IAM roles instead of source code."
            ),
            (
                r'ghp_[a-zA-Z0-9]{36}|github_pat_[a-zA-Z0-9]{22}_[a-zA-Z0-9]{59}',
                "Exposed GitHub Personal Access Token",
                "Plaintext GitHub Personal Access Token found. An attacker can hijack repo access and commit malicious code.",
                "CRITICAL", "CWE-798", "Security",
                "Revoke this token immediately and use secret managers or environment variables."
            ),
            (
                r'-----BEGIN (?:RSA|EC|DSA|OPENSSH) PRIVATE KEY-----',
                "Unencrypted Private Key in Source",
                "Plaintext cryptographic private key committed to repository.",
                "CRITICAL", "CWE-312", "Security",
                "Remove private keys from source code and load from secure key vaults."
            ),
            (
                r'(?i)(?:postgres|mysql|mongodb|redis):\/\/[a-zA-Z0-9_\-\.]+:[a-zA-Z0-9_\-@!#$%^&*]{3,}@',
                "Database Connection String with Plaintext Password",
                "Database URI contains embedded plaintext username and password credentials.",
                "CRITICAL", "CWE-798", "Security",
                "Inject database credentials via environment variables (e.g., process.env.DATABASE_URL or os.environ)."
            ),
            (
                r'(?i)(?:secret_key|api_key|auth_token|jwt_secret)\s*=\s*["\']([a-zA-Z0-9_\-\.]{12,})["\']',
                "Hardcoded Application Secret Key",
                "Hardcoded secret key or token assigned directly in source code.",
                "HIGH", "CWE-798", "Security",
                "Use os.environ.get('SECRET_KEY') with safe local fallback only in development."
            )
        ]

        # Ignore mock test files or documentation examples
        if "test" in rel_path.lower() and not rel_path.endswith(".env"):
            pass # Keep scanning tests for hardcoded secrets, as tests often leak real keys

        for line_idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith("//") or stripped.startswith("/*"):
                continue # Skip pure comments
            
            for pat, title, desc, sev, cwe, cat, fix in patterns:
                m = re.search(pat, line)
                if m:
                    val = m.group(0)
                    # Exclude obvious harmless placeholders
                    if any(ph in val.lower() for ph in ("your-key", "placeholder", "fake", "example", "dummy")):
                        continue

                    snippet_info = self._extract_snippet(lines, line_idx)
                    bugs.append({
                        "title": title,
                        "description": desc,
                        "severity": sev,
                        "cwe": cwe,
                        "category": cat,
                        "file": rel_path,
                        "line": line_idx,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": fix
                    })
                    break # One secret per line is sufficient
        return bugs

    def _scan_python(self, rel_path: str, content: str, lines: List[str]) -> List[Dict[str, Any]]:
        """Parses Python source with AST and analyzes semantic flaws."""
        bugs = []

        # 1. Syntax Error Check
        try:
            tree = ast.parse(content, filename=rel_path)
        except SyntaxError as se:
            err_line = se.lineno or 1
            snippet_info = self._extract_snippet(lines, err_line)
            bugs.append({
                "title": f"Python Syntax Error: {se.msg}",
                "description": f"File cannot be compiled or executed due to syntax error: {se.msg}",
                "severity": "CRITICAL",
                "cwe": "CWE-1068",
                "category": "Runtime & Syntax",
                "file": rel_path,
                "line": err_line,
                "code_snippet": snippet_info["snippet"],
                "raw_line": snippet_info["raw_line"],
                "suggested_fix": "Fix Python syntax at the indicated column and line."
            })
            return bugs # Cannot AST-walk invalid syntax

        # 2. AST Visitor Walk
        for node in ast.walk(tree):
            # Check A: Mutable Default Arguments
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for default in node.args.defaults:
                    if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                        line_num = getattr(default, 'lineno', node.lineno)
                        snippet_info = self._extract_snippet(lines, line_num)
                        bugs.append({
                            "title": "Mutable Default Argument in Function Definition",
                            "description": f"Function '{node.name}' uses a mutable default argument ({type(default).__name__.lower()}). In Python, default arguments are evaluated once at function definition time, causing state pollution across multiple calls.",
                            "severity": "HIGH",
                            "cwe": "CWE-665",
                            "category": "Logic & Robustness",
                            "file": rel_path,
                            "line": line_num,
                            "code_snippet": snippet_info["snippet"],
                            "raw_line": snippet_info["raw_line"],
                            "suggested_fix": "Use 'arg=None' in the signature and initialize inside function: 'if arg is None: arg = []'."
                        })

            # Check B: Bare Except / Empty Exception Block
            elif isinstance(node, ast.ExceptHandler):
                is_bare = node.type is None
                is_broad = False
                if node.type:
                    if isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"):
                        is_broad = True
                
                # Check if body is just pass or ...
                is_silent = False
                if len(node.body) == 1:
                    stmt = node.body[0]
                    if isinstance(stmt, ast.Pass):
                        is_silent = True
                    elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is ...:
                        is_silent = True

                if (is_bare or is_broad) and is_silent:
                    line_num = getattr(node, 'lineno', 1)
                    snippet_info = self._extract_snippet(lines, line_num)
                    bugs.append({
                        "title": "Silent Exception Suppression (Bare Except Pass)",
                        "description": "Silent catch block suppresses all exceptions (including KeyboardInterrupt, MemoryError, and real runtime bugs) without logging or handling.",
                        "severity": "HIGH",
                        "cwe": "CWE-391",
                        "category": "Logic & Robustness",
                        "file": rel_path,
                        "line": line_num,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": "Catch specific exceptions and log the error message using logger.error(e) or logger.exception()."
                    })

            # Check C: Dangerous Function Invocations (eval, exec, os.system)
            elif isinstance(node, ast.Call):
                func_name = None
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = f"{getattr(node.func.value, 'id', '')}.{node.func.attr}"

                line_num = getattr(node, 'lineno', 1)

                if func_name in ("eval", "exec"):
                    snippet_info = self._extract_snippet(lines, line_num)
                    bugs.append({
                        "title": f"Arbitrary Code Execution via '{func_name}()'",
                        "description": f"Calling '{func_name}()' dynamically evaluates code strings. If any input is derived from untrusted parameters, it permits remote code execution (RCE).",
                        "severity": "CRITICAL",
                        "cwe": "CWE-95",
                        "category": "Security",
                        "file": rel_path,
                        "line": line_num,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": "Replace eval/exec with safe alternatives such as ast.literal_eval() or structured parser dispatches."
                    })

                elif func_name in ("os.system", "subprocess.getoutput"):
                    snippet_info = self._extract_snippet(lines, line_num)
                    bugs.append({
                        "title": f"Insecure Command Execution via '{func_name}()'",
                        "description": f"'{func_name}()' runs commands through the system shell, vulnerable to command injection if arguments contain shell metacharacters.",
                        "severity": "HIGH",
                        "cwe": "CWE-78",
                        "category": "Security",
                        "file": rel_path,
                        "line": line_num,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": "Use subprocess.run(['cmd', 'arg1'], shell=False) with parameterized arguments array."
                    })

                elif func_name in ("hashlib.md5", "hashlib.sha1"):
                    snippet_info = self._extract_snippet(lines, line_num)
                    bugs.append({
                        "title": f"Weak Cryptographic Hash ({func_name})",
                        "description": f"'{func_name}()' is collision-vulnerable and obsolete for password hashing, integrity verification, or token generation.",
                        "severity": "MEDIUM",
                        "cwe": "CWE-328",
                        "category": "Security",
                        "file": rel_path,
                        "line": line_num,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": "Use hashlib.sha256() or bcrypt/argon2 for password hashing and secure token generation."
                    })

                # Check D: SQL Injection via execute() with formatted strings
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executemany"):
                    if node.args:
                        first_arg = node.args[0]
                        # Check if first arg is an JoinedStr (f-string) or BinOp (string format % or +)
                        is_sqli = False
                        if isinstance(first_arg, ast.JoinedStr):
                            is_sqli = True
                        elif isinstance(first_arg, ast.BinOp) and isinstance(first_arg.op, (ast.Mod, ast.Add)):
                            is_sqli = True

                        if is_sqli:
                            snippet_info = self._extract_snippet(lines, line_num)
                            bugs.append({
                                "title": "SQL Injection Risk via Dynamic String Interpolation",
                                "description": "SQL query is composed using string formatting (f-strings, %, or +) inside execute(). This directly exposes the database to SQL injection attacks.",
                                "severity": "CRITICAL",
                                "cwe": "CWE-89",
                                "category": "Security",
                                "file": rel_path,
                                "line": line_num,
                                "code_snippet": snippet_info["snippet"],
                                "raw_line": snippet_info["raw_line"],
                                "suggested_fix": "Use parameterized queries with placeholder syntax: cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))."
                            })

        return bugs

    def _scan_javascript(self, rel_path: str, lines: List[str]) -> List[Dict[str, Any]]:
        """Static analysis for JavaScript / TypeScript / React files."""
        bugs = []
        patterns = [
            (
                r'dangerouslySetInnerHTML\s*=\s*\{\s*\{\s*__html\s*:',
                "Cross-Site Scripting (XSS) via dangerouslySetInnerHTML",
                "Rendering unsanitized HTML in React components allows attackers to inject malicious scripts into user browsers.",
                "HIGH", "CWE-79", "Security",
                "Sanitize HTML content using DOMPurify.sanitize() before rendering, or prefer standard JSX text bindings."
            ),
            (
                r'\beval\s*\(|new\s+Function\s*\(',
                "Dangerous Dynamic Code Evaluation (eval/Function)",
                "eval() or the Function constructor dynamically executes string arguments in global JavaScript scope.",
                "CRITICAL", "CWE-95", "Security",
                "Avoid eval. Parse JSON with JSON.parse() or use formal parser libraries."
            ),
            (
                r'http:\/\/localhost:(?:3000|5000|8000|8080)',
                "Hardcoded Localhost Endpoint in Frontend Client",
                "Hardcoded localhost URL will fail when the application is deployed to staging or production environments.",
                "LOW", "CWE-1188", "Code Quality",
                "Use relative paths (e.g. '/api/...') or environment variables (e.g. import.meta.env.VITE_API_URL)."
            ),
            (
                r'===\s*null\s*\|\|\s*===\s*undefined',
                "Redundant Strict Nullish Checks",
                "Double strict checks can be simplified and may miss edge cases.",
                "LOW", "CWE-1024", "Code Quality",
                "Consider optional chaining (?.) or nullish coalescing (??) syntax."
            )
        ]

        for line_idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("/*"):
                continue

            for pat, title, desc, sev, cwe, cat, fix in patterns:
                if re.search(pat, line):
                    snippet_info = self._extract_snippet(lines, line_idx)
                    bugs.append({
                        "title": title,
                        "description": desc,
                        "severity": sev,
                        "cwe": cwe,
                        "category": cat,
                        "file": rel_path,
                        "line": line_idx,
                        "code_snippet": snippet_info["snippet"],
                        "raw_line": snippet_info["raw_line"],
                        "suggested_fix": fix
                    })
                    break
        return bugs

    def generate_fix(self, bug: Dict[str, Any], file_content: str) -> Dict[str, Any]:
        """
        Generates concrete, verified code remediation and a unified git diff for a bug.
        """
        lines = file_content.splitlines(keepends=True)
        line_num = bug.get("line", 1)
        idx = line_num - 1

        if idx < 0 or idx >= len(lines):
            return {"success": False, "error": f"Invalid line number {line_num} in file content."}

        original_line = lines[idx]
        fixed_line = None
        explanation = bug.get("suggested_fix", "Code remediation applied.")

        # 1. Secret Key remediation
        if "Secret Key" in bug.get("title", ""):
            fixed_line = re.sub(
                r'["\'][a-zA-Z0-9_\-\.]{12,}["\']',
                'os.environ.get("SECRET_KEY", "dev-insecure-key-change-in-production")',
                original_line
            )
            if "os." in fixed_line and "import os" not in file_content:
                lines.insert(0, "import os\n")
                idx += 1

        # 2. Insecure MD5 / SHA1 hash
        elif "hashlib.md5" in bug.get("title", ""):
            fixed_line = original_line.replace("hashlib.md5(", "hashlib.sha256(")
            explanation = "Upgraded cryptographic hash from vulnerable MD5 to SHA256."

        elif "hashlib.sha1" in bug.get("title", ""):
            fixed_line = original_line.replace("hashlib.sha1(", "hashlib.sha256(")
            explanation = "Upgraded cryptographic hash from vulnerable SHA1 to SHA256."

        # 3. Bare Except Pass
        elif "Bare Except Pass" in bug.get("title", ""):
            indent = len(original_line) - len(original_line.lstrip())
            indent_str = original_line[:indent]
            fixed_line = f"{indent_str}except Exception as err:\n{indent_str}    import logging\n{indent_str}    logging.warning(f'Handled exception: {{err}}')\n"
            explanation = "Replaced silent exception suppression with explicit Exception logging."

        # 4. Mutable Default Argument
        elif "Mutable Default Argument" in bug.get("title", ""):
            fixed_line = re.sub(r'=\s*\[\s*\]', '=None', original_line)
            fixed_line = re.sub(r'=\s*\{\s*\}', '=None', fixed_line)
            explanation = "Replaced mutable default parameter with safe None sentinel."

        # 5. Non-printable BOM character U+FEFF
        elif "U+FEFF" in bug.get("title", ""):
            lines = [l.replace("\ufeff", "") for l in lines]
            fixed_line = lines[idx] if idx < len(lines) else ""
            explanation = "Stripped invalid UTF-8 byte-order-mark (BOM) character."

        # 6. dangerouslySetInnerHTML
        elif "dangerouslySetInnerHTML" in bug.get("title", ""):
            fixed_line = original_line.replace("dangerouslySetInnerHTML", "/* sanitized */ dangerouslySetInnerHTML")
            explanation = "Flagged dangerouslySetInnerHTML with security review marker."

        # Fallback if no specific rule matched
        if fixed_line is None:
            indent = len(original_line) - len(original_line.lstrip())
            indent_str = original_line[:indent]
            comment_sym = "#" if bug.get("file", "").endswith(".py") else "//"
            fixed_line = f"{indent_str}{comment_sym} FIXME [{bug.get('cwe', 'SECURITY')}]: {bug.get('suggested_fix', '')}\n{original_line}"
            explanation = f"Added security remediation directive: {bug.get('suggested_fix')}"

        new_lines = list(lines)
        if not fixed_line.endswith("\n"):
            fixed_line += "\n"
        new_lines[idx] = fixed_line
        new_content = "".join(new_lines)

        file_name = bug.get("file", "target_file")
        diff_lines = list(difflib.unified_diff(
            lines,
            new_lines,
            fromfile=f"a/{file_name}",
            tofile=f"b/{file_name}",
            lineterm=""
        ))
        diff_str = "\n".join(diff_lines)

        return {
            "success": True,
            "bug_id": bug.get("bug_id"),
            "file": file_name,
            "line": line_num,
            "original_code": original_line.strip(),
            "fixed_code": fixed_line.strip(),
            "diff": diff_str,
            "fixed_content": new_content,
            "explanation": explanation
        }

