import sys
import os
import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from app import app
from services.llm_service import LLMService, MODEL_CAPABILITY_CONFIG
from evaluation.adaptive_engine import AdaptiveEvaluationEngine
from rag.embeddings import EmbeddingService

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

@pytest.fixture
def llm():
    return LLMService()

# ==============================================================================
# Model Capability & Metadata Classification Tests
# ==============================================================================

def test_model_classification_with_ollama_metadata(llm, monkeypatch):
    """
    Validates candidate models using Ollama metadata (/api/show).
    Embedding-only models must be classified as embedding_only.
    Generative Code models must be classified as code_generation.
    """
    def mock_get_model_info(model_name):
        if "nomic" in model_name:
            return {
                "capabilities": ["embedding"],
                "details": {"family": "nomic-bert", "parameter_size": "137M"},
                "model_info": {"general.architecture": "nomic-bert"}
            }
        elif "qwen" in model_name:
            return {
                "capabilities": ["completion", "tools", "insert"],
                "details": {"family": "qwen2", "parameter_size": "1.5B"},
                "model_info": {"general.architecture": "qwen2"}
            }
        return {}

    monkeypatch.setattr(llm, "get_model_info", mock_get_model_info)

    # 1. nomic-embed-text metadata check
    nomic_class = llm.classify_model("nomic-embed-text:latest")
    assert nomic_class["type"] == "embedding_only"
    assert nomic_class["supports_generation"] is False
    assert nomic_class["supports_chat"] is False
    assert nomic_class["supports_embedding"] is True
    assert nomic_class["classification_source"] == "ollama_capabilities_metadata"

    # 2. qwen2.5-coder metadata check
    qwen_class = llm.classify_model("qwen2.5-coder:1.5b")
    assert qwen_class["type"] == "code_generation"
    assert qwen_class["supports_generation"] is True
    assert qwen_class["supports_chat"] is True
    assert qwen_class["classification_source"] == "ollama_capabilities_metadata"


def test_model_classification_fallback_explicit_config(llm, monkeypatch):
    """
    Validates classification via explicit capability configuration when Ollama metadata is missing/offline.
    """
    monkeypatch.setattr(llm, "get_model_info", lambda m: {})

    # Code models in explicit config
    starcoder = llm.classify_model("starcoder2:3b")
    assert starcoder["supports_generation"] is True
    assert starcoder["classification_source"] == "explicit_capability_config"

    codellama = llm.classify_model("codellama:latest")
    assert codellama["supports_generation"] is True

    deepseek = llm.classify_model("deepseek-coder:1.3b")
    assert deepseek["supports_generation"] is True

    # Embedding models in explicit config
    nomic = llm.classify_model("nomic-embed-text:latest")
    assert nomic["supports_generation"] is False
    assert nomic["supports_embedding"] is True
    assert nomic["type"] == "embedding_only"


def test_get_available_models_excludes_embedding_only(llm, monkeypatch):
    """
    Validates get_available_models() returns only code generation models
    and strictly excludes embedding-only models like nomic-embed-text:latest.
    """
    monkeypatch.setattr(llm, "get_model_catalog", lambda: {
        "code_models": ["qwen2.5-coder:1.5b", "starcoder2:3b", "codellama:latest"],
        "embedding_models": ["nomic-embed-text:latest"],
        "all_models": ["qwen2.5-coder:1.5b", "starcoder2:3b", "codellama:latest", "nomic-embed-text:latest"],
        "catalog": []
    })

    available = llm.get_available_models()
    assert "nomic-embed-text:latest" not in available
    assert "qwen2.5-coder:1.5b" in available
    assert "starcoder2:3b" in available
    assert "codellama:latest" in available


def test_get_embedding_models_maintains_separate_list(llm, monkeypatch):
    """
    Validates get_embedding_models() maintains a distinct list for retrieval and indexing.
    """
    monkeypatch.setattr(llm, "get_model_catalog", lambda: {
        "code_models": ["qwen2.5-coder:1.5b", "codellama:latest"],
        "embedding_models": ["nomic-embed-text:latest"],
        "all_models": ["qwen2.5-coder:1.5b", "codellama:latest", "nomic-embed-text:latest"],
        "catalog": []
    })

    embeddings = llm.get_embedding_models()
    assert "nomic-embed-text:latest" in embeddings
    assert "qwen2.5-coder:1.5b" not in embeddings


