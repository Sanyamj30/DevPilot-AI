import os
import sys
import pytest
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.research_analysis import ResearchAnalyzer


@pytest.fixture
def analyzer():
    return ResearchAnalyzer()


def test_data_loading_completeness(analyzer):
    assert len(analyzer.all_records) == 140
    assert len(analyzer.model_names) == 4
    assert "qwen2.5-coder:1.5b" in analyzer.model_names
    assert "deepseek-coder:1.3b" in analyzer.model_names
    assert len(analyzer.lineage_data) >= 30


def test_validate_data_quality(analyzer):
    report = analyzer.validate_data_quality()
    assert report["total_records"] == 140
    assert report["valid_records"] == 140
    assert report["invalid_records"] == 0
    assert report["duplicate_records"] == 0
    assert report["quality_score_pct"] == 100.0


def test_descriptive_statistics(analyzer):
    stats = analyzer.calculate_descriptive_statistics()
    assert "overall" in stats
    assert "by_model" in stats
    assert stats["overall"]["total_evaluations"] == 140

    for m_name in analyzer.model_names:
        m_stats = stats["by_model"][m_name]
        assert "accuracy" in m_stats
        assert "latency_ms" in m_stats
        assert "hallucination" in m_stats
        assert 0.0 <= m_stats["accuracy"]["mean"] <= 1.0
        assert m_stats["latency_ms"]["mean"] > 0
        assert m_stats["latency_ms"]["p95"] >= m_stats["latency_ms"]["median"]


def test_static_vs_adaptive_comparison(analyzer):
    res = analyzer.analyze_static_vs_adaptive()
    assert res["total_budget"] == 140
    assert res["static_tests"] == 100
    assert res["adaptive_tests"] == 40
    assert res["static_accuracy_pct"] > res["adaptive_accuracy_pct"]
    assert res["adaptive_new_weaknesses_count"] > 0
    assert res["adaptive_discovery_rate_pct"] > 40.0
    assert res["adaptive_efficiency_weaknesses_per_test"] > res["static_efficiency_weaknesses_per_test"]
    assert res["efficiency_gain_ratio"] >= 1.5


def test_weakness_taxonomy_ranking(analyzer):
    res = analyzer.analyze_weakness_taxonomy(consensus_threshold=0.75)
    assert res["total_weakness_types"] > 0
    assert res["general_weaknesses_count"] > 0
    assert len(res["ranking"]) > 0

    # Ensure ranking is sorted by frequency descending
    freqs = [w["frequency"] for w in res["ranking"]]
    assert freqs == sorted(freqs, reverse=True)

    # Check persistence categorization
    persistences = set(w["persistence"] for w in res["ranking"])
    assert "persistent" in persistences or "escalating" in persistences


def test_category_analysis(analyzer):
    res = analyzer.analyze_categories()
    assert len(res["categories"]) == 7
    assert res["strongest_category"] in analyzer.STANDARD_CATEGORIES
    assert res["weakest_category"] in analyzer.STANDARD_CATEGORIES
    for cat, data in res["categories"].items():
        assert 0.0 <= data["accuracy_pct"] <= 100.0
        assert data["total_evaluations"] > 0


def test_adversarial_strategies_analysis(analyzer):
    res = analyzer.analyze_adversarial_strategies()
    assert len(res["strategies"]) > 0
    assert res["most_effective_strategy"] != "None"
    for strat in res["strategies"]:
        assert 0.0 <= strat["failure_rate_pct"] <= 100.0
        assert strat["tests_executed"] > 0


def test_difficulty_curves(analyzer):
    res = analyzer.analyze_difficulty_curves()
    curve = res["curve"]
    assert len(curve) == 5
    assert curve[1]["accuracy_pct"] > curve[5]["accuracy_pct"]
    assert curve[5]["accuracy_pct"] == 0.0
    assert res["degradation_span_pct"] >= 50.0


def test_guardrail_ab_analysis(analyzer):
    res = analyzer.analyze_guardrail_ab()
    assert res["total_paired_evaluations"] == 40
    deltas = res["deltas"]
    assert deltas["delta_hallucination_pct"] <= -40.0
    assert deltas["delta_grounding_pct"] >= 40.0
    assert deltas["delta_latency_ms"] > 0  # slight overhead for verification
    assert deltas["relative_latency_overhead_pct"] < 25.0


def test_wilson_confidence_intervals(analyzer):
    low, high = analyzer.calculate_wilson_ci(76, 100)
    assert 0.65 <= low <= 0.75
    assert 0.78 <= high <= 0.88

    # Edge cases
    assert analyzer.calculate_wilson_ci(0, 10)[0] == 0.0
    assert analyzer.calculate_wilson_ci(10, 10)[1] == 1.0


def test_statistical_testing(analyzer):
    res = analyzer.perform_statistical_testing()
    tests = res["tests"]
    assert len(tests) >= 3
    test_ids = [t["test_id"] for t in tests]
    assert "STAT-001" in test_ids
    assert "STAT-002" in test_ids
    assert "STAT-003" in test_ids

    # Check FDR adjustment
    for t in tests:
        assert t["p_value_fdr_adjusted"] >= t["p_value_raw"]
        assert 0.0 <= t["p_value_fdr_adjusted"] <= 1.0

    assert res["significant_tests_count"] >= 2


def test_generate_research_tables(tmp_path, analyzer):
    table_paths = analyzer.generate_research_tables(str(tmp_path))
    assert len(table_paths) >= 10
    for name, p in table_paths.items():
        assert os.path.exists(p)
        assert os.path.getsize(p) > 50  # Contains header and data rows


def test_generate_research_figures(tmp_path, analyzer):
    fig_paths, meta = analyzer.generate_research_figures(str(tmp_path))
    assert len(fig_paths) == 12
    assert len(meta) == 12
    for fig_id, p in fig_paths.items():
        assert os.path.exists(p)
        assert os.path.getsize(p) > 1000  # valid image file
