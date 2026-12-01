import pytest
from unittest.mock import patch, MagicMock
import requests
from services.sourcegraph_service import SourcegraphService

def test_sourcegraph_service_defaults():
    sg = SourcegraphService()
    assert sg.endpoint == "https://sourcegraph.com/.api/graphql"
    assert sg.timeout == 5.0
    assert sg.is_configured is False
    assert sg.get_masked_token() is None

def test_sourcegraph_service_custom_config():
    sg = SourcegraphService(
        endpoint="https://sourcegraph.example.com",
        token="sgp_v2_1234567890abcdef",
        repo="github.com/org/repo",
        timeout=10.0
    )
    assert sg.endpoint == "https://sourcegraph.example.com/.api/graphql"
    assert sg.timeout == 10.0
    assert sg.is_configured is True
    assert sg.get_masked_token() == "sgp_****cdef"

def test_sourcegraph_to_dict_omits_raw_token():
    raw_secret = "sgp_topsecret_token_12345"
    sg = SourcegraphService(token=raw_secret)
    d = sg.to_dict()
    assert raw_secret not in str(d)
    assert d["has_token"] is True
    assert d["token_masked"] == "sgp_****2345"

def test_check_connectivity_timeout():
    sg = SourcegraphService(endpoint="https://sourcegraph.com/.api/graphql", timeout=1.0)
    with patch("requests.post", side_effect=requests.exceptions.Timeout("Timeout")):
        status = sg.check_connectivity()
        assert status["connected"] is False
        assert status["status"] == "TIMEOUT"
        assert "timed out" in status["message"]

def test_check_connectivity_auth_failure():
    sg = SourcegraphService(token="invalid_token")
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    with patch("requests.post", return_value=mock_resp):
        status = sg.check_connectivity()
        assert status["connected"] is False
        assert status["status"] == "AUTHENTICATION_FAILED"
        assert status["authenticated"] is False

def test_check_connectivity_authenticated_user():
    sg = SourcegraphService(token="valid_token", repo="github.com/my/repo")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": {
            "currentUser": {"username": "alice", "email": "alice@example.com"},
            "repository": {"id": "repo123", "name": "github.com/my/repo", "isFork": False}
        }
    }
    with patch("requests.post", return_value=mock_resp):
        status = sg.check_connectivity()
        assert status["connected"] is True
        assert status["authenticated"] is True
        assert status["user"] == "alice"
        assert status["repo_accessible"] is True
        assert status["status"] == "READY"

def test_check_connectivity_repo_not_indexed():
    sg = SourcegraphService(token="valid_token", repo="github.com/nonexistent/repo")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": {
            "currentUser": {"username": "alice"},
            "repository": None
        }
    }
    with patch("requests.post", return_value=mock_resp):
        status = sg.check_connectivity()
        assert status["connected"] is True
        assert status["authenticated"] is True
        assert status["repo_accessible"] is False
        assert status["status"] == "REPO_NOT_INDEXED"

def test_search_code_success_normalized():
    sg = SourcegraphService(repo="github.com/test/repo")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": {
            "search": {
                "results": {
                    "matchCount": 2,
                    "results": [
                        {
                            "__typename": "FileMatch",
                            "repository": {"name": "github.com/test/repo"},
                            "file": {
                                "path": "services/auth_service.py",
                                "canonicalURL": "https://sourcegraph.com/test/repo/-/blob/services/auth_service.py"
                            },
                            "lineMatches": [
                                {
                                    "lineNumber": 15,
                                    "offsetAndLengths": [[4, 10]],
                                    "preview": "    def authenticate_user(self, username, password):"
                                }
                            ]
                        }
                    ]
                }
            }
        }
    }
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("authenticate_user")
        assert res["success"] is True
        assert res["total_matches"] == 2
        assert len(res["results"]) == 1
        match = res["results"][0]
        assert match["file"] == "services/auth_service.py"
        assert match["start_line"] == 15
        assert match["lines"] == "L15"
        assert "authenticate_user" in match["preview"]
        assert match["source_type"] == "sourcegraph"
        assert "canonicalURL" not in match
        assert match["source_url"] == "https://sourcegraph.com/test/repo/-/blob/services/auth_service.py"

def test_search_code_graphql_error():
    sg = SourcegraphService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "errors": [{"message": "Invalid search syntax: missing closing quote"}]
    }
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("invalid query \"")
        assert res["success"] is False
        assert res["status"] == "GRAPHQL_ERROR"
        assert "Invalid search syntax" in res["error"]
        assert res["results"] == []

def test_search_code_connection_error():
    sg = SourcegraphService()
    with patch("requests.post", side_effect=requests.exceptions.ConnectionError("Connection refused")):
        res = sg.search_code("test query")
        assert res["success"] is False
        assert res["status"] == "CONNECTION_ERROR"
        assert res["results"] == []

def test_search_code_multi_repo_query_formatting():
    """Verify that multiple repositories are joined via boolean OR with regex anchors."""
    sg = SourcegraphService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"data": {"search": {"results": {"matchCount": 0, "results": []}}}}
    
    with patch("requests.post", return_value=mock_resp) as mock_post:
        sg.search_code("AuthService", repo=["repoA", "repoB"])
        call_kwargs = mock_post.call_args[1]
        sent_query = call_kwargs["json"]["variables"]["query"]
        assert "(repo:^repoA$ or repo:^repoB$)" in sent_query
        assert "AuthService" in sent_query

def test_search_code_empty_results_status():
    """Verify that 0 matches yields EMPTY_RESULTS status rather than error."""
    sg = SourcegraphService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"data": {"search": {"results": {"matchCount": 0, "results": []}}}}
    
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("nonexistent_symbol_xyz")
        assert res["success"] is True
        assert res["status"] == "EMPTY_RESULTS"
        assert res["total_matches"] == 0
        assert res["results"] == []

def test_search_code_provenance_structure():
    """Verify that results include granular provenance: repository, path, line, canonical_url."""
    sg = SourcegraphService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": {
            "search": {
                "results": {
                    "matchCount": 1,
                    "results": [
                        {
                            "__typename": "FileMatch",
                            "repository": {"name": "github.com/example/repo"},
                            "file": {
                                "path": "models/user.py",
                                "canonicalURL": "https://sourcegraph.com/example/repo/-/blob/models/user.py"
                            },
                            "lineMatches": [
                                {
                                    "lineNumber": 42,
                                    "preview": "class User:"
                                }
                            ]
                        }
                    ]
                }
            }
        }
    }
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("class User")
        assert res["success"] is True
        assert len(res["results"]) == 1
        r = res["results"][0]
        assert "provenance" in r
        prov = r["provenance"]
        assert prov["repository"] == "github.com/example/repo"
        assert prov["path"] == "models/user.py"
        assert prov["line"] == 42
        assert prov["canonical_url"] == "https://sourcegraph.com/example/repo/-/blob/models/user.py"

def test_search_code_http_401_authentication_failed():
    """Verify that HTTP 401 returns AUTHENTICATION_FAILED with clear error message."""
    sg = SourcegraphService(token="expired_token")
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.text = "Unauthorized"
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("query")
        assert res["success"] is False
        assert res["status"] == "AUTHENTICATION_FAILED"
        assert "401" in res["error"]