def test_embedding_service_catalog():
    """
    Validates that EmbeddingService exposes supported embedding models.
    """
    models = EmbeddingService.get_supported_embedding_models()
    assert "nomic-embed-text:latest" in models
    assert "all-MiniLM-L6-v2" in models


def test_validate_generation_model_helper(llm):
    """
    Validates validate_generation_model logic:
    - Code models return (True, "")
    - Embedding models return (False, error_explanation)
    """
    # Valid code models
    is_valid, err = llm.validate_generation_model("qwen2.5-coder:1.5b")
    assert is_valid is True
    assert err == ""

    is_valid, err = llm.validate_generation_model("starcoder2:3b")
    assert is_valid is True

    # Invalid embedding model
    is_valid, err = llm.validate_generation_model("nomic-embed-text:latest")
    assert is_valid is False
    assert "embedding-only" in err.lower()
    assert "nomic-embed-text:latest" in err

    # Empty model name
    is_valid, err = llm.validate_generation_model("")
    assert is_valid is False


def test_llm_generate_blocks_embedding_model(llm):
    """
    Validates that calling generate() directly with an embedding-only model
    returns an immediate validation error without calling Ollama.
    """
    res = llm.generate(prompt="Write a fibonacci function", model="nomic-embed-text:latest")
    assert res["status"] == "error"
    assert res["validation_status"] == "invalid_model_type"
    assert "embedding-only" in res["error"].lower()


# ==============================================================================
# REST API Endpoint Validation Tests
# ==============================================================================

def test_api_adaptive_models_endpoint(client):
    """
    Validates GET /api/adaptive/models returns target_models (excluding embedding models)
    and separate embedding_models.
    """
    res = client.get("/api/adaptive/models")
    assert res.status_code == 200
    data = res.get_json()
    assert "target_models" in data
    assert "embedding_models" in data
    assert "default_model" in data

    # Excluded from target_models
    assert "nomic-embed-text:latest" not in data["target_models"]
    assert "nomic-embed-text" not in data["target_models"]

    # Present in embedding_models
    assert any("nomic" in m for m in data["embedding_models"])


def test_api_health_endpoint_separates_models(client):
    """
    Validates GET /api/health exposes models/code_models excluding nomic-embed-text
    and provides embedding_models separately.
    """
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.get_json()
    assert "models" in data
    assert "code_models" in data
    assert "embedding_models" in data

    # nomic-embed-text must not be in models or code_models
    assert "nomic-embed-text:latest" not in data["models"]
    assert "nomic-embed-text:latest" not in data["code_models"]
    assert "nomic-embed-text:latest" in data["embedding_models"]


def test_api_adaptive_start_rejects_embedding_model(client):
    """
    Validates POST /api/adaptive/start with an embedding-only model
    returns HTTP 400 with a clear validation error.
    """
    payload = {
        "model": "nomic-embed-text:latest",
        "max_rounds": 2
    }
    res = client.post("/api/adaptive/start", json=payload)
    assert res.status_code == 400
    data = res.get_json()
    assert data["status"] == "validation_error"
    assert data["model_type"] == "embedding_only"
    assert "embedding-only" in data["error"].lower()
    assert "nomic-embed-text:latest" in data["error"]


def test_api_chat_rejects_embedding_model(client):
    """
    Validates POST /api/chat with an embedding-only model
    returns HTTP 400 with a clear validation error.
    """
    payload = {
        "prompt": "Explain the payment architecture",
        "model": "nomic-embed-text:latest"
    }
    res = client.post("/api/chat", json=payload)
    assert res.status_code == 400
    data = res.get_json()
    assert data["status"] == "validation_error"
    assert "embedding-only" in data["error"].lower()


def test_adaptive_engine_loop_refuses_embedding_model():
    """
    Validates AdaptiveEvaluationEngine.run_adaptive_evaluation_loop raises ValueError
    when invoked with an embedding-only model.
    """
    engine = AdaptiveEvaluationEngine(llm_service=LLMService())
    with pytest.raises(ValueError) as excinfo:
        engine.run_adaptive_evaluation_loop(model_name="nomic-embed-text:latest", max_rounds=1)
    assert "embedding-only" in str(excinfo.value).lower()
