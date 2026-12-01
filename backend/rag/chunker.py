import ast
import os
import re

class CodeChunk:
    def __init__(self, content, file_path, start_line, end_line, chunk_type="code", symbol_name="", language="python"):
        self.content = content
        self.file_path = file_path
        self.start_line = start_line
        self.end_line = end_line
        self.chunk_type = chunk_type  # "function", "class", "imports", "block"
        self.symbol_name = symbol_name
        self.language = language

    def to_dict(self):
        return {
            "content": self.content,
            "file": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "type": self.chunk_type,
            "symbol": self.symbol_name,
            "language": self.language
        }

class CodeChunker:
    def __init__(self, chunk_size=40, overlap=10):
        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk_file(self, file_path, content):
        """
        Chunks code file intelligently.
        Attempts AST-based parsing for Python, falls back to sliding-window overlapping chunking.
        """
        _, ext = os.path.splitext(file_path)
        ext = ext.lower()
        
        if ext == ".py":
            chunks = self._chunk_python_ast(file_path, content)
            if chunks:
                return chunks
        
        return self._chunk_sliding_window(file_path, content, ext)

    def _chunk_python_ast(self, file_path, content):
        """AST-based chunking for Python files."""
        chunks = []
        lines = content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        try:
            tree = ast.parse(content)
        except SyntaxError:
            # Fall back to sliding window if syntax error
            return None

        imports = []
        import_end_line = 0

        # Extract functions, classes, and top-level imports
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append(node)
                import_end_line = max(import_end_line, getattr(node, "end_lineno", node.lineno))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = node.lineno
                end = getattr(node, "end_lineno", start + 10)
                chunk_lines = lines[start - 1 : end]
                chunks.append(CodeChunk(
                    content="\n".join(chunk_lines),
                    file_path=file_path,
                    start_line=start,
                    end_line=end,
                    chunk_type="function",
                    symbol_name=node.name,
                    language="python"
                ))
            elif isinstance(node, ast.ClassDef):
                start = node.lineno
                end = getattr(node, "end_lineno", start + 15)
                chunk_lines = lines[start - 1 : end]
                chunks.append(CodeChunk(
                    content="\n".join(chunk_lines),
                    file_path=file_path,
                    start_line=start,
                    end_line=end,
                    chunk_type="class",
                    symbol_name=node.name,
                    language="python"
                ))
                # Also index individual class methods as sub-chunks
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        m_start = item.lineno
                        m_end = getattr(item, "end_lineno", m_start + 10)
                        m_lines = lines[m_start - 1 : m_end]
                        chunks.append(CodeChunk(
                            content="\n".join(m_lines),
                            file_path=file_path,
                            start_line=m_start,
                            end_line=m_end,
                            chunk_type="method",
                            symbol_name=f"{node.name}.{item.name}",
                            language="python"
                        ))

        # Add imports / top-level configuration chunk
        if imports:
            import_content = "\n".join(lines[:import_end_line])
            chunks.insert(0, CodeChunk(
                content=import_content,
                file_path=file_path,
                start_line=1,
                end_line=import_end_line,
                chunk_type="imports",
                symbol_name="module_imports",
                language="python"
            ))

        return chunks if chunks else None

    def _chunk_sliding_window(self, file_path, content, ext):
        """Fallback sliding-window chunking with overlap."""
        chunks = []
        lines = content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        step = max(1, self.chunk_size - self.overlap)
        language = "python" if ext == ".py" else ("javascript" if ext in [".js", ".jsx", ".ts", ".tsx"] else "plaintext")

        for i in range(0, total_lines, step):
            chunk_lines = lines[i : i + self.chunk_size]
            start_line = i + 1
            end_line = min(total_lines, i + len(chunk_lines))
            chunk_content = "\n".join(chunk_lines)

            chunks.append(CodeChunk(
                content=chunk_content,
                file_path=file_path,
                start_line=start_line,
                end_line=end_line,
                chunk_type="block",
                symbol_name=f"block_L{start_line}_L{end_line}",
                language=language
            ))

            if end_line == total_lines:
                break

        return chunks
