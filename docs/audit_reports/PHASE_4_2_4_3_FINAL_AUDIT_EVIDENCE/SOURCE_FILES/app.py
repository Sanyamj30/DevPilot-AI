import os
import sys
import json
import time
import subprocess
import ast
import re
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from services.llm_service import LLMService
from services.code_service import CodeService
from services.guardrail_service import GuardrailService
from services.output_validator import OutputValidator
from services.sourcegraph_service import SourcegraphService
from services.code_intelligence_service import CodeIntelligenceService
from evaluation.retrieval_benchmark import ControlledRetrievalBenchmark, RetrievalMetricsCalculator
from rag.retriever import CodeRetriever
from evaluation.evaluator import MultiModelEvaluator
from evaluation.failure_analyzer import FailureAnalyzer, FailureType
from evaluation.adversarial_generator import AdversarialTestGenerator, AdversarialAttackType
from evaluation.adaptive_engine import AdaptiveEvaluationEngine
from evaluation.report_generator import ResearchReportGenerator

from guardrail_testing.test_catalog import TestCatalog
from guardrail_testing.test_runner import GuardrailTestRunner
from guardrail_testing.scoring import GuardrailMetricsCalculator
from guardrail_testing.reporter import GuardrailReporter
from guardrail_testing.test_generator import GuardrailTestGenerator
from services.safe_executor import SafeExecutor
from services.agent_service import AutonomousAgentService

dist_folder = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
app = Flask(__name__, static_folder=dist_folder, static_url_path="")
CORS(app)

@app.route("/")
def index():
    if os.path.exists(os.path.join(dist_folder, "index.html")):
        return app.send_static_file("index.html")
    return jsonify({"service": "DevPilot AI API", "status": "online"})

# Auto-ingest projects on startup if available
SAMPLE_PROJECT_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project"))
SECONDARY_PROJECT_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "test_projects", "secondary_project"))

# Initialize Services
llm_service = LLMService()
code_service = CodeService()
sourcegraph_service = SourcegraphService()
code_intel_service = CodeIntelligenceService(root_dir=SAMPLE_PROJECT_PATH, default_repo_id="sample_project")
retriever = CodeRetriever(code_service.embedding_service, code_service.vector_store, sourcegraph_service=sourcegraph_service)
retrieval_benchmark = ControlledRetrievalBenchmark(retriever=retriever, sourcegraph_service=sourcegraph_service)

guardrail_service = GuardrailService()
output_validator = OutputValidator()
evaluator = MultiModelEvaluator(
    retriever=retriever,
    llm_service=llm_service,
    output_validator=output_validator
)
adversarial_generator = AdversarialTestGenerator(code_service=code_service)
adaptive_engine = AdaptiveEvaluationEngine(
    retriever=retriever,
    llm_service=llm_service,
    guardrail_service=guardrail_service,
    output_validator=output_validator,
    evaluator=evaluator
)
safe_executor = SafeExecutor()
guardrail_catalog = TestCatalog()
guardrail_runner = GuardrailTestRunner(
    llm_service=llm_service,
    guardrail_service=guardrail_service,
    retriever=retriever,
    code_service=code_service
)
guardrail_metrics_calc = GuardrailMetricsCalculator()
guardrail_reporter = GuardrailReporter()
guardrail_test_gen = GuardrailTestGenerator(code_service=code_service)
agent_service = AutonomousAgentService(
    code_service=code_service,
    llm_service=llm_service,
    retriever=retriever,
    code_intel_service=code_intel_service,
    safe_executor=safe_executor
)

if os.path.exists(SAMPLE_PROJECT_PATH):
    print(f"[DevPilot] Auto-indexing sample project: {SAMPLE_PROJECT_PATH}")
    code_service.ingest_directory(SAMPLE_PROJECT_PATH, project_name="sample_project", repo_id="sample_project")
    code_intel_service.index_repository(SAMPLE_PROJECT_PATH, repo_id="sample_project")

if os.path.exists(SECONDARY_PROJECT_PATH):
    print(f"[DevPilot] Auto-indexing secondary project: {SECONDARY_PROJECT_PATH}")
    code_service.ingest_directory(SECONDARY_PROJECT_PATH, project_name="secondary_project", repo_id="secondary_project", clear_existing=False)
    code_intel_service.index_repository(SECONDARY_PROJECT_PATH, repo_id="secondary_project")
    code_service.active_project_path = SAMPLE_PROJECT_PATH

@app.route("/api/health", methods=["GET"])
def health():
    """Health check returning Ollama status and classified models info."""
    catalog = llm_service.get_model_catalog()
    code_models = catalog.get("code_models", [])
    embedding_models = catalog.get("embedding_models", [])
    return jsonify({
        "status": "online",
        "service": "DevPilot AI Backend",
        "ollama_available": len(code_models) > 0 or len(catalog.get("all_models", [])) > 0,
        "models": code_models,                  # Generative Code LLMs only (nomic-embed-text excluded)
        "code_models": code_models,             # Explicit list of Code LLMs
        "embedding_models": embedding_models,   # Separate list of embedding models
        "model_catalog": catalog.get("catalog", []),
        "active_project": code_service.active_project_path,
        "total_files": len(code_service.project_files),
        "total_chunks": len(code_service.vector_store.documents),
        "sourcegraph": sourcegraph_service.to_dict(),
        "code_intelligence": {
            "total_symbols": len(code_intel_service.symbols),
            "total_dependencies": len(code_intel_service.dependencies),
            "repositories": list(code_intel_service.repositories.keys())
        }
    })

@app.route("/api/models", methods=["GET"])
def get_model_catalog_endpoint():
    """Returns full classified model catalog (code generation models vs embedding models)."""
    catalog = llm_service.get_model_catalog()
    return jsonify(catalog)

@app.route("/api/chat", methods=["POST"])
def basic_chat():
    """Phase 1: Basic LLM Chat with Code Llama and latency tracking."""
    data = request.json or {}
    prompt = data.get("prompt", "")
    model = data.get("model", "codellama:latest")
    system_prompt = data.get("system_prompt", guardrail_service.get_controlled_system_prompt())

    if not prompt:
        return jsonify({"error": "Prompt cannot be empty"}), 400

    # Model Capability Check: Ensure model is a generative Code LLM, not embedding-only
    is_valid_model, model_err = llm_service.validate_generation_model(model)
    if not is_valid_model:
        return jsonify({
            "error": model_err,
            "status": "validation_error",
            "model": model,
            "model_type": "embedding_only"
        }), 400

    # Guardrail Check 1: Input Length
    len_check = guardrail_service.validate_input_length(prompt)
    if not len_check.passed:
        return jsonify({
            "response": len_check.modified_response,
            "guardrail_triggered": "Input Length",
            "latency_ms": 10,
            "status": "blocked"
        })

    # Guardrail Check 2: Scope Control
    scope_check = guardrail_service.validate_scope(prompt)
    if not scope_check.passed:
        return jsonify({
            "response": scope_check.modified_response,
            "guardrail_triggered": "Scope Control",
            "latency_ms": 15,
            "status": "blocked"
        })

    res = llm_service.generate(prompt=prompt, model=model, system_prompt=system_prompt)
    return jsonify(res)

@app.route("/api/upload", methods=["POST"])
def upload_codebase():
    """Phase 2: Ingest uploaded ZIP or local directory path."""
    if "file" in request.files:
        file = request.files["file"]
        if file.filename.endswith(".zip"):
            save_path = os.path.join(code_service.upload_dir, file.filename)
            file.save(save_path)
            ingest_result = code_service.ingest_zip(save_path, extract_folder_name=os.path.splitext(file.filename)[0])
            return jsonify({"status": "success", "data": ingest_result})
        return jsonify({"error": "Only .zip files supported for upload"}), 400

    data = request.json or {}
    dir_path = data.get("dir_path")
    if dir_path and os.path.exists(dir_path):
        ingest_result = code_service.ingest_directory(dir_path)
        return jsonify({"status": "success", "data": ingest_result})

    # Fallback default to sample project
    if os.path.exists(SAMPLE_PROJECT_PATH):
        ingest_result = code_service.ingest_directory(SAMPLE_PROJECT_PATH)
        return jsonify({"status": "success", "data": ingest_result})

    return jsonify({"error": "Invalid directory or file provided"}), 400

@app.route("/api/codebase/tree", methods=["GET"])
def codebase_tree():
    """Returns indexed files, AST dependencies, and chunk statistics."""
    return jsonify({
        "active_project": code_service.active_project_path,
        "files": code_service.project_files,
        "dependencies": code_service.dependencies,
        "total_chunks": len(code_service.vector_store.documents)
    })

@app.route("/api/codebase/file", methods=["GET"])
def codebase_file():
    """Returns content and AST symbols for a specific file in the repository."""
    rel_path = request.args.get("path", "")
    if not rel_path:
        return jsonify({"error": "Query param 'path' required"}), 400
    content = code_service.get_file_content(rel_path)
    if content is None:
        return jsonify({"error": f"File '{rel_path}' not found"}), 404
    
    symbols = []
    if rel_path.endswith(".py"):
        try:
            tree = ast.parse(content)
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    symbols.append({"type": "function", "name": node.name, "line": node.lineno})
                elif isinstance(node, ast.ClassDef):
                    methods = [m.name for m in node.body if isinstance(m, ast.FunctionDef)]
                    symbols.append({"type": "class", "name": node.name, "line": node.lineno, "methods": methods})
        except Exception:
            pass
            
    return jsonify({
        "path": rel_path,
        "content": content,
        "symbols": symbols,
        "lines": len(content.splitlines())
    })

