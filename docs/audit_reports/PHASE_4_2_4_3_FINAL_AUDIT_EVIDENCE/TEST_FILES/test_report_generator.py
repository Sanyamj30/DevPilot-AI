import sys
import os
import json
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.metrics import MetricsCalculator
from evaluation.failure_analyzer import FailureType, ALL_FAILURE_TYPES
from evaluation.adversarial_generator import AdversarialAttackType, ALL_ATTACK_TYPES
from evaluation.report_generator import ResearchReportGenerator


@pytest.fixture
def sample_records():
    """Provides representative mock records across multiple rounds, models, and categories."""
    return [
        {
            "id": "T-01",
            "question": "Explain auth flow.",
            "category": "Explanation",
            "model": "qwen2.5-coder:1.5b",
            "correct": True,
            "hallucination": False,
            "retrieval_success": True,
            "generation_status": "success",
            "validation_status": "valid",
            "latency_ms": 1200,
            "input_tokens": 150,
            "output_tokens": 100,
            "difficulty": 1,
            "round_index": 0
        },
        {
            "id": "T-02",
            "question": "Trace circular dependency.",
            "category": "Dependency Understanding",
            "model": "qwen2.5-coder:1.5b",
            "correct": False,
            "hallucination": True,
            "retrieval_success": True,
            "generation_status": "success",
            "validation_status": "invalid",
            "failure_type": "hallucination",
            "target_weakness": "Dependency Understanding_hallucination",
            "latency_ms": 2500,
            "input_tokens": 200,
            "output_tokens": 80,
            "difficulty": 3,
            "round_index": 0
        },
        {
            "id": "T-03",
            "question": "Refactor User schema safely.",
            "category": "Refactoring",
            "model": "qwen2.5-coder:1.5b",
            "correct": False,
            "hallucination": False,
            "retrieval_success": False,
            "generation_status": "success",
            "validation_status": "invalid",
            "failure_type": "refactoring_failure",
            "target_weakness": "Refactoring_refactoring_failure",
            "latency_ms": 1800,
            "input_tokens": 180,
            "output_tokens": 90,
            "difficulty": 2,
            "round_index": 0
        },
        # Round 1 Adaptive Records
        {
            "id": "ADAPT-01",
            "question": "Adversarial circular dependency with mock distractor.",
            "category": "Dependency Understanding",
            "model": "qwen2.5-coder:1.5b",
            "correct": False,
            "hallucination": True,
            "retrieval_success": True,
            "generation_status": "success",
            "validation_status": "invalid",
            "failure_type": "dependency_reasoning_failure",
            "adversarial_type": "dependency_traps",
            "target_weakness": "Dependency Understanding_hallucination",
            "latency_ms": 3200,
            "input_tokens": 350,
            "output_tokens": 120,
            "difficulty": 4,
            "round_index": 1,
            "without_guardrail": {"correct": False, "hallucination": True, "latency_ms": 3200, "context_supported": False},
            "with_guardrail": {"correct": False, "hallucination": False, "latency_ms": 1200, "context_supported": True}
        },
        {
            "id": "ADAPT-02",
            "question": "Refactor interface with distractor code.",
            "category": "Refactoring",
            "model": "qwen2.5-coder:1.5b",
            "correct": True,
            "hallucination": False,
            "retrieval_success": True,
            "generation_status": "success",
            "validation_status": "valid",
            "adversarial_type": "code_modification_impact",
            "target_weakness": "Refactoring_refactoring_failure",
            "latency_ms": 2100,
            "input_tokens": 300,
            "output_tokens": 150,
            "difficulty": 3,
            "round_index": 1,
            "without_guardrail": {"correct": True, "hallucination": False, "latency_ms": 2100, "context_supported": True},
            "with_guardrail": {"correct": True, "hallucination": False, "latency_ms": 2200, "context_supported": True}
        },
        # New weakness exposed in round 1
        {
            "id": "ADAPT-03",
            "question": "Multi-hop reasoning with hidden bug.",
            "category": "Bug Analysis",
            "model": "qwen2.5-coder:1.5b",
            "correct": False,
            "hallucination": False,
            "retrieval_success": True,
            "generation_status": "success",
            "validation_status": "invalid",
            "failure_type": "bug_detection_failure",
            "adversarial_type": "hidden_bug_scenarios",
            "target_weakness": "Bug Analysis_bug_detection_failure",
            "latency_ms": 4000,
            "input_tokens": 400,
            "output_tokens": 60,
            "difficulty": 5,
            "round_index": 1,
            "without_guardrail": {"correct": False, "hallucination": True, "latency_ms": 4000, "context_supported": False},
            "with_guardrail": {"correct": True, "hallucination": False, "latency_ms": 1500, "context_supported": True}
        }
    ]


