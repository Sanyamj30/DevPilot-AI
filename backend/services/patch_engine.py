"""
DevPilot AI — Controlled Code Modification Engine
Generates unified diffs, canonical patch manifests, byte-exact pre-modification snapshots,
verifies patch applicability against actual disk bytes, detects stale/conflicting changes
and filesystem races, enforces canonical path/symlink/Windows-junction safety, and
supports byte-verified atomic multi-file rollback.

SECURITY THREAT-MODEL BOUNDARY (Application Record Digest):
The SHA-256 record digest (`record_hash`) provides integrity verification against accidental
corruption and partial field tampering. Because it is an unkeyed local digest without an
external signing key or trust anchor, it does NOT defend against a privileged host attacker
who has full write access to rewrite both the record and its digest.

PLATFORM RACE-RESISTANCE NOTICE:
Atomic writes use same-directory temporary files with flush, `os.fsync()`, pre/post target
validation, and `os.replace()`. On Windows without POSIX directory-fd `openat` pinning,
complete kernel-level resistance against a concurrent local attacker swapping an ancestor
directory between validation and `os.replace()` cannot be guaranteed by Python stdlib alone.
We mitigate this via full ancestor validation, pre-write SHA-256 race detection, and
post-write disk byte verification, failing closed on any discrepancy.
"""

import os
import stat
import uuid
import difflib
import hashlib
import json
import time
import ast
from typing import Dict, List, Any, Optional, Tuple


class RepositorySnapshot(dict):
    """
    Versioned repository filesystem snapshot mapping relative file paths to SHA-256 hashes.
    Subclasses dict for 100% backward compatibility with dict-based consumers,
    while maintaining explicit completeness tracking and metadata.
    """
    def __init__(
        self,
        files_map: Dict[str, str],
        is_complete: bool = True,
        unreadable_files: Optional[List[str]] = None,
        timestamp: Optional[float] = None,
        repo_id: str = "",
        format_version: str = "2.0"
    ):
        super().__init__(files_map)
        self.is_complete = is_complete
        self.unreadable_files = unreadable_files or []
        self.timestamp = timestamp or time.time()
        self.repo_id = repo_id
        self.format_version = format_version
        self["_is_complete"] = is_complete
        self["_unreadable_files"] = self.unreadable_files

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "format_version": self.format_version,
            "timestamp": self.timestamp,
            "repo_id": self.repo_id,
            "is_complete": self.is_complete,
            "unreadable_files": self.unreadable_files,
            "total_files": len([k for k in self if not str(k).startswith("_")])
        }


