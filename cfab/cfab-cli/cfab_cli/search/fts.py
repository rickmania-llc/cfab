"""Full-text search using SQLite FTS5.

Lifted from cfab_mcp.index.fts — no mcp.* imports.
"""

import logging
from typing import Optional

from .config import DEFAULT_SEARCH_LIMIT
from .database import Database
from .reader import KnowledgeReader

logger = logging.getLogger("cfab.search.fts")


class FTSSearch:
    """Full-text search using SQLite FTS5."""

    def __init__(self, db: Database, reader: KnowledgeReader) -> None:
        self.db = db
        self.reader = reader

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _escape_query(self, query: str) -> str:
        """Strip FTS5 special characters from the query."""
        special_chars = ['"', "'", '*', '-', '+', '(', ')', ':']
        escaped = query
        for char in special_chars:
            escaped = escaped.replace(char, ' ')
        return ' '.join(escaped.split())

    def _parse_planning_identity(
        self, path: str, entity_type: Optional[str]
    ) -> tuple[Optional[str], Optional[str]]:
        """Derive ``(epic, slug)`` from a planning-entity's synthetic path (R2).

        Synthetic path shapes (see ``indexer.py::_index_planning_entities``):
          - epic:    ``planning/{epic}/epic.json``               -> (epic, epic)
          - quest:   ``planning/{epic}/quests/{slug}/quest.json`` -> (epic, slug)
          - feature: ``planning/{epic}/features/{slug}/feature.json`` -> (epic, slug)

        Returns ``(None, None)`` for knowledge documents (entity_type is
        None) or an unparseable path.
        """
        if not entity_type:
            return None, None
        parts = path.split("/")
        if entity_type == "epic" and len(parts) >= 2:
            return parts[1], parts[1]
        if entity_type in ("quest", "feature") and len(parts) >= 4:
            return parts[1], parts[3]
        return None, None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        project_id: Optional[str] = None,
        doc_type: Optional[str] = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
        entity_type: Optional[str] = None,
    ) -> list[dict]:
        """Search documents using FTS5.

        Returns a list of result dicts, each containing: path, project_id,
        project_path, doc_type, entity_type, epic, slug, title, source_path,
        snippet, score. ``entity_type``/``epic``/``slug`` are ``None`` for
        knowledge-document results (R2 adds these for planning entities).
        """
        escaped_query = self._escape_query(query)
        if not escaped_query.strip():
            return []

        words = escaped_query.split()
        fts_query = ' OR '.join(f'"{word}"' for word in words if word)

        sql = """
            SELECT
                d.path,
                d.project_id,
                d.doc_type,
                d.entity_type,
                d.title,
                d.source_path,
                snippet(documents_fts, 1, '<mark>', '</mark>', '...', 40) as snippet,
                bm25(documents_fts) as score
            FROM documents_fts
            JOIN documents d ON documents_fts.rowid = d.id
            WHERE documents_fts MATCH ?
        """
        params: list = [fts_query]

        if project_id:
            sql += " AND d.project_id = ?"
            params.append(project_id)

        if doc_type:
            sql += " AND d.doc_type = ?"
            params.append(doc_type)

        if entity_type:
            sql += " AND d.entity_type = ?"
            params.append(entity_type)

        sql += " ORDER BY score LIMIT ?"
        params.append(limit)

        results: list[dict] = []

        with self.db.connection() as conn:
            try:
                rows = conn.execute(sql, params).fetchall()
            except Exception as exc:
                logger.error("FTS search failed: %s", exc)
                return self._fallback_search(query, project_id, doc_type, limit, entity_type)

            for row in rows:
                project_path = None
                if row["project_id"]:
                    path_info = self.reader.get_project_path(row["project_id"])
                    if path_info:
                        project_path = path_info["path"]

                row_entity_type = row["entity_type"]
                epic_id, slug = self._parse_planning_identity(row["path"], row_entity_type)

                results.append({
                    "path": row["path"],
                    "project_id": row["project_id"],
                    "project_path": project_path,
                    "doc_type": row["doc_type"],
                    "entity_type": row_entity_type,
                    "epic": epic_id,
                    "slug": slug,
                    "title": row["title"],
                    "source_path": row["source_path"],
                    "snippet": row["snippet"],
                    "score": abs(row["score"]),  # BM25 returns negative scores
                })

        return results

    def _fallback_search(
        self,
        query: str,
        project_id: Optional[str] = None,
        doc_type: Optional[str] = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
        entity_type: Optional[str] = None,
    ) -> list[dict]:
        """Fallback LIKE search when FTS5 fails."""
        logger.info("Using fallback LIKE search")

        sql = """
            SELECT
                path,
                project_id,
                doc_type,
                entity_type,
                title,
                source_path,
                substr(content, 1, 200) as snippet
            FROM documents
            WHERE (title LIKE ? OR content LIKE ?)
        """
        like_pattern = f"%{query}%"
        params: list = [like_pattern, like_pattern]

        if project_id:
            sql += " AND project_id = ?"
            params.append(project_id)

        if doc_type:
            sql += " AND doc_type = ?"
            params.append(doc_type)

        if entity_type:
            sql += " AND entity_type = ?"
            params.append(entity_type)

        sql += " LIMIT ?"
        params.append(limit)

        results: list[dict] = []

        with self.db.connection() as conn:
            rows = conn.execute(sql, params).fetchall()

            for row in rows:
                project_path = None
                if row["project_id"]:
                    path_info = self.reader.get_project_path(row["project_id"])
                    if path_info:
                        project_path = path_info["path"]

                row_entity_type = row["entity_type"]
                epic_id, slug = self._parse_planning_identity(row["path"], row_entity_type)

                results.append({
                    "path": row["path"],
                    "project_id": row["project_id"],
                    "project_path": project_path,
                    "doc_type": row["doc_type"],
                    "entity_type": row_entity_type,
                    "epic": epic_id,
                    "slug": slug,
                    "title": row["title"],
                    "source_path": row["source_path"],
                    "snippet": row["snippet"] + "...",
                    "score": 1.0,
                })

        return results
