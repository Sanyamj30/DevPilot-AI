import os
import pytest
from services.code_intelligence_service import CodeIntelligenceService

SAMPLE_PROJECT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project")
)

@pytest.fixture
def code_intel():
    service = CodeIntelligenceService(root_dir=SAMPLE_PROJECT_DIR)
    service.index_repository()
    return service

def test_code_intelligence_indexing(code_intel):
    assert len(code_intel.known_files) > 0
    assert "models/user.py" in code_intel.known_files
    assert "services/auth_service.py" in code_intel.known_files
    assert len(code_intel.symbols) > 0
    assert len(code_intel.dependencies) > 0

def test_symbol_definitions_and_stable_ids(code_intel):
    user_class_id = "models/user.py::User"
    sym = code_intel.get_symbol(user_class_id)
    assert sym is not None
    assert sym["name"] == "User"
    assert sym["kind"] == "class"
    assert sym["start_line"] > 0
    assert sym["end_line"] >= sym["start_line"]
    assert "models/user.py" in sym["symbol_id"]

    # Check method symbol
    auth_method_id = "services/auth_service.py::AuthService.authenticate_user"
    method_sym = code_intel.get_symbol(auth_method_id)
    assert method_sym is not None
    assert method_sym["kind"] == "method"
    assert method_sym["parent_class"] == "AuthService"
    assert "username" in method_sym["args"]

def test_symbol_search(code_intel):
    matches = code_intel.search_symbols("authenticate_user")
    assert len(matches) >= 1
    assert any("authenticate_user" in m["name"] for m in matches)

def test_confirmed_import_dependencies(code_intel):
    graph = code_intel.get_module_dependency_graph()
    assert graph["summary"]["confirmed_count"] > 0
    confirmed = graph["confirmed_internal_imports"]
    
    # Verify auth_service imports user model
    auth_imports = [
        d for d in confirmed 
        if d["source_file"] == "services/auth_service.py" and d["target_file"] == "models/user.py"
    ]
    assert len(auth_imports) >= 1
    assert auth_imports[0]["confidence"] == 1.0
    assert auth_imports[0]["relationship_type"] == "CONFIRMED_IMPORT"

def test_dynamic_dispatch_categorization():
    ci = CodeIntelligenceService()
    # Snippet with dynamic import
    code_with_dynamic = """
import importlib
mod = importlib.import_module("services.auth_service")
x = __import__("sys")
"""
    ci._parse_file("dynamic_demo.py", code_with_dynamic)
    dynamic_deps = [d for d in ci.dependencies if d.relationship_type == "UNSUPPORTED_DYNAMIC_DISPATCH"]
    assert len(dynamic_deps) >= 2
    assert any("importlib" in d.raw_statement for d in dynamic_deps)
    assert any("__import__" in d.raw_statement for d in dynamic_deps)

def test_change_impact_user_model(code_intel):
    impact = code_intel.analyze_change_impact("models/user.py")
    assert impact["target_file"] == "models/user.py"
    assert impact["exists_in_repository"] is True
    
    # Directly affected files should include services that directly import User
    direct = impact["directly_affected_files"]
    assert "services/auth_service.py" in direct
    assert "services/user_service.py" in direct
    
    # routes/auth.py is transitively affected via auth_service and user_service
    all_affected = impact["all_affected_files"]
    assert "routes/auth.py" in all_affected
    assert impact["total_affected_count"] >= 3
    assert impact["is_critical_core_file"] is True
    assert "relationship_scope_notice" in impact

def test_change_impact_transitive(code_intel):
    # Changing auth_service should impact routes/auth.py and tests/test_auth.py
    impact = code_intel.analyze_change_impact("services/auth_service.py")
    all_affected = impact["all_affected_files"]
    assert "routes/auth.py" in all_affected
    assert any("test_auth.py" in f for f in all_affected)

def test_architectural_disclaimer_presence(code_intel):
    impact = code_intel.analyze_change_impact("models/user.py")
    assert "call graph" in impact["relationship_scope_notice"].lower()
    
    graph = code_intel.get_module_dependency_graph()
    assert "call graph" in graph["call_graph_distinction"].lower()

def test_evidence_linking():
    chunks = [
        {"file": "services/auth_service.py", "symbol": "AuthService.authenticate_user", "content": "def authenticate_user(...):"},
        {"file": "models/user.py", "symbol": "User", "content": "class User:"}
    ]
    # Grounded response
    grounded_ans = "The AuthService class in services/auth_service.py handles authentication by checking user credentials in models/user.py."
    res = CodeIntelligenceService.link_evidence_to_answer(chunks, grounded_ans)
    assert res["groundedness_score"] > 0.8
    assert "services/auth_service.py" in res["cited_files"]
    assert len(res["unsupported_file_claims"]) == 0

    # Response citing nonexistent file
    ungrounded_ans = "This feature is implemented in nonexistent/secret_service.py using PaymentProcessor."
    res2 = CodeIntelligenceService.link_evidence_to_answer(chunks, ungrounded_ans)
    assert "nonexistent/secret_service.py" in res2["unsupported_file_claims"]
    assert res2["groundedness_score"] < 0.8
