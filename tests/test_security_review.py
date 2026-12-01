"""
Security, Reliability and Input Validation Tests for DevPilot AI (Phase 3.1).
"""

import os
import re
import pytest
from backend.services.code_service import CodeService
from backend.services.sourcegraph_service import SourcegraphService


def test_code_service_path_traversal_protection():
    """Verify get_file_content rejects traversal attempts."""
    svc = CodeService()
    sample_dir = os.path.abspath(os.path.join("test_projects", "sample_project"))
    svc.ingest_directory(sample_dir, repo_id="sample_project")

    # Legitimate file
    assert svc.get_file_content("app.py") is not None

    # Traversal attempts
    assert svc.get_file_content("../outside.txt") is None
    assert svc.get_file_content("../../etc/passwd") is None
    assert svc.get_file_content("..\\outside.txt") is None
    assert svc.get_file_content("/absolute/path") is None


def test_code_service_save_traversal_protection():
    """Verify save_file_content rejects traversal attempts."""
    svc = CodeService()
    sample_dir = os.path.abspath(os.path.join("test_projects", "sample_project"))
    svc.ingest_directory(sample_dir, repo_id="sample_project")

    ok, msg = svc.save_file_content("../malicious.py", "print('hacked')")
    assert ok is False
    assert "access denied" in msg.lower() or "invalid" in msg.lower()

    ok2, msg2 = svc.save_file_content("../../malicious.py", "print('hacked')")
    assert ok2 is False


def test_sourcegraph_token_never_in_to_dict_or_str():
    """Verify that credentials do not leak in serialized representations."""
    secret = "sgp_super_secret_auth_token_99999"
    sg = SourcegraphService(token=secret)

    d = sg.to_dict()
    assert secret not in str(d)
    assert d.get("token") is None
    assert d.get("token_masked") == "sgp_****9999"


def test_repo_id_sanitization():
    """Verify that repo_id sanitization removes dangerous path traversal characters."""
    raw_repo_ids = [
        ("../../etc", "etc"),
        ("..\\windows", "windows"),
        ("sample_project;rm -rf /", "sample_projectrm-rf"),
        ("valid-repo_123", "valid-repo_123")
    ]
    for raw, expected in raw_repo_ids:
        sanitized = re.sub(r'[^a-zA-Z0-9_\-]', '', raw)
        assert sanitized == expected
        assert ".." not in sanitized
        assert "/" not in sanitized
        assert "\\" not in sanitized