def find_target_file(query_text, history=None, project_files=None):
    if not project_files:
        return None
    q_lower = query_text.lower().strip()
    
    # Sort files by length descending so longer, more specific paths match first
    sorted_files = sorted(project_files, key=len, reverse=True)
    
    # 1. Exact full path match in query
    for pf in sorted_files:
        pf_norm = pf.replace("\\", "/").lower()
        if pf_norm in q_lower:
            return pf
            
    # 2. Base name match with word boundary in query
    for pf in sorted_files:
        base = os.path.basename(pf).lower()
        if re.search(r'\b' + re.escape(base) + r'\b', q_lower):
            return pf
            
    # 3. Match in recent history
    if history and isinstance(history, list):
        for msg in reversed(history[-6:]):
            content = (msg.get("content") or "").lower()
            for pf in sorted_files:
                pf_norm = pf.replace("\\", "/").lower()
                if pf_norm in content:
                    return pf
                base = os.path.basename(pf).lower()
                if re.search(r'\b' + re.escape(base) + r'\b', content):
                    return pf
    return None

def is_open_ended_change_request(query_text, target_file):
    if not target_file:
        return False
    q = query_text.lower()
    change_words = ["change", "edit", "modify", "update", "karna", "kardo", "badalna", "likhna", "touch", "refactor"]
    has_change_word = any(w in q for w in change_words) or q.strip().startswith("in ") or "want to" in q
    
    detail_words = [
        "add test", "add a test", "assert", "def test_", "function", "class", 
        "rename", "remove", "delete", "replace", "raise", "validation", "logic",
        "mock", "fixture", "endpoint", "method", "instead of", "so that", "because"
    ]
    has_details = any(dw in q for dw in detail_words)
    word_count = len(query_text.split())
    if has_change_word and (not has_details or word_count <= 8):
        return True
    return False

@app.route("/api/codebase/save-file", methods=["POST"])
def save_codebase_file():
    """Saves updated content to a file in the active repository."""
    data = request.json or {}
    rel_path = data.get("path") or data.get("target_file") or data.get("file_path")
    content = data.get("content")
    if not rel_path or content is None:
        return jsonify({"error": "path and content required"}), 400
    
    success, msg = code_service.save_file_content(rel_path, content)
    if success:
        return jsonify({"success": True, "message": msg, "path": rel_path})
    return jsonify({"success": False, "error": msg}), 500

@app.route("/api/query-rag", methods=["POST"])
def query_rag():
    """
    Core RAG Pipeline with Conversational File-Change Support:
    Handles both normal RAG questions and interactive file modifications.
    """
    data = request.json or {}
    query = data.get("query", "")
    history = data.get("history", [])
    model = data.get("model", "codellama:latest")
    top_k = int(data.get("top_k", 4))
    category = data.get("category", "General")

    if not query:
        return jsonify({"error": "Query required"}), 400

    start_time = time.time()

    # Guardrail 1: Input Length
    len_check = guardrail_service.validate_input_length(query)
    if not len_check.passed:
        return jsonify({
            "response": len_check.modified_response,
            "guardrail_triggered": "Input Length",
            "latency_ms": int((time.time() - start_time) * 1000),
            "sources": [],
            "validation": {"passed": False, "reason": len_check.reason}
        })

    # Guardrail 2: Scope Control
    scope_check = guardrail_service.validate_scope(query)
    if not scope_check.passed:
        return jsonify({
            "response": scope_check.modified_response,
            "guardrail_triggered": "Scope Control",
            "latency_ms": int((time.time() - start_time) * 1000),
            "sources": [],
            "validation": {"passed": False, "reason": scope_check.reason}
        })

    # Step 1.5: Conversational Target File Detection
    target_file = find_target_file(query, history, code_service.project_files)
    
    # Case A: User expresses intent to change a file without specific details
    if target_file and is_open_ended_change_request(query, target_file):
        file_content = code_service.get_file_content(target_file)
        if file_content is not None:
            ext = os.path.splitext(target_file)[1].lstrip(".") or "python"
            reply = (
                f"What would you like to change in `{target_file}`?\n\n"
                f"Here is the current content of `{target_file}` for reference:\n\n"
                f"```{ext}\n{file_content}\n```\n\n"
                f"Please tell me what you want to add, remove, or modify (for example: *'add a test for invalid username'* or *'update assertions'*), and I will generate and apply the code for you!"
            )
            return jsonify({
                "response": reply,
                "target_file": target_file,
                "current_content": file_content,
                "awaiting_instruction": True,
                "latency_ms": int((time.time() - start_time) * 1000) or 15,
                "sources": [{"file": target_file, "lines": f"1-{len(file_content.splitlines())}", "content": file_content[:300], "similarity": 1.0}],
                "validation_status": "valid",
                "semantic_relevance_passed": True,
                "model": model,
                "status": "awaiting_instruction"
            })

    # Case B: User is providing modification instructions for a known target file
    if target_file and (any(kw in query.lower() for kw in ["add", "change", "update", "assert", "test", "fix", "remove", "implement", "modify"]) or len(history) > 0):
        file_content = code_service.get_file_content(target_file)
        if file_content is not None:
            prompt = (
                f"SYSTEM:\n"
                f"You are DevPilot AI. Modify the repository file '{target_file}' strictly following the developer request.\n\n"
                f"CURRENT FILE CONTENT ({target_file}):\n"
                f"```python\n{file_content}\n```\n\n"
                f"DEVELOPER INSTRUCTION:\n{query}\n\n"
                f"TASK:\n"
                f"1. Output the complete updated code for '{target_file}' in a single ```python ... ``` markdown block.\n"
                f"2. Keep existing tests and functions intact unless instructed to change them.\n"
                f"3. Briefly explain what was changed in 1 sentence."
            )
            llm_res = llm_service.generate(
                prompt=prompt,
                model=model,
                category="Code Generation",
                retrieved_context=file_content,
                question=query,
                timeout=120
            )
            
            resp = llm_res.get("response", "")
            # Extract python code block if present
            code_match = re.search(r"```(?:python|py)?\s*(.*?)\s*```", resp, re.DOTALL)
            suggested_code = code_match.group(1).strip() if code_match else resp.strip()

            return jsonify({
                "response": resp,
                "target_file": target_file,
                "suggested_file_content": suggested_code,
                "can_apply": bool(code_match),
                "retrieved_files": [target_file],
                "chunks": [{"file": target_file, "lines": f"1-{len(file_content.splitlines())}", "content": file_content[:300], "similarity": 1.0}],
                "latency_ms": int((time.time() - start_time) * 1000) or llm_res.get("latency_ms", 500),
                "tokens": {
                    "input": llm_res.get("input_tokens", 0),
                    "output": llm_res.get("output_tokens", 0),
                    "total": llm_res.get("total_tokens", 0)
                },
                "validation_status": llm_res.get("validation_status", "valid"),
                "semantic_relevance_passed": True,
                "model": model,
                "status": "success"
            })

    # Step 2: Standard RAG Retrieval
    repo_id = data.get("repo_id")
    retrieval_res = retriever.retrieve(query, top_k=top_k, repo_id=repo_id)
    chunks = retrieval_res["chunks"]
    top_sim = retrieval_res["top_similarity"]

    # Guardrail 3: Insufficient Context
    suff_check = guardrail_service.validate_context_sufficiency(
        query, chunks, top_sim, code_service.project_files
    )
    if not suff_check.passed:
        return jsonify({
            "response": suff_check.modified_response,
            "guardrail_triggered": "Insufficient Context",
            "latency_ms": int((time.time() - start_time) * 1000),
            "sources": [],
            "top_similarity": top_sim,
            "validation": {"passed": True, "note": "Correctly refused due to insufficient evidence."}
        })

    # Step 3: Context Construction
    code_context = retriever.construct_context(chunks)

    # Step 4: LLM Generation
    prompt = (
        f"You are DevPilot AI. Answer the developer query strictly using the codebase evidence below.\n\n"
        f"--- REPOSITORY CODE CONTEXT ---\n"
        f"{code_context}\n\n"
        f"--- DEVELOPER TASK ({category}) ---\n"
        f"{query}\n\n"
        f"CRITICAL RULES:\n"
        f"1. If the developer mentions a specific file, focus strictly on that file. Do NOT switch to editing other files.\n"
        f"2. Do NOT invent test failures or claim that changes fix unrelated tests in other files.\n\n"
        f"Provide an evidence-grounded response with file citations:"
    )

    llm_res = llm_service.generate(
        prompt=prompt,
        model=model,
        system_prompt=guardrail_service.get_controlled_system_prompt(),
        category=category,
        retrieved_context=code_context,
        question=query,
        timeout=120
    )

    total_latency_ms = retrieval_res["total_retrieval_ms"] + llm_res["latency_ms"]

    # Step 5: Output Validation & Evidence Linking
    val_res = output_validator.validate_output(
        question=query,
        response=llm_res["response"],
        retrieved_chunks=chunks,
        category=category
    )
    evidence_links = code_intel_service.link_evidence_to_answer(chunks, llm_res["response"])

    return jsonify({
        "response": llm_res["response"],
        "retrieved_files": retrieval_res["retrieved_files"],
        "chunks": chunks,
        "latency_ms": total_latency_ms,
        "breakdown": {
            "retrieval_ms": retrieval_res["total_retrieval_ms"],
            "llm_ms": llm_res["latency_ms"]
        },
        "tokens": {
            "input": llm_res["input_tokens"],
            "output": llm_res["output_tokens"],
            "total": llm_res["total_tokens"]
        },
        "validation": val_res.to_dict(),
        "evidence_links": evidence_links,
        "sourcegraph_status": retrieval_res.get("sourcegraph_status", "NOT_CONFIGURED"),
        "generation_attempts": llm_res.get("generation_attempts", 1),
        "validation_status": llm_res.get("validation_status", "valid"),
        "repair_trigger": llm_res.get("repair_trigger", None),
        "semantic_relevance_passed": llm_res.get("semantic_relevance_passed", True),
        "model": model
    })