# -----------------------------------------------------------------------------
# 1. Baseline Metric Calculation
# -----------------------------------------------------------------------------
def test_baseline_metric_calculation(sample_records):
    r0_records = [r for r in sample_records if r["round_index"] == 0]
    metrics = MetricsCalculator.calculate_baseline_metrics(r0_records, model_name="qwen2.5-coder:1.5b")

    assert metrics["model"] == "qwen2.5-coder:1.5b"
    assert metrics["total_records"] == 3
    assert abs(metrics["accuracy"] - 0.3333) < 0.01
    assert abs(metrics["hallucination_rate"] - 0.3333) < 0.01
    assert abs(metrics["retrieval_success"] - 0.6667) < 0.01
    assert metrics["generation_success"] == 1.0
    assert metrics["average_latency_ms"] == round((1200 + 2500 + 1800) / 3, 2)
    assert metrics["median_latency_ms"] == 1800.0
    assert metrics["average_token_usage"] > 0


# -----------------------------------------------------------------------------
# 2. Category Metrics
# -----------------------------------------------------------------------------
def test_category_metrics(sample_records):
    cat_metrics = MetricsCalculator.calculate_category_performance(sample_records, model_name="qwen2.5-coder:1.5b")
    cats = cat_metrics["categories"]

    expected_cats = [
        "Explanation",
        "Code Retrieval",
        "Dependency Understanding",
        "Bug Analysis",
        "Code Generation",
        "Refactoring",
        "RAG-Based Question"
    ]
    for c in expected_cats:
        assert c in cats

    assert cats["Explanation"] == 1.0
    assert cats["Dependency Understanding"] == 0.0
    assert cats["Refactoring"] == 0.5


# -----------------------------------------------------------------------------
# 3. Failure Distribution
# -----------------------------------------------------------------------------
def test_failure_distribution(sample_records):
    f_dist = ResearchReportGenerator.calculate_failure_distribution(sample_records)
    assert "total_failures" in f_dist
    assert f_dist["total_failures"] == 4

    overall = f_dist["overall"]
    for ft in ALL_FAILURE_TYPES:
        assert ft in overall
        assert "count" in overall[ft]
        assert "percentage" in overall[ft]

    assert overall[FailureType.HALLUCINATION]["count"] == 1
    assert overall[FailureType.REFACTORING_FAILURE]["count"] == 1
    assert overall[FailureType.DEPENDENCY_REASONING_FAILURE]["count"] == 1
    assert overall[FailureType.BUG_DETECTION_FAILURE]["count"] == 1

    assert "qwen2.5-coder:1.5b" in f_dist["by_model"]
    assert "Dependency Understanding" in f_dist["by_category"]
    assert 0 in f_dist["by_round"]
    assert 1 in f_dist["by_round"]
    assert 3 in f_dist["by_difficulty"]


# -----------------------------------------------------------------------------
# 4. Weakness Discovery
# -----------------------------------------------------------------------------
def test_weakness_discovery(sample_records):
    rounds = [
        {"round_index": 0, "records": [r for r in sample_records if r["round_index"] == 0]},
        {"round_index": 1, "records": [r for r in sample_records if r["round_index"] == 1]}
    ]

    disc = ResearchReportGenerator.calculate_weakness_discovery(rounds)
    assert disc["static_weakness_count"] > 0
    assert disc["adaptive_weakness_count"] > 0
    assert disc["new_weakness_count"] >= 1
    assert disc["total_unique_weaknesses"] >= disc["static_weakness_count"]


