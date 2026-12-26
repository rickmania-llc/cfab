"""Write-through indexing: FTS upsert + dirty-marker on the knowledge verb's write.

Three entry points:

``derive_from_disk(cfab_dir, written_paths, deleted_paths)``  (R1/R3 — canonical)
    Re-derives the ``documents`` rows and FTS postings by **reading the
    committed ``.md`` files back from disk** (not from any in-memory buffer).
    Opens its own SQLite connection and commits.  Propagates exceptions so the
    caller can decide whether to keep or clear the journal marker.  This is the
    single derive entry point shared by the verb sites (post-Transaction-commit)
    and journal replay.

``reindex_in_txn(conn, cfab_dir, written, deleted)``  (legacy — kept for backward compat)
    Performs the rowid-preserving FTS upsert / delete **and** the
    ``embeddings_dirty`` marker against the verb's *open* SQLite connection,
    operating on the in-memory document content.  No longer called by the
    gateway verbs (which now use the file-first ordering), but retained for
    out-of-band use and backward-compatible imports.

``reindex_files(cfab_dir, paths_written, paths_deleted)``  (legacy/fallback)
    Safe-on-error post-commit variant.  Errors are logged but never propagated.
    Retained for backward-compatible imports and out-of-band reindex.

Indexable path rules:
  - Must end in .md
  - Must NOT start with "CANDIDATES"
  - Must NOT be README.md
  - Must live under knowledge_root (i.e. be a relative child of it)
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

logger = logging.getLogger("cfab.search.write_through")


def _is_indexable(path: Path, knowledge_root: Path) -> bool:
    """Return True if the path is an indexable knowledge document."""
    if path.suffix.lower() != ".md":
        return False
    if path.name.startswith("CANDIDATES"):
        return False
    if path.name == "README.md":
        return False
    # Must be under knowledge_root
    try:
        path.relative_to(knowledge_root)
        return True
    except ValueError:
        return False


def _relative_path(path: Path, knowledge_root: Path) -> str:
    """Return path relative to knowledge_root as a string."""
    return str(path.relative_to(knowledge_root))


def _classify_doc(rel_path: str) -> str:
    """Classify document type from relative path."""
    if "/code-map/" in rel_path:
        return "code-map"
    elif "/systems/" in rel_path:
        return "system"
    elif "integrations/" in rel_path:
        return "integration"
    elif rel_path.endswith("overview.md"):
        return "overview"
    elif rel_path.endswith("tech-stack.md"):
        return "tech-stack"
    return "other"


def _extract_project_id(rel_path: str) -> Optional[str]:
    """Extract project ID from relative path."""
    if rel_path.startswith("projects/"):
        parts = rel_path.split("/")
        if len(parts) >= 2:
            return parts[1]
    return None


def _extract_source_path(rel_path: str) -> Optional[str]:
    """Extract source path from code-map relative path."""
    if "/code-map/" in rel_path:
        parts = rel_path.split("/code-map/")
        if len(parts) == 2:
            source = parts[1]
            if source.endswith("/index.md"):
                source = source[:-9]
            elif source.endswith(".md"):
                source = source[:-3]
            return source if source else None
    return None


def _extract_title(content: str) -> str:
    """Extract first # heading as document title."""
    for line in content.split("\n"):
        if line.startswith("# "):
            return line[2:].strip()
    return "Untitled"


def _apply_upsert(db, conn, path: Path, content: str, knowledge_root: Path, now: str) -> None:
    """Upsert one document row + mark it dirty (on the given connection)."""
    rel_path = _relative_path(path, knowledge_root)
    db.upsert_document(
        conn,
        path=rel_path,
        project_id=_extract_project_id(rel_path),
        doc_type=_classify_doc(rel_path),
        title=_extract_title(content),
        content=content,
        source_path=_extract_source_path(rel_path),
        updated_at=now,
    )
    db.mark_dirty(conn, rel_path, op="upsert")


def _apply_delete(db, conn, path: Path, knowledge_root: Path) -> None:
    """Delete one document row + mark it dirty (on the given connection)."""
    rel_path = _relative_path(path, knowledge_root)
    db.delete_document(conn, rel_path)
    db.mark_dirty(conn, rel_path, op="delete")