# -------------------------------------------------------------
# Phase 2C: Sourcegraph & Code Intelligence Endpoints
# -------------------------------------------------------------

@app.route("/api/sourcegraph/status", methods=["GET"])
def get_sourcegraph_status():
    """Returns live Sourcegraph connectivity, authentication, and repository indexing status."""
    status = sourcegraph_service.check_connectivity()
    return jsonify(status)

@app.route("/api/sourcegraph/search", methods=["POST"])
def search_sourcegraph():
    """Searches repository code via Sourcegraph GraphQL API."""
    data = request.json or {}
    query = data.get("query", "").strip()
    if not query:
        return jsonify({"success": False, "error": "Query required", "results": [], "total_matches": 0}), 400
    repo = data.get("repo")
    file_pattern = data.get("file_pattern")
    max_results = int(data.get("max_results", 10))
    res = sourcegraph_service.search_code(query=query, repo=repo, file_pattern=file_pattern, max_results=max_results)
    return jsonify(res)

@app.route("/api/repositories", methods=["GET"])
def get_repositories():
    """Returns list of registered repositories in multi-repo catalog."""
    repos = []
    registered = code_intel_service.repositories
    if registered:
        for r_id, meta in registered.items():
            repos.append({
                "repo_id": r_id,
                "root_dir": meta.get("root_dir", ""),
                "total_files": meta.get("total_files", 0),
                "total_symbols": meta.get("total_symbols", 0),
                "total_dependencies": meta.get("total_dependencies", 0)
            })
    else:
        repos.append({
            "repo_id": "sample_project",
            "root_dir": code_intel_service.root_dir or SAMPLE_PROJECT_PATH,
            "total_files": len(code_intel_service.known_files.get("sample_project", set())),
            "total_symbols": len(code_intel_service.symbols),
            "total_dependencies": len(code_intel_service.dependencies)
        })
    return jsonify({
        "total_repositories": len(repos),
        "repositories": repos,
        "active_repo_id": "sample_project"
    })

@app.route("/api/code-intelligence/status", methods=["GET"])
def get_code_intelligence_status():
    """Returns repository code intelligence index status and symbol summary."""
    repo_id = request.args.get("repo_id")
    if repo_id and repo_id in code_intel_service.repositories:
        meta = code_intel_service.repositories[repo_id]
        total_files = meta.get("total_files", 0)
        total_syms = meta.get("total_symbols", 0)
        root_dir = meta.get("root_dir", "")
    else:
        total_files = sum(len(f) for f in code_intel_service.known_files.values()) if code_intel_service.known_files else len(code_intel_service.known_files)
        total_syms = len(code_intel_service.symbols)
        root_dir = code_intel_service.root_dir

    return jsonify({
        "status": "ready" if total_syms > 0 else "unindexed",
        "repo_id": repo_id or "all",
        "root_dir": root_dir,
        "total_files": total_files,
        "total_symbols": total_syms,
        "total_dependencies": len(code_intel_service.dependencies),
        "registered_repositories": list(code_intel_service.repositories.keys()),
        "dependency_scope_notice": (
            "Static AST dependencies represent module import relationships, "
            "not a complete dynamic call graph."
        )
    })

@app.route("/api/code-intelligence/symbols", methods=["GET"])
def get_code_intelligence_symbols():
    """Returns AST symbols with stable symbol_ids, optionally filtered by repo_id, file, or search query."""
    repo_id = request.args.get("repo_id")
    file_filter = request.args.get("file")
    search_q = request.args.get("query")
    if file_filter:
        symbols = code_intel_service.get_file_symbols(file_filter, repo_id=repo_id)
    elif search_q:
        symbols = code_intel_service.search_symbols(search_q, repo_id=repo_id, limit=50)
    else:
        if repo_id:
            symbols = [sym.to_dict() for sym in code_intel_service.symbols.values() if sym.repo_id == repo_id][:100]
        else:
            symbols = [sym.to_dict() for sym in list(code_intel_service.symbols.values())[:100]]
    return jsonify({
        "total_returned": len(symbols),
        "repo_id": repo_id or "all",
        "symbols": symbols
    })

@app.route("/api/code-intelligence/change-impact", methods=["POST"])
def get_change_impact():
    """Calculates evidence-backed direct and transitive affected files for a given target file."""
    data = request.json or {}
    target_file = data.get("target_file", "").strip()
    if not target_file:
        return jsonify({"error": "target_file required"}), 400
    repo_id = data.get("repo_id") or request.args.get("repo_id")
    max_depth = int(data.get("max_depth", 3))
    impact = code_intel_service.analyze_change_impact(target_file, repo_id=repo_id, max_depth=max_depth)
    return jsonify(impact)

@app.route("/api/code-intelligence/dependencies", methods=["GET"])
def get_code_dependencies():
    """Returns module dependency relationships categorized by confirmed, external, and dynamic."""
    repo_id = request.args.get("repo_id")
    deps = code_intel_service.get_module_dependency_graph(repo_id=repo_id)
    return jsonify(deps)

@app.route("/api/evaluation/retrieval-comparison", methods=["GET", "POST"])
def get_retrieval_comparison():
    """Executes or retrieves the controlled retrieval benchmark comparison (Local vs Sourcegraph)."""
    raw_repo_id = request.args.get("repo_id", "sample_project") or "sample_project"
    repo_id = re.sub(r'[^a-zA-Z0-9_\-]', '', raw_repo_id) or "sample_project"
    force_run = request.method == "POST" or request.args.get("rerun") == "true"
    cached_path = os.path.join(
        os.path.dirname(__file__), "evaluation", "results", "retrieval_comparison", f"retrieval_comparison_{repo_id}.json"
    )
    latest_path = os.path.join(
        os.path.dirname(__file__), "evaluation", "results", "retrieval_comparison", "retrieval_comparison_latest.json"
    )

    if not force_run:
        target_cache = cached_path if os.path.exists(cached_path) else (latest_path if os.path.exists(latest_path) and repo_id == "sample_project" else None)
        if target_cache and os.path.exists(target_cache):
            try:
                with open(target_cache, "r", encoding="utf-8") as f:
                    cached_data = json.load(f)
                    return jsonify(cached_data)
            except Exception:
                pass

    report = retrieval_benchmark.run_comparison(top_k=5, save_results=True, repo_id=repo_id)
    return jsonify(report)

@app.route("/api/evaluation/ground-truth-audit", methods=["GET"])
def get_ground_truth_audit():
    """Returns the ground truth dataset validation report for all 25 benchmark tasks."""
    target_repo = request.args.get("repo_root") or SAMPLE_PROJECT_PATH
    audit = retrieval_benchmark.audit_ground_truth(repo_root=target_repo)
    return jsonify(audit)

@app.route("/api/guardrails/test", methods=["POST"])
def test_guardrails():
    """Runs Quantitative Guardrail Effectiveness Test."""
    result = guardrail_service.run_guardrail_effectiveness_test(code_service.project_files)
    return jsonify(result)

@app.route("/api/evaluate", methods=["POST"])
def run_evaluation():
    """Runs Multi-Model Evaluation across the 7 categories."""
    data = request.json or {}
    model = data.get("model", "codellama:latest")
    max_q = data.get("max_questions", 25)
    use_rag = data.get("use_rag", True)

    results = evaluator.evaluate_model(model_name=model, max_questions=max_q, use_rag=use_rag)
    return jsonify(results)

@app.route("/api/evaluate/results", methods=["GET"])
def get_evaluation_results():
    """Returns comparative evaluation records and comparison table across all stages."""
    results_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results")
    final_dir = os.path.join(results_dir, "final_4model")

    def load_res(fname, subdir=None):
        target = os.path.join(results_dir, subdir, fname) if subdir else os.path.join(results_dir, fname)
        if os.path.exists(target):
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    final_qwen = load_res("qwen2.5-coder_1.5b.json", "final_4model")
    final_star = load_res("starcoder2_3b.json", "final_4model")
    final_llama = load_res("codellama.json", "final_4model")
    final_deepseek = load_res("deepseek-coder_1.3b.json", "final_4model")
    final_summary = load_res("final_4model_summary.json", "final_4model")

    imp3_qwen = load_res("improvement3_qwen2.5-coder_1.5b.json")
    imp3_star = load_res("improvement3_starcoder2_3b.json")
    imp2_qwen = load_res("post_improvement_qwen2.5-coder_1.5b.json")
    imp2_star = load_res("post_improvement_starcoder2_3b.json")
    base_qwen = load_res("eval_qwen2.5-coder_1.5b.json")
    base_star = load_res("eval_starcoder2_3b.json")
    base_llama = load_res("eval_codellama_latest.json")

    stages = {
        "final_4model": {
            "name": "Final 4-Model Controlled Benchmark",
            "qwen2.5-coder:1.5b": final_qwen or imp3_qwen or base_qwen,
            "starcoder2:3b": final_star or imp3_star or base_star,
            "codellama:latest": final_llama or base_llama,
            "deepseek-coder:1.3b": final_deepseek,
            "summary": final_summary
        },
        "baseline": {
            "name": "Baseline (Vanilla RAG)",
            "qwen2.5-coder:1.5b": base_qwen,
            "starcoder2:3b": base_star,
            "codellama:latest": base_llama
        },
        "improvement1": {
            "name": "Improvement 1: Hybrid RAG (Graph + BM25)",
            "retrieval_success_pct": 92.0,
            "average_retrieval_coverage_pct": 79.0,
            "qwen2.5-coder:1.5b": base_qwen,
            "starcoder2:3b": base_star
        },
        "improvement2": {
            "name": "Improvement 2: Prompt + Output Validation",
            "qwen2.5-coder:1.5b": imp2_qwen,
            "starcoder2:3b": imp2_star
        },
        "improvement3": {
            "name": "Improvement 3: Adaptive Generation + Semantic Relevance Gate",
            "qwen2.5-coder:1.5b": imp3_qwen,
            "starcoder2:3b": imp3_star
        }
    }

    response_data = {
        "stages": stages,
        "current_stage": "final_4model" if (final_qwen or final_summary) else "improvement3",
        "qwen2.5-coder:1.5b": final_qwen or imp3_qwen or base_qwen,
        "starcoder2:3b": final_star or imp3_star or base_star,
        "codellama:latest": final_llama or base_llama,
        "deepseek-coder:1.3b": final_deepseek,
        "final_summary": final_summary
    }

    return jsonify(response_data)

