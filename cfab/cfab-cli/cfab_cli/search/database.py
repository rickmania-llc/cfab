"""SQLite database setup and operations for the CLI search engine.

Lifted from cfab_mcp.index.database — no mcp.* imports.

Additions vs. original MCP database:
  - embeddings table (BLOB storage, R5)
  - embeddings_dirty table (write-through ledger, R4/R5)
  - upsert_document()  — rowid-preserving INSERT … ON CONFLICT DO UPDATE
  - delete_document()  — DELETE FROM documents WHERE path=?
  - mark_dirty()       — INSERT OR REPLACE INTO embeddings_dirty
  - drain_dirty()      — consume the dirty ledger
"""

import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import DB_PATH

logger = logging.getLogger("cfab.search.database")


class Database:
    """SQLite database manager for the search index."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = db_path if db_path is not None else DB_PATH
        self._ensure_schema()

    @contextmanager
    def connection(self):
        """Context manager for database connections."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        """Create database schema if not exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        with self.connection() as conn:
            conn.executescript("""
                -- Main documents table
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY,
                    path TEXT UNIQUE NOT NULL,
                    project_id TEXT,
                    doc_type TEXT NOT NULL,
                    entity_type TEXT,
                    title TEXT,
                    content TEXT NOT NULL,
                    source_path TEXT,
                    updated_at TEXT NOT NULL
                );

                -- FTS5 full-text search index
                CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                    title,
                    content,
                    content='documents',
                    content_rowid='id',
                    tokenize='porter unicode61'
                );

                -- Triggers to keep FTS in sync
                CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
                    INSERT INTO documents_fts(rowid, title, content)
                    VALUES (new.id, new.title, new.content);
                END;

                CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
                    INSERT INTO documents_fts(documents_fts, rowid, title, content)
                    VALUES('delete', old.id, old.title, old.content);
                END;

                CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
                    INSERT INTO documents_fts(documents_fts, rowid, title, content)
                    VALUES('delete', old.id, old.title, old.content);
                    INSERT INTO documents_fts(rowid, title, content)
                    VALUES (new.id, new.title, new.content);
                END;

                -- Index metadata
                CREATE TABLE IF NOT EXISTS index_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );

                -- Filtering indexes
                CREATE INDEX IF NOT EXISTS idx_documents_project
                ON documents(project_id);

                CREATE INDEX IF NOT EXISTS idx_documents_type
                ON documents(doc_type);

                -- R2: the entity_type facet index is created in
                -- _migrate_entity_type_column (below), NOT here. On a pre-R2
                -- store the documents table already exists WITHOUT the
                -- entity_type column, so CREATE TABLE IF NOT EXISTS is a no-op
                -- and referencing entity_type in an index here would raise
                -- "no such column: entity_type" before the ALTER TABLE
                -- migration could add it. The migration adds the column (when
                -- missing) THEN creates the index unconditionally, so fresh
                -- and pre-R2 stores both end up with the facet index.

                -- Vector embeddings BLOB storage (R5)
                CREATE TABLE IF NOT EXISTS embeddings (
                    path TEXT NOT NULL,
                    chunk_ord INTEGER NOT NULL,
                    vec BLOB NOT NULL,
                    chunk_text TEXT NOT NULL,
                    PRIMARY KEY (path, chunk_ord)
                );

                -- Dirty ledger for write-through incremental updates (R4)
                CREATE TABLE IF NOT EXISTS embeddings_dirty (
                    path TEXT PRIMARY KEY,
                    op TEXT NOT NULL DEFAULT 'upsert',
                    marked_at TEXT NOT NULL
                );
            """)
            conn.commit()
            self._migrate_entity_type_column(conn)

        logger.debug("Database initialised at %s", self.db_path)

    def _migrate_entity_type_column(self, conn: sqlite3.Connection) -> None:
        """R2 migration: ensure the ``entity_type`` column *and* its facet index.

        ``CREATE TABLE IF NOT EXISTS`` never alters an already-existing
        ``documents`` table, so a store created before R2 would otherwise
        never gain the ``entity_type`` column. The column is added (when
        missing) via ``ALTER TABLE`` — checked with ``PRAGMA table_info`` so
        the ALTER is a no-op once migrated. The facet index is then created
        *unconditionally* (``IF NOT EXISTS``) so that BOTH a fresh store (whose
        ``CREATE TABLE`` already carries ``entity_type``, so the ALTER is
        skipped) and a migrated pre-R2 store end up with the index. The index
        deliberately lives here rather than in the main DDL script: that script
        runs before this migration, and on a pre-R2 store it would reference a
        not-yet-added column and crash ``Database`` initialisation. This is the
        path ``cfab rebuild`` exercises to backfill an existing store.
        """
        cols = [row[1] for row in conn.execute("PRAGMA table_info(documents)").fetchall()]
        if "entity_type" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN entity_type TEXT")
            logger.info("Migrated documents table: added entity_type column")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_entity_type ON documents(entity_type)"
        )
        conn.commit()

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    def clear(self) -> None:
        """Clear all documents from the database."""
        with self.connection() as conn:
            conn.execute("DELETE FROM documents")
            conn.commit()
        logger.info("Database cleared")

    def get_document_count(self) -> int:
        """Return number of indexed documents."""
        with self.connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]

    def get_index_timestamp(self) -> Optional[str]:
        """Return the last-indexed-at timestamp, or None."""
        with self.connection() as conn:
            row = conn.execute(
                "SELECT value FROM index_meta WHERE key = 'indexed_at'"
            ).fetchone()
            return row[0] if row else None

    def set_index_timestamp(self, timestamp: str) -> None:
        """Persist the index timestamp."""
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES ('indexed_at', ?)",
                [timestamp],
            )
            conn.commit()

    def get_stats(self) -> dict:
        """Return index statistics."""
        with self.connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]

            type_counts: dict = {}
            for row in conn.execute(
                "SELECT doc_type, COUNT(*) as cnt FROM documents GROUP BY doc_type"
            ).fetchall():
                type_counts[row["doc_type"]] = row["cnt"]

            project_counts: dict = {}
            for row in conn.execute(
                "SELECT project_id, COUNT(*) as cnt FROM documents"
                " WHERE project_id IS NOT NULL GROUP BY project_id"
            ).fetchall():
                project_counts[row["project_id"]] = row["cnt"]

            return {
                "total_documents": total,
                "by_type": type_counts,
                "by_project": project_counts,
                "indexed_at": self.get_index_timestamp(),
            }

    # ------------------------------------------------------------------
    # Write-through helpers (take an open connection — caller manages txn)
    # ------------------------------------------------------------------

    def upsert_document(
        self,
        conn: sqlite3.Connection,
        path: str,
        project_id: Optional[str],
        doc_type: str,
        title: str,
        content: str,
        source_path: Optional[str],
        updated_at: str,
        entity_type: Optional[str] = None,
    ) -> None:
        """Rowid-preserving upsert — INSERT … ON CONFLICT(path) DO UPDATE.

        The FTS triggers fire automatically because they are AFTER INSERT /
        AFTER UPDATE triggers on the documents table. ``entity_type`` (R2) is
        ``None`` for knowledge documents and one of ``epic``/``quest``/
        ``feature`` for planning-entity rows.
        """
        conn.execute(
            """
            INSERT INTO documents (path, project_id, doc_type, entity_type, title, content, source_path, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                project_id  = excluded.project_id,
                doc_type    = excluded.doc_type,
                entity_type = excluded.entity_type,
                title       = excluded.title,
                content     = excluded.content,
                source_path = excluded.source_path,
                updated_at  = excluded.updated_at
            """,
            [path, project_id, doc_type, entity_type, title, content, source_path, updated_at],
        )

    def delete_document(self, conn: sqlite3.Connection, path: str) -> None:
        """Delete a document by path (FTS delete trigger fires automatically)."""
        conn.execute("DELETE FROM documents WHERE path = ?", [path])

    def mark_dirty(
        self,
        conn: sqlite3.Connection,
        path: str,
        op: str = "upsert",
    ) -> None:
        """Mark a path as dirty in the embeddings dirty ledger."""
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT OR REPLACE INTO embeddings_dirty (path, op, marked_at) VALUES (?, ?, ?)",
            [path, op, now],
        )

    def drain_dirty(self, conn: sqlite3.Connection) -> list[dict]:
        """Return and clear all dirty ledger entries.

        Called at flush time (e.g. by VectorIndex.flush_dirty).
        """
        rows = conn.execute(
            "SELECT path, op FROM embeddings_dirty"
        ).fetchall()
        conn.execute("DELETE FROM embeddings_dirty")
        return [{"path": row["path"], "op": row["op"]} for row in rows]