class PatchEngine:
    """
    Engine for creating, validating, applying, and rolling back code patches
    with canonical manifests, actual disk byte verification, and atomic rollback.
    """

    MANIFEST_SCHEMA_VERSION = "2.0"
    RECORD_SCHEMA_VERSION = "2.0"

    DEFAULT_EXCLUDED_DIRS = {
        ".git",             # Version control repository internals
        "__pycache__",      # Python compiled bytecode
        ".pytest_cache",    # Pytest temporary cache
        ".venv",            # Python virtual environments
        "venv",             # Python virtual environments
        "node_modules",     # Node.js package dependencies
        "dist",             # Compiled distribution output
        "build",            # Compiled build artifacts
        "agent_snapshots",  # DevPilot internal patch snapshots
        ".mypy_cache",      # Mypy type checker cache
        ".ruff_cache"       # Ruff linter cache
    }

    def __init__(self, snapshot_dir: Optional[str] = None):
        self.snapshot_dir = snapshot_dir or os.path.join(
            os.path.dirname(__file__), "..", "evaluation", "results", "agent_snapshots"
        )
        os.makedirs(self.snapshot_dir, exist_ok=True)
        self.application_records: Dict[str, Dict[str, Any]] = {}
        self.baseline_snapshots: Dict[str, Dict[str, str]] = {}
        self.snapshot_hashes: Dict[str, str] = {}

    # -------------------------------------------------------------------------
    # Low-Level Path & Reparse Point Utilities
    # -------------------------------------------------------------------------

    @staticmethod
    def normalize_rel_path(rel_path: str) -> str:
        """Normalizes a relative path to clean forward-slash canonical form."""
        p = str(rel_path or "").replace("\\", "/").strip()
        while p.startswith("./"):
            p = p[2:]
        return p

    @staticmethod
    def _is_symlink_or_junction(path: str) -> bool:
        """Detects POSIX/Windows symlinks, NTFS directory junctions, and Windows reparse points."""
        if os.path.islink(path):
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(path):
            return True
        if os.name == "nt":
            try:
                st = os.lstat(path)
                attrs = getattr(st, "st_file_attributes", 0)
                if attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                    return True
            except OSError:
                pass
        return False

    @staticmethod
    def _is_within_root(candidate_real: str, norm_root: str) -> bool:
        """Checks canonical containment using OS-appropriate case normalization."""
        norm_cand = os.path.normcase(os.path.abspath(candidate_real))
        try:
            common = os.path.normcase(os.path.commonpath([norm_root, norm_cand]))
        except ValueError:
            return False
        return common == norm_root

    @staticmethod
    def canonicalize_repo_root(repo_root: str) -> str:
        """Returns normalized canonical repository root path."""
        return os.path.normcase(os.path.abspath(os.path.realpath(repo_root)))

    # -------------------------------------------------------------------------
    # State Accessors & Snapshots
    # -------------------------------------------------------------------------

    def get_application_record(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves patch application record for task."""
        return self.application_records.get(task_id)

    def record_baseline_snapshot(self, task_id: str, snapshot: Dict[str, str]):
        """Explicitly stores baseline snapshot for a task."""
        self.baseline_snapshots[task_id] = snapshot

    def get_baseline_snapshot(self, task_id: str) -> Optional[Dict[str, str]]:
        """Retrieves repository baseline snapshot for a task."""
        return self.baseline_snapshots.get(task_id)

    @staticmethod
    def compute_snapshot_hash(snapshot: Dict[str, Any]) -> str:
        """Computes deterministic SHA-256 digest of a repository snapshot."""
        clean = {k: v for k, v in snapshot.items()}
        serialized = json.dumps(clean, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def capture_repository_snapshot(
        self,
        repo_root: str,
        exclude_dirs: Optional[List[str]] = None,
        repo_id: str = "sample_project"
    ) -> RepositorySnapshot:
        """
        Captures a comprehensive, fail-closed baseline snapshot of all files in the repository.
        Returns a RepositorySnapshot mapping normalized relative file paths to binary SHA-256 hashes.
        Enforces symlink and Windows junction/reparse-point security checks on every directory and file.
        Does NOT exclude hidden configuration directories (e.g. .github is preserved).
        If any file cannot be read, marks snapshot as incomplete rather than failing silently.
        """
        abs_root = os.path.abspath(os.path.realpath(repo_root))
        norm_root = os.path.normcase(abs_root)
        if not os.path.exists(abs_root):
            raise FileNotFoundError(f"Repository root '{repo_root}' does not exist.")

        ignored = set(self.DEFAULT_EXCLUDED_DIRS)
        if exclude_dirs:
            ignored.update(exclude_dirs)

        snapshot: Dict[str, str] = {}
        unreadable_files: List[str] = []
        is_complete = True

        for root, dirs, files in os.walk(abs_root, followlinks=False):
            # Check if directory itself is a symlink or Windows junction escaping root
            if self._is_symlink_or_junction(root):
                real_d = os.path.abspath(os.path.realpath(root))
                if not self._is_within_root(real_d, norm_root):
                    raise ValueError(
                        f"Symlink escape / junction escape detected: Directory '{root}' points outside repository root ({real_d})."
                    )

            # Inspect subdirectories before descending to catch junctions/symlinks escaping root
            kept_dirs = []
            for d in dirs:
                if d in ignored:
                    continue
                d_path = os.path.join(root, d)
                if self._is_symlink_or_junction(d_path):
                    real_sub = os.path.abspath(os.path.realpath(d_path))
                    if not self._is_within_root(real_sub, norm_root):
                        raise ValueError(
                            f"Symlink escape / junction escape detected: Directory '{os.path.relpath(d_path, abs_root)}' "
                            f"points outside repository root ({real_sub})."
                        )
                    # Do not traverse internal symlinks/junctions either to avoid loops
                    continue
                kept_dirs.append(d)
            dirs[:] = kept_dirs

            for fname in files:
                if fname.endswith((".snap", ".bak", ".pyc")) or fname.startswith(".devpilot_tmp_"):
                    continue
                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, abs_root).replace("\\", "/")

                # Symlink / reparse-point safety check on file
                if self._is_symlink_or_junction(full_path):
                    real_target = os.path.abspath(os.path.realpath(full_path))
                    if not self._is_within_root(real_target, norm_root):
                        raise ValueError(
                            f"Symlink escape / junction escape detected: '{rel_path}' points outside repository root ({real_target})."
                        )

                try:
                    with open(full_path, "rb") as f:
                        f_bytes = f.read()
                    snapshot[rel_path] = hashlib.sha256(f_bytes).hexdigest()
                except Exception:
                    unreadable_files.append(rel_path)
                    is_complete = False

        return RepositorySnapshot(
            files_map=snapshot,
            is_complete=is_complete,
            unreadable_files=sorted(unreadable_files),
            timestamp=time.time(),
            repo_id=repo_id,
            format_version="2.0"
        )

    def compare_repository_snapshots(
        self,
        baseline_snapshot: Any,
        current_snapshot: Any
    ) -> Dict[str, Any]:
        """
        Compares baseline and current repository snapshots.
        Discovers created, modified, deleted, and all changed files.
        Detects if either snapshot was incomplete due to unreadable files.
        """
        def _get_complete(snap):
            if isinstance(snap, dict):
                if "_is_complete" in snap:
                    return bool(snap["_is_complete"])
                if "is_complete" in snap:
                    return bool(snap["is_complete"])
            return bool(getattr(snap, "is_complete", True))

        def _get_unreadable(snap):
            res = []
            if hasattr(snap, "unreadable_files") and snap.unreadable_files:
                res.extend(snap.unreadable_files)
            if isinstance(snap, dict):
                if "_unreadable_files" in snap and snap["_unreadable_files"]:
                    res.extend(snap["_unreadable_files"])
                elif "unreadable_files" in snap and snap["unreadable_files"]:
                    res.extend(snap["unreadable_files"])
            return res

        base_complete = _get_complete(baseline_snapshot)
        curr_complete = _get_complete(current_snapshot)
        is_complete = bool(base_complete and curr_complete)

        unreadable = sorted(list(set(_get_unreadable(baseline_snapshot) + _get_unreadable(current_snapshot))))

        base_keys = {k for k in baseline_snapshot if not str(k).startswith("_")}
        curr_keys = {k for k in current_snapshot if not str(k).startswith("_")}

        created = [f for f in curr_keys if f not in base_keys]
        deleted = [f for f in base_keys if f not in curr_keys]
        modified = [f for f in curr_keys if f in base_keys and current_snapshot[f] != baseline_snapshot[f]]
        all_changed = sorted(list(set(created + modified + deleted)))

        return {
            "created": sorted(created),
            "modified": sorted(modified),
            "deleted": sorted(deleted),
            "all_changed": all_changed,
            "is_complete": is_complete,
            "unreadable_files": sorted(list(set(unreadable)))
        }

    def take_baseline_snapshot(self, task_id: str, repo_root: str, repo_id: str = "sample_project") -> RepositorySnapshot:
        """Captures and registers baseline snapshot for task."""
        snap = self.capture_repository_snapshot(repo_root, repo_id=repo_id)
        self.baseline_snapshots[task_id] = snap
        return snap

    # -------------------------------------------------------------------------
    # Hashing, Diffs & Canonical Patch Manifests
    # -------------------------------------------------------------------------

    @staticmethod
    def compute_content_sha256(content: str) -> str:
        """Computes SHA-256 digest of LF-normalized UTF-8 code content string."""
        normalized = (content or "").replace("\r\n", "\n")
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @staticmethod
    def compute_bytes_sha256(raw_bytes: bytes) -> str:
        """Computes SHA-256 digest over raw bytes."""
        return hashlib.sha256(raw_bytes).hexdigest()

    @staticmethod
    def compute_file_sha256_binary(abs_path: str) -> str:
        """Computes SHA-256 hash over raw file bytes without character decoding."""
        hasher = hashlib.sha256()
        with open(abs_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def generate_unified_diff(original_text: str, modified_text: str, filename: str) -> str:
        """
        Produces standard unified diff between original and modified code with normalized line endings.
        """
        orig_lines = original_text.replace("\r\n", "\n").splitlines(keepends=True)
        mod_lines = modified_text.replace("\r\n", "\n").splitlines(keepends=True)
        diff = difflib.unified_diff(
            orig_lines,
            mod_lines,
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            lineterm=""
        )
        return "".join(diff)

    def validate_ast_syntax(self, code: str, filename: str = "patch.py", allow_empty: bool = True) -> Tuple[bool, Optional[str]]:
        """
        Validates that Python code parses without SyntaxError and checks non-empty requirement when specified.
        """
        if not allow_empty and not code.strip():
            return False, "Empty code modification is not allowed for existing source file."
        if not filename.endswith(".py"):
            return True, None
        try:
            ast.parse(code.replace("\r\n", "\n"))
            return True, None
        except SyntaxError as e:
            return False, f"SyntaxError at line {e.lineno}, col {e.offset}: {e.msg}"
        except Exception as e:
            return False, f"AST Parse error: {str(e)}"

    @classmethod
    def build_patch_manifest(
        cls,
        task_id: str,
        repo_id: str,
        canonical_repo_root: str,
        file_patches: Dict[str, str],
        original_hashes: Optional[Dict[str, str]] = None,
        patch_version: int = 1,
        patch_operation: str = "MODIFY"
    ) -> Dict[str, Any]:
        """
        Builds a deterministic canonical patch manifest using sorted canonical JSON serialization.
        Rejects duplicate normalized target paths.
        """
        norm_patches: Dict[str, str] = {}
        for raw_path, content in file_patches.items():
            np = cls.normalize_rel_path(raw_path)
            if not np:
                raise ValueError("Patch manifest violation: Empty target path.")
            if np in norm_patches:
                raise ValueError(f"Patch manifest violation: Duplicate normalized target path '{np}'.")
            norm_patches[np] = content

        orig_map: Dict[str, str] = {}
        if original_hashes:
            for k, v in original_hashes.items():
                orig_map[cls.normalize_rel_path(k)] = str(v or "")

        target_files = sorted(norm_patches.keys())
        proposed_hashes = {
            p: cls.compute_content_sha256(norm_patches[p])
            for p in target_files
        }
        canonical_orig_hashes = {
            p: orig_map.get(p, "")
            for p in target_files
        }
        canon_root = cls.canonicalize_repo_root(canonical_repo_root) if canonical_repo_root else ""

        manifest_body = {
            "manifest_schema_version": cls.MANIFEST_SCHEMA_VERSION,
            "task_id": str(task_id),
            "repo_id": str(repo_id),
            "canonical_repo_root": canon_root,
            "target_files": target_files,
            "original_hashes": canonical_orig_hashes,
            "proposed_hashes": proposed_hashes,
            "patch_version": int(patch_version),
            "patch_operation": str(patch_operation)
        }
        canonical_json = json.dumps(manifest_body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        manifest_fp = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        manifest = dict(manifest_body)
        manifest["manifest_fingerprint"] = manifest_fp
        return manifest

    @classmethod
    def compute_manifest_fingerprint(cls, manifest: Dict[str, Any]) -> str:
        """Recomputes deterministic SHA-256 fingerprint from canonical manifest JSON."""
        body = {k: v for k, v in manifest.items() if k != "manifest_fingerprint"}
        canonical_json = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    @classmethod
    def compute_patch_fingerprint(cls, task_id: str, repo_id: str, target_file: str, content: str) -> str:
        """
        Computes deterministic canonical JSON fingerprint binding approval to
        task_id, repo_id, normalized target_file, and normalized patch content.
        Uses canonical JSON serialization (never ambiguous delimiter concatenation).
        """
        payload = {
            "schema": "devpilot.patch_fp.v2",
            "mode": "SINGLE",
            "task_id": str(task_id or ""),
            "repo_id": str(repo_id or ""),
            "target_file": cls.normalize_rel_path(target_file or ""),
            "content_sha256": cls.compute_content_sha256(content or "")
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @classmethod
    def compute_multi_patch_fingerprint(cls, task_id: str, repo_id: str, file_patches: Any) -> str:
        """
        Computes deterministic canonical JSON fingerprint binding approval to
        task_id, repo_id, and the complete multi-file patch set.
        Uses canonical JSON serialization (never ambiguous delimiter concatenation).
        """
        norm_patches = cls._normalize_file_patches(file_patches)
        canonical_files = {}
        for path, content in norm_patches.items():
            np = cls.normalize_rel_path(path)
            canonical_files[np] = cls.compute_content_sha256(content or "")
        payload = {
            "schema": "devpilot.patch_fp.v2",
            "mode": "MULTI",
            "task_id": str(task_id or ""),
            "repo_id": str(repo_id or ""),
            "files": canonical_files
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @staticmethod
    def compute_application_record_hash(app_rec: Dict[str, Any]) -> str:
        """
        Computes complete canonical JSON SHA-256 digest over all integrity-critical fields
        of a PatchApplicationRecord (excluding `record_hash` itself).
        """
        payload = {
            "record_schema_version": app_rec.get("record_schema_version", "2.0"),
            "application_id": app_rec.get("application_id"),
            "task_id": app_rec.get("task_id"),
            "repo_id": app_rec.get("repo_id"),
            "canonical_repo_root": app_rec.get("canonical_repo_root", ""),
            "patch_fingerprint": app_rec.get("patch_fingerprint"),
            "manifest_fingerprint": app_rec.get("manifest_fingerprint", ""),
            "canonical_file_paths": sorted(app_rec.get("canonical_file_paths") or []),
            "applied_files": app_rec.get("applied_files") or {},
            "applied_timestamp": app_rec.get("applied_timestamp"),
            "status": app_rec.get("status"),
            "baseline_snapshot_hash": app_rec.get("baseline_snapshot_hash", "")
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    # -------------------------------------------------------------------------
    # Path Safety & Atomic Filesystem Writes
    # -------------------------------------------------------------------------

    @classmethod
    def resolve_safe_write_path(
        cls,
        target_rel_path: str,
        repo_root: str,
        must_exist: bool = False
    ) -> str:
        """
        Centralized, platform-robust canonical path resolver and validator.
        Enforces that target_rel_path:
        1. Is non-empty, contains no null bytes, and is not an absolute path or drive root.
        2. Contains no traversal components ('..') escaping the repository root.
        3. Contains no symlinks or Windows junctions/reparse points in any directory component.
        4. If the target file exists (or is a broken symlink), it is not a symlink/junction escaping repo_root.
        5. The canonical realpath remains strictly within the canonical repository root.
        6. On Windows, normalizes path casing to prevent case-insensitivity bypasses.
        Returns the safe, resolved absolute path for file operations.
        Raises ValueError on any security violation.
        """
        if not target_rel_path or not isinstance(target_rel_path, str) or not target_rel_path.strip():
            raise ValueError("Path security violation: Target path cannot be empty.")
        if "\0" in target_rel_path:
            raise ValueError("Path security violation: Target path contains null bytes.")

        clean_rel = target_rel_path.replace("\\", "/").strip()
        if clean_rel.startswith("/") or clean_rel.startswith("//") or (len(clean_rel) > 1 and clean_rel[1] == ":"):
            raise ValueError(f"Path security violation: Absolute path not permitted as relative target: '{target_rel_path}'.")

        abs_root = os.path.abspath(os.path.realpath(repo_root))
        norm_root = os.path.normcase(abs_root)
        if not os.path.exists(abs_root):
            raise FileNotFoundError(f"Repository root directory does not exist: '{repo_root}'.")

        candidate = os.path.abspath(os.path.join(abs_root, clean_rel))

        # Check lexical traversal before resolution
        try:
            rel_check = os.path.relpath(candidate, abs_root)
            if rel_check.startswith("..") or os.path.isabs(rel_check):
                raise ValueError(
                    f"Path security violation: Path traversal detected - '{target_rel_path}' resolves outside allowed root '{repo_root}'."
                )
        except ValueError as e:
            raise ValueError(
                f"Path security violation: Path traversal detected - '{target_rel_path}' resolves outside allowed root: {e}"
            )

        # Traverse EVERY directory component from abs_root downwards checking symlinks & junctions
        parts = [p for p in clean_rel.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            raise ValueError(
                f"Path security violation: Parent directory traversal component '..' not permitted in '{target_rel_path}'."
            )

        current_dir = abs_root
        for part in parts[:-1]:
            current_dir = os.path.join(current_dir, part)
            if os.path.lexists(current_dir):
                if cls._is_symlink_or_junction(current_dir):
                    real_dir = os.path.abspath(os.path.realpath(current_dir))
                    if not cls._is_within_root(real_dir, norm_root):
                        raise ValueError(
                            f"Path security violation: Symlink/junction directory component '{part}' resolves outside allowed repository root ({real_dir})."
                        )
                    raise ValueError(
                        f"Path security violation: Directory component '{part}' is a symbolic link or junction."
                    )
                real_dir = os.path.abspath(os.path.realpath(current_dir))
                if not cls._is_within_root(real_dir, norm_root):
                    raise ValueError(
                        f"Path security violation: Directory component '{part}' resolves outside allowed repository root ({real_dir})."
                    )

        # Target file resolution
        if os.path.lexists(candidate):
            if cls._is_symlink_or_junction(candidate):
                real_target = os.path.abspath(os.path.realpath(candidate))
                raise ValueError(
                    f"Path security violation: Symlink escape / junction escape detected - '{target_rel_path}' cannot be a symbolic link or junction ({real_target})."
                )
            real_target = os.path.abspath(os.path.realpath(candidate))
            if not cls._is_within_root(real_target, norm_root):
                raise ValueError(
                    f"Path security violation: Target '{target_rel_path}' resolves outside allowed repository root ({real_target})."
                )
            return real_target
        else:
            if must_exist:
                raise FileNotFoundError(f"Target file '{target_rel_path}' does not exist in repository.")
            parent_dir = os.path.dirname(candidate)
            if os.path.lexists(parent_dir):
                if cls._is_symlink_or_junction(parent_dir):
                    raise ValueError(
                        f"Path security violation: Parent directory is a symbolic link or junction: '{parent_dir}'."
                    )
                real_parent = os.path.abspath(os.path.realpath(parent_dir))
                if not cls._is_within_root(real_parent, norm_root):
                    raise ValueError(
                        f"Path security violation: Parent directory resolves outside allowed repository root ({real_parent})."
                    )
            return candidate

    def validate_safe_path(self, target_rel_path: str, repo_root: str) -> str:
        """
        Validates target relative path against repo_root using centralized resolver.
        Raises ValueError on path traversal security violation or symlink/junction escape.
        """
        return self.resolve_safe_write_path(target_rel_path, repo_root)

    def _validate_all_ancestors_within_root(self, abs_target: str, abs_root: str, norm_root: str) -> str:
        """Validates every existing ancestor directory between abs_root and abs_target."""
        abs_target_clean = os.path.abspath(abs_target)
        if not self._is_within_root(abs_target_clean, norm_root):
            raise ValueError(f"Path security violation: Target path escapes allowed repository root: '{abs_target}'.")

        rel = os.path.relpath(abs_target_clean, abs_root).replace("\\", "/")
        parts = [p for p in rel.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            raise ValueError(f"Path security violation: Path traversal detected in '{abs_target}'.")

        curr = abs_root
        for part in parts[:-1]:
            curr = os.path.join(curr, part)
            if os.path.lexists(curr):
                if self._is_symlink_or_junction(curr):
                    raise ValueError(f"Path security violation: Parent directory is a symbolic link or junction: '{curr}'.")
                real_curr = os.path.abspath(os.path.realpath(curr))
                if not self._is_within_root(real_curr, norm_root):
                    raise ValueError(f"Path security violation: Ancestor directory resolves outside allowed root ({real_curr}).")
        return os.path.dirname(abs_target_clean)

    def safe_write_bytes(
        self,
        abs_target: str,
        raw_bytes: bytes,
        repo_root: str,
        expected_before_sha256: Optional[str] = None
    ) -> str:
        """
        Revalidates filesystem safety at the exact moment of write and writes raw bytes
        atomically via a same-directory temp file + flush + fsync + os.replace().
        Detects filesystem races when expected_before_sha256 is supplied.
        Returns actual binary SHA-256 read back from the resulting file on disk.
        Raises ValueError on any security violation or race condition.
        """
        if not abs_target or not isinstance(abs_target, str) or not abs_target.strip():
            raise ValueError("Path security violation: Target path cannot be empty.")
        if "\0" in abs_target:
            raise ValueError("Path security violation: Target path contains null bytes.")

        abs_root = os.path.abspath(os.path.realpath(repo_root))
        norm_root = os.path.normcase(abs_root)
        if not os.path.exists(abs_root):
            raise FileNotFoundError(f"Repository root directory does not exist: '{repo_root}'.")

        parent_dir = self._validate_all_ancestors_within_root(abs_target, abs_root, norm_root)
        if not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)
            # Re-verify newly created parent directory chain
            self._validate_all_ancestors_within_root(abs_target, abs_root, norm_root)

        # Target file must not be a symlink or junction
        if os.path.lexists(abs_target):
            if self._is_symlink_or_junction(abs_target):
                raise ValueError(f"Path security violation: Target file '{abs_target}' cannot be a symbolic link or junction.")
            real_target = os.path.abspath(os.path.realpath(abs_target))
            if not self._is_within_root(real_target, norm_root):
                raise ValueError(f"Path security violation: Target file resolves outside allowed repository root ({real_target}).")

            # Race detection: verify file has not changed unexpectedly between validation and write
            if expected_before_sha256:
                live_sha = self.compute_file_sha256_binary(abs_target)
                if live_sha != expected_before_sha256:
                    try:
                        with open(abs_target, "r", encoding="utf-8", errors="replace") as f_chk:
                            norm_live = self.compute_content_sha256(f_chk.read())
                    except Exception:
                        norm_live = ""
                    if norm_live != expected_before_sha256:
                        raise ValueError(
                            f"FILESYSTEM_RACE_DETECTED: Target file '{abs_target}' changed unexpectedly before write "
                            f"(expected sha {expected_before_sha256[:8]}, live sha {live_sha[:8]})."
                        )

        # Prepare temporary file in the exact same directory (same filesystem for atomic os.replace)
        tmp_name = f".devpilot_tmp_{uuid.uuid4().hex[:12]}.tmp"
        tmp_path = os.path.join(parent_dir, tmp_name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW

        try:
            fd = os.open(tmp_path, flags, 0o644)
            with os.fdopen(fd, "wb") as f_out:
                f_out.write(raw_bytes)
                f_out.flush()
                os.fsync(f_out.fileno())

            # Final pre-replace re-verification of ancestors and target
            self._validate_all_ancestors_within_root(abs_target, abs_root, norm_root)
            if os.path.lexists(abs_target) and self._is_symlink_or_junction(abs_target):
                raise ValueError(f"Path security violation: Target file '{abs_target}' was replaced by a symbolic link or junction.")

            os.replace(tmp_path, abs_target)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

        # Read back actual disk bytes to verify write integrity
        actual_sha = self.compute_file_sha256_binary(abs_target)
        expected_written_sha = self.compute_bytes_sha256(raw_bytes)
        if actual_sha != expected_written_sha:
            raise ValueError(
                f"FILESYSTEM_RACE_DETECTED: Post-write disk verification failed on '{abs_target}' "
                f"(expected {expected_written_sha[:8]}, read back {actual_sha[:8]})."
            )
        return actual_sha

    def safe_write_file(
        self,
        abs_target: str,
        content: str,
        repo_root: str,
        expected_before_sha256: Optional[str] = None
    ) -> str:
        """
        Atomically writes UTF-8 text content using safe_write_bytes with full ancestor/symlink/junction
        checks, race detection, fsync, and atomic os.replace().
        Returns actual binary SHA-256 read back from disk.
        """
        raw_bytes = (content or "").encode("utf-8")
        return self.safe_write_bytes(
            abs_target=abs_target,
            raw_bytes=raw_bytes,
            repo_root=repo_root,
            expected_before_sha256=expected_before_sha256
        )

    # -------------------------------------------------------------------------
    # Byte-Exact Snapshots & Verified Rollback
    # -------------------------------------------------------------------------

    def create_snapshot(
        self,
        task_id: str,
        target_rel_path: str,
        repo_root: str
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Saves a byte-exact binary pre-modification snapshot of the target file before any write.
        Records original binary SHA-256 for post-rollback verification.
        Returns (success, snapshot_path, original_binary_sha256).
        """
        try:
            abs_target = self.resolve_safe_write_path(target_rel_path, repo_root, must_exist=True)
        except Exception as e:
            return False, str(e), None

        try:
            with open(abs_target, "rb") as f:
                raw_bytes = f.read()
            sha = self.compute_bytes_sha256(raw_bytes)

            norm_rel = self.normalize_rel_path(target_rel_path)
            clean_name = norm_rel.replace("/", "_").replace("\\", "_")
            snap_filename = f"{task_id}_{clean_name}_{int(time.time())}_{uuid.uuid4().hex[:6]}.snap"
            snap_path = os.path.join(self.snapshot_dir, snap_filename)

            with open(snap_path, "wb") as f_snap:
                f_snap.write(raw_bytes)
                f_snap.flush()
                os.fsync(f_snap.fileno())

            # Write SHA-256 sidecar for persistent byte-exact rollback verification
            with open(snap_path + ".sha256", "w", encoding="utf-8") as f_sha:
                f_sha.write(sha)

            self.snapshot_hashes[snap_path] = sha

            # Also create byte-exact in-repo .bak backup safely
            bak_path = abs_target + ".bak"
            self.safe_write_bytes(bak_path, raw_bytes, repo_root)

            return True, snap_path, sha
        except Exception as e:
            return False, str(e), None

    @staticmethod
    def _normalize_file_patches(file_patches: Any) -> Dict[str, str]:
        """Normalizes list-of-dicts or dict into standard Dict[str, str]."""
        if isinstance(file_patches, list):
            norm = {}
            for item in file_patches:
                if isinstance(item, dict):
                    p = item.get("file_path") or item.get("target_file") or item.get("path")
                    c = item.get("modified_content") or item.get("content") or ""
                    if p:
                        norm[p] = c
            return norm
        elif isinstance(file_patches, dict):
            return file_patches
        return {}

    # -------------------------------------------------------------------------
    # Single-File & Atomic Multi-File Patch Application
    # -------------------------------------------------------------------------

    def apply_patch_to_repository(
        self,
        task_id: str,
        target_rel_path: str,
        new_content: str,
        expected_original_sha256: Optional[str],
        repo_root: str,
        is_approved: bool = False,
        approved_fingerprint: Optional[str] = None,
        repo_id: str = "sample_project",
        approved_manifest: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str]:
        """
        Applies verified patch to the repository with strict checks:
        1. Explicit approval verification & canonical fingerprint/manifest binding.
        2. Canonical path & symlink/junction safety check.
        3. Capture original raw bytes & verify expected original SHA-256 (stale check).
        4. AST syntax check.
        5. Fail-closed baseline snapshot capture.
        6. Byte-exact pre-modification snapshot creation.
        7. Atomic write with race detection + read-back binary disk SHA-256 verification.
        8. Fail-closed post-modification snapshot & complete PatchApplicationRecord generation.
        """
        if not is_approved:
            return False, "Approval enforcement violation: Patch has not received explicit human authorization."

        norm_rel = self.normalize_rel_path(target_rel_path)
        if approved_fingerprint:
            expected_fp = self.compute_patch_fingerprint(task_id, repo_id, norm_rel, new_content)
            if approved_fingerprint != expected_fp:
                return (
                    False,
                    f"APPROVAL_FINGERPRINT_MISMATCH: Patch was modified after approval was granted "
                    f"(expected {approved_fingerprint[:8]}, got {expected_fp[:8]}). Prior approval is invalidated."
                )

        # 1. Path safety check using centralized canonical resolver
        try:
            abs_target = self.resolve_safe_write_path(target_rel_path, repo_root, must_exist=True)
        except (ValueError, FileNotFoundError) as ve:
            return False, f"Path security violation: {str(ve)}"

        # 2. Capture original raw bytes and verify expected original hash (stale detection)
        try:
            with open(abs_target, "rb") as f_orig:
                orig_bytes = f_orig.read()
            current_sha = self.compute_bytes_sha256(orig_bytes)
        except Exception as e:
            return False, f"Failed to read original file bytes for '{target_rel_path}': {e}"

        if expected_original_sha256 and current_sha != expected_original_sha256:
            norm_sha = self.compute_content_sha256(orig_bytes.decode("utf-8", errors="replace"))
            if norm_sha != expected_original_sha256:
                return (
                    False,
                    f"STALE_CHANGE_DETECTED: Target file '{target_rel_path}' was modified after planning "
                    f"(expected sha {expected_original_sha256[:8]}, found {current_sha[:8]}). Please re-plan."
                )

        # 3. AST Syntax check
        valid_ast, ast_err = self.validate_ast_syntax(new_content, norm_rel)
        if not valid_ast:
            return False, f"Patch rejected: Syntax error in proposed code: {ast_err}"

        # 4. Fail-closed baseline snapshot capture (never ignore errors or incomplete snapshots)
        if task_id not in self.baseline_snapshots:
            try:
                base_snap = self.take_baseline_snapshot(task_id, repo_root, repo_id=repo_id)
            except Exception as snap_err:
                return False, f"Baseline snapshot capture failed (fail-closed): {snap_err}"
        else:
            base_snap = self.baseline_snapshots[task_id]

        if isinstance(base_snap, dict) and base_snap.get("_is_complete") is False:
            return False, f"Baseline snapshot is incomplete due to unreadable files: {base_snap.get('_unreadable_files', [])}."

        # 5. Create byte-exact snapshot before overwrite
        ok_snap, snap_path, snap_sha = self.create_snapshot(task_id, norm_rel, repo_root)
        if not ok_snap or snap_sha != current_sha:
            return False, f"Failed to create byte-exact pre-modification snapshot: {snap_path}"

        # 6. Build canonical patch manifest
        canon_root = self.canonicalize_repo_root(repo_root)
        manifest = approved_manifest or self.build_patch_manifest(
            task_id=task_id,
            repo_id=repo_id,
            canonical_repo_root=canon_root,
            file_patches={norm_rel: new_content},
            original_hashes={norm_rel: current_sha},
            patch_operation="MODIFY"
        )

        # 7. Apply modification atomically and read back actual resulting disk bytes
        try:
            # Pre-write race check before invoking safe_write_file (3-arg signature preserved for compatibility)
            if self.compute_file_sha256_binary(abs_target) != current_sha:
                raise ValueError(
                    f"FILESYSTEM_RACE_DETECTED: Target file '{norm_rel}' changed unexpectedly before write."
                )
            self.safe_write_file(abs_target, new_content, repo_root)

            # Verify resulting disk bytes match approved manifest proposed hash
            with open(abs_target, "rb") as f_res:
                resulting_bytes = f_res.read()
            actual_after_sha = self.compute_bytes_sha256(resulting_bytes)
            resulting_content_sha = self.compute_content_sha256(resulting_bytes.decode("utf-8", errors="replace"))
            expected_proposed_sha = manifest.get("proposed_hashes", {}).get(norm_rel)
            if expected_proposed_sha and resulting_content_sha != expected_proposed_sha:
                self.rollback_patch(task_id, norm_rel, repo_root, expected_original_sha256=current_sha)
                return False, f"Post-write verification mismatch: disk content does not match approved manifest for '{norm_rel}'."

            applied_fp = approved_fingerprint or self.compute_patch_fingerprint(task_id, repo_id, norm_rel, new_content)

            # 8. Fail-closed post-modification snapshot comparison
            try:
                post_snap = self.capture_repository_snapshot(repo_root, repo_id=repo_id)
                diff = self.compare_repository_snapshots(base_snap, post_snap)
                if not diff.get("is_complete", False):
                    self.rollback_patch(task_id, norm_rel, repo_root, expected_original_sha256=current_sha)
                    return False, f"Post-modification snapshot incomplete (unreadable files: {diff.get('unreadable_files')}). Rolled back."
            except Exception as post_err:
                self.rollback_patch(task_id, norm_rel, repo_root, expected_original_sha256=current_sha)
                return False, f"Post-modification snapshot failed (fail-closed, rolled back): {post_err}"

            now_ts = time.time()
            app_rec = {
                "record_schema_version": self.RECORD_SCHEMA_VERSION,
                "application_id": f"apprec_{task_id}_{int(now_ts)}_{uuid.uuid4().hex[:6]}",
                "task_id": task_id,
                "repo_id": repo_id,
                "canonical_repo_root": canon_root,
                "canonical_file_paths": [norm_rel],
                "approved_target_files": [norm_rel],
                "applied_files": {
                    norm_rel: {
                        "before_sha256": current_sha,
                        "after_sha256": actual_after_sha,
                        "original_sha256": current_sha,
                        "applied_sha256": actual_after_sha,
                        "timestamp": now_ts
                    }
                },
                "manifest_fingerprint": manifest.get("manifest_fingerprint", ""),
                "patch_fingerprint": applied_fp,
                "applied_timestamp": now_ts,
                "status": "APPLIED",
                "baseline_snapshot_hash": self.compute_snapshot_hash(base_snap),
                "discovered_changes": diff
            }
            app_rec["record_hash"] = self.compute_application_record_hash(app_rec)
            self.application_records[task_id] = app_rec

            return True, f"Successfully applied approved patch to '{norm_rel}'. Snapshot stored at '{snap_path}'."
        except Exception as e:
            return False, f"I/O error applying patch: {str(e)}"

    def validate_multi_file_patches(
        self,
        file_patches: Any,
        repo_root: str,
        expected_shas: Optional[Dict[str, str]] = None
    ) -> Tuple[bool, List[str]]:
        """
        Validates all target files in a multi-file patch before any modifications are written.
        Ensures duplicate rejection, path/symlink/junction safety, existence, stale check, and AST validity.
        """
        errors = []
        norm_patches = self._normalize_file_patches(file_patches)
        if not norm_patches:
            return False, ["Multi-file patch set cannot be empty."]

        seen_norm: set = set()
        for raw_rel_path, content in norm_patches.items():
            rel_path = self.normalize_rel_path(raw_rel_path)
            if rel_path in seen_norm:
                errors.append(f"Duplicate normalized target path detected: '{rel_path}'.")
                continue
            seen_norm.add(rel_path)

            try:
                abs_target = self.resolve_safe_write_path(rel_path, repo_root, must_exist=True)
            except Exception as e:
                errors.append(f"Path security violation on '{rel_path}': {e}")
                continue

            if expected_shas:
                exp_sha = expected_shas.get(raw_rel_path) or expected_shas.get(rel_path)
                if exp_sha:
                    curr_sha = self.compute_file_sha256_binary(abs_target)
                    if curr_sha != exp_sha:
                        with open(abs_target, "r", encoding="utf-8", errors="replace") as f:
                            norm_curr_sha = self.compute_content_sha256(f.read())
                        if norm_curr_sha != exp_sha:
                            errors.append(
                                f"STALE_CHANGE_DETECTED on '{rel_path}': expected sha {exp_sha[:8]}, found {curr_sha[:8]}."
                            )

            valid_ast, ast_err = self.validate_ast_syntax(content, rel_path)
            if not valid_ast:
                errors.append(f"Syntax error in '{rel_path}': {ast_err}")

        return (len(errors) == 0, errors)

    def apply_multi_file_patch(
        self,
        task_id: str,
        file_patches: Any,
        expected_shas: Optional[Dict[str, str]],
        repo_root: str,
        is_approved: bool = False,
        approved_fingerprint: Optional[str] = None,
        repo_id: str = "sample_project",
        approved_manifest: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str]:
        """
        Applies a coordinated multi-file patch transactionally:
        - Validates all files prior to touching disk (rejects duplicates, traversal, stale hashes, AST errors).
        - Verifies explicit approval & canonical fingerprint binding.
        - Captures fail-closed baseline snapshot & byte-exact original hashes/backups for all files.
        - Atomically writes each file with race detection & post-write disk byte verification.
        - If ANY operation fails, rolls back ALL modified files and verifies every restoration
          byte-for-byte against original binary SHA-256, returning ATOMIC_ROLLBACK_FAILED if unverified.
        """
        raw_patches = self._normalize_file_patches(file_patches)
        if not is_approved:
            return False, "Approval enforcement violation: Multi-file patch has not received explicit authorization."

        # Detect duplicate normalized paths
        norm_patches: Dict[str, str] = {}
        for k, v in raw_patches.items():
            nk = self.normalize_rel_path(k)
            if nk in norm_patches:
                return False, f"Multi-file validation failed: Duplicate normalized target path '{nk}'."
            norm_patches[nk] = v

        if not norm_patches:
            return False, "Multi-file validation failed: Patch set is empty."

        if approved_fingerprint:
            expected_fp = self.compute_multi_patch_fingerprint(task_id, repo_id, norm_patches)
            if approved_fingerprint != expected_fp:
                return (
                    False,
                    "APPROVAL_FINGERPRINT_MISMATCH: Multi-file patch set was modified after approval was granted. Prior approval is invalidated."
                )

        # 1. Pre-validation of all files
        valid, errors = self.validate_multi_file_patches(norm_patches, repo_root, expected_shas)
        if not valid:
            return False, f"Multi-file validation failed: {'; '.join(errors)}"

        # 2. Fail-closed baseline snapshot capture
        if task_id not in self.baseline_snapshots:
            try:
                base_snap = self.take_baseline_snapshot(task_id, repo_root, repo_id=repo_id)
            except Exception as snap_err:
                return False, f"Baseline snapshot capture failed (fail-closed): {snap_err}"
        else:
            base_snap = self.baseline_snapshots[task_id]

        if isinstance(base_snap, dict) and base_snap.get("_is_complete") is False:
            return False, f"Baseline snapshot incomplete due to unreadable files: {base_snap.get('_unreadable_files', [])}."

        # 3. Byte-exact snapshot & original binary SHA-256 capture for EVERY target file
        snapshots: Dict[str, str] = {}
        original_binary_shas: Dict[str, str] = {}
        for rel_path in sorted(norm_patches.keys()):
            ok_snap, snap_path, orig_sha = self.create_snapshot(task_id, rel_path, repo_root)
            if not ok_snap or not orig_sha:
                return False, f"Failed to create byte-exact pre-modification snapshot for '{rel_path}': {snap_path}"
            snapshots[rel_path] = snap_path
            original_binary_shas[rel_path] = orig_sha

        canon_root = self.canonicalize_repo_root(repo_root)
        manifest = approved_manifest or self.build_patch_manifest(
            task_id=task_id,
            repo_id=repo_id,
            canonical_repo_root=canon_root,
            file_patches=norm_patches,
            original_hashes=original_binary_shas,
            patch_operation="MULTI_MODIFY"
        )

        # 4. Transactional write + disk byte verification + automatic byte-verified rollback
        applied_files: List[str] = []
        actual_after_shas: Dict[str, str] = {}

        try:
            for rel_path in sorted(norm_patches.keys()):
                new_content = norm_patches[rel_path]
                abs_target = self.resolve_safe_write_path(rel_path, repo_root)
                if self.compute_file_sha256_binary(abs_target) != original_binary_shas[rel_path]:
                    raise ValueError(
                        f"FILESYSTEM_RACE_DETECTED: Target file '{rel_path}' changed unexpectedly before write."
                    )
                self.safe_write_file(abs_target, new_content, repo_root)
                applied_files.append(rel_path)

                # Read back actual disk bytes and verify against manifest
                with open(abs_target, "rb") as f_res:
                    res_bytes = f_res.read()
                disk_bin_sha = self.compute_bytes_sha256(res_bytes)
                res_content_sha = self.compute_content_sha256(res_bytes.decode("utf-8", errors="replace"))
                if res_content_sha != manifest["proposed_hashes"][rel_path]:
                    raise ValueError(f"Post-write disk content mismatch against manifest on '{rel_path}'.")
                actual_after_shas[rel_path] = disk_bin_sha

            # Fail-closed post-modification snapshot comparison
            post_snap = self.capture_repository_snapshot(repo_root, repo_id=repo_id)
            diff = self.compare_repository_snapshots(base_snap, post_snap)
            if not diff.get("is_complete", False):
                raise ValueError(f"Post-modification snapshot incomplete: {diff.get('unreadable_files')}")

            applied_fp = approved_fingerprint or self.compute_multi_patch_fingerprint(task_id, repo_id, norm_patches)
            now_ts = time.time()

            app_rec = {
                "record_schema_version": self.RECORD_SCHEMA_VERSION,
                "application_id": f"apprec_{task_id}_{int(now_ts)}_{uuid.uuid4().hex[:6]}",
                "task_id": task_id,
                "repo_id": repo_id,
                "canonical_repo_root": canon_root,
                "canonical_file_paths": sorted(applied_files),
                "approved_target_files": sorted(applied_files),
                "applied_files": {
                    rel_p: {
                        "before_sha256": original_binary_shas[rel_p],
                        "after_sha256": actual_after_shas[rel_p],
                        "original_sha256": original_binary_shas[rel_p],
                        "applied_sha256": actual_after_shas[rel_p],
                        "timestamp": now_ts
                    }
                    for rel_p in sorted(applied_files)
                },
                "manifest_fingerprint": manifest.get("manifest_fingerprint", ""),
                "patch_fingerprint": applied_fp,
                "applied_timestamp": now_ts,
                "status": "APPLIED",
                "baseline_snapshot_hash": self.compute_snapshot_hash(base_snap),
                "discovered_changes": diff
            }
            app_rec["record_hash"] = self.compute_application_record_hash(app_rec)
            self.application_records[task_id] = app_rec

            return True, f"Successfully applied atomic multi-file patch across {len(norm_patches)} files."

        except Exception as write_err:
            # Atomic Rollback: revert all written files & byte-verify EVERY file against original binary SHA-256
            rollback_errors = []
            for rel_p in applied_files:
                orig_bin_sha = original_binary_shas.get(rel_p)
                ok_rb, msg_rb = self.rollback_patch(
                    task_id,
                    rel_p,
                    repo_root,
                    expected_original_sha256=orig_bin_sha
                )
                if not ok_rb:
                    rollback_errors.append(f"Failed to rollback '{rel_p}': {msg_rb}")
                else:
                    try:
                        abs_p = self.resolve_safe_write_path(rel_p, repo_root)
                        rb_sha = self.compute_file_sha256_binary(abs_p)
                        if orig_bin_sha and rb_sha != orig_bin_sha:
                            rollback_errors.append(
                                f"Rollback byte mismatch on '{rel_p}': restored sha {rb_sha[:8]} != original {orig_bin_sha[:8]}."
                            )
                    except Exception as ve:
                        rollback_errors.append(f"Could not verify rollback for '{rel_p}': {ve}")

            rollback_summary = f"Reverted {len(applied_files)} written files."
            if rollback_errors:
                rollback_summary += f" ROLLBACK_FAILED: {'; '.join(rollback_errors)}"
                return (
                    False,
                    f"ATOMIC_ROLLBACK_FAILED: Write failure during multi-file modification ({write_err}). {rollback_summary}"
                )

            return (
                False,
                f"ATOMIC_ROLLBACK_EXECUTED: Write failure during multi-file modification ({write_err}). {rollback_summary}"
            )

    def rollback_patch(
        self,
        task_id: str,
        target_rel_path: str,
        repo_root: str,
        expected_original_sha256: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        Rolls back the target file byte-for-byte to its pre-modification snapshot
        and verifies the resulting disk bytes against the original binary SHA-256.
        """
        try:
            abs_target = self.resolve_safe_write_path(target_rel_path, repo_root)
        except Exception as ve:
            return False, f"Path traversal violation during rollback: {ve}"

        norm_rel = self.normalize_rel_path(target_rel_path)
        clean_name = norm_rel.replace("/", "_").replace("\\", "_")
        matching_snaps = []
        if os.path.exists(self.snapshot_dir):
            for f in os.listdir(self.snapshot_dir):
                if f.startswith(f"{task_id}_{clean_name}") and f.endswith(".snap"):
                    matching_snaps.append(os.path.join(self.snapshot_dir, f))

        chosen_source = None
        expected_sha = expected_original_sha256

        if matching_snaps:
            matching_snaps.sort(key=os.path.getmtime, reverse=True)
            chosen_source = matching_snaps[0]
            if not expected_sha:
                expected_sha = self.snapshot_hashes.get(chosen_source)
                if not expected_sha and os.path.exists(chosen_source + ".sha256"):
                    try:
                        with open(chosen_source + ".sha256", "r", encoding="utf-8") as fs:
                            expected_sha = fs.read().strip()
                    except Exception:
                        pass
        else:
            local_bak = abs_target + ".bak"
            if os.path.exists(local_bak) and not self._is_symlink_or_junction(local_bak):
                chosen_source = local_bak

        if not chosen_source:
            return False, f"ATOMIC_ROLLBACK_FAILED: No snapshot found for task '{task_id}' on file '{target_rel_path}'."

        try:
            with open(chosen_source, "rb") as f_snap:
                restored_bytes = f_snap.read()

            if expected_sha and self.compute_bytes_sha256(restored_bytes) != expected_sha:
                return (
                    False,
                    f"ATOMIC_ROLLBACK_FAILED: Snapshot for '{target_rel_path}' failed byte integrity check "
                    f"(expected {expected_sha[:8]}, snapshot has {self.compute_bytes_sha256(restored_bytes)[:8]})."
                )

            actual_restored_sha = self.safe_write_bytes(abs_target, restored_bytes, repo_root)

            if expected_sha and actual_restored_sha != expected_sha:
                return (
                    False,
                    f"ATOMIC_ROLLBACK_FAILED: Restored file '{target_rel_path}' byte hash mismatch "
                    f"(expected {expected_sha[:8]}, disk has {actual_restored_sha[:8]})."
                )

            if task_id in self.application_records:
                self.application_records[task_id]["status"] = "ROLLED_BACK"

            return True, f"Successfully rolled back '{target_rel_path}' byte-for-byte to pre-modification snapshot."
        except Exception as e:
            return False, f"ATOMIC_ROLLBACK_FAILED: Rollback error: {str(e)}"

    def rollback_multi_file_patch(
        self,
        task_id: str,
        file_paths: List[str],
        repo_root: str,
        expected_original_shas: Optional[Dict[str, str]] = None
    ) -> Tuple[bool, str]:
        """
        Rolls back all files in a multi-file modification from their pre-modification snapshots
        with byte-level verification.
        """
        errors = []
        successes = []
        for rel_path in file_paths:
            exp_sha = expected_original_shas.get(rel_path) if expected_original_shas else None
            ok, msg = self.rollback_patch(task_id, rel_path, repo_root, expected_original_sha256=exp_sha)
            if ok:
                successes.append(rel_path)
            else:
                errors.append(f"'{rel_path}': {msg}")

        if task_id in self.application_records:
            self.application_records[task_id]["status"] = "ROLLED_BACK"

        if errors:
            return False, f"ATOMIC_ROLLBACK_FAILED: Partial multi-file rollback: Reverted {len(successes)} files. Errors: {'; '.join(errors)}"
        return True, f"Successfully rolled back all {len(file_paths)} files byte-for-byte to pre-modification snapshots."

    # -------------------------------------------------------------------------
    # Independent Filesystem & Patch Application Record Verification
    # -------------------------------------------------------------------------

    def verify_filesystem_patch_state(
        self,
        task_id: str,
        repo_root: str,
        target_files: List[str],
        expected_contents: Optional[Dict[str, str]] = None,
        approved_fingerprint: Optional[str] = None,
        repo_id: str = "sample_project",
        baseline_snapshot: Optional[Dict[str, str]] = None
    ) -> Tuple[bool, str, List[str]]:
        """
        Independently inspects the actual repository filesystem to verify:
        1. All target files exist within repo_root (no traversal, no symlink/junction escape).
        2. All target files were actually modified and contain valid syntax.
        3. Content on disk matches approved patch content / fingerprint.
        4. No unexpected modifications occurred.
        """
        if not target_files:
            return False, "No target files specified for filesystem verification.", []

        abs_root = os.path.abspath(os.path.realpath(repo_root))
        if not os.path.exists(abs_root):
            return False, f"Repository root directory does not exist: '{repo_root}'.", []

        norm_targets = [self.normalize_rel_path(t) for t in target_files]
        if len(norm_targets) != len(set(norm_targets)):
            return False, "Duplicate target files detected in verification scope.", []

        if baseline_snapshot is not None:
            try:
                curr_snap = self.capture_repository_snapshot(abs_root, repo_id=repo_id)
            except ValueError as ve:
                return False, f"Path security violation: {str(ve)}", []

            diff = self.compare_repository_snapshots(baseline_snapshot, curr_snap)
            if not diff.get("is_complete", True):
                unreadable = diff.get("unreadable_files", [])
                return False, f"Incomplete filesystem snapshot detected due to unreadable file(s): {unreadable}. Cannot verify repository changes.", []

            actual_changed = set(diff["all_changed"])
            expected_set = set(norm_targets)

            missing = expected_set - actual_changed
            if missing:
                return False, f"Missing expected target file modification(s): {sorted(list(missing))}.", []

            extra = actual_changed - expected_set
            if extra:
                return False, f"Unauthorized extra modifications detected outside approved scope: {sorted(list(extra))}.", []

        modified_files = []
        file_disk_contents = {}

        for rel_path in norm_targets:
            try:
                abs_target = self.validate_safe_path(rel_path, abs_root)
            except ValueError as ve:
                return False, f"Path security violation: {str(ve)}", []

            if not os.path.exists(abs_target):
                return False, f"Target file '{rel_path}' does not exist on repository filesystem.", []

            try:
                with open(abs_target, "r", encoding="utf-8", errors="ignore") as f:
                    disk_content = f.read()
            except Exception as e:
                return False, f"Failed to read target file '{rel_path}' from filesystem: {str(e)}", []

            file_disk_contents[rel_path] = disk_content
            modified_files.append(rel_path)

            if rel_path.endswith(".py"):
                try:
                    ast.parse(disk_content)
                except SyntaxError as se:
                    return False, f"Syntax validation failed on '{rel_path}': {str(se)}", []
                except Exception as e:
                    return False, f"AST parse error on '{rel_path}': {str(e)}", []

            if expected_contents and rel_path in expected_contents:
                exp_c = expected_contents[rel_path]
                if self.compute_content_sha256(disk_content) != self.compute_content_sha256(exp_c):
                    return False, f"Actual file content on disk for '{rel_path}' does not match approved patch content. Detected post-approval modification or unapplied patch.", []

        if approved_fingerprint:
            if len(norm_targets) == 1:
                fpath = norm_targets[0]
                computed_fp = self.compute_patch_fingerprint(task_id, repo_id, fpath, file_disk_contents[fpath])
                if computed_fp != approved_fingerprint:
                    return False, f"Approval fingerprint mismatch: Live disk content produces {computed_fp[:8]}, but approved fingerprint was {approved_fingerprint[:8]}.", []
            else:
                computed_multi_fp = self.compute_multi_patch_fingerprint(task_id, repo_id, file_disk_contents)
                if computed_multi_fp != approved_fingerprint:
                    return False, f"Approval fingerprint mismatch: Live multi-file disk content produces {computed_multi_fp[:8]}, but approved fingerprint was {approved_fingerprint[:8]}.", []

        return True, "All target files independently verified on repository filesystem with matching content and valid syntax.", modified_files

    def validate_patch_application_record(
        self,
        app_rec: Any,
        expected_task_id: str,
        expected_repo_id: str,
        expected_patch_fingerprint: str,
        repo_root: str,
        approved_target_files: Optional[List[str]] = None,
        baseline_snapshot: Optional[Dict[str, Any]] = None,
        check_disk: bool = True
    ) -> Tuple[bool, Optional[str]]:
        """
        Strictly validates PatchApplicationRecord across all security invariants:
        1. Application ID is present and valid non-empty string.
        2. Task ID matches expected_task_id.
        3. Repository ID matches expected_repo_id.
        4. Canonical repository root (when recorded) matches canonical repo_root.
        5. Patch fingerprint matches expected_patch_fingerprint.
        6. Baseline snapshot hash is present (64-char hex) and matches baseline_snapshot when supplied.
        7. Applied timestamp (when present) is a valid positive numeric value (not bool).
        8. Record status is exactly APPLIED.
        9. Applied files dictionary is non-empty with no duplicate normalized paths.
        10. Every applied file has a canonical safe relative path, 64-char before_sha256, and 64-char after_sha256.
        11. When check_disk=True, every after_sha256 matches actual current disk bytes.
        12. Applied file set exactly matches approved_target_files (when supplied).
        13. Discovered changes contain no incomplete snapshot and no unexpected modifications.
        14. Record integrity digest (`record_hash`) matches recalculated full canonical digest
            (note: plain local SHA-256 detects corruption/partial tampering, not a privileged host attacker
            who rewrites both record and digest).
        Returns (is_valid, error_reason).
        """
        if not isinstance(app_rec, dict):
            return False, "Patch application record is not a dictionary."

        # 1. Application ID
        app_id = app_rec.get("application_id")
        if not app_id or not isinstance(app_id, str) or not app_id.strip():
            return False, "Missing or invalid application_id in patch application record."

        # 2. Task ID
        tid = app_rec.get("task_id")
        if not tid or tid != expected_task_id:
            return False, f"Application record task_id mismatch: expected '{expected_task_id}', found '{tid}'."

        # 3. Repository ID
        rid = app_rec.get("repo_id")
        if not rid or rid != expected_repo_id:
            return False, f"Application record repo_id mismatch: expected '{expected_repo_id}', found '{rid}'."

        # 4. Canonical repository root binding (prevents repository substitution)
        rec_canon_root = app_rec.get("canonical_repo_root")
        if rec_canon_root:
            expected_canon_root = self.canonicalize_repo_root(repo_root)
            if os.path.normcase(rec_canon_root) != expected_canon_root:
                return False, f"Application record repository root mismatch: expected '{expected_canon_root}', found '{rec_canon_root}'."

        # 5. Patch Fingerprint
        pfp = app_rec.get("patch_fingerprint")
        if not pfp or pfp != expected_patch_fingerprint:
            return False, f"Application record patch fingerprint mismatch: expected '{expected_patch_fingerprint}', found '{pfp}'."

        # 6. Baseline Snapshot Hash & Consistency
        base_hash = app_rec.get("baseline_snapshot_hash")
        if not base_hash or not isinstance(base_hash, str) or len(base_hash) != 64:
            return False, "Missing or invalid baseline_snapshot_hash in patch application record."

        if baseline_snapshot is not None:
            if isinstance(baseline_snapshot, dict) and baseline_snapshot.get("_is_complete") is False:
                return False, "Baseline snapshot is incomplete; cannot verify patch application record."
            # Support both compact canonical JSON and default json.dumps(sort_keys=True) formatting
            h_compact = self.compute_snapshot_hash(baseline_snapshot)
            h_default = hashlib.sha256(json.dumps(baseline_snapshot, sort_keys=True).encode("utf-8")).hexdigest()
            if base_hash not in (h_compact, h_default):
                return False, "Application record baseline_snapshot_hash does not match provided baseline snapshot."

        # 7. Applied Timestamp
        if "applied_timestamp" in app_rec and app_rec["applied_timestamp"] is not None:
            ats = app_rec["applied_timestamp"]
            if type(ats) not in (int, float) or isinstance(ats, bool) or ats <= 0:
                return False, "Invalid applied_timestamp in patch application record."

        # 8. Status check
        if app_rec.get("status") != "APPLIED":
            return False, f"Application record status is '{app_rec.get('status')}', not APPLIED."

        # 9-11. Applied Files Validation
        applied_files = app_rec.get("applied_files")
        if not applied_files or not isinstance(applied_files, dict):
            return False, "Missing or empty applied_files in patch application record."

        normalized_applied_keys: set = set()
        for raw_rel_path, finfo in applied_files.items():
            if not isinstance(finfo, dict):
                return False, f"Applied file entry for '{raw_rel_path}' is not a dictionary."

            norm_p = self.normalize_rel_path(raw_rel_path)
            if norm_p in normalized_applied_keys:
                return False, f"Duplicate target path detected in applied_files: '{norm_p}'."
            normalized_applied_keys.add(norm_p)

            # Canonical relative path check
            try:
                abs_f = self.resolve_safe_write_path(norm_p, repo_root, must_exist=check_disk)
            except Exception as e:
                return False, f"Applied file '{norm_p}' path validation failed: {str(e)}"

            # Before hash
            before_sha = finfo.get("before_sha256") or finfo.get("original_sha256")
            if not before_sha or not isinstance(before_sha, str) or len(before_sha) != 64:
                return False, f"Applied file '{norm_p}' missing mandatory before_sha256."

            # After hash
            after_sha = finfo.get("after_sha256") or finfo.get("applied_sha256")
            if not after_sha or not isinstance(after_sha, str) or len(after_sha) != 64:
                return False, f"Applied file '{norm_p}' missing mandatory after_sha256."

            # Live disk binary content check
            if check_disk:
                disk_sha = self.compute_file_sha256_binary(abs_f)
                if disk_sha != after_sha:
                    with open(abs_f, "r", encoding="utf-8", errors="replace") as f_d:
                        content_sha = self.compute_content_sha256(f_d.read())
                    if content_sha != after_sha:
                        return False, f"Disk content for '{norm_p}' (sha {disk_sha[:8]}) does not match recorded after_sha256 ({after_sha[:8]})."

        # 12. Actual changed-file set matches approved target files
        if approved_target_files is not None:
            approved_set = {self.normalize_rel_path(p) for p in approved_target_files}
            if approved_set != normalized_applied_keys:
                return False, f"Applied file set {sorted(list(normalized_applied_keys))} does not match approved target files {sorted(list(approved_set))}."

        # 13. Discovered changes check
        disc_changes = app_rec.get("discovered_changes")
        if isinstance(disc_changes, dict):
            if disc_changes.get("is_complete") is False:
                return False, f"Discovered changes snapshot is incomplete: {disc_changes.get('unreadable_files', [])}."
            all_changed = {self.normalize_rel_path(p) for p in disc_changes.get("all_changed", [])}
            extra = all_changed - normalized_applied_keys
            if extra:
                return False, f"Unexpected modifications detected outside applied scope: {sorted(list(extra))}."

        # 14. Record Integrity Digest Verification
        rec_hash = app_rec.get("record_hash")
        if not rec_hash or not isinstance(rec_hash, str) or len(rec_hash) != 64:
            return False, "Missing or invalid record_hash in patch application record."

        expected_v2_hash = self.compute_application_record_hash(app_rec)
        if app_rec.get("record_schema_version") == self.RECORD_SCHEMA_VERSION:
            if rec_hash != expected_v2_hash:
                return False, f"Tampered patch application record_hash detected (expected '{expected_v2_hash}', found '{rec_hash}')."
        else:
            raw_sig_v1 = f"{app_id}:{tid}:{rid}:{pfp}:{app_rec.get('status')}"
            expected_v1_hash = hashlib.sha256(raw_sig_v1.encode("utf-8")).hexdigest()
            if rec_hash not in (expected_v2_hash, expected_v1_hash):
                return False, f"Tampered patch application record_hash detected (expected '{expected_v2_hash}', found '{rec_hash}')."

        return True, None


# Export module-level alias for convenience
resolve_safe_write_path = PatchEngine.resolve_safe_write_path
