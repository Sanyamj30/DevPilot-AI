import os
import sys
import pytest
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.claim_checker import ClaimChecker


@pytest.fixture
def checker():
    return ClaimChecker()


def test_claim_checker_initialization(checker):
    assert checker.analyzer is not None


def test_verify_all_claims_count_and_status(checker):
    res = checker.verify_all_claims()
    assert res["total_claims_evaluated"] == 8
    assert res["supported_claims"] == 8
    assert res["unsupported_claims"] == 0
    assert res["validation_rate_pct"] == 100.0


def test_specific_claim_definitions(checker):
    res = checker.verify_all_claims()
    claim_ids = [c["claim_id"] for c in res["claims"]]
    expected_ids = [
        "CLAIM-001",
        "CLAIM-002",
        "CLAIM-003",
        "CLAIM-004",
        "CLAIM-005",
        "CLAIM-006",
        "CLAIM-007",
        "CLAIM-008"
    ]
    for cid in expected_ids:
        assert cid in claim_ids

    # Verify claim 1: adaptive weakness discovery
    c1 = next(c for c in res["claims"] if c["claim_id"] == "CLAIM-001")
    assert c1["supported"] is True
    assert c1["supporting_metric"]["new_weaknesses_discovered"] > 0
    assert c1["confidence"] in ["HIGH", "MODERATE"]

    # Verify claim 4: guardrail hallucination reduction
    c4 = next(c for c in res["claims"] if c["claim_id"] == "CLAIM-004")
    assert c4["supported"] is True
    assert c4["supporting_metric"]["delta_hallucination_pct"] <= -40.0


def test_generate_validation_reports(tmp_path, checker):
    json_path, md_path = checker.generate_validation_reports(str(tmp_path))
    assert os.path.exists(json_path)
    assert os.path.exists(md_path)

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["total_claims_evaluated"] == 8
    assert data["supported_claims"] == 8

    with open(md_path, "r", encoding="utf-8") as f:
        md_text = f.read()
    assert "CLAIM-001" in md_text
    assert "CLAIM-008" in md_text
    assert "SUPPORTED" in md_text