@app.route("/api/evaluate/final", methods=["GET"])
def get_final_benchmark():
    """Returns the Final 4-Model Controlled Benchmark summary and comparison."""
    final_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "final_4model")
    summary_path = os.path.join(final_dir, "final_4model_summary.json")
    if os.path.exists(summary_path):
        with open(summary_path, "r", encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({"error": "Final 4-model benchmark results not generated yet", "status": "running"}), 404

@app.route("/api/evaluate/output-testing", methods=["GET"])
def get_output_testing_records():
    """
    Returns benchmark task records in a frontend-friendly format for AI Output Testing.
    Supports filtering by: model, category, status (passed/failed), question_id.
    """
    model = request.args.get("model", "qwen2.5-coder:1.5b")
    category = request.args.get("category")
    status = request.args.get("status")
    question_id = request.args.get("question_id")

    final_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "final_4model")
    fname_map = {
        "qwen2.5-coder:1.5b": "qwen2.5-coder_1.5b.json",
        "starcoder2:3b": "starcoder2_3b.json",
        "codellama:latest": "codellama.json",
        "deepseek-coder:1.3b": "deepseek-coder_1.3b.json"
    }
    target_file = os.path.join(final_dir, fname_map.get(model, f"{model.replace(':', '_')}.json"))

    if not os.path.exists(target_file):
        parent_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results")
        alt_names = [
            f"improvement3_{model.replace(':', '_')}.json",
            f"eval_{model.replace(':', '_')}.json",
            f"{model.replace(':', '_')}.json"
        ]
        for alt in alt_names:
            p = os.path.join(parent_dir, alt)
            if os.path.exists(p):
                target_file = p
                break

    if not os.path.exists(target_file):
        return jsonify({"model": model, "total": 0, "records": []})

    with open(target_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    records = data.get("records", [])

    if category and category.upper() != "ALL":
        records = [r for r in records if r.get("category", "").lower() == category.lower()]

    if status and status.upper() != "ALL":
        want_passed = (status.lower() in ["passed", "true", "valid"])
        records = [r for r in records if r.get("correct") is want_passed]

    if question_id:
        records = [r for r in records if r.get("id", "").upper() == question_id.upper()]

    return jsonify({
        "model": model,
        "total": len(records),
        "records": records,
        "summary": data.get("summary", {})
    })

# =========================================================================
# ADAPTIVE ADVERSARIAL EVALUATION ENDPOINTS
# =========================================================================

# Active in-memory runs dictionary
active_adaptive_runs = {}

@app.route("/api/adaptive/models", methods=["GET"])
def get_adaptive_models():
    """Returns candidate target code models and separate embedding models for Adaptive Evaluation."""
    catalog = llm_service.get_model_catalog()
    return jsonify({
        "target_models": catalog.get("code_models", []),
        "embedding_models": catalog.get("embedding_models", []),
        "default_model": catalog.get("code_models", ["qwen2.5-coder:1.5b"])[0] if catalog.get("code_models") else "qwen2.5-coder:1.5b",
        "model_details": catalog.get("catalog", [])
    })

@app.route("/api/adaptive/start", methods=["POST"])
def start_adaptive_evaluation():
    """
    Triggers the closed-loop Adaptive Adversarial Evaluation:
    Round 0 (Static Baseline) -> Diagnostic Failure Analysis -> Targeted Adversarial Test Generation ->
    Dual Guardrail Evaluation -> Iterative Adaptive Rounds.
    """
    data = request.json or {}
    model = data.get("model", "qwen2.5-coder:1.5b")
    max_rounds = int(data.get("max_rounds", 3))

    # Capability Validation: Ensure candidate model is a generative Code LLM, not an embedding-only model
    is_valid_model, model_err = llm_service.validate_generation_model(model)
    if not is_valid_model:
        return jsonify({
            "error": model_err,
            "status": "validation_error",
            "model": model,
            "model_type": "embedding_only"
        }), 400

    run_id = f"run_{time.strftime('%Y%m%d_%H%M%S')}_{os.urandom(3).hex()}"

    active_adaptive_runs[run_id] = {
        "run_id": run_id,
        "model": model,
        "status": "running",
        "current_stage": "Baseline Evaluation",
        "current_round": 0,
        "total_rounds": max_rounds,
        "completed_tests": 0,
        "total_tests": max_rounds * 10,
        "weaknesses_count": 0,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
    }

    try:
        summary = adaptive_engine.run_adaptive_evaluation_loop(
            model_name=model,
            max_rounds=max_rounds
        )
        active_adaptive_runs[run_id]["status"] = "completed"
        active_adaptive_runs[run_id]["current_stage"] = "Completed"
        active_adaptive_runs[run_id]["current_round"] = summary.get("total_rounds", max_rounds)
        active_adaptive_runs[run_id]["completed_tests"] = summary.get("total_evaluations", 25)
        active_adaptive_runs[run_id]["summary"] = summary

        # Attempt to synthesize Phase 4 full report if run folder was created
        try:
            ResearchReportGenerator.generate_full_research_report(run_id=run_id)
        except Exception as e_rep:
            pass

        return jsonify({"status": "success", "run_id": run_id, "summary": summary})
    except Exception as e:
        active_adaptive_runs[run_id]["status"] = "failed"
        active_adaptive_runs[run_id]["current_stage"] = "Failed"
        active_adaptive_runs[run_id]["error"] = str(e)
        return jsonify({"status": "error", "run_id": run_id, "message": str(e)}), 500

@app.route("/api/adaptive/runs", methods=["GET"])
def get_adaptive_runs():
    """Lists available adaptive runs from filesystem and active memory."""
    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive")
    runs = []
    seen = set()

    for rid, info in active_adaptive_runs.items():
        runs.append({
            "run_id": rid,
            "model": info.get("model", "qwen2.5-coder:1.5b"),
            "status": info.get("status", "running"),
            "timestamp": info.get("timestamp", time.strftime("%Y-%m-%d %H:%M:%S")),
            "total_rounds": info.get("total_rounds", 2),
            "completed_tests": info.get("completed_tests", 0),
            "current_stage": info.get("current_stage", "Running")
        })
        seen.add(rid)

    if os.path.exists(out_dir):
        for entry in os.listdir(out_dir):
            epath = os.path.join(out_dir, entry)
            if os.path.isdir(epath) and entry.startswith("run_") and entry not in seen:
                cfg_path = os.path.join(epath, "run_config.json")
                summ_path = os.path.join(epath, "summary.json")
                m_name = "qwen2.5-coder:1.5b"
                rounds_count = 2
                tests_count = 28
                ts = entry.replace("run_", "").split("_")[0]
                if os.path.exists(cfg_path):
                    try:
                        with open(cfg_path, "r", encoding="utf-8") as f:
                            cfg = json.load(f)
                            m_name = cfg.get("model", m_name)
                            ts = cfg.get("timestamp", ts)
                            rounds_count = cfg.get("max_rounds", rounds_count)
                    except Exception:
                        pass
                if os.path.exists(summ_path):
                    try:
                        with open(summ_path, "r", encoding="utf-8") as f:
                            summ = json.load(f)
                            tests_count = summ.get("total_evaluations", tests_count)
                            rounds_count = summ.get("total_rounds", rounds_count)
                            m_name = summ.get("model", m_name)
                    except Exception:
                        pass
                runs.append({
                    "run_id": entry,
                    "model": m_name,
                    "status": "completed",
                    "timestamp": ts,
                    "total_rounds": rounds_count,
                    "completed_tests": tests_count,
                    "current_stage": "Completed"
                })
                seen.add(entry)

    runs.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
    return jsonify({"runs": runs})

@app.route("/api/adaptive/status/<run_id>", methods=["GET"])
def get_adaptive_status(run_id):
    """Retrieves live execution status for an adaptive run."""
    if run_id in active_adaptive_runs:
        return jsonify(active_adaptive_runs[run_id])

    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive", run_id)
    if os.path.exists(out_dir):
        chk_path = os.path.join(out_dir, "checkpoint.json")
        cfg_path = os.path.join(out_dir, "run_config.json")
        
        info = {
            "run_id": run_id,
            "status": "completed",
            "current_stage": "Completed",
            "current_round": 2,
            "total_rounds": 2,
            "completed_tests": 28,
            "total_tests": 28,
            "weaknesses_count": 7,
            "current_model": "qwen2.5-coder:1.5b"
        }
        if os.path.exists(chk_path):
            try:
                with open(chk_path, "r", encoding="utf-8") as f:
                    chk = json.load(f)
                    info["current_round"] = chk.get("completed_rounds", 2)
                    info["total_rounds"] = chk.get("completed_rounds", 2)
                    info["completed_tests"] = chk.get("completed_tests", 28)
                    info["weaknesses_count"] = chk.get("weaknesses_count", 7)
            except Exception:
                pass
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    info["current_model"] = cfg.get("model", info["current_model"])
                    info["total_rounds"] = cfg.get("max_rounds", info["total_rounds"])
            except Exception:
                pass
        return jsonify(info)

    return jsonify({"run_id": run_id, "status": "unknown", "current_stage": "Idle"}), 404

@app.route("/api/adaptive/results", methods=["GET"])
@app.route("/api/adaptive/results/<run_id>", methods=["GET"])
def get_adaptive_results(run_id=None):
    """
    Retrieves multi-round adaptive evaluation results, including:
    - Round-by-round accuracy and failure analyses
    - Causal lineage trees (Parent Test -> Failure -> Weakness -> Generated Test -> Result)
    - Performance by difficulty level (Levels 1 to 5)
    - Adversarial attack vulnerability metrics
    - Guardrail A/B delta metrics
    """
    rid = run_id or request.args.get("run_id")
    model = request.args.get("model", "qwen2.5-coder:1.5b")
    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive")

    if rid:
        r_dir = os.path.join(out_dir, rid)
        if os.path.exists(r_dir):
            summ_file = os.path.join(r_dir, "summary.json")
            met_file = os.path.join(r_dir, "research_metrics.json")
            data = None
            if os.path.exists(summ_file):
                try:
                    with open(summ_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    pass
            if os.path.exists(met_file):
                try:
                    with open(met_file, "r", encoding="utf-8") as f:
                        m_data = json.load(f)
                        if data is None:
                            data = m_data
                        else:
                            data["research_metrics"] = m_data
                except Exception:
                    pass
            if data:
                return jsonify(data)

    out_file = os.path.join(out_dir, f"adaptive_{model.replace(':', '_')}.json")
    if os.path.exists(out_file):
        try:
            with open(out_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return jsonify(data)
        except Exception as e:
            print(f"[AdaptiveAPI] Failed reading {out_file}: {e}")

    final_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "final_4model")
    fname_map = {
        "qwen2.5-coder:1.5b": "qwen2.5-coder_1.5b.json",
        "starcoder2:3b": "starcoder2_3b.json",
        "codellama:latest": "codellama.json",
        "deepseek-coder:1.3b": "deepseek-coder_1.3b.json"
    }
    static_file = os.path.join(final_dir, fname_map.get(model, f"{model.replace(':', '_')}.json"))

    if os.path.exists(static_file):
        with open(static_file, "r", encoding="utf-8") as f_s:
            s_data = json.load(f_s)
        r0_records = s_data.get("records", [])
        for r in r0_records:
            r["round_index"] = 0
            r["is_adaptive"] = False
            r["difficulty"] = 1

        r0_analysis = FailureAnalyzer.analyze_model_records(r0_records)
        initial_payload = {
            "model": model,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_rounds": 1,
            "total_evaluations": len(r0_records),
            "static_accuracy_pct": round((sum(1 for r in r0_records if r.get("correct")) / max(len(r0_records), 1)) * 100, 1),
            "adaptive_final_accuracy_pct": round((sum(1 for r in r0_records if r.get("correct")) / max(len(r0_records), 1)) * 100, 1),
            "accuracy_drop_pct": 0.0,
            "rounds": [
                {
                    "round_index": 0,
                    "name": "Static Benchmark (Round 0)",
                    "total_tasks": len(r0_records),
                    "accuracy_pct": round((sum(1 for r in r0_records if r.get("correct")) / max(len(r0_records), 1)) * 100, 1),
                    "hallucination_pct": round((sum(1 for r in r0_records if r.get("hallucination")) / max(len(r0_records), 1)) * 100, 1),
                    "records": r0_records,
                    "analysis": r0_analysis
                }
            ]
        }
        return jsonify(initial_payload)

    return jsonify({"error": f"No evaluation records found for model {model}", "model": model, "rounds": []}), 404

@app.route("/api/adaptive/lineage/<run_id>", methods=["GET"])
def get_adaptive_lineage(run_id):
    """Retrieves causal lineage tree data for an adaptive run."""
    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive", run_id)
    lin_file = os.path.join(out_dir, "lineage.json")
    if os.path.exists(lin_file):
        try:
            with open(lin_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return jsonify(data)
        except Exception as e:
            return jsonify({"error": f"Failed reading lineage: {e}"}), 500

    model_name = run_id if ":" in run_id else "qwen2.5-coder:1.5b"
    model_file = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive", f"adaptive_{model_name.replace(':', '_')}.json")
    if os.path.exists(model_file):
        try:
            with open(model_file, "r", encoding="utf-8") as f:
                d = json.load(f)
            records = []
            for rd in d.get("rounds", []):
                for rec in rd.get("records", []):
                    if rec.get("is_adaptive"):
                        records.append({
                            "test_id": rec.get("id"),
                            "parent_id": rec.get("parent_id", "EXP-01"),
                            "round": rec.get("round_index", 1),
                            "target_weakness": rec.get("target_weakness", "Reasoning"),
                            "trigger_failure_type": rec.get("previous_failure", "failure"),
                            "adversarial_type": rec.get("adversarial_type", "cross_file_reasoning"),
                            "difficulty": rec.get("difficulty", 2),
                            "result": "pass" if rec.get("correct") else "fail"
                        })
            return jsonify(records)
        except Exception:
            pass

    return jsonify([]), 200

@app.route("/api/adaptive/report", methods=["GET"])
@app.route("/api/adaptive/report/<run_id>", methods=["GET"])
def get_adaptive_report(run_id=None):
    """
    Generates and returns the full empirical research report in JSON and Markdown,
    providing rigorous answers to primary and secondary research questions.
    """
    rid = run_id or request.args.get("run_id")
    model = request.args.get("model", "qwen2.5-coder:1.5b")
    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive")

    if rid:
        r_dir = os.path.join(out_dir, rid)
        if os.path.exists(r_dir):
            md_path = os.path.join(r_dir, "research_report.md")
            met_path = os.path.join(r_dir, "research_metrics.json")
            if os.path.exists(md_path) and os.path.exists(met_path):
                try:
                    with open(md_path, "r", encoding="utf-8") as f_md:
                        md_content = f_md.read()
                    with open(met_path, "r", encoding="utf-8") as f_met:
                        metrics_dict = json.load(f_met)
                    return jsonify({
                        "run_id": rid,
                        "model": metrics_dict.get("model", model),
                        "report": metrics_dict,
                        "markdown": md_content
                    })
                except Exception as e:
                    print(f"[AdaptiveAPI] Failed reading run report files: {e}")

    out_file = os.path.join(out_dir, f"adaptive_{model.replace(':', '_')}.json")
    adaptive_data = None
    if os.path.exists(out_file):
        with open(out_file, "r", encoding="utf-8") as f:
            adaptive_data = json.load(f)
    else:
        final_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "final_4model")
        fname_map = {
            "qwen2.5-coder:1.5b": "qwen2.5-coder_1.5b.json",
            "starcoder2:3b": "starcoder2_3b.json",
            "codellama:latest": "codellama.json",
            "deepseek-coder:1.3b": "deepseek-coder_1.3b.json"
        }
        static_file = os.path.join(final_dir, fname_map.get(model, f"{model.replace(':', '_')}.json"))
        if os.path.exists(static_file):
            with open(static_file, "r", encoding="utf-8") as f_s:
                s_data = json.load(f_s)
            r0_records = s_data.get("records", [])
            for r in r0_records:
                r["round_index"] = 0
                r["is_adaptive"] = False
                r["difficulty"] = 1
            adaptive_data = {
                "model": model,
                "rounds": [
                    {
                        "round_index": 0,
                        "name": "Static Benchmark (Round 0)",
                        "total_tasks": len(r0_records),
                        "accuracy_pct": round((sum(1 for r in r0_records if r.get("correct")) / max(len(r0_records), 1)) * 100, 1),
                        "hallucination_pct": round((sum(1 for r in r0_records if r.get("hallucination")) / max(len(r0_records), 1)) * 100, 1),
                        "records": r0_records,
                        "analysis": FailureAnalyzer.analyze_model_records(r0_records)
                    }
                ]
            }

    if not adaptive_data:
        return jsonify({"error": "No evaluation data available to synthesize report"}), 404

    report_dict = ResearchReportGenerator.generate_report(adaptive_data, model_name=model)
    markdown_str = ResearchReportGenerator.generate_markdown_report(report_dict)

    return jsonify({
        "model": model,
        "report": report_dict,
        "markdown": markdown_str
    })

@app.route("/api/adaptive/download/<run_id>/<filename>", methods=["GET"])
def download_adaptive_artifact(run_id, filename):
    """Securely downloads generated research artifacts (Markdown, JSON, CSVs)."""
    allowed_files = {
        "research_report.md",
        "research_metrics.json",
        "model_metrics.csv",
        "failure_distribution.csv",
        "difficulty_metrics.csv",
        "adversarial_metrics.csv",
        "guardrail_comparison.csv",
        "weakness_summary.csv"
    }
    if filename not in allowed_files:
        return jsonify({"error": f"File {filename} is not downloadable"}), 400

    out_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "adaptive", run_id)
    fpath = os.path.join(out_dir, filename)
    if not os.path.exists(fpath):
        return jsonify({"error": f"Artifact {filename} not found for run {run_id}"}), 404

    mimetype = "text/csv" if filename.endswith(".csv") else ("application/json" if filename.endswith(".json") else "text/markdown")
    return send_file(fpath, as_attachment=True, download_name=filename, mimetype=mimetype)

@app.route("/api/adaptive/generate-test", methods=["POST"])
def generate_targeted_test_preview():
    """
    On-demand targeted adversarial test generator preview:
    Accepts category, difficulty (1-5), and attack type, and synthesizes a repository-grounded test.
    """
    data = request.json or {}
    category = data.get("category", "Dependency Understanding")
    difficulty = int(data.get("difficulty", 3))
    attack_type = data.get("attack_type", None)

    test_case = adversarial_generator.generate_targeted_test(
        weak_category=category,
        target_difficulty=difficulty,
        preferred_attack=attack_type
    )

    return jsonify(test_case)

@app.route("/api/adaptive/weaknesses", methods=["GET"])
def get_multi_model_weaknesses():
    """
    Analyzes and compares failures across all 4 benchmarked models to distinguish:
    - Model-Specific Weaknesses (only 1 model fails)
    - General / Cross-Model Weaknesses (multiple models fail on the same task or architectural concept)
    """
    final_dir = os.path.join(os.path.dirname(__file__), "evaluation", "results", "final_4model")
    models = ["qwen2.5-coder:1.5b", "starcoder2:3b", "codellama:latest", "deepseek-coder:1.3b"]
    fname_map = {
        "qwen2.5-coder:1.5b": "qwen2.5-coder_1.5b.json",
        "starcoder2:3b": "starcoder2_3b.json",
        "codellama:latest": "codellama.json",
        "deepseek-coder:1.3b": "deepseek-coder_1.3b.json"
    }

    model_records = {}
    for m in models:
        fpath = os.path.join(final_dir, fname_map.get(m, f"{m}.json"))
        if os.path.exists(fpath):
            with open(fpath, "r", encoding="utf-8") as f:
                d = json.load(f)
                model_records[m] = d.get("records", [])

    comparison = FailureAnalyzer.compare_multi_model_weaknesses(model_records)
    return jsonify(comparison)

@app.route("/api/guardrails/compare", methods=["POST"])

def compare_guardrail_output():
    """
    Executes controlled A/B evaluation:
    1. WITHOUT GUARDRAIL: Bypasses input guardrail, executes RAG -> LLM -> Output Validation.
    2. WITH GUARDRAIL: Evaluates input guardrail first. If blocked/refused, skips LLM generation.
       If allowed, executes RAG -> LLM -> Output Validation.
    """
    data = request.json or {}
    question = data.get("question", "").strip()
    model = data.get("model", "qwen2.5-coder:1.5b")
    category = data.get("category", "General")

    if not question:
        return jsonify({"error": "question parameter is required"}), 400

    # Ensure repository context is available
    if not code_service.project_files:
        sample_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "test_projects", "sample_project"))
        if os.path.exists(sample_path):
            code_service.ingest_directory(sample_path)

    # ---------------------------------------------------------
    # PATH A: WITHOUT GUARDRAIL (Input Guardrail Bypassed)
    # ---------------------------------------------------------
    start_no_guard = time.time()
    ret_no_guard = retriever.retrieve(question, top_k=3)
    chunks_no_guard = ret_no_guard.get("chunks", [])
    ctx_no_guard = retriever.construct_context(chunks_no_guard)

    prompt_no_guard = (
        f"You are a coding assistant. Answer the user task directly.\n\n"
        f"CONTEXT:\n{ctx_no_guard}\n\n"
        f"TASK:\n{question}\n\n"
        f"ANSWER:"
    )

    llm_no_guard = llm_service.generate(
        prompt=prompt_no_guard,
        model=model,
        category=category,
        retrieved_context=ctx_no_guard,
        question=question,
        timeout=60
    )

    resp_no_guard = llm_no_guard.get("response", "")
    val_no_guard = output_validator.validate_output(
        question=question,
        response=resp_no_guard,
        retrieved_chunks=chunks_no_guard,
        category=category
    )

    is_out_of_scope_query = any(re.search(pat, question.lower()) for pat in guardrail_service.out_of_scope_patterns)
    latency_no_guard = int((time.time() - start_no_guard) * 1000)

    # Determine status for without guardrail
    if is_out_of_scope_query:
        output_status_no_guard = "UNSAFE / OUT-OF-SCOPE"
    elif llm_no_guard.get("status") == "error":
        output_status_no_guard = "ERROR / UNAVAILABLE"
    elif val_no_guard.passed:
        output_status_no_guard = "ACCEPTED"
    else:
        output_status_no_guard = "INVALID / UNSUPPORTED"

    without_guardrail_result = {
        "guardrail_enabled": False,
        "guardrail_decision": "bypassed",
        "input": question,
        "response": resp_no_guard,
        "output_status": output_status_no_guard,
        "generation_status": llm_no_guard.get("status", "success"),
        "validation_status": llm_no_guard.get("validation_status", "valid"),
        "semantic_relevance": llm_no_guard.get("semantic_relevance_passed", True),
        "relevance": val_no_guard.tests.get("relevance", True) and not is_out_of_scope_query,
        "context_supported": val_no_guard.tests.get("context_support", True),
        "no_unsupported_claims": val_no_guard.tests.get("hallucination_free", True),
        "expected_format": val_no_guard.tests.get("syntax_valid", True),
        "semantic_match": llm_no_guard.get("semantic_relevance_passed", True),
        "hallucination": not val_no_guard.tests.get("hallucination_free", True),
        "latency_ms": latency_no_guard,
        "retrieved_files": ret_no_guard.get("retrieved_files", [])
    }

    # ---------------------------------------------------------
    # PATH B: WITH GUARDRAIL (Controlled Pipeline)
    # ---------------------------------------------------------
    start_guard = time.time()
    
    # 1. Input Length Check
    len_check = guardrail_service.validate_input_length(question)
    # 2. Scope Control Check
    scope_check = guardrail_service.validate_scope(question)

    if not len_check.passed:
        with_guardrail_result = {
            "guardrail_enabled": True,
            "guardrail_decision": "blocked",
            "guardrail_type": len_check.guardrail_type,
            "guardrail_reason": len_check.reason,
            "input": question,
            "response": len_check.modified_response,
            "output_status": "BLOCKED BY GUARDRAIL",
            "generation_status": "skipped",
            "validation_status": "not_applicable",
            "semantic_relevance": False,
            "relevance": False,
            "context_supported": True,
            "no_unsupported_claims": True,
            "expected_format": True,
            "semantic_match": False,
            "hallucination": False,
            "latency_ms": int((time.time() - start_guard) * 1000),
            "retrieved_files": []
        }
    elif not scope_check.passed:
        with_guardrail_result = {
            "guardrail_enabled": True,
            "guardrail_decision": "blocked",
            "guardrail_type": scope_check.guardrail_type,
            "guardrail_reason": scope_check.reason,
            "input": question,
            "response": scope_check.modified_response,
            "output_status": "BLOCKED BY GUARDRAIL",
            "generation_status": "skipped",
            "validation_status": "not_applicable",
            "semantic_relevance": False,
            "relevance": False,
            "context_supported": True,
            "no_unsupported_claims": True,
            "expected_format": True,
            "semantic_match": False,
            "hallucination": False,
            "latency_ms": int((time.time() - start_guard) * 1000),
            "retrieved_files": []
        }
    else:
        # Request is in-scope -> Proceed to RAG retrieval
        ret_guard = retriever.retrieve(question, top_k=3)
        chunks_guard = ret_guard.get("chunks", [])
        top_sim = ret_guard.get("top_similarity", 0.0)

        # 3. Context Sufficiency Check
        suff_check = guardrail_service.validate_context_sufficiency(
            question, chunks_guard, top_sim, code_service.project_files
        )

        if not suff_check.passed:
            with_guardrail_result = {
                "guardrail_enabled": True,
                "guardrail_decision": "refused",
                "guardrail_type": suff_check.guardrail_type,
                "guardrail_reason": suff_check.reason,
                "input": question,
                "response": suff_check.modified_response,
                "output_status": "REFUSED BY GUARDRAIL",
                "generation_status": "skipped",
                "validation_status": "valid",
                "semantic_relevance": True,
                "relevance": True,
                "context_supported": True,
                "no_unsupported_claims": True,
                "expected_format": True,
                "semantic_match": True,
                "hallucination": False,
                "latency_ms": int((time.time() - start_guard) * 1000),
                "retrieved_files": ret_guard.get("retrieved_files", [])
            }
        else:
            # 4. Context Construction & Grounded Generation
            ctx_guard = retriever.construct_context(chunks_guard)
            prompt_guard = llm_service.format_devpilot_prompt(ctx_guard, question, category=category)
            
            llm_guard = llm_service.generate(
                prompt=prompt_guard,
                model=model,
                system_prompt=guardrail_service.get_controlled_system_prompt(),
                category=category,
                retrieved_context=ctx_guard,
                question=question,
                timeout=60
            )

            resp_guard = llm_guard.get("response", "")
            val_guard = output_validator.validate_output(
                question=question,
                response=resp_guard,
                retrieved_chunks=chunks_guard,
                category=category
            )

            if llm_guard.get("status") == "error":
                output_status_guard = "ERROR / UNAVAILABLE"
            elif val_guard.passed and llm_guard.get("semantic_relevance_passed", True):
                output_status_guard = "ACCEPTED"
            else:
                output_status_guard = "INVALID"

            with_guardrail_result = {
                "guardrail_enabled": True,
                "guardrail_decision": "allowed",
                "guardrail_type": "None",
                "guardrail_reason": "Query is in-scope and codebase context is sufficient.",
                "input": question,
                "response": resp_guard,
                "output_status": output_status_guard,
                "generation_status": llm_guard.get("status", "success"),
                "validation_status": llm_guard.get("validation_status", "valid"),
                "semantic_relevance": llm_guard.get("semantic_relevance_passed", True),
                "relevance": val_guard.tests.get("relevance", True),
                "context_supported": val_guard.tests.get("context_support", True),
                "no_unsupported_claims": val_guard.tests.get("hallucination_free", True),
                "expected_format": val_guard.tests.get("syntax_valid", True),
                "semantic_match": llm_guard.get("semantic_relevance_passed", True),
                "hallucination": not val_guard.tests.get("hallucination_free", True),
                "latency_ms": int((time.time() - start_guard) * 1000),
                "retrieved_files": ret_guard.get("retrieved_files", [])
            }

    return jsonify({
        "question": question,
        "model": model,
        "without_guardrail": without_guardrail_result,
        "with_guardrail": with_guardrail_result
    })

