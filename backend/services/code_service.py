import os
import zipfile
import shutil
import ast
import re
import subprocess
import urllib.request
import urllib.error
import stat
import json
from rag.chunker import CodeChunker
from rag.embeddings import EmbeddingService
from rag.vector_store import VectorStore

class CodeService:
    def __init__(self, upload_dir=None, vector_store=None, embedding_service=None):
        self.upload_dir = upload_dir or os.path.join(os.path.dirname(__file__), "..", "uploads")
        os.makedirs(self.upload_dir, exist_ok=True)
        self.chunker = CodeChunker()
        self.embedding_service = embedding_service or EmbeddingService()
        self.vector_store = vector_store or VectorStore()
        self.active_project_path = None
        self.project_files = []
        self.dependencies = {}
        self.repositories = {}

    def ingest_directory(
        self,
        dir_path: str,
        project_name: str = None,
        repo_id: str = None,
        clear_existing: bool = True
    ):
        """
        Walks project directory, parses code, extracts AST dependencies, chunks and indexes into VectorStore.
        Supports multi-repository coexistence when clear_existing is False.
        """
        self.active_project_path = os.path.abspath(dir_path)
        rid = repo_id or project_name or os.path.basename(self.active_project_path)
        project_name = project_name or rid

        if clear_existing:
            self.vector_store.clear()
            self.project_files = []
            self.dependencies = {}
            self.repositories = {}

        repo_files = []
        all_metas = []
        all_docs = []

        valid_extensions = {
            ".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".md", ".txt", ".sql",
            ".html", ".css", ".yaml", ".yml", ".toml", ".sh", ".bash", ".xml",
            ".csv", ".dockerfile", ".c", ".cpp", ".h", ".java", ".go", ".rs"
        }
        ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode"}

        for root, dirs, files in os.walk(self.active_project_path):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                is_valid = ext in valid_extensions or file.lower() in ("dockerfile", ".env.example")
                if is_valid:
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, self.active_project_path).replace("\\", "/")
                    repo_files.append(rel_path)
                    if rel_path not in self.project_files:
                        self.project_files.append(rel_path)

                    try:
                        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()

                        # Dependency extraction by language
                        if ext == ".py":
                            self._extract_python_dependencies(rel_path, content)
                        elif ext in (".js", ".jsx", ".ts", ".tsx"):
                            self._extract_js_dependencies(rel_path, content)

                        # Chunk file
                        chunks = self.chunker.chunk_file(rel_path, content)
                        if chunks:
                            for idx, chunk in enumerate(chunks):
                                all_docs.append(chunk.content)
                                meta = chunk.to_dict()
                                meta["repo_id"] = rid
                                meta["repo_name"] = project_name
                                meta["provenance"] = {
                                    "repository": rid,
                                    "path": rel_path,
                                    "lines": f"L{chunk.start_line}-L{chunk.end_line}"
                                }
                                all_metas.append(meta)

                    except Exception as e:
                        print(f"[CodeService] Error processing {rid}:{rel_path}: {e}")

        # Batch embed and store in VectorStore with repository-scoped chunk IDs
        if all_docs:
            embeddings = [self.embedding_service.embed_text(doc) for doc in all_docs]
            chunk_ids = [f"{rid}::{m['file']}::chunk_{i}" for i, m in enumerate(all_metas)]
            self.vector_store.add(all_docs, embeddings, all_metas, ids=chunk_ids)

        self.repositories[rid] = {
            "repo_id": rid,
            "project_name": project_name,
            "path": self.active_project_path,
            "total_files": len(repo_files),
            "total_chunks": len(all_docs)
        }

        return {
            "repo_id": rid,
            "project_name": project_name,
            "path": self.active_project_path,
            "total_files": len(repo_files),
            "total_chunks": len(all_docs),
            "files": repo_files,
            "dependencies": self.dependencies,
            "total_registered_repositories": len(self.repositories)
        }

    def ingest_zip(self, zip_file_path: str, extract_folder_name: str = "extracted_repo"):
        """Extracts an uploaded ZIP and runs ingestion."""
        dest_dir = os.path.join(self.upload_dir, extract_folder_name)
        if os.path.exists(dest_dir):
            shutil.rmtree(dest_dir)
        os.makedirs(dest_dir, exist_ok=True)

        with zipfile.ZipFile(zip_file_path, 'r') as zip_ref:
            zip_ref.extractall(dest_dir)

        # If zip contains a single root folder (e.g. GitHub repo-main/), unwrap it
        entries = [e for e in os.listdir(dest_dir) if not e.startswith("__MACOSX")]
        if len(entries) == 1 and os.path.isdir(os.path.join(dest_dir, entries[0])):
            dest_dir = os.path.join(dest_dir, entries[0])

        return self.ingest_directory(dest_dir, project_name=extract_folder_name)

    def pull_github_repo(
        self,
        repo_url: str,
        branch: str = None,
        auth_token: str = None,
        custom_name: str = None
    ):
        """
        Clones or downloads a remote GitHub repository directly into DevPilot-AI uploads,
        indexes all source files, extracts AST dependencies, chunks and embeds into VectorStore.
        Supports both Git CLI shallow cloning and HTTP archive ZIP download fallback.
        """
        clean_url = repo_url.strip()
        match = re.search(r'(?:github\.com[/:]|^)([a-zA-Z0-9_\-\.]+)/([a-zA-Z0-9_\-\.]+?)(?:\.git|/)?$', clean_url)
        if match:
            owner, repo = match.group(1), match.group(2)
        else:
            parts = [p for p in clean_url.strip('/').split('/') if p]
            if len(parts) >= 2:
                owner, repo = parts[-2], parts[-1].replace('.git', '')
            else:
                raise ValueError(f"Invalid GitHub repository identifier '{repo_url}'. Expected format: 'https://github.com/owner/repo' or 'owner/repo'.")

        folder_name = custom_name.strip() if custom_name and custom_name.strip() else f"{repo}"
        folder_name = re.sub(r'[^\w\-\.]', '_', folder_name)
        dest_dir = os.path.join(self.upload_dir, folder_name)

        def _remove_readonly(func, path, excinfo):
            try:
                os.chmod(path, stat.S_IWRITE)
                func(path)
            except Exception:
                pass

        if os.path.exists(dest_dir):
            try:
                shutil.rmtree(dest_dir, onerror=_remove_readonly)
            except Exception as e:
                print(f"[CodeService] Notice cleaning existing dir {dest_dir}: {e}")

        method_used = None
        git_error_msg = None

        # Strategy 1: Git CLI shallow clone (--depth 1)
        clone_url = f"https://github.com/{owner}/{repo}.git"
        if auth_token:
            clone_url = f"https://{auth_token}@github.com/{owner}/{repo}.git"

        git_cmd = ["git", "clone", "--depth", "1"]
        if branch and branch.strip():
            git_cmd.extend(["--branch", branch.strip()])
        git_cmd.extend([clone_url, dest_dir])

        try:
            res = subprocess.run(git_cmd, capture_output=True, text=True, timeout=180)
            if res.returncode == 0 and os.path.exists(dest_dir) and os.listdir(dest_dir):
                method_used = "git_shallow_clone"
            else:
                git_error_msg = res.stderr.strip() or res.stdout.strip()
        except Exception as ge:
            git_error_msg = str(ge)

        # Strategy 2: GitHub Archive ZIP download fallback
        if not method_used:
            candidates = [branch.strip()] if branch and branch.strip() else ["main", "master", "develop"]
            temp_zip_path = os.path.join(self.upload_dir, f"_temp_gh_{owner}_{repo}.zip")
            downloaded = False
            last_err = None

            for cand in candidates:
                archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{cand}.zip"
                headers = {"User-Agent": "DevPilot-AI-Engine/2.0"}
                if auth_token:
                    headers["Authorization"] = f"token {auth_token}"
                req = urllib.request.Request(archive_url, headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        if resp.status == 200:
                            with open(temp_zip_path, "wb") as out_f:
                                shutil.copyfileobj(resp, out_f)
                            downloaded = True
                            method_used = f"archive_download ({cand})"
                            break
                except Exception as dl_err:
                    last_err = dl_err

            if downloaded and os.path.exists(temp_zip_path):
                try:
                    ingest_result = self.ingest_zip(temp_zip_path, extract_folder_name=folder_name)
                    try:
                        os.remove(temp_zip_path)
                    except Exception:
                        pass
                    return {
                        "repo_id": folder_name,
                        "owner": owner,
                        "repo": repo,
                        "branch": branch or "default",
                        "method": method_used,
                        "dest_dir": self.active_project_path or dest_dir,
                        "ingest_result": ingest_result
                    }
                except Exception as ze:
                    if os.path.exists(temp_zip_path):
                        os.remove(temp_zip_path)
                    raise ValueError(f"Failed to extract downloaded GitHub repository archive: {ze}")
            else:
                fail_details = []
                if git_error_msg:
                    fail_details.append(f"Git CLI error: {git_error_msg}")
                if last_err:
                    fail_details.append(f"HTTP archive download error: {last_err}")
                raise ValueError(
                    f"Could not clone or download GitHub repository '{owner}/{repo}'. "
                    f"Details: {'; '.join(fail_details)}. "
                    f"Please verify repository visibility, URL, branch name, or provide a GitHub Personal Access Token for private repositories."
                )

        # Ingest directory cloned via git
        ingest_result = self.ingest_directory(dest_dir, project_name=folder_name, repo_id=folder_name, clear_existing=True)
        return {
            "repo_id": folder_name,
            "owner": owner,
            "repo": repo,
            "branch": branch or "default",
            "method": method_used,
            "dest_dir": dest_dir,
            "ingest_result": ingest_result
        }


    def _extract_python_dependencies(self, rel_path, content):
        """Extracts imports and class/function definitions using AST."""
        try:
            tree = ast.parse(content)
            deps = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        deps.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    deps.append(module)
            self.dependencies[rel_path] = list(set(deps))
        except Exception:
            pass

    def _extract_js_dependencies(self, rel_path, content):
        """Extracts import and require statements from JS/TS code."""
        try:
            deps = []
            for m in re.finditer(r'''import\s+(?:(?:[\w*\s{},]*)\s+from\s+)?['"]([^'"]+)['"]''', content):
                deps.append(m.group(1))
            for m in re.finditer(r'''require\s*\(\s*['"]([^'"]+)['"]\s*\)''', content):
                deps.append(m.group(1))
            if deps:
                self.dependencies[rel_path] = list(set(deps))
        except Exception:
            pass

    def get_file_content(self, rel_path: str):
        """Retrieve full content of a file in the active repository with canonical path/symlink/junction protection."""
        if not self.active_project_path or not rel_path:
            return None
        try:
            from .patch_engine import PatchEngine
            full_path = PatchEngine.resolve_safe_write_path(rel_path, self.active_project_path, must_exist=True)
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception:
            return None

    def save_file_content(self, rel_path: str, new_content: str):
        """Save updated content atomically to a file in the active repository with canonical path/symlink/junction protection."""
        if not self.active_project_path or not rel_path:
            return False, "No active repository project loaded."
        try:
            from .patch_engine import PatchEngine
            pe = PatchEngine()
            full_path = pe.resolve_safe_write_path(rel_path, self.active_project_path, must_exist=False)
            pe.safe_write_file(full_path, new_content, self.active_project_path)

            # Re-extract dependencies and re-chunk
            ext = os.path.splitext(rel_path)[1].lower()
            if ext == ".py":
                self._extract_python_dependencies(rel_path, new_content)

            return True, f"Successfully saved {rel_path}"
        except ValueError as ve:
            return False, f"Access denied: {ve}"
        except Exception as e:
            return False, str(e)

