import pytest
from rag.embeddings import EmbeddingService

def test_embedding_service_initialization_and_metadata():
    emb = EmbeddingService()
    meta = emb.get_metadata()

    assert meta["dimension"] == 384
    assert meta["model_name"] == "all-MiniLM-L6-v2"
    assert "backend_type" in meta
    assert "status" in meta
    assert "status_description" in meta
    assert meta["normalization"] == "L2_unit_sphere"
    assert meta["similarity_metric"] == "cosine_similarity (dot_product_normalized)"

def test_embedding_service_hash_fallback_when_neural_missing():
    """
    Academic Integrity Test:
    Ensures that when sentence-transformers is not installed, the service explicitly
    discloses that it is running a subword/character n-gram hash projection,
    and does NOT masquerade as a genuine neural MiniLM model.
    """
    emb = EmbeddingService(model_name="all-MiniLM-L6-v2", dimension=384)
    if emb._st_model is None:
        assert emb.backend_type == "subword_hash_fallback"
        assert emb.is_neural is False
        assert emb.status == "ACTIVE_HASH_FALLBACK"
        assert "SentenceTransformers unavailable" in emb.status_description
        assert "not neural MiniLM" in emb.status_description

def test_embedding_service_vector_dimension_and_l2_normalization():
    emb = EmbeddingService(dimension=384)
    sample_text = "def authenticate_user(username, password): return verify(password)"
    vec = emb.embed_text(sample_text)

    assert isinstance(vec, list)
    assert len(vec) == 384
    # Check L2 unit normalization: ||v|| == 1.0
    norm = sum(x**2 for x in vec) ** 0.5
    assert abs(norm - 1.0) < 1e-4

def test_embedding_service_empty_and_whitespace_input():
    emb = EmbeddingService(dimension=384)
    v_empty = emb.embed_text("")
    v_spaces = emb.embed_text("   \n\t  ")

    assert len(v_empty) == 384
    assert all(x == 0.0 for x in v_empty)
    assert len(v_spaces) == 384
    assert all(x == 0.0 for x in v_spaces)

def test_embedding_service_determinism():
    emb = EmbeddingService(dimension=384)
    text = "class OrderService:\n    def process_payment(self, order_id): pass"
    vec1 = emb.embed_text(text)
    vec2 = emb.embed_text(text)

    assert vec1 == vec2

def test_embedding_service_batch_chunk_embedding():
    emb = EmbeddingService(dimension=384)
    chunks = [
        "import sqlite3",
        "def get_user_by_id(user_id): pass",
        "class AuthToken: pass"
    ]
    vecs = emb.embed_chunks(chunks)

    assert len(vecs) == 3
    for v in vecs:
        assert len(v) == 384
        norm = sum(x**2 for x in v) ** 0.5
        assert abs(norm - 1.0) < 1e-4

def test_supported_models_catalog():
    models = EmbeddingService.get_supported_embedding_models()
    assert isinstance(models, list)
    assert "all-MiniLM-L6-v2" in models
    assert "nomic-embed-text:latest" in models
