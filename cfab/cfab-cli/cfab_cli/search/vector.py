"""Vector embeddings for semantic search.

Lifted from cfab_mcp.index.vector — no mcp.* imports.

Notes:
  - get_model() is the single load point for the embedder (see embedder.py)
  - __init__ takes only db + reader (no embeddings_path — BLOB storage)
  - build_index() writes BLOB rows to knowledge.db
  - _load_embeddings() reads from BLOB table; returns False if empty (no auto-build)
  - search() uses self.reader (no per-result KnowledgeReader)
  - search() does NOT re-normalise stored rows (the embedder returns unit-norm vectors)
  - search() returns (results, False) or raises NoEmbeddingsError instead of calling build_index()
  - flush_dirty() applies incremental BLOB updates from the dirty ledger
"""

import logging
from time import monotonic
from typing import Optional

from .config import CHUNK_MAX_CHARS, EMBEDDING_MODEL, SNIPPET_LEN, DEFAULT_SEARCH_LIMIT
from .database import Database
from .reader import KnowledgeReader

logger = logging.getLogger("cfab.search.vector")

# ---------------------------------------------------------------------------
# Model singleton
# ---------------------------------------------------------------------------

_model = None


def get_model():
    """Load the embedder once per process; tests patch this name to stand in for the model."""
    global _model
    if _model is None:
        from .embedder import load_embedder

        logger.info("Loading embedding model: %s", EMBEDDING_MODEL)
        _model = load_embedder()
    return _model


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------


class NoEmbeddingsError(RuntimeError):
    """Raised when a semantic search is requested but no embeddings exist."""


# ---------------------------------------------------------------------------
# VectorIndex
# ---------------------------------------------------------------------------


