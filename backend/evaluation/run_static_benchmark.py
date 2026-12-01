import sys
import os
import json
import time

backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from evaluation.evaluator import MultiModelEvaluator
from services.code_service import CodeService
from services.llm_service import LLMService
from services.output_validator import OutputValidator
from rag.retriever import CodeRetriever

def main():
    print("=" * 60)
    print("DevPilot-AI: Final 4-Model Controlled Benchmark (100 Evaluations)")
    print("=" * 60)

    code_srv = CodeService()
    sample_dir = os.path.abspath(os.path.join(backend_dir, "..", "test_projects", "sample_project"))
    
    print(f"[DevPilot Evaluator] Indexing reference codebase: {sample_dir}")
    code_srv.ingest_directory(sample_dir)
    
    retriever = CodeRetriever(code_srv.embedding_service, code_srv.vector_store)
    llm_service = LLMService()
    validator = OutputValidator()

    final_results_dir = os.path.join(backend_dir, "evaluation", "results", "final_4model")
    os.makedirs(final_results_dir, exist_ok=True)

    evaluator = MultiModelEvaluator(
        retriever=retriever,
        llm_service=llm_service,
        output_validator=validator,
        results_dir=final_results_dir
    )

    models_config = [
        ("qwen2.5-coder:1.5b", "qwen2.5-coder_1.5b.json"),
        ("starcoder2:3b", "starcoder2_3b.json"),
        ("codellama:latest", "codellama.json"),
        ("deepseek-coder:1.3b", "deepseek-coder_1.3b.json")
    ]

    all_results = {}
    total_evals = 0

    for m_name, out_fname in models_config:
        print(f"\n" + "-" * 50)
        print(f"[Benchmark] Starting 25-Question Evaluation on: {m_name}")
        print("-" * 50)
        out_path = os.path.join(final_results_dir, out_fname)
        
        start_m = time.time()
        res = evaluator.evaluate_model(
            model_name=m_name,
            max_questions=25,
            use_rag=True,
            output_file=out_path
        )
        elapsed_m = int(time.time() - start_m)
        all_results[m_name] = res
        total_evals += len(res.get("records", []))
        
        summ = res["summary"]
        print(f"\n-> Completed {m_name} in {elapsed_m}s:")
        print(f"   Overall Accuracy: {summ.get('overall_accuracy_pct')}%")
        print(f"   Hallucination Rate: {summ.get('overall_hallucination_pct')}%")
        print(f"   Average Latency: {summ.get('average_latency_ms')} ms")
        print(f"   Average Relevance: {summ.get('average_relevance')} / 2.0")
        print(f"   Retrieval Success: {summ.get('retrieval_success_pct')}%")
        print(f"   Generation Success: {summ.get('generation_success_pct')}%")
        print(f"   Semantic Pass Rate: {summ.get('semantic_relevance_pass_rate_pct')}%")

    # Build 7-Category Comparison
    categories = [
        "Explanation",
        "Code Retrieval",
        "Dependency Understanding",
        "Bug Analysis",
        "Code Generation",
        "Refactoring",
        "RAG-based Question"
    ]

    category_comparison = {}
    for cat in categories:
        category_comparison[cat] = {}
        for m_name, _ in models_config:
            cat_data = all_results.get(m_name, {}).get("summary", {}).get("category_breakdown", {}).get(cat, {})
            category_comparison[cat][m_name] = {
                "accuracy_pct": cat_data.get("accuracy_pct", 0.0),
                "avg_latency_ms": cat_data.get("avg_latency_ms", 0),
                "hallucination_pct": cat_data.get("hallucination_pct", 0.0),
                "total": cat_data.get("total", 0),
                "correct": cat_data.get("correct", 0)
            }

    # Failure Analysis
    failure_analysis = {}
    for m_name, _ in models_config:
        records = all_results.get(m_name, {}).get("records", [])
        failed_records = [r for r in records if not r.get("correct", False)]
        failure_analysis[m_name] = {
            "total_failures": len(failed_records),
            "failures_by_category": {},
            "failure_details": [
                {
                    "id": r["id"],
                    "category": r["category"],
                    "question": r["question"],
                    "validation_status": r.get("validation_status"),
                    "generation_status": r.get("generation_status"),
                    "repair_trigger": r.get("repair_trigger"),
                    "failure_reasons": r.get("failure_reasons", [])
                }
                for r in failed_records
            ]
        }
        for r in failed_records:
            c = r["category"]
            failure_analysis[m_name]["failures_by_category"][c] = failure_analysis[m_name]["failures_by_category"].get(c, 0) + 1

    summary_payload = {
        "title": "Final 4-Model Controlled Benchmark",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_evaluations": total_evals,
        "evaluation_scope": {
            "models_count": len(models_config),
            "questions_per_model": 25,
            "total_evaluations": total_evals,
            "models": [m[0] for m in models_config],
            "categories": categories
        },
        "model_summaries": {
            m_name: all_results[m_name]["summary"]
            for m_name, _ in models_config
        },
        "seven_category_comparison": category_comparison,
        "retrieval_metrics": {
            m_name: {
                "retrieval_success_pct": all_results[m_name]["summary"].get("retrieval_success_pct", 0.0),
                "average_retrieval_coverage_pct": all_results[m_name]["summary"].get("average_retrieval_coverage_pct", 0.0)
            }
            for m_name, _ in models_config
        },
        "generation_metrics": {
            m_name: {
                "generation_success_pct": all_results[m_name]["summary"].get("generation_success_pct", 0.0),
                "average_generation_attempts": all_results[m_name]["summary"].get("average_generation_attempts", 1.0)
            }
            for m_name, _ in models_config
        },
        "output_validation_metrics": {
            m_name: {
                "semantic_relevance_pass_rate_pct": all_results[m_name]["summary"].get("semantic_relevance_pass_rate_pct", 0.0),
                "overall_hallucination_pct": all_results[m_name]["summary"].get("overall_hallucination_pct", 0.0),
                "overall_accuracy_pct": all_results[m_name]["summary"].get("overall_accuracy_pct", 0.0)
            }
            for m_name, _ in models_config
        },
        "failure_analysis": failure_analysis
    }

    summary_file = os.path.join(final_results_dir, "final_4model_summary.json")
    with open(summary_file, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=2)

    print("\n" + "=" * 60)
    print(f"Benchmark Complete! Total Evaluations: {total_evals}")
    print(f"Results saved to: {final_results_dir}")
    print(f"Combined summary: {summary_file}")
    print("=" * 60)

if __name__ == "__main__":
    main()
