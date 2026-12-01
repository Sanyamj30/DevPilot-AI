import os
import json
import pytest
from evaluation.retrieval_benchmark import ControlledRetrievalBenchmark, RetrievalMetricsCalculator
from services.sourcegraph_service import SourcegraphService

def test_ground_truth_dataset_completeness():
    questions_path = os.path.join(
        os.path.dirname(__file__), "..", "backend", "evaluation", "questions.json"
    )
    with open(questions_path, "r", encoding="utf-8") as f:
        questions = json.load(f)

    assert len(questions) == 25, "Benchmark dataset must contain exactly 25 tasks"

    seen_ids = set()
    for q in questions:
        qid = q.get("id")
        assert qid, "Every question must have an ID"
        assert qid not in seen_ids, f"Duplicate question ID: {qid}"
        seen_ids.add(qid)

        assert q.get("category"), f"Question {qid} must have a category"
        assert q.get("question"), f"Question {qid} must have non-empty prompt"
        assert len(q.get("expected_files", [])) > 0, f"Question {qid} must have expected_files"

def test_ground_truth_files_exist_in_sample_project():
    sample_repo = os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project")
    sg = SourcegraphService()
    bench = ControlledRetrievalBenchmark(retriever=None, sourcegraph_service=sg)
    audit = bench.audit_ground_truth(repo_root=sample_repo)

    assert audit["total_questions"] == 25
    assert audit["valid_questions_count"] == 25
    assert len(audit["issues"]) == 0

def test_ground_truth_audit_detects_missing_and_duplicate_files(tmp_path):
    mock_questions = [
        {
            "id": "TEST-01",
            "category": "Test",
            "question": "Where is nonexistent file?",
            "expected_files": ["services/nonexistent_file.py", "app.py"]
        },
        {
            "id": "TEST-02",
            "category": "Test",
            "question": "Duplicate label test",
            "expected_files": ["app.py", "app.py"]
        },
        {
            "id": "TEST-03",
            "category": "Test",
            "question": "Empty label test",
            "expected_files": []
        }
    ]
    q_file = tmp_path / "mock_questions.json"
    q_file.write_text(json.dumps(mock_questions), encoding="utf-8")

    sample_repo = os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project")
    sg = SourcegraphService()
    bench = ControlledRetrievalBenchmark(retriever=None, sourcegraph_service=sg, questions_path=str(q_file))
    audit = bench.audit_ground_truth(repo_root=sample_repo)

    assert audit["total_questions"] == 3
    assert audit["valid_questions_count"] == 0
    assert len(audit["issues"]) >= 3
    
    issue_msgs = [iss["error"] for iss in audit["issues"]]
    assert any("Missing repo files" in msg for msg in issue_msgs)
    assert any("Duplicate expected labels" in msg for msg in issue_msgs)
    assert any("Empty expected_files list" in msg for msg in issue_msgs)
