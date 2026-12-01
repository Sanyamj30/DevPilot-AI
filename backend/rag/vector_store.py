import os
import json
import numpy as np

class VectorStore:
    """
    Vector Database implementation adhering to ChromaDB interface.
    Stores:
      - embedding vector (384-dim)
      - code chunk content
      - filename & symbol metadata
    Supports persistence to disk and cosine similarity retrieval.
    """
    def __init__(self, persist_path=None):
        self.persist_path = persist_path or os.path.join(os.path.dirname(__file__), "vector_store.json")
        self.documents = []  # list of chunk content
        self.embeddings = [] # list of vectors
        self.metadatas = []  # list of metadata dicts
        self.ids = []        # list of string IDs
        self.load()

    def clear(self):
        self.documents = []
        self.embeddings = []
        self.metadatas = []
        self.ids = []
        self.save()

    def add(self, documents, embeddings, metadatas, ids=None):
        """Add batch of documents with their embeddings and metadata."""
        if ids is None:
            ids = [f"chunk_{len(self.ids) + i}" for i in range(len(documents))]
        
        for doc, emb, meta, doc_id in zip(documents, embeddings, metadatas, ids):
            self.documents.append(doc)
            self.embeddings.append(emb)
            self.metadatas.append(meta)
            self.ids.append(doc_id)
        
        self.save()

    def query(self, query_embedding, n_results=5, filter_dict=None):
        """
        Query vector store using cosine similarity.
        Returns:
            {
                "documents": [...],
                "metadatas": [...],
                "distances": [...],
                "similarities": [...]
            }
        """
        if not self.embeddings:
            return {"documents": [], "metadatas": [], "similarities": [], "distances": []}

        query_vec = np.array(query_embedding, dtype=np.float32)
        q_norm = np.linalg.norm(query_vec)
        if q_norm > 1e-6:
            query_vec = query_vec / q_norm

        scores = []
        for idx, emb in enumerate(self.embeddings):
            # Apply metadata filters if provided
            if filter_dict:
                meta = self.metadatas[idx]
                if not all(meta.get(k) == v for k, v in filter_dict.items()):
                    continue

            doc_vec = np.array(emb, dtype=np.float32)
            d_norm = np.linalg.norm(doc_vec)
            if d_norm > 1e-6:
                doc_vec = doc_vec / d_norm

            sim = float(np.dot(query_vec, doc_vec))
            scores.append((sim, idx))

        # Sort descending by cosine similarity
        scores.sort(key=lambda x: x[0], reverse=True)
        top_k = scores[:n_results]

        res_docs = [self.documents[idx] for _, idx in top_k]
        res_metas = [self.metadatas[idx] for _, idx in top_k]
        res_sims = [sim for sim, _ in top_k]
        res_dists = [1.0 - sim for sim, _ in top_k]

        return {
            "documents": res_docs,
            "metadatas": res_metas,
            "similarities": res_sims,
            "distances": res_dists
        }

    def save(self):
        """Persist vector index to disk."""
        try:
            data = {
                "ids": self.ids,
                "documents": self.documents,
                "embeddings": self.embeddings,
                "metadatas": self.metadatas
            }
            with open(self.persist_path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception as e:
            print(f"[VectorStore] Failed to persist: {e}")

    def load(self):
        """Load vector index from disk if present."""
        if os.path.exists(self.persist_path):
            try:
                with open(self.persist_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.ids = data.get("ids", [])
                    self.documents = data.get("documents", [])
                    self.embeddings = data.get("embeddings", [])
                    self.metadatas = data.get("metadatas", [])
            except Exception as e:
                print(f"[VectorStore] Failed to load: {e}")
