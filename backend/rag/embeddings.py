import os
import re
import hashlib
import json
import numpy as np

class EmbeddingService:
    """
    Embedding service supporting:
    1. Neural Sentence-Transformers (when installed, e.g., 'all-MiniLM-L6-v2').
    2. Local Ollama embeddings (when running, e.g., 'nomic-embed-text:latest').
    3. Deterministic character n-gram & subword hashing vector projection fallback (384-dim, L2-normalized).

    ACADEMIC INTEGRITY & AUDIT NOTICE:
    When sentence-transformers or Ollama is unavailable, this service utilizes a deterministic
    subword/character n-gram hashing vectorizer. It must NEVER be reported or described
    as a genuine neural MiniLM model. Introspection methods (backend_type, is_neural, get_metadata)
    provide transparent disclosure of the active embedding mechanism.
    """
    AVAILABLE_EMBEDDING_MODELS = [
        "all-MiniLM-L6-v2",
        "nomic-embed-text:latest",
        "bge-m3:latest",
        "mxbai-embed-large:latest"
    ]

    def __init__(self, model_name="all-MiniLM-L6-v2", dimension=384, ollama_url=None):
        if not ollama_url:
            ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        if "localhost" in ollama_url:
            ollama_url = ollama_url.replace("localhost", "127.0.0.1")
        self.model_name = model_name
        self.dimension = dimension
        self.ollama_url = ollama_url.rstrip("/")
        self._st_model = None
        self.backend_type = "subword_hash_fallback"
        self.is_neural = False
        self.status = "INITIALIZING"
        self.status_description = ""
        
        self._initialize_backend()

    @classmethod
    def get_supported_embedding_models(cls) -> list:
        """Returns the list of dedicated embedding models for repository indexing."""
        return list(cls.AVAILABLE_EMBEDDING_MODELS)

    def _initialize_backend(self):
        """Attempts to initialize neural backends (SentenceTransformers or Ollama) with explicit fallback."""
        # 1. Attempt SentenceTransformers
        try:
            from sentence_transformers import SentenceTransformer
            self._st_model = SentenceTransformer(self.model_name)
            self.backend_type = "sentence_transformers"
            self.is_neural = True
            self.status = "ACTIVE_NEURAL_ST"
            self.status_description = f"Loaded neural SentenceTransformer model: '{self.model_name}'"
            print(f"[EmbeddingService] {self.status_description}")
            return
        except ImportError:
            st_msg = "sentence-transformers library not installed in Python environment."
        except Exception as e:
            st_msg = f"Failed to load SentenceTransformer ('{self.model_name}'): {e}"

        # 2. Check if model is Ollama-based and reachable
        if any(embed_kw in self.model_name.lower() for embed_kw in ["nomic", "bge", "mxbai", "arctic"]):
            try:
                import urllib.request
                req = urllib.request.Request(
                    f"{self.ollama_url}/api/embeddings",
                    data=json.dumps({"model": self.model_name, "prompt": "test"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        self.backend_type = "ollama"
                        self.is_neural = True
                        self.status = "ACTIVE_NEURAL_OLLAMA"
                        self.status_description = f"Connected to local Ollama embedding endpoint for '{self.model_name}'"
                        return
            except Exception:
                pass

        # 3. Deterministic Hashing Projection Fallback
        self.backend_type = "subword_hash_fallback"
        self.is_neural = False
        self.status = "ACTIVE_HASH_FALLBACK"
        self.status_description = (
            f"SentenceTransformers unavailable ({st_msg}). "
            f"Active backend is a deterministic 384-dimensional subword and character n-gram hashing projection "
            "with L2 normalization. (Academic note: Lexical-hash fallback, not neural MiniLM)."
        )

    def get_metadata(self) -> dict:
        """Returns comprehensive embedding backend configuration for audit and reproducibility."""
        return {
            "backend_type": self.backend_type,
            "is_neural": self.is_neural,
            "status": self.status,
            "model_name": self.model_name,
            "dimension": self.dimension,
            "status_description": self.status_description,
            "normalization": "L2_unit_sphere",
            "similarity_metric": "cosine_similarity (dot_product_normalized)"
        }

    def _get_subwords_and_ngrams(self, word: str) -> set:
        """Generates stems and character n-grams to bridge words like 'authenticate' and 'authentication'."""
        grams = set()
        grams.add(word)
        # Stemming prefixes
        if len(word) >= 5:
            grams.add(word[:5])
        if len(word) >= 6:
            grams.add(word[:6])
        # 3-grams
        for i in range(len(word) - 2):
            grams.add(word[i:i+3])
        return grams

    def embed_text(self, text: str) -> list:
        """
        Generate a dense embedding vector of length self.dimension.
        Uses active backend: SentenceTransformer -> Ollama -> Subword Hashing.
        Always returns an L2-normalized list of floats.
        """
        if not text or not text.strip():
            return [0.0] * self.dimension

        # Backend 1: SentenceTransformers
        if self._st_model is not None:
            try:
                vec = self._st_model.encode(text)
                return vec.tolist()
            except Exception as e:
                print(f"[EmbeddingService] ST encode error: {e}")

        # Backend 2: Ollama (if active)
        if self.backend_type == "ollama":
            try:
                import urllib.request
                req = urllib.request.Request(
                    f"{self.ollama_url}/api/embeddings",
                    data=json.dumps({"model": self.model_name, "prompt": text[:2000]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        raw_emb = data.get("embedding", [])
                        if raw_emb:
                            arr = np.array(raw_emb, dtype=np.float32)
                            norm = np.linalg.norm(arr)
                            if norm > 1e-6:
                                arr = arr / norm
                            return arr.tolist()
            except Exception:
                pass

        # Backend 3: Deterministic Subword & Character N-Gram Hashed Vector Projection
        words = re.findall(r'[a-zA-Z0-9_]+', text.lower())
        vec = np.zeros(self.dimension, dtype=np.float32)

        for w in words:
            subgrams = self._get_subwords_and_ngrams(w)
            for gram in subgrams:
                h = int(hashlib.sha256(gram.encode('utf-8')).hexdigest()[:8], 16)
                idx = h % self.dimension
                weight = 2.0 if len(gram) >= 5 else 1.0
                vec[idx] += weight

        # L2 Normalize the vector so cosine similarity is directly the dot product
        norm = np.linalg.norm(vec)
        if norm > 1e-6:
            vec = vec / norm
        return vec.tolist()

    def embed_chunks(self, chunks: list) -> list:
        """Batch embed a list of CodeChunk objects or strings."""
        results = []
        for chunk in chunks:
            text = chunk.content if hasattr(chunk, "content") else str(chunk)
            results.append(self.embed_text(text))
        return results
