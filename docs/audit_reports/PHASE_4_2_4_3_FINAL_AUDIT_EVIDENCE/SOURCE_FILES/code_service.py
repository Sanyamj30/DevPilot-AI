import os
import zipfile
import shutil
import ast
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

        valid_extensions = {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".md", ".txt", ".sql"}
        ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode"}

        for root, dirs, files in os.walk(self.active_project_path):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                if ext in valid_extensions:
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, self.active_project_path).replace("\\", "/")
                    repo_files.append(rel_path)
                    if rel_path not in self.project_files:
                        self.project_files.append(rel_path)

                    try:
                        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()

                        # AST dependency extraction for Python files
                        if ext == ".py":
                            self._extract_python_dependencies(rel_path, content)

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

