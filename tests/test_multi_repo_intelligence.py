import os
import pytest
from services.code_intelligence_service import CodeIntelligenceService
from services.code_service import CodeService
from rag.retriever import CodeRetriever
from rag.embeddings import EmbeddingService
from rag.vector_store import VectorStore
from evaluation.retrieval_benchmark import ControlledRetrievalBenchmark

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SAMPLE_PROJECT_DIR = os.path.join(REPO_ROOT, "test_projects", "sample_project")
SECONDARY_PROJECT_DIR = os.path.join(REPO_ROOT, "test_projects", "secondary_project")


def test_multi_repo_indexing_and_isolation():
    """Verify that multiple repositories can be indexed without overwriting each other."""
    intel = CodeIntelligenceService(default_repo_id="sample_project")
    
    # 1. Index sample project
    res_sample = intel.index_repository(SAMPLE_PROJECT_DIR, repo_id="sample_project")
    assert res_sample["success"] is True
    assert "sample_project" in intel.repositories
    sample_files = intel.known_files["sample_project"]
    assert "models/user.py" in sample_files
    assert "app.py" in sample_files

    # 2. Index secondary project without clearing
    res_sec = intel.index_repository(SECONDARY_PROJECT_DIR, repo_id="secondary_project", clear_existing=False)
    assert res_sec["success"] is True
    assert "secondary_project" in intel.repositories
    sec_files = intel.known_files["secondary_project"]
    assert "models/user.py" in sec_files
    assert "app.py" in sec_files

    # 3. Verify total symbols are distinct across both repos
    assert len(intel.repositories) == 2
    assert len(intel.known_files["sample_project"]) > 0
    assert len(intel.known_files["secondary_project"]) > 0


def test_duplicate_file_paths_have_distinct_symbol_ids():
    """Verify that identical relative file paths in different repos produce collision-proof symbol IDs."""
    intel = CodeIntelligenceService(default_repo_id="sample_project")
    intel.index_repository(SAMPLE_PROJECT_DIR, repo_id="sample_project")
    intel.index_repository(SECONDARY_PROJECT_DIR, repo_id="secondary_project", clear_existing=False)

    # In sample_project: models/user.py defines User
    sample_user_sym = intel.get_symbol("sample_project::models/user.py::User")
    assert sample_user_sym is not None
    assert sample_user_sym["name"] == "User"
    assert sample_user_sym["repo_id"] == "sample_project"
    assert sample_user_sym["file"] == "models/user.py"

    # In secondary_project: models/user.py defines CustomerProfile
    sec_user_sym = intel.get_symbol("secondary_project::models/user.py::CustomerProfile")
    assert sec_user_sym is not None
    assert sec_user_sym["name"] == "CustomerProfile"
    assert sec_user_sym["repo_id"] == "secondary_project"
    assert sec_user_sym["file"] == "models/user.py"

    # Verify no collision: sample_project does not contain CustomerProfile
    sample_syms = intel.get_file_symbols("models/user.py", repo_id="sample_project")
    sample_names = [s["name"] for s in sample_syms]
    assert "User" in sample_names
    assert "CustomerProfile" not in sample_names

    # secondary_project does not contain User
    sec_syms = intel.get_file_symbols("models/user.py", repo_id="secondary_project")
    sec_names = [s["name"] for s in sec_syms]
    assert "CustomerProfile" in sec_names
    assert "User" not in sec_names


def test_repository_filtered_symbol_search():
    """Verify that symbol searching strictly respects the repo_id filter."""
    intel = CodeIntelligenceService(default_repo_id="sample_project")
    intel.index_repository(SAMPLE_PROJECT_DIR, repo_id="sample_project")
    intel.index_repository(SECONDARY_PROJECT_DIR, repo_id="secondary_project", clear_existing=False)

    # Search for "app" in secondary_project
    sec_app = intel.search_symbols("app", repo_id="secondary_project")
    assert any("create_secondary_app" in s["name"] for s in sec_app)
    assert not any(s["repo_id"] == "sample_project" for s in sec_app)

    # Search for "initialize" in sample_project
    sample_app = intel.search_symbols("initialize", repo_id="sample_project")
    assert any("initialize_database" in s["name"] for s in sample_app)
    assert not any(s["repo_id"] == "secondary_project" for s in sample_app)


def test_repository_scoped_change_impact_isolation():
    """Verify change impact is scoped strictly to the target repository and includes causal reasons."""
    intel = CodeIntelligenceService(default_repo_id="sample_project")
    intel.index_repository(SAMPLE_PROJECT_DIR, repo_id="sample_project")
    intel.index_repository(SECONDARY_PROJECT_DIR, repo_id="secondary_project", clear_existing=False)

    # Impact in secondary_project: modifying models/user.py affects services/notification_service.py
    sec_impact = intel.analyze_change_impact("models/user.py", repo_id="secondary_project")
    assert sec_impact["repository"] == "secondary_project"
    assert "services/notification_service.py" in sec_impact["directly_affected_files"]
    # Check that sample_project files are NOT in sec_impact
    assert "services/auth_service.py" not in sec_impact["directly_affected_files"]
    assert "services/user_service.py" not in sec_impact["directly_affected_files"]

    # Verify causal reason is present
    assert len(sec_impact["direct_evidence"]) > 0
    ev = sec_impact["direct_evidence"][0]
    assert ev["repository"] == "secondary_project"
    assert "Direct dependent:" in ev["reason"]
    assert "services/notification_service.py" in ev["reason"]

    # Impact in sample_project: modifying models/user.py affects services/auth_service.py and services/user_service.py
    sample_impact = intel.analyze_change_impact("models/user.py", repo_id="sample_project")
    assert sample_impact["repository"] == "sample_project"
    assert "services/auth_service.py" in sample_impact["directly_affected_files"]
    assert "services/user_service.py" in sample_impact["directly_affected_files"]
    # Check that secondary_project files are NOT in sample_impact
    assert "services/notification_service.py" not in sample_impact["directly_affected_files"]


