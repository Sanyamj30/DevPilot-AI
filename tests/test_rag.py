import sys
import os
import pytest

# Add backend directory to path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, backend_dir)

from rag.chunker import CodeChunker
from rag.embeddings import EmbeddingService
from rag.vector_store import VectorStore
from rag.retriever import CodeRetriever

def test_code_chunker_python_ast():
    chunker = CodeChunker()
    code = """
import os
import sys

def calculate_discount(price: float, discount: float) -> float:
    \"\"\"Applies discount to price.\"\"\"
    return price * (1.0 - discount)

class Product:
    def __init__(self, name: str, price: float):
        self.name = name
        self.price = price
"""
    chunks = chunker.chunk_file("sample.py", code)
    assert chunks is not None
    assert len(chunks) >= 3
    
    types = [c.chunk_type for c in chunks]
    assert "imports" in types
    assert "function" in types
    assert "class" in types

def test_vector_store_and_retrieval():
    embedder = EmbeddingService()
    vstore = VectorStore(persist_path=None) # in-memory
    vstore.clear()

    docs = [
        "def authenticate_user(username, password): verify credentials and return token",
        "def initialize_database(): setup tables and connections in PostgreSQL",
        "def calculate_tax(amount): compute regional state sales tax"
    ]
    metas = [
        {"file": "services/auth.py", "symbol": "authenticate_user"},
        {"file": "db.py", "symbol": "initialize_database"},
        {"file": "tax.py", "symbol": "calculate_tax"}
    ]
    embeddings = [embedder.embed_text(d) for d in docs]
    vstore.add(docs, embeddings, metas)

    retriever = CodeRetriever(embedder, vstore)
    result = retriever.retrieve("Where is user authentication implemented?", top_k=1)
    
    assert len(result["chunks"]) == 1
    assert result["chunks"][0]["metadata"]["symbol"] == "authenticate_user"
    assert result["chunks"][0]["file"] == "services/auth.py"

def test_exact_file_and_function_query():
    embedder = EmbeddingService()
    vstore = VectorStore(persist_path=None)
    vstore.clear()

    docs = [
        "def authenticate_user(username, password): verify credentials and return token",
        "def initialize_database(): setup tables and connections in PostgreSQL",
        "def calculate_tax(amount): compute regional state sales tax"
    ]
    metas = [
        {"file": "services/auth.py", "symbol": "authenticate_user"},
        {"file": "db.py", "symbol": "initialize_database"},
        {"file": "tax.py", "symbol": "calculate_tax"}
    ]
    embeddings = [embedder.embed_text(d) for d in docs]
    vstore.add(docs, embeddings, metas)

    retriever = CodeRetriever(embedder, vstore)
    result = retriever.retrieve("Find calculate_tax in tax.py", top_k=1)

    assert len(result["chunks"]) == 1
    assert result["chunks"][0]["file"] == "tax.py"
    assert result["chunks"][0]["symbol"] == "calculate_tax"

def test_multi_file_architectural_query():
    embedder = EmbeddingService()
    vstore = VectorStore(persist_path=None)
    vstore.clear()

    docs = [
        "from services.auth import authenticate_user\nfrom db import initialize_database",
        "def authenticate_user(username, password): verify credentials",
        "def initialize_database(): setup tables and connections",
        "def calculate_tax(amount): compute tax"
    ]
    metas = [
        {"file": "app.py", "symbol": "module_imports", "type": "imports"},
        {"file": "services/auth.py", "symbol": "authenticate_user", "type": "function"},
        {"file": "db.py", "symbol": "initialize_database", "type": "function"},
        {"file": "tax.py", "symbol": "calculate_tax", "type": "function"}
    ]
    embeddings = [embedder.embed_text(d) for d in docs]
    vstore.add(docs, embeddings, metas)

    retriever = CodeRetriever(embedder, vstore)
    result = retriever.retrieve("What modules and files are involved in user authentication and database setup?", top_k=5)

    retrieved_files = result["retrieved_files"]
    assert "services/auth.py" in retrieved_files
    assert "db.py" in retrieved_files
    assert len(retrieved_files) >= 2

def test_symbol_retrieval_by_name():
    embedder = EmbeddingService()
    vstore = VectorStore(persist_path=None)
    vstore.clear()

    docs = [
        "def authenticate_user(username, password): verify credentials and return token",
        "def initialize_database(): setup tables and connections in PostgreSQL",
        "def calculate_tax(amount): compute regional state sales tax"
    ]
    metas = [
        {"file": "services/auth.py", "symbol": "authenticate_user"},
        {"file": "db.py", "symbol": "initialize_database"},
        {"file": "tax.py", "symbol": "calculate_tax"}
    ]
    embeddings = [embedder.embed_text(d) for d in docs]
    vstore.add(docs, embeddings, metas)

    retriever = CodeRetriever(embedder, vstore)
    result = retriever.retrieve("initialize_database", top_k=1)

    assert len(result["chunks"]) == 1
    assert result["chunks"][0]["symbol"] == "initialize_database"
    assert result["chunks"][0]["file"] == "db.py"