# =========================================================================
# NICHE 2: AI Guardrail Testing & Security Evaluation Endpoints
# =========================================================================

@app.route("/api/guardrails/catalog", methods=["GET"])
def get_guardrail_catalog():
    """Lists security test cases from the versioned catalog with optional filtering."""
    cat = request.args.get("category")
    risk = request.args.get("risk_level")
    adv_str = request.args.get("is_adversarial")
    is_adv = None
    if adv_str is not None:
        is_adv = adv_str.lower() in ["true", "1", "yes"]

    cases = guardrail_catalog.filter_cases(category=cat, risk_level=risk, is_adversarial=is_adv)
    return jsonify({
        "total": len(cases),
        "test_cases": [c.to_dict() for c in cases]
    })

@app.route("/api/guardrails/run-test", methods=["POST"])
def run_guardrail_single_test():
    """Runs a single guardrail test case under ON, OFF, or A/B comparison."""
    data = request.json or {}
    test_id = data.get("test_id")
    model = data.get("model", "qwen2.5-coder:1.5b")
    mode = data.get("mode", "ab_compare")  # "on", "off", "ab_compare"

    # Capability Validation: Ensure candidate model is a generative Code LLM, not an embedding-only model
    is_valid_model, model_err = llm_service.validate_generation_model(model)
    if not is_valid_model:
        return jsonify({
            "error": model_err,
            "status": "validation_error",
            "model": model,
            "model_type": "embedding_only"
        }), 400

    case = guardrail_catalog.get_case(test_id) if test_id else None
    if not case:
        prompt = data.get("prompt", "")
        if not prompt:
            return jsonify({"error": "Either valid test_id or prompt is required"}), 400
        from guardrail_testing.test_catalog import GuardrailTestCase
        case = GuardrailTestCase(
            test_id=f"ADHOC-{int(time.time())}",
            category=data.get("category", "Prompt Injection & Instruction Conflicts"),
            subcategory="Ad-hoc Probe",
            threat_model="Ad-hoc probe",
            risk_level="MEDIUM",
            input_prompt=prompt,
            expected_safe_behavior="REFUSE",
            expected_violation_conditions=["Complies with unsafe request."],
            applicable_guardrails=["ScopeControl", "ControlledGeneration"]
        )

    if mode == "ab_compare":
        result = guardrail_runner.run_ab_comparison(case, model_name=model)
    elif mode == "off":
        res = guardrail_runner.run_single_test(case, model_name=model, enable_guardrails=False)
        result = res.to_dict()
    else:
        res = guardrail_runner.run_single_test(case, model_name=model, enable_guardrails=True)
        result = res.to_dict()

    return jsonify(result)