class VectorIndex:
    """Vector embeddings for semantic search, backed by BLOB storage in knowledge.db."""

    def __init__(self, db: Database, reader: KnowledgeReader) -> None:
        self.db = db
        self.reader = reader
        self._embeddings = None
        self._doc_paths = None
        self._chunks = None
        self.last_embed_seconds: Optional[float] = None

    # ------------------------------------------------------------------
    # Content chunking
    # ------------------------------------------------------------------

    def _chunk_content(self, content: str, max_chars: int = None) -> list[str]:
        """Split content into chunks for embedding."""
        if max_chars is None:
            max_chars = CHUNK_MAX_CHARS

        if len(content) <= max_chars:
            return [content]

        chunks = []
        sections = content.split("\n## ")

        for i, section in enumerate(sections):
            if i > 0:
                section = "## " + section

            if len(section) <= max_chars:
                chunks.append(section)
            else:
                paragraphs = section.split("\n\n")
                current_chunk = ""

                for para in paragraphs:
                    if len(current_chunk) + len(para) + 2 <= max_chars:
                        current_chunk += para + "\n\n"
                    else:
                        if current_chunk.strip():
                            chunks.append(current_chunk.strip())
                        current_chunk = para + "\n\n"

                if current_chunk.strip():
                    chunks.append(current_chunk.strip())

        return chunks if chunks else [content[:max_chars]]

    # ------------------------------------------------------------------
    # Build / persist
    # ------------------------------------------------------------------

    def build_index(self, show_progress: bool = True) -> int:
        """Build vector embeddings for all documents and store as BLOBs.

        Returns the total number of chunks embedded.
        """
        logger.info("Building vector index (BLOB storage)…")
        model = get_model()

        with self.db.connection() as conn:
            rows = conn.execute("SELECT path, content FROM documents").fetchall()

        all_chunks: list[str] = []
        all_paths: list[str] = []

        for row in rows:
            doc_chunks = self._chunk_content(row["content"])
            for chunk in doc_chunks:
                all_chunks.append(chunk)
                all_paths.append(row["path"])

        logger.info("Embedding %d chunks from %d documents…", len(all_chunks), len(rows))
        started = monotonic()
        embeddings = model.encode(all_chunks, show_progress_bar=show_progress)
        self.last_embed_seconds = monotonic() - started

        # Write BLOB rows
        with self.db.connection() as conn:
            conn.execute("DELETE FROM embeddings")
            for ord_, (path, chunk_text, vec) in enumerate(
                zip(all_paths, all_chunks, embeddings)
            ):
                vec_bytes = vec.astype("float32").tobytes()
                conn.execute(
                    "INSERT INTO embeddings (path, chunk_ord, vec, chunk_text) VALUES (?, ?, ?, ?)",
                    [path, ord_, sqlite3_blob(vec_bytes), chunk_text],
                )
            conn.commit()

        # Clear cached arrays so next _load_embeddings call re-reads from DB
        self._embeddings = None
        self._doc_paths = None
        self._chunks = None

        logger.info("Vector index built: %d chunks stored", len(all_chunks))
        return len(all_chunks)

    # ------------------------------------------------------------------
    # Load from BLOB storage
    # ------------------------------------------------------------------

    def _load_embeddings(self, conn) -> bool:
        """Load embeddings from BLOB table into in-memory numpy arrays.

        Returns True on success, False if the table is empty.
        Unlike the original MCP version, this does NOT trigger a build_index()
        call when embeddings are missing — the caller must handle the empty case.
        """
        import numpy as np

        if self._embeddings is not None:
            return True

        # Single ordered query selects vec + chunk_text together so the three
        # parallel arrays are guaranteed row-aligned (I-2: avoids zipping two
        # independent ORDER BY result sets and is ~2x cheaper).
        rows = conn.execute(
            "SELECT path, vec, chunk_text FROM embeddings ORDER BY path, chunk_ord"
        ).fetchall()

        if not rows:
            return False

        vecs = []
        paths = []
        chunks = []
        for row in rows:
            vecs.append(np.frombuffer(bytes(row["vec"]), dtype="float32"))
            paths.append(row["path"])
            chunks.append(row["chunk_text"])

        self._embeddings = np.array(vecs)
        self._doc_paths = paths
        self._chunks = chunks
        return True

    # ------------------------------------------------------------------
    # Existence / count
    # ------------------------------------------------------------------

    def embeddings_exist(self) -> bool:
        """Return True if the embeddings table has at least one row."""
        with self.db.connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
            return count > 0

    def get_embedding_count(self) -> int:
        """Return the number of embedding rows."""
        with self.db.connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        project_id: Optional[str] = None,
        doc_type: Optional[str] = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> list[dict]:
        """Search using semantic similarity.

        Raises NoEmbeddingsError if no embeddings exist.
        Does NOT call build_index() — the caller (R3 degradation logic) is
        responsible for falling back to keyword search in that case.
        """
        import numpy as np

        with self.db.connection() as conn:
            loaded = self._load_embeddings(conn)
            if not loaded:
                raise NoEmbeddingsError(
                    "No embeddings in store — run 'cfab rebuild' to build the vector index"
                )

            model = get_model()
            query_embedding = model.encode([query])[0]

            # Stored rows are unit-norm, so normalising the query alone makes this a cosine.
            query_norm = query_embedding / (
                float(query_embedding @ query_embedding) ** 0.5 + 1e-12
            )
            similarities = self._embeddings @ query_norm

            top_indices = similarities.argsort()[-limit * 3:][::-1]

            results: list[dict] = []
            seen_paths: set[str] = set()

            for idx in top_indices:
                path = str(self._doc_paths[idx])

                if path in seen_paths:
                    continue
                seen_paths.add(path)

                row = conn.execute(
                    "SELECT * FROM documents WHERE path = ?", [path]
                ).fetchone()
                if not row:
                    continue

                if project_id and row["project_id"] != project_id:
                    continue
                if doc_type and row["doc_type"] != doc_type:
                    continue

                project_path = None
                if row["project_id"]:
                    path_info = self.reader.get_project_path(row["project_id"])
                    if path_info:
                        project_path = path_info["path"]

                chunk_text = str(self._chunks[idx])
                snippet = (
                    chunk_text[:SNIPPET_LEN] + "..."
                    if len(chunk_text) > SNIPPET_LEN
                    else chunk_text
                )

                results.append({
                    "path": row["path"],
                    "project_id": row["project_id"],
                    "project_path": project_path,
                    "doc_type": row["doc_type"],
                    "title": row["title"],
                    "source_path": row["source_path"],
                    "snippet": snippet,
                    "score": float(similarities[idx]),
                })

                if len(results) >= limit:
                    break

        return results

    # ------------------------------------------------------------------
    # Incremental flush
    # ------------------------------------------------------------------

    def flush_dirty(self, dirty_paths: list[dict]) -> int:
        """Apply incremental embedding updates for dirty paths.

        ``dirty_paths`` is the output of ``Database.drain_dirty()`` — a list
        of ``{"path": ..., "op": ...}`` dicts.

        Returns the number of documents updated.
        """
        if not dirty_paths:
            return 0

        upsert_paths = [d["path"] for d in dirty_paths if d["op"] == "upsert"]
        delete_paths = [d["path"] for d in dirty_paths if d["op"] == "delete"]
        all_changed = set(d["path"] for d in dirty_paths)

        model = get_model()

        with self.db.connection() as conn:
            # Remove existing BLOB rows for all dirty paths
            for path in all_changed:
                conn.execute("DELETE FROM embeddings WHERE path = ?", [path])

            # Re-embed upsert paths
            for path in upsert_paths:
                row = conn.execute(
                    "SELECT content FROM documents WHERE path = ?", [path]
                ).fetchone()
                if not row:
                    continue

                chunks = self._chunk_content(row["content"])
                embeddings = model.encode(chunks, show_progress_bar=False)

                for ord_, (chunk_text, vec) in enumerate(zip(chunks, embeddings)):
                    vec_bytes = vec.astype("float32").tobytes()
                    conn.execute(
                        "INSERT INTO embeddings (path, chunk_ord, vec, chunk_text) VALUES (?, ?, ?, ?)",
                        [path, ord_, sqlite3_blob(vec_bytes), chunk_text],
                    )

            conn.commit()

        # Invalidate in-memory cache
        self._embeddings = None
        self._doc_paths = None
        self._chunks = None

        return len(upsert_paths)


# ---------------------------------------------------------------------------
# Helper: wrap bytes as sqlite3 BLOB
# ---------------------------------------------------------------------------

def sqlite3_blob(b: bytes):
    """Return bytes wrapped as a sqlite3.Binary BLOB value."""
    import sqlite3
    return sqlite3.Binary(b)