def test_nonexistent_repository_handling():
    """Verify that querying an unindexed or nonexistent repo_id returns graceful empty results without crashing."""
    intel = CodeIntelligenceService()
    res = intel.index_repository("/nonexistent/directory/path/xyz", repo_id="ghost_repo")
    assert res["success"] is False
    assert "does not exist" in res["error"]

    syms = intel.get_symbols(repo_id="ghost_repo")
    assert syms == []

    impact = intel.analyze_change_impact("models/user.py", repo_id="ghost_repo")
    assert impact["total_affected_count"] == 0
    assert impact["directly_affected_files"] == []


def test_code_service_multi_repo_chunk_tagging():
    """Verify that CodeService tags chunks with collision-proof IDs and repo_id metadata."""
    code_svc = CodeService()
    code_svc.ingest_directory(SAMPLE_PROJECT_DIR, project_name="sample_project", repo_id="sample_project")
    code_svc.ingest_directory(SECONDARY_PROJECT_DIR, project_name="secondary_project", repo_id="secondary_project", clear_existing=False)

    metas = code_svc.vector_store.metadatas
    ids = code_svc.vector_store.ids
    assert len(metas) > 0

    sample_metas = [m for m in metas if m.get("repo_id") == "sample_project"]
    secondary_metas = [m for m in metas if m.get("repo_id") == "secondary_project"]

    assert len(sample_metas) > 0
    assert len(secondary_metas) > 0
    assert len(sample_metas) + len(secondary_metas) == len(metas)

    # Chunk IDs are collision-proof: contain repo_id prefix
    sample_ids = [doc_id for doc_id, m in zip(ids, metas) if m.get("repo_id") == "sample_project"]
    secondary_ids = [doc_id for doc_id, m in zip(ids, metas) if m.get("repo_id") == "secondary_project"]
    assert all(i.startswith("sample_project::") for i in sample_ids)
    assert all(i.startswith("secondary_project::") for i in secondary_ids)


def test_retriever_repository_scoping():
    """Verify that retriever scopes candidates to the requested repository."""
    code_svc = CodeService()
    code_svc.ingest_directory(SAMPLE_PROJECT_DIR, project_name="sample_project", repo_id="sample_project")
    code_svc.ingest_directory(SECONDARY_PROJECT_DIR, project_name="secondary_project", repo_id="secondary_project", clear_existing=False)

    retriever = CodeRetriever(code_svc.embedding_service, code_svc.vector_store)

    # Retrieve scoped to secondary_project
    res_sec = retriever.retrieve("CustomerProfile notification", top_k=5, repo_id="secondary_project")
    assert all(c.get("repo_id") == "secondary_project" for c in res_sec["chunks"])

    # Retrieve scoped to sample_project
    res_sample = retriever.retrieve("User authentication token", top_k=5, repo_id="sample_project")
    assert all(c.get("repo_id") == "sample_project" for c in res_sample["chunks"])


def test_identical_relative_path_retrieval_content_isolation():
    """
    CRITICAL MULTI-REPO AUDIT:
    When querying for the identical relative path ('models/user.py'),
    retrieval scoped to 'sample_project' must ONLY return 'User' content,
    and retrieval scoped to 'secondary_project' must ONLY return 'CustomerProfile' content.
    No cross-repository leakage is permitted.
    """
    code_svc = CodeService()
    code_svc.ingest_directory(SAMPLE_PROJECT_DIR, project_name="sample_project", repo_id="sample_project")
    code_svc.ingest_directory(SECONDARY_PROJECT_DIR, project_name="secondary_project", repo_id="secondary_project", clear_existing=False)

    retriever = CodeRetriever(code_svc.embedding_service, code_svc.vector_store)

    # 1. Query models/user.py scoped to sample_project
    res_sample = retriever.retrieve("models/user.py user model", top_k=5, repo_id="sample_project")
    assert len(res_sample["chunks"]) > 0
    assert all(c["repo_id"] == "sample_project" for c in res_sample["chunks"])
    all_sample_text = " ".join(c["content"] for c in res_sample["chunks"])
    all_sample_symbols = " ".join(c.get("symbol", "") for c in res_sample["chunks"])
    assert "User" in all_sample_symbols or "user_id" in all_sample_text
    assert "CustomerProfile" not in all_sample_text
    assert "CustomerProfile" not in all_sample_symbols

    # 2. Query models/user.py scoped to secondary_project
    res_sec = retriever.retrieve("models/user.py customer profile", top_k=5, repo_id="secondary_project")
    assert len(res_sec["chunks"]) > 0
    assert all(c["repo_id"] == "secondary_project" for c in res_sec["chunks"])
    all_sec_text = " ".join(c["content"] for c in res_sec["chunks"])
    all_sec_symbols = " ".join(c.get("symbol", "") for c in res_sec["chunks"])
    assert "CustomerProfile" in all_sec_text or "CustomerProfile" in all_sec_symbols
    assert "user_id" not in all_sec_text

    # 3. Query with invalid / unknown repo_id
    res_unknown = retriever.retrieve("user model", top_k=5, repo_id="invalid_repo_id_123")
    assert res_unknown["chunks"] == []
    assert res_unknown["retrieved_files"] == []

