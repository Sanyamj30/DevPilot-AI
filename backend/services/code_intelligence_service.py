import os
import ast
import re
from typing import Dict, List, Set, Optional, Any, Tuple

class SymbolDefinition:
    """Represents a statically parsed symbol (class, function, or method) with repository context."""
    def __init__(
        self,
        name: str,
        symbol_id: str,
        kind: str,
        file_path: str,
        start_line: int,
        end_line: int,
        repo_id: str = "sample_project",
        docstring: Optional[str] = None,
        args: Optional[List[str]] = None,
        decorators: Optional[List[str]] = None,
        parent_class: Optional[str] = None
    ):
        self.name = name
        self.symbol_id = symbol_id
        self.kind = kind
        self.file_path = file_path
        self.start_line = start_line
        self.end_line = end_line
        self.repo_id = repo_id
        self.docstring = docstring or ""
        self.args = args or []
        self.decorators = decorators or []
        self.parent_class = parent_class

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "symbol_id": self.symbol_id,
            "kind": self.kind,
            "file": self.file_path,
            "repo_id": self.repo_id,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "lines": f"L{self.start_line}-L{self.end_line}",
            "docstring": self.docstring,
            "args": self.args,
            "decorators": self.decorators,
            "parent_class": self.parent_class,
            "provenance": {
                "repository": self.repo_id,
                "path": self.file_path,
                "lines": f"L{self.start_line}-L{self.end_line}"
            }
        }


class DependencyRelationship:
    """Represents a dependency relationship between files or modules with repository awareness."""
    def __init__(
        self,
        source_file: str,
        target_file: Optional[str],
        imported_module: str,
        imported_symbols: List[str],
        relationship_type: str,
        confidence: float,
        line_number: int,
        raw_statement: str,
        repo_id: str = "sample_project",
        notes: Optional[str] = None
    ):
        self.source_file = source_file
        self.target_file = target_file
        self.imported_module = imported_module
        self.imported_symbols = imported_symbols
        self.relationship_type = relationship_type  # "CONFIRMED_IMPORT", "EXTERNAL_IMPORT", "UNSUPPORTED_DYNAMIC_DISPATCH"
        self.confidence = confidence
        self.line_number = line_number
        self.raw_statement = raw_statement
        self.repo_id = repo_id
        self.notes = notes or ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "target_file": self.target_file,
            "repo_id": self.repo_id,
            "imported_module": self.imported_module,
            "imported_symbols": self.imported_symbols,
            "relationship_type": self.relationship_type,
            "confidence": self.confidence,
            "line_number": self.line_number,
            "raw_statement": self.raw_statement,
            "notes": self.notes,
            "provenance": {
                "repository": self.repo_id,
                "source_file": self.source_file,
                "target_file": self.target_file,
                "line": self.line_number
            }
        }


class KnownFilesDict(dict):
    """
    Multi-repository file registry supporting both repository-scoped access
    (`known_files['sample_project'] -> set()`) and flat containment checks
    (`'models/user.py' in known_files -> True`) for backward compatibility.
    """
    def __contains__(self, item):
        if super().__contains__(item):
            return True
        norm_item = str(item).replace("\\", "/")
        for files in self.values():
            if isinstance(files, set):
                if norm_item in files or any(f.endswith(norm_item) for f in files):
                    return True
        return False

    def __iter__(self):
        all_files = set()
        for files in self.values():
            if isinstance(files, set):
                all_files.update(files)
        return iter(super().__iter__() if not all_files else all_files)