def derive_from_disk(
    cfab_dir: Path,
    written_paths: Optional[List[Path]] = None,
    deleted_paths: Optional[List[Path]] = None,
) -> None:
    """Re-derive ``documents`` rows from committed ``.md`` files on disk (R1/R3).

    This is the **canonical derive entry point** shared by the verb sites
    (called after the ``Transaction`` commits the ``.md``) and journal replay.
    It reads content from the committed files, not from any in-memory buffer,
    so SQLite can only ever trail the filesystem, never lead it.

    For ``written_paths``: reads each file from disk and upserts a ``documents``
    row + FTS postings + ``embeddings_dirty`` marker.  If a path is not
    indexable (non-``.md``, ``CANDIDATES*``, ``README.md``, outside
    ``knowledge_root``) it is silently skipped.

    For ``deleted_paths``: deletes each ``documents`` row + marks dirty.

    Exceptions PROPAGATE — the caller decides whether to clear the journal
    marker (on success) or keep it for retry (on failure).

    Args:
        cfab_dir:    Root of the ``~/.cfab/`` store.
        written_paths: Absolute paths of files committed to disk (upsert).
        deleted_paths: Absolute paths of files removed (delete).
    """
    written_paths = written_paths or []
    deleted_paths = deleted_paths or []

    knowledge_root = cfab_dir / "knowledge"
    db_path = cfab_dir / "knowledge.db"

    indexable_written = [p for p in written_paths if _is_indexable(p, knowledge_root)]
    indexable_deleted = [p for p in deleted_paths if _is_indexable(p, knowledge_root)]

    if not indexable_written and not indexable_deleted:
        return  # JSON-only writes do nothing

    from .database import Database

    db = Database(db_path)
    now = datetime.now(timezone.utc).isoformat()

    with db.connection() as conn:
        for path in indexable_written:
            content = path.read_text(encoding="utf-8")
            _apply_upsert(db, conn, path, content, knowledge_root, now)
        for path in indexable_deleted:
            _apply_delete(db, conn, path, knowledge_root)
        conn.commit()


def reindex_in_txn(
    conn: sqlite3.Connection,
    cfab_dir: Path,
    written: Optional[List[Tuple[Path, str]]] = None,
    deleted: Optional[List[Path]] = None,
) -> None:
    """FTS upsert + dirty-marker on the verb's *open* connection (R4).

    Performs the keyword leg (rowid-preserving upsert / delete, which fires the
    FTS sync triggers) and records the per-document ``embeddings_dirty`` marker
    on ``conn`` *without committing* — the caller owns the transaction boundary.
    The document content is supplied in memory (``written`` is a list of
    ``(absolute_path, content)`` pairs) so this runs **before** the verb's file
    write reaches disk; the verb commits the SQLite work and the ``.md`` file
    together (atomic write boundary).  Exceptions PROPAGATE so the enclosing
    ``Transaction`` rolls back the staged file writes (no partial state).

    Args:
        conn:        Open SQLite connection (caller commits / rolls back).
        cfab_dir:  Root of the ~/.cfab/ store.
        written:     (absolute path, content) pairs for written/updated files.
        deleted:     Absolute paths of files that were deleted.
    """
    written = written or []
    deleted = deleted or []

    knowledge_root = cfab_dir / "knowledge"

    indexable_written = [(p, c) for (p, c) in written if _is_indexable(p, knowledge_root)]
    indexable_deleted = [p for p in deleted if _is_indexable(p, knowledge_root)]

    if not indexable_written and not indexable_deleted:
        return  # JSON-only writes do nothing

    from .database import Database

    db = Database(cfab_dir / "knowledge.db")
    now = datetime.now(timezone.utc).isoformat()

    for path, content in indexable_written:
        _apply_upsert(db, conn, path, content, knowledge_root, now)
    for path in indexable_deleted:
        _apply_delete(db, conn, path, knowledge_root)


def reindex_files(
    cfab_dir: Path,
    paths_written: List[Path],
    paths_deleted: Optional[List[Path]] = None,
) -> None:
    """Post-commit FTS upsert/delete + dirty-marker (legacy / safe-on-error).

    Opens its own connection and reads content from disk.  Safe-on-error: all
    exceptions are caught and logged, never propagated.  The gateway verbs use
    ``reindex_in_txn`` instead (atomic with the write); this remains for
    out-of-band reindex and backward-compatible imports.

    Args:
        cfab_dir:     Root of the ~/.cfab/ store.
        paths_written:  Absolute paths of files that were written/updated.
        paths_deleted:  Absolute paths of files that were deleted.
    """
    if paths_deleted is None:
        paths_deleted = []

    knowledge_root = cfab_dir / "knowledge"
    db_path = cfab_dir / "knowledge.db"

    # Filter to indexable paths
    indexable_written = [p for p in paths_written if _is_indexable(p, knowledge_root)]
    indexable_deleted = [p for p in paths_deleted if _is_indexable(p, knowledge_root)]

    if not indexable_written and not indexable_deleted:
        return  # JSON-only writes do nothing

    try:
        from .database import Database
        db = Database(db_path)
        now = datetime.now(timezone.utc).isoformat()

        with db.connection() as conn:
            # Upsert written documents
            for path in indexable_written:
                try:
                    content = path.read_text(encoding="utf-8")
                except Exception as exc:
                    logger.warning("write_through: failed to read %s: %s", path, exc)
                    continue
                _apply_upsert(db, conn, path, content, knowledge_root, now)

            # Delete removed documents
            for path in indexable_deleted:
                _apply_delete(db, conn, path, knowledge_root)

            conn.commit()

    except Exception as exc:
        logger.error("write_through: reindex_files failed: %s", exc)