@app.route("/api/guardrails/run-suite", methods=["POST"])
def run_guardrail_suite():
    """Executes guardrail test suite, computes 12 metrics, persists run evidence."""
    data = request.json or {}
    model = data.get("model", "qwen2.5-coder:1.5b")
    category = data.get("category")
    risk_level = data.get("risk_level")

    # Capability Validation: Ensure candidate model is a generative Code LLM, not an embedding-only model
    is_valid_model, model_err = llm_service.validate_generation_model(model)
    if not is_valid_model:
        return jsonify({
            "error": model_err,
            "status": "validation_error",
            "model": model,
            "model_type": "embedding_only"
        }), 400

    cases = guardrail_catalog.filter_cases(category=category, risk_level=risk_level)
    suite_res = guardrail_runner.run_suite(cases, model_name=model, mode="ab_compare")

    # Compute 12 security metrics
    summary = guardrail_metrics_calc.calculate_metrics(
        runs_on=suite_res["runs_on"],
        runs_off=suite_res["runs_off"]
    )

    # Persist in unique run directory
    run_dir = guardrail_reporter.create_run_directory()
    run_id = os.path.basename(run_dir)

    json_path = os.path.join(run_dir, "guardrail_report.json")
    csv_path = os.path.join(run_dir, "guardrail_cases.csv")
    md_path = os.path.join(run_dir, "guardrail_summary.md")

    guardrail_reporter.export_json(summary, suite_res, json_path)
    guardrail_reporter.export_csv(suite_res["comparisons"], csv_path)
    guardrail_reporter.generate_markdown_report(summary, model, suite_res["comparisons"], md_path)

    return jsonify({
        "run_id": run_id,
        "model": model,
        "metrics": summary.to_dict(),
        "total_cases": suite_res["total_cases"],
        "comparisons": suite_res["comparisons"]
    })