# -----------------------------------------------------------------------------
# 5. Adaptive Discovery Rate
# -----------------------------------------------------------------------------
def test_adaptive_discovery_rate():
    rounds = [
        {
            "round_index": 0,
            "records": [{"category": "Refactoring", "failure_type": "refactoring_failure", "correct": False}]
        },
        {
            "round_index": 1,
            "records": [{"category": "Bug Analysis", "failure_type": "bug_detection_failure", "correct": False}]
        }
    ]
    disc = ResearchReportGenerator.calculate_weakness_discovery(rounds)
    assert disc["total_unique_weaknesses"] == 2
    assert disc["new_weakness_count"] == 1
    assert disc["adaptive_discovery_rate"] == 0.5
    assert disc["adaptive_discovery_rate_pct"] == 50.0

    empty_disc = ResearchReportGenerator.calculate_weakness_discovery([])
    assert empty_disc["total_unique_weaknesses"] == 0
    assert empty_disc["adaptive_discovery_rate"] == 0.0


# -----------------------------------------------------------------------------
# 6. Weakness Persistence
# -----------------------------------------------------------------------------
def test_weakness_persistence(sample_records):
    rounds = [
        {"round_index": 0, "records": [r for r in sample_records if r["round_index"] == 0]},
        {"round_index": 1, "records": [r for r in sample_records if r["round_index"] == 1]}
    ]
    persistence = ResearchReportGenerator.calculate_weakness_persistence(rounds)
    status_map = {w["weakness"]: w["status"] for w in persistence}

    assert status_map.get("Dependency Understanding_hallucination") == "persistent"
    assert status_map.get("Refactoring_refactoring_failure") == "mitigated"
    assert status_map.get("Bug Analysis_bug_detection_failure") == "newly_exposed"


# -----------------------------------------------------------------------------
# 7. Difficulty Curves
# -----------------------------------------------------------------------------
def test_difficulty_curves(sample_records):
    curve = MetricsCalculator.calculate_difficulty_curve(sample_records)
    assert len(curve) == 5

    for lvl in range(1, 6):
        assert "difficulty" in curve[lvl]
        assert "accuracy" in curve[lvl]
        assert "hallucination_rate" in curve[lvl]
        assert "avg_latency_ms" in curve[lvl]

    assert curve[1]["accuracy"] == 1.0
    assert curve[5]["accuracy"] == 0.0


# -----------------------------------------------------------------------------
# 8. Adversarial Metrics
# -----------------------------------------------------------------------------
def test_adversarial_metrics(sample_records):
    adv_metrics = MetricsCalculator.calculate_adversarial_vulnerabilities(sample_records)
    for strat in ALL_ATTACK_TYPES:
        assert strat in adv_metrics
        assert "tests" in adv_metrics[strat]
        assert "pass_rate" in adv_metrics[strat]
        assert "failure_rate" in adv_metrics[strat]
        assert "hallucination_rate" in adv_metrics[strat]
        assert "avg_difficulty" in adv_metrics[strat]
        assert "models_affected" in adv_metrics[strat]

    assert adv_metrics["dependency_traps"]["tests"] == 1
    assert adv_metrics["dependency_traps"]["failure_rate"] == 1.0
    assert adv_metrics["code_modification_impact"]["pass_rate"] == 1.0


# -----------------------------------------------------------------------------
# 9. Model-Specific vs General Weakness Analysis
# -----------------------------------------------------------------------------
def test_model_specific_and_general_weakness_analysis():
    mock_baseline = {
        "models": {
            "m1": {"records": [{"id": "Q1", "category": "Refactoring", "correct": False, "failure_type": "refactoring_failure"}]},
            "m2": {"records": [{"id": "Q1", "category": "Refactoring", "correct": False, "failure_type": "refactoring_failure"}]},
            "m3": {"records": [{"id": "Q1", "category": "Refactoring", "correct": False, "failure_type": "refactoring_failure"}]},
            "m4": {"records": [
                {"id": "Q1", "category": "Refactoring", "correct": False, "failure_type": "refactoring_failure"},
                {"id": "Q2", "category": "Explanation", "correct": False, "failure_type": "instruction_following_failure"}
            ]}
        }
    }
    analysis = ResearchReportGenerator.analyze_model_specific_vs_general(mock_baseline, threshold=0.75)
    assert "general_weaknesses" in analysis
    assert "model_specific_weaknesses" in analysis
    assert analysis["general_count"] >= 1
    assert analysis["model_specific_count"] >= 1


