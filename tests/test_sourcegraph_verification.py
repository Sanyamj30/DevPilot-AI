"""
Automated Verification Tests for Sourcegraph Service, Token Masking,
Provenance Metadata, Error Handling, and Live Query Classification.
"""

import pytest
from unittest.mock import patch, MagicMock
from requests.exceptions import Timeout, ConnectionError

from backend.services.sourcegraph_service import SourcegraphService


def test_token_masking_security():
    """Verify that credentials are never exposed in cleartext."""
    sg = SourcegraphService(token="sgp_a1b2c3d4e5f6g7h8_secret_token_12345")
    masked = sg.get_masked_token()
    assert masked == "sgp_****2345"
    assert "secret" not in masked

    serialized = sg.to_dict()
    assert "token" not in serialized
    assert serialized["token_masked"] == "sgp_****2345"
    assert serialized["has_token"] is True

    # Short token
    sg_short = SourcegraphService(token="12345")
    assert sg_short.get_masked_token() == "********"

    # None / Empty token
    sg_none = SourcegraphService(token="")
    assert sg_none.get_masked_token() is None
    assert sg_none.to_dict()["token_masked"] is None


def test_sourcegraph_timeout_classification():
    """Verify timeout is properly classified as TIMEOUT status."""
    sg = SourcegraphService(timeout=0.001)
    with patch("requests.post", side_effect=Timeout("Request timed out")):
        res = sg.search_code("test query", repo="sample_project")
        assert res["success"] is False
        assert res["status"] == "TIMEOUT"
        assert "timed out" in res["error"].lower()

        conn = sg.check_connectivity()
        assert conn["connected"] is False
        assert conn["status"] == "TIMEOUT"


def test_sourcegraph_connection_error():
    """Verify connection error is classified as CONNECTION_REFUSED or CONNECTION_ERROR."""
    sg = SourcegraphService(endpoint="https://unreachable.invalid.sourcegraph.local/.api/graphql")
    with patch("requests.post", side_effect=ConnectionError("Failed to resolve host")):
        res = sg.search_code("test query")
        assert res["success"] is False
        assert res["status"] == "CONNECTION_ERROR"

        conn = sg.check_connectivity()
        assert conn["connected"] is False
        assert conn["status"] == "CONNECTION_REFUSED"


def test_sourcegraph_http_401_auth_failure():
    """Verify HTTP 401 produces AUTHENTICATION_FAILED status."""
    sg = SourcegraphService(token="invalid_token")
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("test query")
        assert res["success"] is False
        assert res["status"] == "AUTHENTICATION_FAILED"

        conn = sg.check_connectivity()
        assert conn["status"] == "AUTHENTICATION_FAILED"
        assert conn["authenticated"] is False


def test_unindexed_repository_handling():
    """Verify querying an unindexed repository returns EMPTY_RESULTS, not fake matches."""
    sg = SourcegraphService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": {
            "search": {
                "results": {
                    "matchCount": 0,
                    "results": []
                }
            }
        }
    }
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("authenticate_user", repo="sample_project")
        assert res["success"] is True
        assert res["status"] == "EMPTY_RESULTS"
        assert res["total_matches"] == 0
        assert res["results"] == []


def test_provenance_metadata_structure():
    """Verify returned candidates contain full repository, file, line, and url provenance."""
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
                            "repository": {"name": "github.com/pallets/flask"},
                            "file": {
                                "path": "src/flask/sansio/scaffold.py",
                                "canonicalURL": "/r/github.com/pallets/flask/-/blob/src/flask/sansio/scaffold.py"
                            },
                            "lineMatches": [
                                {
                                    "lineNumber": 343,
                                    "offsetAndLengths": [[0, 9]],
                                    "preview": "def route(self, rule: str):"
                                }
                            ]
                        }
                    ]
                }
            }
        }
    }
    with patch("requests.post", return_value=mock_resp):
        res = sg.search_code("def route", repo="github.com/pallets/flask")
        assert res["success"] is True
        assert res["status"] == "SUCCESS"
        assert len(res["results"]) == 1

        match = res["results"][0]
        assert match["file"] == "src/flask/sansio/scaffold.py"
        assert match["repository"] == "github.com/pallets/flask"
        assert match["start_line"] == 343
        assert match["lines"] == "L343"
        assert "provenance" in match
        prov = match["provenance"]
        assert prov["repository"] == "github.com/pallets/flask"
        assert prov["path"] == "src/flask/sansio/scaffold.py"
        assert prov["line"] == 343
        assert "/r/github.com/pallets/flask" in prov["canonical_url"]