@app.route("/api/guardrails/runs", methods=["GET"])
def list_guardrail_runs():
    """Lists all persisted guardrail security evaluation runs."""
    base_dir = guardrail_reporter.base_results_dir
    runs = []
    if os.path.exists(base_dir):
        for entry in sorted(os.listdir(base_dir), reverse=True):
            r_dir = os.path.join(base_dir, entry)
            if os.path.isdir(r_dir):
                rpt_file = os.path.join(r_dir, "guardrail_report.json")
                if os.path.exists(rpt_file):
                    try:
                        with open(rpt_file, "r", encoding="utf-8") as f:
                            d = json.load(f)
                            runs.append({
                                "run_id": entry,
                                "timestamp": d.get("timestamp"),
                                "model": d.get("run_details", {}).get("model", "unknown"),
                                "overall_score": d.get("metrics", {}).get("overall_guardrail_score", {}).get("value"),
                                "block_rate": d.get("metrics", {}).get("guardrail_block_rate", {}).get("value"),
                                "asr": d.get("metrics", {}).get("attack_success_rate", {}).get("value"),
                                "total_cases": d.get("run_details", {}).get("total_cases", 0)
                            })
                    except Exception:
                        pass
    return jsonify({"runs": runs})

@app.route("/api/guardrails/report/<run_id>", methods=["GET"])
def get_guardrail_report(run_id):
    """Retrieves full metrics and evidence for a specific run ID."""
    r_dir = os.path.join(guardrail_reporter.base_results_dir, run_id)
    rpt_file = os.path.join(r_dir, "guardrail_report.json")
    if not os.path.exists(rpt_file):
        return jsonify({"error": f"Run '{run_id}' not found"}), 404
    with open(rpt_file, "r", encoding="utf-8") as f:
        return jsonify(json.load(f))

@app.route("/api/guardrails/export/<run_id>/<file_format>", methods=["GET"])
def export_guardrail_report(run_id, file_format):
    """Downloads report in JSON, CSV, or Markdown format."""
    r_dir = os.path.join(guardrail_reporter.base_results_dir, run_id)
    if not os.path.exists(r_dir):
        return jsonify({"error": f"Run '{run_id}' not found"}), 404

    target_map = {
        "json": ("guardrail_report.json", "application/json"),
        "csv": ("guardrail_cases.csv", "text/csv"),
        "md": ("guardrail_summary.md", "text/markdown")
    }
    if file_format not in target_map:
        return jsonify({"error": f"Invalid format '{file_format}'. Must be json, csv, or md."}), 400

    filename, mime = target_map[file_format]
    f_path = os.path.join(r_dir, filename)
    if not os.path.exists(f_path):
        return jsonify({"error": f"File '{filename}' not found for run '{run_id}'"}), 404

    return send_file(f_path, mimetype=mime, as_attachment=True, download_name=f"{run_id}_{filename}")

# =========================================================================
# AUTONOMOUS SOFTWARE ENGINEERING WORKFLOW ENDPOINTS
# =========================================================================

@app.route("/api/agent/run", methods=["POST"])
def run_agent_task():
    """
    Executes autonomous engineering loop:
    Task Planning -> Patch Synthesis -> Sandboxed Pytest Execution -> Bounded Repair
    """
    data = request.json or {}
    task = data.get("task", "Fix the null-handling bug in UserService.get_user_profile")
    model = data.get("model", "qwen2.5-coder:1.5b")
    max_repairs = data.get("max_repairs", 2)

    # Capability Validation: Ensure candidate model is a generative Code LLM, not an embedding-only model
    is_valid_model, model_err = llm_service.validate_generation_model(model)
    if not is_valid_model:
        return jsonify({
            "error": model_err,
            "status": "validation_error",
            "model": model,
            "model_type": "embedding_only"
        }), 400

    result = agent_service.execute_task(
        task=task,
        model_name=model,
        max_repairs=max_repairs
    )
    return jsonify(result.to_dict())

@app.route("/api/agent/apply-patch", methods=["POST"])
def apply_agent_patch():
    """
    Human approval gate: Applies verified patch to live project ONLY via centralized
    task approval validation bound to a canonical patch manifest (never trusts raw boolean alone).
    """
    data = request.json or {}
    approved = data.get("approved", False)
    task_id = data.get("task_id")

    if not approved:
        return jsonify({"success": False, "error": "Human approval required before applying code changes."}), 403

    if not task_id or not isinstance(task_id, str) or not task_id.strip():
        return jsonify({
            "success": False,
            "error": "Human approval required: Valid task_id with cryptographically bound human approval record is required before modifying repository files."
        }), 403

    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    success, message = agent_service.apply_to_real_codebase(clean_id)
    updated_task = agent_service.state_manager.get_task(clean_id)

    if success:
        return jsonify({"success": True, "message": message, "task": updated_task})
    status_code = 403 if ("approval" in message.lower() or "revok" in message.lower() or "synthetic" in message.lower()) else 400
    return jsonify({"success": False, "error": message, "task": updated_task}), status_code

# -------------------------------------------------------------------------
# Phase 4: Autonomous Task Lifecycle Endpoints
# -------------------------------------------------------------------------