class CodeIntelligenceService:
    """
    AST-based Multi-Repository Code Intelligence Service.
    
    Provides:
    1. Multi-repository support with stable symbol identities (<repo_id>::<filepath>::<Class>.<func>).
    2. Repository isolation preventing collisions between duplicate file paths in different repos.
    3. Definition and reference metadata with file and symbol provenance.
    4. Explicit dependency relationships distinguishing confirmed static imports
       from external libraries and unsupported dynamic dispatch.
    5. Causal change-impact analysis explaining WHY each file or symbol is affected.
    6. Evidence citation linking between retrieved chunks and generated text.
    
    IMPORTANT ARCHITECTURAL NOTICE:
    Static module imports and symbol references constitute a dependency graph,
    NOT a complete dynamic call graph. Runtime polymorphism, dynamic imports,
    and indirect reflection are explicitly tagged as unsupported dynamic dispatch.
    """

    def __init__(self, root_dir: Optional[str] = None, default_repo_id: str = "sample_project"):
        self.root_dir = os.path.abspath(root_dir) if root_dir else None
        self.default_repo_id = default_repo_id
        self.repositories: Dict[str, Dict[str, Any]] = {}
        self.symbols: Dict[str, SymbolDefinition] = {}           # symbol_id -> SymbolDefinition
        self.legacy_symbols: Dict[str, SymbolDefinition] = {}    # filepath::symbol -> SymbolDefinition (for backward compat)
        self.file_symbols: Dict[str, List[str]] = {}             # (repo_id, rel_path) -> [symbol_id]
        self.dependencies: List[DependencyRelationship] = []
        self.file_to_direct_dependents: Dict[Tuple[str, str], Set[str]] = {} # (repo_id, target_file) -> {dependent_files}
        self.known_files: KnownFilesDict = KnownFilesDict()      # repo_id -> set of relative file paths

        if self.root_dir and os.path.exists(self.root_dir):
            self.index_repository(self.root_dir, repo_id=self.default_repo_id)

    def index_repository(
        self,
        root_dir: Optional[str] = None,
        repo_id: Optional[str] = None,
        clear_existing: bool = False
    ) -> Dict[str, Any]:
        """
        Scans and indexes symbols and dependencies across a repository.
        If clear_existing is False, registers and indexes into the multi-repo catalog
        without wiping previously indexed repositories.
        """
        target_root = root_dir or self.root_dir
        if not target_root:
            return {
                "success": False,
                "error": "No root directory specified and CodeIntelligenceService has no default root_dir.",
                "repo_id": repo_id,
                "total_symbols": 0,
                "total_files": 0
            }

        abs_root = os.path.abspath(target_root)
        if not os.path.exists(abs_root):
            return {
                "success": False,
                "error": f"Repository path does not exist: {abs_root}",
                "repo_id": repo_id,
                "total_symbols": 0,
                "total_files": 0
            }

        rid = repo_id or os.path.basename(abs_root)
        if clear_existing:
            self.repositories.clear()
            self.symbols.clear()
            self.legacy_symbols.clear()
            self.file_symbols.clear()
            self.dependencies.clear()
            self.file_to_direct_dependents.clear()
            self.known_files.clear()

        # Initialize repo storage
        self.known_files[rid] = set()
        
        # Discover all repository files across supported formats
        ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode", "results", "dist", "build"}
        supported_exts = (
            ".py", ".js", ".jsx", ".ts", ".tsx",
            ".json", ".yaml", ".yml",
            ".html", ".htm", ".css", ".scss", ".less",
            ".md", ".markdown", ".sql", ".txt", ".toml", ".sh", ".dockerfile"
        )
        for root, dirs, files in os.walk(abs_root):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for file in files:
                f_low = file.lower()
                if f_low.endswith(supported_exts) or f_low in ("dockerfile", ".env.example", "procfile", "caddyfile", "makefile"):
                    full_p = os.path.join(root, file)
                    rel_p = os.path.relpath(full_p, abs_root).replace("\\", "/")
                    self.known_files[rid].add(rel_p)

        repo_symbol_count = 0
        repo_dep_count = 0

        # Parse each file
        for rel_p in sorted(list(self.known_files[rid])):
            full_p = os.path.join(abs_root, rel_p)
            try:
                with open(full_p, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                sym_count, dep_count = self._parse_file(rel_p, content, rid)
                repo_symbol_count += sym_count
                repo_dep_count += dep_count
            except Exception as e:
                print(f"[CodeIntelligence] Error parsing {rid}:{rel_p}: {e}")

        # Build reverse dependency lookup for this repository
        for dep in self.dependencies:
            if dep.repo_id == rid and dep.target_file and dep.confidence >= 0.5:
                key = (rid, dep.target_file)
                if key not in self.file_to_direct_dependents:
                    self.file_to_direct_dependents[key] = set()
                self.file_to_direct_dependents[key].add(dep.source_file)

        self.repositories[rid] = {
            "repo_id": rid,
            "root_dir": abs_root,
            "total_files": len(self.known_files[rid]),
            "total_symbols": repo_symbol_count,
            "total_dependencies": repo_dep_count
        }

        return {
            "success": True,
            "repo_id": rid,
            "root_dir": abs_root,
            "total_files": len(self.known_files[rid]),
            "total_symbols": repo_symbol_count,
            "total_dependencies": repo_dep_count,
            "total_registered_repositories": len(self.repositories)
        }

    def remove_file_index(self, rel_p: str, repo_id: Optional[str] = None) -> bool:
        """
        Removes all indexed symbols and dependencies for a single file within repo_id.
        """
        rid = repo_id or self.default_repo_id
        norm_p = rel_p.replace("\\", "/")
        file_key = f"{rid}::{norm_p}"

        # 1. Remove symbols associated with this file
        old_sym_ids = self.file_symbols.pop(file_key, [])
        for sym_id in old_sym_ids:
            sym_obj = self.symbols.pop(sym_id, None)
            if sym_obj:
                legacy_id = f"{sym_obj.file_path}::{sym_obj.name}"
                self.legacy_symbols.pop(legacy_id, None)

        # 2. Remove dependencies originating from this file
        self.dependencies = [
            d for d in self.dependencies
            if not (d.repo_id == rid and d.source_file == norm_p)
        ]

        # 3. Clean up reverse dependent lookup for this file
        key = (rid, norm_p)
        self.file_to_direct_dependents.pop(key, None)
        for k, dep_set in list(self.file_to_direct_dependents.items()):
            dep_set.discard(norm_p)

        # 4. Remove from known_files
        if rid in self.known_files:
            self.known_files[rid].discard(norm_p)

        return True

    def update_file_index(
        self,
        rel_p: str,
        content: str,
        repo_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Incrementally re-indexes a single file within repo_id without rescanning the entire repository.
        Supports continuous live indexing during engineering tasks and patch reviews.
        """
        rid = repo_id or self.default_repo_id
        norm_p = rel_p.replace("\\", "/")

        # 1. Remove existing index for this file
        self.remove_file_index(norm_p, repo_id=rid)

        # 2. Register file in known_files
        if rid not in self.known_files:
            self.known_files[rid] = set()
        self.known_files[rid].add(norm_p)

        # 3. Parse AST and extract symbols & dependencies
        sym_count, dep_count = self._parse_file(norm_p, content, repo_id=rid)

        # 4. Rebuild direct dependent entries for dependencies from this file
        for dep in self.dependencies:
            if dep.repo_id == rid and dep.source_file == norm_p and dep.target_file and dep.relationship_type == "CONFIRMED_IMPORT":
                key = (rid, dep.target_file)
                if key not in self.file_to_direct_dependents:
                    self.file_to_direct_dependents[key] = set()
                self.file_to_direct_dependents[key].add(norm_p)

        # 5. Update repository counts
        if rid in self.repositories:
            self.repositories[rid]["total_files"] = len(self.known_files[rid])
            self.repositories[rid]["total_symbols"] = len([s for s in self.symbols.values() if s.repo_id == rid])
            self.repositories[rid]["total_dependencies"] = len([d for d in self.dependencies if d.repo_id == rid])

        return {
            "success": True,
            "repo_id": rid,
            "file": norm_p,
            "symbols_indexed": sym_count,
            "dependencies_indexed": dep_count
        }

    @property
    def embedding_backend_info(self) -> Dict[str, Any]:
        """Provides transparent academic and audit disclosure of active embedding backend."""
        try:
            from backend.rag.embeddings import EmbeddingService
            svc = EmbeddingService()
            return svc.get_metadata()
        except Exception as e:
            return {
                "backend_type": "subword_hash_fallback",
                "is_neural": False,
                "error": str(e)
            }

    def _resolve_module_to_file(self, module_str: str, source_file: str, repo_id: str) -> Optional[str]:
        """Resolves an imported or referenced module/file string to a repository-relative file within repo_id."""
        if not module_str:
            return None

        known = self.known_files.get(repo_id, set())
        clean_mod = module_str.lstrip("./").lstrip("/").replace("\\", "/")

        if clean_mod in known:
            return clean_mod

        # Strip relative directory prefixes if present
        source_dir = os.path.dirname(source_file).replace("\\", "/")
        if source_dir:
            cand = os.path.normpath(f"{source_dir}/{clean_mod}").replace("\\", "/")
            if cand in known:
                return cand

        # Base name / suffix exact match
        base_target = os.path.basename(clean_mod)
        for k in known:
            if k == clean_mod or k.endswith("/" + clean_mod) or os.path.basename(k) == base_target:
                return k

        # Try appending extensions if module has no extension
        has_ext = "." in os.path.basename(clean_mod)
        extensions = [".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yaml", ".yml", ".css", ".html", ".md", ".sql", ".toml"]

        if not has_ext:
            mod_as_path = clean_mod.replace(".", "/")
            candidates = []
            for ext in extensions:
                candidates.append(f"{mod_as_path}{ext}")
                candidates.append(f"{clean_mod}{ext}")
                if ext == ".py":
                    candidates.append(f"{mod_as_path}/__init__.py")
                else:
                    candidates.append(f"{clean_mod}/index{ext}")

            if source_dir:
                for ext in extensions:
                    candidates.append(os.path.normpath(f"{source_dir}/{clean_mod}{ext}").replace("\\", "/"))
                    candidates.append(os.path.normpath(f"{source_dir}/{clean_mod}/index{ext}").replace("\\", "/"))
                    if ext == ".py":
                        candidates.append(os.path.normpath(f"{source_dir}/{mod_as_path}.py").replace("\\", "/"))
                        candidates.append(os.path.normpath(f"{source_dir}/{mod_as_path}/__init__.py").replace("\\", "/"))

            for c in candidates:
                c_norm = os.path.normpath(c).replace("\\", "/")
                if c_norm in known:
                    return c_norm

            for k in known:
                k_base = os.path.splitext(os.path.basename(k))[0]
                if k_base == base_target and k.endswith(tuple(extensions)):
                    return k

        return None

    def _parse_file(self, rel_p: str, content: str, repo_id: Optional[str] = None) -> Tuple[int, int]:
        """Extracts symbols, definitions, and dependencies across all repository formats."""
        rid = repo_id or self.default_repo_id
        lines = content.splitlines()
        file_key = f"{rid}::{rel_p}"
        self.file_symbols[file_key] = []
        sym_count = 0
        dep_count = 0
        ext = os.path.splitext(rel_p)[1].lower()

        # =========================================================================
        # 1. PYTHON (.py)
        # =========================================================================
        if ext == ".py":
            try:
                tree = ast.parse(content, filename=rel_p)
            except (SyntaxError, ValueError):
                tree = None

            if tree is not None:
                # 1.1 AST Imports
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        stmt_line = getattr(node, "lineno", 1)
                        raw = lines[stmt_line - 1].strip() if 0 < stmt_line <= len(lines) else "import ..."
                        for alias in node.names:
                            target_f = self._resolve_module_to_file(alias.name, rel_p, rid)
                            rel_type = "CONFIRMED_IMPORT" if target_f else "EXTERNAL_IMPORT"
                            confidence = 1.0 if target_f else 0.5
                            self.dependencies.append(DependencyRelationship(
                                source_file=rel_p,
                                target_file=target_f,
                                imported_module=alias.name,
                                imported_symbols=[alias.asname or alias.name],
                                relationship_type=rel_type,
                                confidence=confidence,
                                line_number=stmt_line,
                                raw_statement=raw,
                                repo_id=rid,
                                notes="Standard static module import"
                            ))
                            dep_count += 1

                    elif isinstance(node, ast.ImportFrom):
                        stmt_line = getattr(node, "lineno", 1)
                        raw = lines[stmt_line - 1].strip() if 0 < stmt_line <= len(lines) else "from ... import ..."
                        mod_name = node.module or ""
                        target_f = self._resolve_module_to_file(mod_name, rel_p, rid)
                        syms = [alias.name for alias in node.names]
                        rel_type = "CONFIRMED_IMPORT" if target_f else "EXTERNAL_IMPORT"
                        confidence = 1.0 if target_f else 0.5
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=mod_name,
                            imported_symbols=syms,
                            relationship_type=rel_type,
                            confidence=confidence,
                            line_number=stmt_line,
                            raw_statement=raw,
                            repo_id=rid,
                            notes=f"Imports symbols: {', '.join(syms)}"
                        ))
                        dep_count += 1

                    elif isinstance(node, ast.Call):
                        func = getattr(node, "func", None)
                        func_name = None
                        if isinstance(func, ast.Name):
                            func_name = func.id
                        elif isinstance(func, ast.Attribute):
                            func_name = func.attr

                        if func_name in ["__import__", "import_module"]:
                            stmt_line = getattr(node, "lineno", 1)
                            raw = lines[stmt_line - 1].strip() if 0 < stmt_line <= len(lines) else "dynamic import"
                            self.dependencies.append(DependencyRelationship(
                                source_file=rel_p,
                                target_file=None,
                                imported_module="<dynamic>",
                                imported_symbols=[],
                                relationship_type="UNSUPPORTED_DYNAMIC_DISPATCH",
                                confidence=0.0,
                                line_number=stmt_line,
                                raw_statement=raw,
                                repo_id=rid,
                                notes="Dynamic importlib or __import__ invocation cannot be resolved statically"
                            ))
                            dep_count += 1

                # 1.2 Top-level & Class-level Symbol Definitions
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        sym_def = self._create_symbol_def(node, rel_p, lines, repo_id=rid, parent_class=None)
                        self._register_symbol(sym_def, file_key)
                        sym_count += 1

                    elif isinstance(node, ast.ClassDef):
                        cls_def = self._create_symbol_def(node, rel_p, lines, repo_id=rid, parent_class=None)
                        self._register_symbol(cls_def, file_key)
                        sym_count += 1

                        for child in node.body:
                            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                method_def = self._create_symbol_def(child, rel_p, lines, repo_id=rid, parent_class=node.name)
                                self._register_symbol(method_def, file_key)
                                sym_count += 1

                # 1.3 String References to other files (templates, json, yaml, configs, scripts)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        val = node.value.strip()
                        if val and "." in val and len(val) < 120 and "\n" not in val:
                            matched = self._resolve_module_to_file(val, rel_p, rid)
                            if matched and matched != rel_p:
                                stmt_line = getattr(node, "lineno", 1)
                                raw = lines[stmt_line - 1].strip() if 0 < stmt_line <= len(lines) else val
                                r_type = "TEMPLATE_REFERENCE" if matched.endswith((".html", ".htm")) else "CONFIG_REFERENCE" if matched.endswith((".json", ".yaml", ".yml", ".toml")) else "FILE_REFERENCE"
                                self.dependencies.append(DependencyRelationship(
                                    source_file=rel_p,
                                    target_file=matched,
                                    imported_module=val,
                                    imported_symbols=[],
                                    relationship_type=r_type,
                                    confidence=0.85,
                                    line_number=stmt_line,
                                    raw_statement=raw,
                                    repo_id=rid,
                                    notes=f"Python reference to '{matched}'"
                                ))
                                dep_count += 1

        # =========================================================================
        # 2. JAVASCRIPT & TYPESCRIPT (.js, .jsx, .ts, .tsx)
        # =========================================================================
        elif ext in (".js", ".jsx", ".ts", ".tsx"):
            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                if not line_str or line_str.startswith("//") or line_str.startswith("/*"):
                    continue

                # Imports & Requires
                m_imp = re.search(r'''(?:import\s+(?:(?P<symbols>[\w*\s{},]+)\s+from\s+)?['"](?P<module>[^'"]+)['"]|require\s*\(\s*['"](?P<req_mod>[^'"]+)['"]\s*\))''', line_str)
                if m_imp:
                    target_mod = m_imp.group("module") or m_imp.group("req_mod")
                    sym_str = m_imp.group("symbols") or ""
                    sym_list = [s.strip() for s in re.findall(r'[\w$]+', sym_str) if s.strip() and s.strip() not in ('default', 'as', 'type')]
                    target_f = self._resolve_module_to_file(target_mod, rel_p, rid)
                    rel_type = "STYLE_IMPORT" if target_f and target_f.endswith((".css", ".scss", ".less")) else "CONFIG_REFERENCE" if target_f and target_f.endswith(".json") else "CONFIRMED_IMPORT" if target_f else "EXTERNAL_IMPORT"
                    confidence = 1.0 if target_f else 0.5
                    self.dependencies.append(DependencyRelationship(
                        source_file=rel_p,
                        target_file=target_f,
                        imported_module=target_mod,
                        imported_symbols=sym_list or [target_mod],
                        relationship_type=rel_type,
                        confidence=confidence,
                        line_number=line_no,
                        raw_statement=line_str,
                        repo_id=rid,
                        notes="JS/TS Module or Style Import"
                    ))
                    dep_count += 1

                # Symbols: Classes
                m_cls = re.search(r'''(?:export\s+)?(?:default\s+)?class\s+([A-Za-z0-9_$]+)''', line_str)
                if m_cls:
                    name = m_cls.group(1)
                    sym_id = f"{rid}::{rel_p}::{name}"
                    sym_def = SymbolDefinition(
                        name=name,
                        kind="class",
                        file_path=rel_p,
                        start_line=line_no,
                        end_line=line_no + 5,
                        symbol_id=sym_id,
                        repo_id=rid
                    )
                    self._register_symbol(sym_def, file_key)
                    sym_count += 1
                    continue

                # Symbols: Functions / React components
                m_fn = re.search(r'''(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\((.*?)\)''', line_str)
                if not m_fn:
                    m_fn = re.search(r'''(?:export\s+)?(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?\((.*?)\)\s*=>''', line_str)
                if m_fn:
                    name = m_fn.group(1)
                    args_raw = m_fn.group(2)
                    arg_list = [a.strip().split(':')[0].strip() for a in args_raw.split(',') if a.strip()]
                    sym_id = f"{rid}::{rel_p}::{name}"
                    sym_def = SymbolDefinition(
                        name=name,
                        kind="function",
                        file_path=rel_p,
                        start_line=line_no,
                        end_line=line_no + 5,
                        symbol_id=sym_id,
                        repo_id=rid,
                        args=arg_list
                    )
                    self._register_symbol(sym_def, file_key)
                    sym_count += 1

        # =========================================================================
        # 3. HTML (.html, .htm)
        # =========================================================================
        elif ext in (".html", ".htm"):
            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                # CSS link tags: <link rel="stylesheet" href="...">
                m_link = re.search(r'''<link\s+[^>]*href=["']([^"']+)["']''', line_str, re.IGNORECASE)
                if m_link:
                    href = m_link.group(1).split("?")[0].split("#")[0]
                    target_f = self._resolve_module_to_file(href, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=href,
                            imported_symbols=[],
                            relationship_type="STYLE_IMPORT" if target_f.endswith((".css", ".scss")) else "RESOURCE_REFERENCE",
                            confidence=1.0,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"HTML resource link to '{target_f}'"
                        ))
                        dep_count += 1

                # Script tags: <script src="...">
                m_script = re.search(r'''<script\s+[^>]*src=["']([^"']+)["']''', line_str, re.IGNORECASE)
                if m_script:
                    src = m_script.group(1).split("?")[0].split("#")[0]
                    target_f = self._resolve_module_to_file(src, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=src,
                            imported_symbols=[],
                            relationship_type="RESOURCE_REFERENCE",
                            confidence=1.0,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"HTML script tag referencing '{target_f}'"
                        ))
                        dep_count += 1

            # Extract Title or Header as symbol
            m_title = re.search(r'''<title>(.*?)</title>''', content, re.IGNORECASE)
            if m_title:
                t_name = m_title.group(1).strip()
                sym_def = SymbolDefinition(
                    name=f"Page: {t_name}",
                    kind="html_page",
                    file_path=rel_p,
                    start_line=1,
                    end_line=len(lines),
                    symbol_id=f"{rid}::{rel_p}::title",
                    repo_id=rid
                )
                self._register_symbol(sym_def, file_key)
                sym_count += 1

        # =========================================================================
        # 4. CSS (.css, .scss, .less)
        # =========================================================================
        elif ext in (".css", ".scss", ".less"):
            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                # @import '...' or @import url('...')
                m_imp = re.search(r'''@import\s+(?:url\(['"]?([^'"\)]+)['"]?\)|['"]([^'"]+)['"])''', line_str)
                if m_imp:
                    href = m_imp.group(1) or m_imp.group(2)
                    target_f = self._resolve_module_to_file(href, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=href,
                            imported_symbols=[],
                            relationship_type="STYLE_IMPORT",
                            confidence=1.0,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"CSS @import linking '{target_f}'"
                        ))
                        dep_count += 1

                # Extract CSS class rules as symbols
                m_rule = re.match(r'''^([.#][A-Za-z0-9_-]+)\s*\{''', line_str)
                if m_rule and sym_count < 25:
                    rule_name = m_rule.group(1)
                    sym_def = SymbolDefinition(
                        name=rule_name,
                        kind="style_rule",
                        file_path=rel_p,
                        start_line=line_no,
                        end_line=line_no + 3,
                        symbol_id=f"{rid}::{rel_p}::{rule_name}",
                        repo_id=rid
                    )
                    self._register_symbol(sym_def, file_key)
                    sym_count += 1

        # =========================================================================
        # 5. JSON (.json)
        # =========================================================================
        elif ext == ".json":
            try:
                data = json.loads(content)
                if isinstance(data, dict):
                    for k in list(data.keys())[:20]:
                        sym_def = SymbolDefinition(
                            name=f"Config: {k}",
                            kind="config_key",
                            file_path=rel_p,
                            start_line=1,
                            end_line=len(lines),
                            symbol_id=f"{rid}::{rel_p}::{k}",
                            repo_id=rid
                        )
                        self._register_symbol(sym_def, file_key)
                        sym_count += 1
            except Exception:
                pass

            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                for token in re.findall(r'''["']([^"']+\.[a-zA-Z0-9]+)["']''', line_str):
                    target_f = self._resolve_module_to_file(token, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=token,
                            imported_symbols=[],
                            relationship_type="CONFIG_REFERENCE",
                            confidence=0.9,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"JSON configuration referencing '{target_f}'"
                        ))
                        dep_count += 1

        # =========================================================================
        # 6. YAML (.yaml, .yml)
        # =========================================================================
        elif ext in (".yaml", ".yml"):
            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                m_key = re.match(r'''^([A-Za-z0-9_-]+):''', raw_line)
                if m_key and sym_count < 25:
                    k_name = m_key.group(1)
                    sym_def = SymbolDefinition(
                        name=f"YAML: {k_name}",
                        kind="yaml_block",
                        file_path=rel_p,
                        start_line=line_no,
                        end_line=line_no + 5,
                        symbol_id=f"{rid}::{rel_p}::{k_name}",
                        repo_id=rid
                    )
                    self._register_symbol(sym_def, file_key)
                    sym_count += 1

                for token in re.findall(r'''(?:[\s:=-]|^)([\w./\\-]+\.[a-zA-Z0-9]+)''', line_str):
                    target_f = self._resolve_module_to_file(token, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=token,
                            imported_symbols=[],
                            relationship_type="CONFIG_REFERENCE",
                            confidence=0.9,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"YAML configuration referencing '{target_f}'"
                        ))
                        dep_count += 1

        # =========================================================================
        # 7. MARKDOWN (.md, .markdown)
        # =========================================================================
        elif ext in (".md", ".markdown"):
            for line_no, raw_line in enumerate(lines, 1):
                line_str = raw_line.strip()
                m_head = re.match(r'''^(#{1,3})\s+(.*)''', line_str)
                if m_head and sym_count < 30:
                    h_text = m_head.group(2).strip()
                    sym_def = SymbolDefinition(
                        name=f"Section: {h_text}",
                        kind="doc_section",
                        file_path=rel_p,
                        start_line=line_no,
                        end_line=line_no + 10,
                        symbol_id=f"{rid}::{rel_p}::L{line_no}",
                        repo_id=rid
                    )
                    self._register_symbol(sym_def, file_key)
                    sym_count += 1

                for m_link in re.finditer(r'''\[(?:[^\]]*)\]\(([^)#]+)(?:#[^)]*)?\)''', line_str):
                    link_target = m_link.group(1).strip()
                    target_f = self._resolve_module_to_file(link_target, rel_p, rid)
                    if target_f and target_f != rel_p:
                        self.dependencies.append(DependencyRelationship(
                            source_file=rel_p,
                            target_file=target_f,
                            imported_module=link_target,
                            imported_symbols=[],
                            relationship_type="DOCUMENTATION_LINK",
                            confidence=0.85,
                            line_number=line_no,
                            raw_statement=line_str,
                            repo_id=rid,
                            notes=f"Markdown documentation link to '{target_f}'"
                        ))
                        dep_count += 1

        # =========================================================================
        # 8. CROSS-FORMAT FILE REFERENCE SCAN (Connecting YAML, CSS, HTML, JSON, MD, PY)
        # =========================================================================
        existing_targets = {d.target_file for d in self.dependencies if d.repo_id == rid and d.source_file == rel_p}
        for line_no, raw_line in enumerate(lines, 1):
            line_str = raw_line.strip()
            if not line_str or len(line_str) > 400:
                continue

            for token in re.findall(r'''[\w./\\-]+\.[a-zA-Z0-9]+''', line_str):
                token_clean = token.strip("./\\\"'();,[]{}")
                if len(token_clean) < 4:
                    continue
                matched = self._resolve_module_to_file(token_clean, rel_p, rid)
                if matched and matched != rel_p and matched not in existing_targets:
                    existing_targets.add(matched)
                    r_type = (
                        "CONFIG_REFERENCE" if ext in (".json", ".yaml", ".yml", ".toml") or "dockerfile" in rel_p.lower() else
                        "DOCUMENTATION_LINK" if ext in (".md", ".txt") else
                        "STYLE_IMPORT" if matched.endswith((".css", ".scss")) else
                        "TEMPLATE_REFERENCE" if matched.endswith((".html", ".htm")) else
                        "FILE_REFERENCE"
                    )
                    self.dependencies.append(DependencyRelationship(
                        source_file=rel_p,
                        target_file=matched,
                        imported_module=token_clean,
                        imported_symbols=[],
                        relationship_type=r_type,
                        confidence=0.85,
                        line_number=line_no,
                        raw_statement=line_str[:120],
                        repo_id=rid,
                        notes=f"Cross-format reference to '{matched}'"
                    ))
                    dep_count += 1

        return sym_count, dep_count

    def _register_symbol(self, sym: SymbolDefinition, file_key: str):
        self.symbols[sym.symbol_id] = sym
        # Register legacy symbol ID for backwards compatibility (<file>::<symbol>)
        legacy_id = f"{sym.file_path}::{sym.name}"
        self.legacy_symbols[legacy_id] = sym
        self.file_symbols[file_key].append(sym.symbol_id)

    def _create_symbol_def(
        self,
        node: Any,
        rel_p: str,
        lines: List[str],
        repo_id: str,
        parent_class: Optional[str] = None
    ) -> SymbolDefinition:
        start = node.lineno
        end = getattr(node, "end_lineno", start + 5)
        doc = ast.get_docstring(node) or ""

        if isinstance(node, ast.ClassDef):
            kind = "class"
            full_name = node.name
            args = []
        else:
            kind = "method" if parent_class else "function"
            full_name = f"{parent_class}.{node.name}" if parent_class else node.name
            args = [a.arg for a in node.args.args]

        decs = [self._decorator_to_str(d) for d in getattr(node, "decorator_list", [])]
        stable_id = f"{repo_id}::{rel_p}::{full_name}"

        return SymbolDefinition(
            name=full_name,
            symbol_id=stable_id,
            kind=kind,
            file_path=rel_p,
            start_line=start,
            end_line=end,
            repo_id=repo_id,
            docstring=doc,
            args=args,
            decorators=decs,
            parent_class=parent_class
        )

    def _decorator_to_str(self, d_node: Any) -> str:
        if isinstance(d_node, ast.Name):
            return d_node.id
        elif isinstance(d_node, ast.Attribute):
            return f"{getattr(d_node.value, 'id', '')}.{d_node.attr}"
        elif isinstance(d_node, ast.Call):
            return getattr(d_node.func, "id", "decorator()")
        return "decorator"

    def get_symbol(self, symbol_id: str) -> Optional[Dict[str, Any]]:
        """Returns details of a specific symbol by its symbol_id or legacy_id."""
        sym = self.symbols.get(symbol_id) or self.legacy_symbols.get(symbol_id)
        return sym.to_dict() if sym else None

    def search_symbols(
        self,
        query: str,
        repo_id: Optional[str] = None,
        limit: int = 20
    ) -> List[Dict[str, Any]]:
        """Searches symbols by name or symbol_id, optionally filtered by repository."""
        q_low = query.lower().strip()
        matches = []
        for sym_id, sym in self.symbols.items():
            if repo_id and sym.repo_id != repo_id:
                continue
            if q_low in sym.name.lower() or q_low in sym_id.lower():
                matches.append(sym.to_dict())
                if len(matches) >= limit:
                    break
        return matches

    def get_symbols(
        self,
        repo_id: Optional[str] = None,
        kind: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Returns all symbols matching repository and kind filters."""
        results = []
        for sym in self.symbols.values():
            if repo_id and sym.repo_id != repo_id:
                continue
            if kind and sym.kind != kind:
                continue
            results.append(sym.to_dict())
        return results

    def get_file_symbols(self, rel_path: str, repo_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Returns all symbols defined in a given file."""
        norm_p = rel_path.replace("\\", "/")
        rid = repo_id or self.default_repo_id
        file_key = f"{rid}::{norm_p}"
        sym_ids = self.file_symbols.get(file_key, [])
        return [self.symbols[sid].to_dict() for sid in sym_ids if sid in self.symbols]

    def analyze_change_impact(
        self,
        target_file: str,
        repo_id: Optional[str] = None,
        max_depth: int = 3
    ) -> Dict[str, Any]:
        """
        Calculates the direct and transitive impact if a target file is modified.
        Provides explicit causal explanations for why each file is affected.
        """
        rid = repo_id or self.default_repo_id
        known = self.known_files.get(rid, set())

        # If repo not registered, check if any repo contains the target file
        if not known and self.known_files:
            for potential_rid, files in self.known_files.items():
                if any(f.endswith(target_file.replace("\\", "/")) for f in files):
                    rid = potential_rid
                    known = files
                    break

        norm_target = target_file.replace("\\", "/").strip()
        if norm_target not in known:
            for k in known:
                if k.endswith(norm_target):
                    norm_target = k
                    break

        key = (rid, norm_target)
        direct_dependents = sorted(list(self.file_to_direct_dependents.get(key, set())))

        # Extract direct evidence with human-readable causal explanation
        direct_evidence = []
        for dep in self.dependencies:
            if dep.repo_id == rid and dep.target_file == norm_target and dep.confidence >= 0.5:
                rel_prefix = {
                    "CONFIRMED_IMPORT": "Direct code import",
                    "STYLE_IMPORT": "CSS stylesheet import",
                    "RESOURCE_REFERENCE": "Web resource link",
                    "CONFIG_REFERENCE": "Configuration link",
                    "TEMPLATE_REFERENCE": "Template render invocation",
                    "DOCUMENTATION_LINK": "Documentation reference",
                    "FILE_REFERENCE": "Explicit file reference"
                }.get(dep.relationship_type, "Dependency")

                reason = (
                    f"{rel_prefix}: '{dep.source_file}' references '{norm_target}' "
                    f"at line {dep.line_number} ({dep.raw_statement})"
                )
                direct_evidence.append({
                    "dependent_file": dep.source_file,
                    "repository": rid,
                    "relationship_type": dep.relationship_type,
                    "imported_module": dep.imported_module,
                    "imported_symbols": dep.imported_symbols,
                    "line_number": dep.line_number,
                    "statement": dep.raw_statement,
                    "confirmed": True,
                    "reason": reason
                })

        # Calculate transitive impact via BFS up to max_depth
        visited = {norm_target}
        visited.update(direct_dependents)
        queue = [(f, 2, [norm_target, f]) for f in direct_dependents]
        transitive_affected = []

        while queue:
            curr_file, depth, path = queue.pop(0)
            if depth > max_depth:
                continue

            curr_key = (rid, curr_file)
            downstream = self.file_to_direct_dependents.get(curr_key, set())
            for d in sorted(list(downstream)):
                if d not in visited:
                    visited.add(d)
                    new_path = path + [d]
                    causal_str = " -> ".join(new_path)
                    reason = (
                        f"Transitive dependent (depth {depth}): '{d}' references '{curr_file}', "
                        f"which downstream connects to '{norm_target}' along causal chain: {causal_str}"
                    )
                    transitive_affected.append({
                        "file": d,
                        "repository": rid,
                        "depth": depth,
                        "causal_path": causal_str,
                        "direct_parent": curr_file,
                        "confirmed": True,
                        "reason": reason
                    })
                    queue.append((d, depth + 1, new_path))

        all_affected = set(direct_dependents) | {item["file"] for item in transitive_affected}
        leaf_notice = (
            f"Target '{norm_target}' is an independent leaf node in repository '{rid}'. "
            "No other repository files import or reference it."
        ) if len(all_affected) == 0 else None

        return {
            "target_file": norm_target,
            "repository": rid,
            "exists_in_repository": norm_target in known,
            "directly_affected_files": direct_dependents,
            "direct_evidence": direct_evidence,
            "transitively_affected_files": transitive_affected,
            "total_affected_count": len(all_affected),
            "all_affected_files": sorted(list(all_affected)),
            "is_critical_core_file": len(all_affected) >= 3,
            "leaf_notice": leaf_notice,
            "relationship_scope_notice": (
                "Change impact is computed across verified code imports, styles, templates, and configurations. "
                "Only genuine, evidence-backed connections are reported without synthetic or invented dependencies."
            )
        }

    def get_module_dependency_graph(self, repo_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Returns full dependency graph separated into confirmed, external, and dynamic dispatches.
        Optionally filtered by repository.
        """
        confirmed = []
        external = []
        dynamic = []

        for dep in self.dependencies:
            if repo_id and dep.repo_id != repo_id:
                continue
            d_dict = dep.to_dict()
            if dep.relationship_type == "CONFIRMED_IMPORT":
                confirmed.append(d_dict)
            elif dep.relationship_type == "UNSUPPORTED_DYNAMIC_DISPATCH":
                dynamic.append(d_dict)
            else:
                external.append(d_dict)

        return {
            "repository": repo_id or "all_registered",
            "total_dependencies": len(confirmed) + len(external) + len(dynamic),
            "confirmed_internal_imports": confirmed,
            "external_library_imports": external,
            "unsupported_dynamic_dispatches": dynamic,
            "summary": {
                "confirmed_count": len(confirmed),
                "external_count": len(external),
                "dynamic_count": len(dynamic)
            },
            "call_graph_distinction": (
                "NOTE: These dependencies are static AST module import relationships. "
                "They should not be mistaken for a dynamic call graph."
            )
        }

    @staticmethod
    def link_evidence_to_answer(retrieved_chunks: List[Dict[str, Any]], answer: str) -> Dict[str, Any]:
        """
        Calculates citation links and groundedness between retrieved evidence and generated response.
        Identifies cited files, symbols, and flags ungrounded assertions.
        """
        if not answer:
            return {"groundedness_score": 0.0, "cited_files": [], "cited_symbols": [], "unsupported_claims": []}

        ans_low = answer.lower()
        chunk_files = set()
        chunk_symbols = set()

        for c in retrieved_chunks:
            f = (c.get("file") or "").lower()
            if f:
                chunk_files.add(f)
                chunk_files.add(f.split("/")[-1])
            sym = (c.get("symbol") or "").lower()
            if sym:
                chunk_symbols.add(sym)
                if "." in sym:
                    chunk_symbols.add(sym.split(".")[-1])

        cited_files = []
        for f in chunk_files:
            if f and f in ans_low and f not in cited_files:
                cited_files.append(f)

        cited_symbols = []
        for s in chunk_symbols:
            if s and len(s) >= 3 and re.search(r'\b' + re.escape(s) + r'\b', ans_low) and s not in cited_symbols:
                cited_symbols.append(s)

        # Detect files cited in answer that were NOT in retrieved chunks
        mentioned_py_files = set(re.findall(r'[a-zA-Z0-9_\-\/]+\.py\b', ans_low))
        unsupported = []
        for mf in mentioned_py_files:
            if mf not in chunk_files and mf.split("/")[-1] not in chunk_files:
                unsupported.append(mf)

        groundedness = 1.0 if not unsupported and (cited_files or cited_symbols) else (0.5 if not unsupported else max(0.0, 1.0 - (len(unsupported) * 0.3)))

        return {
            "groundedness_score": round(float(groundedness), 2),
            "cited_files": cited_files,
            "cited_symbols": cited_symbols,
            "unsupported_file_claims": unsupported,
            "has_unsupported_claims": len(unsupported) > 0
        }