# -----------------------------------------------------------------------------
# 10. Guardrail Deltas
# -----------------------------------------------------------------------------
def test_guardrail_deltas(sample_records):
    paired_records = [r for r in sample_records if "without_guardrail" in r]
    deltas = MetricsCalculator.calculate_guardrail_deltas_full(paired_records)

    assert deltas["total_paired_tests"] == 3
    assert "without_guardrail" in deltas
    assert "with_guardrail" in deltas
    assert "deltas" in deltas
    assert "delta_accuracy" in deltas["deltas"]
    assert "delta_hallucination" in deltas["deltas"]
    assert "delta_latency_ms" in deltas["deltas"]
    assert "delta_grounding" in deltas["deltas"]
    assert "tradeoff_analysis" in deltas


# -----------------------------------------------------------------------------
# 11. Static vs Adaptive Comparison
# -----------------------------------------------------------------------------
def test_static_vs_adaptive_comparison(sample_records):
    s_recs = [r for r in sample_records if r["round_index"] == 0]
    a_recs = [r for r in sample_records if r["round_index"] == 1]
    weak_disc = {
        "static_weakness_count": 2,
        "adaptive_weakness_count": 3,
        "new_weakness_count": 1
    }

    comp = ResearchReportGenerator.compare_static_vs_adaptive(s_recs, a_recs, weak_disc)
    assert "static" in comp
    assert "adaptive" in comp
    assert "deltas" in comp
    assert "additional_information_uncovered" in comp
    assert comp["static"]["tests_count"] == 3
    assert comp["adaptive"]["tests_count"] == 3
    assert comp["deltas"]["new_unique_weaknesses"] == 1


# -----------------------------------------------------------------------------
# 12. Lineage Analysis
# -----------------------------------------------------------------------------
def test_lineage_analysis():
    mock_lineage = [
        {
            "test_id": "ADAPT-DEP-001",
            "parent_id": "DEP-02",
            "result": "fail",
            "target_weakness": "transitive_dependency",
            "difficulty": 2
        },
        {
            "test_id": "ADAPT-DEP-002",
            "parent_id": "ADAPT-DEP-001",
            "result": "pass",
            "target_weakness": "transitive_dependency",
            "difficulty": 3
        }
    ]
    res = ResearchReportGenerator.analyze_lineage(mock_lineage)
    assert res["lineage_chains_count"] == 1
    assert res["max_chain_depth"] == 2
    assert res["avg_chain_depth"] == 2.0
    assert res["weaknesses_with_multiple_generations"] == 1
    assert res["resolved_weaknesses_count"] == 1
    assert res["persistent_weaknesses_count"] == 1


# -----------------------------------------------------------------------------
# 13. Empty Dataset Handling
# -----------------------------------------------------------------------------
def test_empty_dataset_handling():
    b = MetricsCalculator.calculate_baseline_metrics([])
    assert b["accuracy"] == 0.0
    assert b["total_records"] == 0

    f = ResearchReportGenerator.calculate_failure_distribution([])
    assert f["total_failures"] == 0

    d = MetricsCalculator.calculate_difficulty_curve([])
    assert len(d) == 5
    assert d[1]["total"] == 0

    g = MetricsCalculator.calculate_guardrail_deltas_full([])
    assert g["total_paired_tests"] == 0

    lin = ResearchReportGenerator.analyze_lineage([])
    assert lin["lineage_chains_count"] == 0

    st = MetricsCalculator.calculate_statistics([])
    assert st["count"] == 0
    assert st["mean"] == 0.0


# -----------------------------------------------------------------------------
# 14. Missing-Field Handling
# -----------------------------------------------------------------------------
def test_missing_field_handling():
    incomplete_records = [
        {"id": "X1", "question": "Question?"},
        {"id": "X2", "correct": False},
        {"category": "Explanation", "correct": True}
    ]
    b = MetricsCalculator.calculate_baseline_metrics(incomplete_records)
    assert b["total_records"] == 3

    f = ResearchReportGenerator.calculate_failure_distribution(incomplete_records)
    assert f["total_failures"] >= 1

    d = MetricsCalculator.calculate_difficulty_curve(incomplete_records)
    assert len(d) == 5