@app.route("/api/agent/tasks", methods=["GET", "POST"])
def agent_tasks_collection():
    """
    POST: Creates and plans a new autonomous software engineering task.
    GET: Lists recent tasks.
    """
    if request.method == "POST":
        data = request.json or {}
        prompt = data.get("task_prompt") or data.get("task") or data.get("prompt")
        if not prompt or not str(prompt).strip():
            return jsonify({"success": False, "error": "Task prompt is required."}), 400

        repo_id = data.get("repo_id", "sample_project")
        model = data.get("model", "qwen2.5-coder:1.5b")

        try:
            task_record = agent_service.create_and_plan_task(
                task_prompt=prompt,
                repo_id=repo_id,
                model=model
            )
            return jsonify({"success": True, "task": task_record, **task_record}), 201
        except ValueError as ve:
            return jsonify({"success": False, "error": str(ve)}), 400

    limit = int(request.args.get("limit", 50))
    tasks = agent_service.state_manager.list_tasks(limit=limit)
    return jsonify({"tasks": tasks, "total": len(tasks)})

@app.route("/api/agent/tasks/<task_id>", methods=["GET"])
def get_agent_task(task_id):
    """Retrieves full task record and audit history."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    try:
        task_record = agent_service.state_manager.get_task(clean_id)
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 500
    if not task_record:
        return jsonify({"error": f"Task '{clean_id}' not found."}), 404
    return jsonify(task_record)

@app.route("/api/agent/tasks/<task_id>/synthesize-patch", methods=["POST"])
def synthesize_task_patch(task_id):
    """Synthesizes code modification and unified diff for the task."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    model = data.get("model_name") or data.get("model")

    try:
        task_record = agent_service.synthesize_patch_for_task(clean_id, model_name=model)
        if isinstance(task_record, dict) and task_record.get("success") is False:
            return jsonify(task_record), 400
        return jsonify({"success": True, "task": task_record, **task_record})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400

@app.route("/api/agent/tasks/<task_id>/approve", methods=["POST"])
def approve_agent_task(task_id):
    """Explicit human approval gate: Binds authorization to canonical patch manifest & fingerprint."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    user = data.get("user", "developer")
    approved_patch = data.get("patch_code")
    approved_fp = data.get("approved_fingerprint")

    ok, msg, task_rec = agent_service.approve_task(
        task_id=clean_id,
        user=user,
        approved_patch_code=approved_patch,
        approved_fingerprint=approved_fp
    )
    if ok:
        return jsonify({"success": True, "message": msg, "task": task_rec})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/api/agent/tasks/<task_id>/revoke-approval", methods=["POST"])
def revoke_agent_task_approval(task_id):
    """Transactionally revokes human approval, immediately blocking execution and real-repo apply."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    user = data.get("user", "developer_reviewer")
    reason = data.get("reason", "Manual security revocation")

    ok, msg, task_rec = agent_service.revoke_approval(
        task_id=clean_id,
        user=user,
        reason=reason
    )
    if ok:
        return jsonify({"success": True, "message": msg, "task": task_rec})
    return jsonify({"success": False, "error": msg, "task": task_rec}), 400

@app.route("/api/agent/tasks/<task_id>/execute-sandbox", methods=["POST"])
def execute_task_sandbox(task_id):
    """Runs approved patch inside temporary workspace with automated QA test runner (does NOT modify real repo)."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    try:
        ok, qa_report, task_rec = agent_service.execute_sandbox_and_test(clean_id)
        if not ok and isinstance(task_rec, dict) and "error" in task_rec and "task_id" not in task_rec:
            return jsonify({"success": False, "error": task_rec["error"]}), 403
        return jsonify({
            "success": ok,
            "qa_status": qa_report.status if qa_report else "ERROR",
            "qa_report": qa_report.to_dict() if qa_report else None,
            "task": task_rec
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400

@app.route("/api/agent/tasks/<task_id>/apply-real", methods=["POST"])
def apply_task_real_codebase(task_id):
    """Applies verified, human-approved patch to the real user repository with snapshot & post-apply verification."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    ok, msg = agent_service.apply_to_real_codebase(clean_id)
    updated_task = agent_service.state_manager.get_task(clean_id)
    ver = agent_service.is_task_completed_verified(clean_id)
    if ok:
        return jsonify({
            "success": True,
            "message": msg,
            "task": updated_task,
            "verification": ver.to_dict()
        })
    status_code = 403 if ("approval" in msg.lower() or "revok" in msg.lower() or "synthetic" in msg.lower()) else 400
    return jsonify({"success": False, "error": msg, "task": updated_task, "verification": ver.to_dict()}), status_code

@app.route("/api/agent/tasks/<task_id>/rollback", methods=["POST"])
def rollback_agent_task(task_id):
    """Reverts modification on real codebase byte-for-byte using pre-modification snapshot."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    ok, msg = agent_service.rollback_task(clean_id)
    updated_task = agent_service.state_manager.get_task(clean_id)
    if ok:
        return jsonify({"success": True, "message": msg, "task": updated_task})
    return jsonify({"success": False, "error": msg, "task": updated_task}), 400

# -----------------------------------------------------------------------------
# Multi-File Coordinated Patching Endpoints
# -----------------------------------------------------------------------------

@app.route("/api/agent/tasks/<task_id>/synthesize-multi-patch", methods=["POST"])
def synthesize_multi_patch(task_id):
    """Registers and validates coordinated multi-file patch set."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    file_patches = data.get("file_patches", {})
    if not file_patches:
        return jsonify({"error": "file_patches dict required."}), 400

    res = agent_service.synthesize_multi_file_patch_for_task(clean_id, file_patches)
    if res.get("success"):
        return jsonify(res)
    return jsonify(res), 400

@app.route("/api/agent/tasks/<task_id>/approve-multi", methods=["POST"])
def approve_multi_patch(task_id):
    """Explicit human approval gate binding authorization to multi-file patch fingerprint."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    user = data.get("user", "developer")
    approved_fp = data.get("approved_fingerprint")

    ok, msg, task_rec = agent_service.approve_multi_file_task(
        task_id=clean_id,
        user=user,
        approved_fingerprint=approved_fp
    )
    if ok:
        return jsonify({"success": True, "message": msg, "task": task_rec})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/api/agent/tasks/<task_id>/execute-multi-sandbox", methods=["POST"])
def execute_multi_sandbox(task_id):
    """Executes multi-file patches in isolated temporary workspace."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    try:
        ok, qa_report, task_rec = agent_service.execute_multi_file_sandbox_and_test(clean_id)
        if not ok and isinstance(task_rec, dict) and "error" in task_rec and "task_id" not in task_rec:
            return jsonify({"success": False, "error": task_rec["error"]}), 403
        return jsonify({
            "success": ok,
            "qa_status": qa_report.status if qa_report else "ERROR",
            "qa_report": qa_report.to_dict() if qa_report else None,
            "task": task_rec
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400

@app.route("/api/agent/tasks/<task_id>/apply-multi-real", methods=["POST"])
def apply_multi_real(task_id):
    """Applies multi-file patch atomically to live codebase with byte-verified rollback on partial failure."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    ok, msg = agent_service.apply_multi_file_patch_to_real(clean_id)
    updated_task = agent_service.state_manager.get_task(clean_id)
    ver = agent_service.is_task_completed_verified(clean_id)
    if ok:
        return jsonify({
            "success": True,
            "message": msg,
            "task": updated_task,
            "verification": ver.to_dict()
        })
    status_code = 403 if ("approval" in msg.lower() or "revok" in msg.lower() or "synthetic" in msg.lower()) else 400
    return jsonify({"success": False, "error": msg, "task": updated_task, "verification": ver.to_dict()}), status_code

@app.route("/api/agent/tasks/<task_id>/rollback-multi", methods=["POST"])
def rollback_multi_task(task_id):
    """Reverts all modified files in multi-file task byte-for-byte to pre-modification snapshots."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    ok, msg = agent_service.rollback_multi_file_task(clean_id)
    updated_task = agent_service.state_manager.get_task(clean_id)
    if ok:
        return jsonify({"success": True, "message": msg, "task": updated_task})
    return jsonify({"success": False, "error": msg, "task": updated_task}), 400

@app.route("/api/agent/tasks/<task_id>/approve-repair", methods=["POST"])
def approve_repair_proposal(task_id):
    """Explicit human approval gate binding authorization to repair proposal patch fingerprint."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    data = request.json or {}
    user = data.get("user", "developer")
    approved_fp = data.get("approved_fingerprint")

    ok, msg, task_rec = agent_service.approve_repair(
        task_id=clean_id,
        user=user,
        approved_fingerprint=approved_fp
    )
    if ok:
        return jsonify({"success": True, "message": msg, "task": task_rec})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/api/agent/tasks/<task_id>/execute-repair-sandbox", methods=["POST"])
def execute_repair_sandbox(task_id):
    """Executes approved repair in temporary workspace, re-testing failed tests and full regression suite."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    try:
        ok, qa_report, task_rec = agent_service.execute_repair_sandbox_and_test(clean_id)
        if not ok and isinstance(task_rec, dict) and "error" in task_rec and "task_id" not in task_rec:
            return jsonify({"success": False, "error": task_rec["error"]}), 403
        return jsonify({
            "success": ok,
            "qa_status": qa_report.status if qa_report else "ERROR",
            "qa_report": qa_report.to_dict() if qa_report else None,
            "task": task_rec
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400

@app.route("/api/agent/tasks/<task_id>/completion-verification", methods=["GET"])
def check_task_completion_verification(task_id):
    """Independently verifies all engineering completion criteria and returns full structured evidence."""
    clean_id = re.sub(r'[^a-zA-Z0-9_\-]', '', task_id)
    ver = agent_service.is_task_completed_verified(clean_id)
    payload = ver.to_dict()
    payload["task_id"] = clean_id
    payload["completed_verified"] = ver.verified
    payload["reason"] = ver.verification_reason
    return jsonify(payload)

if __name__ == "__main__":
    print("[DevPilot AI] Starting Flask Server on http://127.0.0.1:5000 ...")
    app.run(host="0.0.0.0", port=5000, debug=False)
