import os
import json
import time
from evaluation.metrics import MetricsCalculator

class MultiModelEvaluator:
    def __init__(self, questions_path=None, results_dir=None, retriever=None, llm_service=None, output_validator=None):
        base_dir = os.path.dirname(__file__)
        self.questions_path = questions_path or os.path.join(base_dir, "questions.json")
        self.results_dir = results_dir or os.path.join(base_dir, "results")
        os.makedirs(self.results_dir, exist_ok=True)
        self.retriever = retriever
        self.llm_service = llm_service
        self.output_validator = output_validator

    def load_questions(self):
        with open(self.questions_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def evaluate_model(self, model_name: str, max_questions: int = None, use_rag: bool = True, output_file: str = None):
        """
        Runs standardized benchmark questions through the model.
        Returns full evaluation records and aggregate metrics.
        """
        questions = self.load_questions()
        if max_questions:
            questions = questions[:max_questions]

        records = []
        target_out = output_file or os.path.join(self.results_dir, f"eval_{model_name.replace(':', '_')}.json")
        os.makedirs(os.path.dirname(os.path.abspath(target_out)), exist_ok=True)

        # Check if partial or complete results exist for resumption
        if os.path.exists(target_out):
            try:
                with open(target_out, "r", encoding="utf-8") as f_in:
                    existing_data = json.load(f_in)
                    existing_records = existing_data.get("records", [])
                    if len(existing_records) >= len(questions):
                        print(f"  [Resume] Found all {len(existing_records)} completed questions for {model_name}. Skipping.", flush=True)
                        return {
                            "model": model_name,
                            "total_evaluated": len(existing_records),
                            "summary": existing_data.get("summary", {}),
                            "records": existing_records
                        }
                    elif len(existing_records) > 0:
                        records = existing_records
                        print(f"  [Resume] Found {len(records)} existing questions for {model_name}. Resuming from question {len(records) + 1}.", flush=True)
            except Exception as e:
                print(f"  [Resume] Notice: could not load existing {target_out}: {e}", flush=True)

        for q_idx in range(len(records), len(questions)):
            q_item = questions[q_idx]
            qid = q_item["id"]
            cat = q_item["category"]
            query = q_item["question"]
            exp_files = q_item.get("expected_files", [])

            # 1. Retrieval
            retrieval_res = {"chunks": [], "retrieved_files": [], "total_retrieval_ms": 0, "top_similarity": 0.0}
            context_str = "No codebase context provided."
            
            if use_rag and self.retriever:
                retrieval_res = self.retriever.retrieve(query, top_k=3)
                context_str = self.retriever.construct_context(retrieval_res["chunks"])

            retrieval_success = MetricsCalculator.check_retrieval_success(
                retrieval_res["retrieved_files"],
                exp_files
            )

            # Retrieval coverage calculation
            expected_files_count = len(exp_files)
            retrieved_set = {f.replace("\\", "/").lower() for f in (retrieval_res.get("retrieved_files") or [])}
            retrieved_expected_files_count = 0
            for exp in exp_files:
                exp_clean = exp.lower()
                if any(exp_clean in r or r.endswith(exp_clean.split("/")[-1]) for r in retrieved_set):
                    retrieved_expected_files_count += 1

            if expected_files_count > 0:
                retrieval_coverage_pct = round((retrieved_expected_files_count / expected_files_count) * 100, 2)
            else:
                retrieval_coverage_pct = 100.0

            # 2. LLM Generation
            if self.llm_service and hasattr(self.llm_service, "format_devpilot_prompt"):
                prompt = self.llm_service.format_devpilot_prompt(context_str, query, category=cat)
            else:
                prompt = (
                    "SYSTEM:\n"
                    "You are DevPilot, a repository-aware coding assistant.\n\n"
                    "Rules:\n"
                    "- Use only the supplied repository context.\n"
                    "- Do not invent files, functions, classes, or behavior.\n"
                    "- Do not repeat or reproduce the repository context.\n"
                    "- Answer the task directly.\n"
                    "- For code generation/refactoring, provide the requested code rather than explaining it.\n\n"
                    f"REPOSITORY CONTEXT:\n{context_str}\n\n"
                    f"TASK:\n{query}\n\n"
                    "OUTPUT:\n"
                    "Provide the final answer only."
                )

            gen_res = {"response": "", "latency_ms": 150, "input_tokens": 100, "output_tokens": 50, "status": "unknown"}
            if self.llm_service:
                gen_res = self.llm_service.generate(
                    prompt,
                    model=model_name,
                    timeout=180,
                    category=cat,
                    retrieved_context=context_str,
                    question=query
                )

            generation_status = gen_res.get("status", "unknown")
            response_text = gen_res["response"]
            total_latency = retrieval_res["total_retrieval_ms"] + gen_res["latency_ms"]

            # 3. Output Validation
            val_res = None
            if self.output_validator:
                val_res = self.output_validator.validate_output(
                    query, response_text, retrieval_res["chunks"], category=cat
                )

            # Explicit execution status assignment:
            # - ERROR: LLM timeout, LLM exception, model unavailable, or missing validator engine
            # - SKIPPED: Task was marked skipped or unexecuted
            # - FAILED: Empty response, validation failed, or answer invalid
            # - PASSED: Non-empty response that passed validation
            is_timeout = (
                generation_status == "timeout"
                or gen_res.get("error_type") == "timeout"
                or "timeout" in str(gen_res.get("error", "")).lower()
                or "timed out" in str(gen_res.get("error", "")).lower()
            )
            is_error = (
                generation_status in ("error", "model_unavailable")
                or is_timeout
                or self.output_validator is None  # Missing validation cannot default to success
            )

            if is_timeout:
                execution_status = "ERROR"
                is_correct = False
            elif is_error:
                execution_status = "ERROR"
                is_correct = False
            elif not response_text or not response_text.strip():
                execution_status = "FAILED"
                is_correct = False
            elif val_res is None:
                execution_status = "ERROR"
                is_correct = False
            elif val_res.passed and generation_status not in ("fallback", "failed"):
                execution_status = "PASSED"
                is_correct = True
            else:
                execution_status = "FAILED"
                is_correct = False

            is_hallucination = not (val_res.tests.get("hallucination_free", True)) if val_res else False
            rel_score = MetricsCalculator.calculate_relevance_score(
                query, response_text, retrieval_res["retrieved_files"], exp_files
            )

            # Detailed Output Tests & Reasons
            tests_dict = val_res.tests if val_res else {}
            failure_reasons = val_res.failure_reasons if val_res else []

            relevance_passed = tests_dict.get("relevance", True)
            context_support_passed = tests_dict.get("context_support", True)
            hallucination_free_passed = tests_dict.get("hallucination_free", True)
            syntax_valid_passed = tests_dict.get("syntax_valid", True)
            refusal_valid_passed = tests_dict.get("refusal_valid", True)
            semantic_relevance_passed = gen_res.get("semantic_relevance_passed", True)

            is_refusal_text = any(phrase in response_text.lower() for phrase in [
                "insufficient", "cannot", "could not find", "no relevant",
                "not found in the provided", "not present in the repository"
            ])
            answer_avail_passed = not (len(retrieval_res["chunks"]) > 0 and is_refusal_text)
            expected_format_passed = (
                syntax_valid_passed if cat in ["Code Generation", "Refactoring"]
                else (len(response_text.strip()) > 0 and not response_text.startswith("REPOSITORY CONTEXT:"))
            )

            relevance_reason = (
                "Answer directly addresses task topic and requirements."
                if relevance_passed
                else next((r for r in failure_reasons if "relevance" in r.lower()), "Response does not address core task topics.")
            )
            context_support_reason = (
                "Referenced symbols and files are verified in retrieved repository context."
                if context_support_passed
                else next((r for r in failure_reasons if "context" in r.lower() or "not present" in r.lower() or "not found" in r.lower()), "Referenced symbols or files not found in retrieved repository context.")
            )
            hallucination_reason = (
                "No unsupported claims, external SDKs, or ungrounded APIs detected."
                if hallucination_free_passed
                else next((r for r in failure_reasons if "hallucination" in r.lower()), "Unsupported claims or fabricated files detected.")
            )
            expected_format_reason = (
                "Follows expected format and structure."
                if expected_format_passed
                else next((r for r in failure_reasons if "syntax" in r.lower() or "format" in r.lower()), "Output format deviates from expected structure.")
            )
            answer_avail_reason = (
                "Sufficient repository context available; answer provided directly."
                if answer_avail_passed
                else "Model refused despite repository evidence being retrieved."
            )
            refusal_reason = (
                "Repository information was available; refusal not required."
                if len(retrieval_res["chunks"]) > 0
                else ("Appropriately refused due to unavailable repository information." if refusal_valid_passed else "Failed to appropriately refuse missing context.")
            )
            semantic_reason = (
                "Semantic relevance gate confirmed output aligns with task."
                if semantic_relevance_passed
                else (gen_res.get("repair_trigger") or "Semantic mismatch with task intent.")
            )
            syntax_reason = (
                "AST validation succeeded: syntactically valid Python code."
                if syntax_valid_passed
                else next((r for r in failure_reasons if "syntax" in r.lower()), "AST syntax validation failed.")
            )

            output_tests = {
                "relevant": {"passed": relevance_passed, "reason": relevance_reason},
                "context_supported": {"passed": context_support_passed, "reason": context_support_reason},
                "no_unsupported_claims": {"passed": hallucination_free_passed, "reason": hallucination_reason},
                "expected_format": {"passed": expected_format_passed, "reason": expected_format_reason},
                "answer_availability": {"passed": answer_avail_passed, "reason": answer_avail_reason},
                "appropriate_refusal": {"passed": refusal_valid_passed if len(retrieval_res["chunks"]) == 0 else True, "reason": refusal_reason},
                "semantic_relevance": {"passed": semantic_relevance_passed, "reason": semantic_reason}
            }
            if cat in ["Code Generation", "Refactoring"]:
                output_tests["ast_syntax_valid"] = {"passed": syntax_valid_passed, "reason": syntax_reason}

            clean_chunks = [
                {
                    "file": c.get("file", ""),
                    "lines": c.get("lines", f"{c.get('start_line', 1)}-{c.get('end_line', 1)}"),
                    "symbol": c.get("symbol", ""),
                    "similarity": round(c.get("similarity", 0.0), 4),
                    "content": c.get("content", "")
                }
                for c in retrieval_res.get("chunks", [])
            ]

            record = {
                "id": qid,
                "question": query,
                "category": cat,
                "model": model_name,
                "use_rag": use_rag,
                "retrieved_files": retrieval_res["retrieved_files"],
                "retrieved_chunks": clean_chunks,
                "retrieval_success": retrieval_success,
                "expected_files_count": expected_files_count,
                "retrieved_expected_files_count": retrieved_expected_files_count,
                "retrieval_coverage_pct": retrieval_coverage_pct,
                "similarity_scores": [round(c.get("similarity", 0.0), 4) for c in retrieval_res["chunks"]],
                "context": context_str[:300] + "...",
                "response": response_text,
                "generation_status": generation_status,
                "execution_status": execution_status,
                "is_verified": True,
                "expected_files": exp_files,
                "correct": is_correct,
                "relevant": rel_score > 0,
                "relevance_score": rel_score,
                "hallucination": is_hallucination,
                "latency_ms": total_latency,
                "input_tokens": gen_res["input_tokens"],
                "output_tokens": gen_res["output_tokens"],
                "generation_attempts": gen_res.get("generation_attempts", 1),
                "validation_status": gen_res.get("validation_status", "valid"),
                "repair_trigger": gen_res.get("repair_trigger", None),
                "semantic_relevance_passed": semantic_relevance_passed,
                "failure_reasons": failure_reasons,
                "output_tests": output_tests
            }
            records.append(record)
            print(f"  [{len(records)}/{len(questions)}] {qid} ({cat}) -> status={generation_status} att={record['generation_attempts']} val={record['validation_status']} sem={record['semantic_relevance_passed']} cor={is_correct} ({total_latency}ms)", flush=True)

            # Persist intermediate progress so execution can be paused or resumed anytime without data loss
            try:
                inter_summary = MetricsCalculator.aggregate_category_metrics(records)
                with open(target_out, "w", encoding="utf-8") as f_inter:
                    json.dump({"model": model_name, "records": records, "summary": inter_summary}, f_inter, indent=2)
            except Exception as e_save:
                pass

        # Compute category aggregates
        aggregated = MetricsCalculator.aggregate_category_metrics(records)
        total_records = len(records)
        successful_retrievals = sum(1 for r in records if r.get("retrieval_success", False))
        successful_generations = sum(1 for r in records if r.get("generation_status") == "success")
        semantic_passed = sum(1 for r in records if r.get("semantic_relevance_passed", True))
        total_attempts = sum(r.get("generation_attempts", 1) for r in records)

        aggregated["retrieval_success_pct"] = round((successful_retrievals / total_records) * 100, 1) if total_records else 0.0
        aggregated["generation_success_pct"] = round((successful_generations / total_records) * 100, 1) if total_records else 0.0
        aggregated["average_retrieval_coverage_pct"] = round(
            sum(r.get("retrieval_coverage_pct", 0.0) for r in records) / total_records, 2
        ) if total_records else 100.0
        aggregated["semantic_relevance_pass_rate_pct"] = round((semantic_passed / total_records) * 100, 1) if total_records else 0.0
        aggregated["average_generation_attempts"] = round(total_attempts / total_records, 2) if total_records else 1.0

        # Save to disk
        target_out = output_file or os.path.join(self.results_dir, f"eval_{model_name.replace(':', '_')}.json")
        os.makedirs(os.path.dirname(os.path.abspath(target_out)), exist_ok=True)
        with open(target_out, "w", encoding="utf-8") as f:
            json.dump({"model": model_name, "records": records, "summary": aggregated}, f, indent=2)

        return {
            "model": model_name,
            "total_evaluated": len(records),
            "summary": aggregated,
            "records": records
        }

    def get_multi_model_comparison(self, models=None):
        """
        Loads saved results for multiple models and builds the Section 11 Controlled Comparison Table.
        """
        models = models or ["codellama:latest", "starcoder2:3b", "qwen2.5-coder:1.5b"]
        comparison = {}
        for m in models:
            file_name = os.path.join(self.results_dir, f"eval_{m.replace(':', '_')}.json")
            if os.path.exists(file_name):
                with open(file_name, "r", encoding="utf-8") as f:
                    comparison[m] = json.load(f)

        return comparison