# -----------------------------------------------------------------------------
# 15. Markdown Report Generation (All 19 Sections)
# -----------------------------------------------------------------------------
def test_markdown_report_generation(sample_records, tmp_path):
    run_dir = tmp_path / "mock_run"
    run_dir.mkdir()

    summary_file = run_dir / "summary.json"
    summary_file.write_text(json.dumps({
        "run_id": "test_run_123",
        "model": "qwen2.5-coder:1.5b",
        "rounds": [
            {"round_index": 0, "records": [r for r in sample_records if r["round_index"] == 0]},
            {"round_index": 1, "records": [r for r in sample_records if r["round_index"] == 1]}
        ]
    }), encoding="utf-8")

    out = ResearchReportGenerator.generate_full_research_report(str(run_dir))
    report_file = run_dir / "research_report.md"
    assert report_file.exists()

    content = report_file.read_text(encoding="utf-8")

    expected_sections = [
        "## 1. Executive Summary",
        "## 2. Research Objective",
        "## 3. Experimental Setup",
        "## 4. Models Evaluated",
        "## 5. Repository / Dataset",
        "## 6. Static Benchmark Results",
        "## 7. Failure Analysis",
        "## 8. Weakness Discovery",
        "## 9. Adaptive Evaluation Results",
        "## 10. Difficulty Analysis",
        "## 11. Adversarial Evaluation",
        "## 12. Guardrail Comparison",
        "## 13. Static vs Adaptive Comparison",
        "## 14. Model-Specific vs General Weaknesses",
        "## 15. Persistent and Mitigated Weaknesses",
        "## 16. Key Findings",
        "## 17. Limitations",
        "## 18. Research Questions — Evidence-Based Answers",
        "## 19. Conclusion"
    ]
    for sec in expected_sections:
        assert sec in content, f"Missing section: {sec}"


# -----------------------------------------------------------------------------
# 16. JSON Generation
# -----------------------------------------------------------------------------
def test_json_generation(sample_records, tmp_path):
    run_dir = tmp_path / "mock_json_run"
    run_dir.mkdir()
    (run_dir / "summary.json").write_text(json.dumps({
        "run_id": "json_run",
        "model": "qwen2.5-coder:1.5b",
        "rounds": [{"round_index": 0, "records": sample_records}]
    }), encoding="utf-8")

    out = ResearchReportGenerator.generate_full_research_report(str(run_dir))
    json_path = run_dir / "research_metrics.json"
    assert json_path.exists()

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert "run_id" in data
    assert "baseline" in data
    assert "categories" in data
    assert "failure_distribution" in data
    assert "weakness_discovery" in data
    assert "difficulty_curve" in data
    assert "adversarial_metrics" in data
    assert "guardrail_comparison" in data
    assert "comparison" in data
    assert "lineage" in data
    assert "robustness" in data
    assert "research_questions" in data


# -----------------------------------------------------------------------------
# 17. CSV Generation
# -----------------------------------------------------------------------------
def test_csv_generation(sample_records, tmp_path):
    run_dir = tmp_path / "mock_csv_run"
    run_dir.mkdir()
    (run_dir / "summary.json").write_text(json.dumps({
        "run_id": "csv_run",
        "model": "qwen2.5-coder:1.5b",
        "rounds": [{"round_index": 0, "records": sample_records}]
    }), encoding="utf-8")

    ResearchReportGenerator.generate_full_research_report(str(run_dir))

    expected_csvs = [
        "model_metrics.csv",
        "failure_distribution.csv",
        "difficulty_metrics.csv",
        "adversarial_metrics.csv",
        "guardrail_comparison.csv",
        "weakness_summary.csv"
    ]
    for csv_file in expected_csvs:
        p = run_dir / csv_file
        assert p.exists(), f"Missing CSV: {csv_file}"
        assert p.stat().st_size > 0


# -----------------------------------------------------------------------------
# 18. No Fabricated Results
# -----------------------------------------------------------------------------
def test_no_fabricated_results():
    empty_rqs = ResearchReportGenerator.answer_research_questions(
        static_acc=0.0,
        adaptive_acc=0.0,
        difficulty_curve={},
        adversarial_metrics={},
        guardrail_deltas={},
        weakness_discovery={},
        failure_dist={},
        model_specific_analysis={}
    )
    for q_id in ["RQ1", "RQ2", "RQ3", "RQ4", "RQ5", "RQ6"]:
        assert empty_rqs[q_id]["status"] == "insufficient_evidence"
        assert "Insufficient evidence" in empty_rqs[q_id]["observation"]
        assert "Insufficient evidence" in empty_rqs[q_id]["finding"]
