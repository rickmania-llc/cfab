"""Build the FTS search index from knowledge layer markdown files.

Lifted from cfab_mcp.index.indexer — no mcp.* imports.

Fixes applied:
  - _classify_doc: integration check uses "integrations/" (no leading slash)
    so that files at integrations/<id>.md classify correctly.

R2 addition: planning-entity ingestion (epic/quest/feature), so the command
palette (D:14) can find planning entities by name via the keyword FTS path.
See ``Indexer._index_planning_entities``.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .database import Database
from .reader import KnowledgeReader

logger = logging.getLogger("cfab.search.indexer")


class Indexer:
    """Builds the FTS search index from knowledge layer markdown files."""

    def __init__(self, db: Database, reader: KnowledgeReader) -> None:
        self.db = db
        self.reader = reader

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _extract_title(self, content: str) -> str:
        """Extract first ``# `` heading as title."""
        for line in content.split("\n"):
            if line.startswith("# "):
                return line[2:].strip()
        return "Untitled"

    def _classify_doc(self, path: str) -> str:
        """Classify document type based on its relative path.

        Note: the integration check intentionally uses ``"integrations/"``
        (no leading slash) so that top-level integrations/<id>.md files are
        classified correctly.
        """
        if "/code-map/" in path:
            return "code-map"
        elif "/systems/" in path:
            return "system"
        elif "integrations/" in path:
            return "integration"
        elif path.endswith("overview.md"):
            return "overview"
        elif path.endswith("tech-stack.md"):
            return "tech-stack"
        return "other"

    def _extract_project_id(self, path: str) -> Optional[str]:
        """Extract project ID from a relative knowledge-root path."""
        if path.startswith("projects/"):
            parts = path.split("/")
            if len(parts) >= 2:
                return parts[1]
        return None

    def _extract_source_path(self, path: str) -> Optional[str]:
        """Extract source code path from a code-map relative path."""
        if "/code-map/" in path:
            parts = path.split("/code-map/")
            if len(parts) == 2:
                source = parts[1]
                if source.endswith("/index.md"):
                    source = source[:-9]
                elif source.endswith(".md"):
                    source = source[:-3]
                return source if source else None
        return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def index_all(self) -> int:
        """Index all markdown files in the knowledge base, plus planning entities.

        Clears the existing index first, then re-indexes everything. This is
        also the migration path (`cfab rebuild`) that backfills the R2
        ``entity_type`` column / planning-entity rows into a pre-R2 store.
        Returns the total number of documents indexed (knowledge + planning).
        """
        logger.info("Starting full index rebuild…")

        self.db.clear()

        documents = []
        knowledge_root = self.reader.knowledge_root
        now = datetime.now(timezone.utc).isoformat()

        for md_file in knowledge_root.rglob("*.md"):
            if md_file.name.startswith("CANDIDATES"):
                continue
            if md_file.name == "README.md":
                continue

            try:
                content = md_file.read_text(encoding="utf-8")
            except Exception as exc:
                logger.warning("Failed to read %s: %s", md_file, exc)
                continue

            rel_path = str(md_file.relative_to(knowledge_root))

            documents.append({
                "path": rel_path,
                "project_id": self._extract_project_id(rel_path),
                "doc_type": self._classify_doc(rel_path),
                "entity_type": None,
                "title": self._extract_title(content),
                "content": content,
                "source_path": self._extract_source_path(rel_path),
                "updated_at": now,
            })

        if documents:
            with self.db.connection() as conn:
                conn.executemany(
                    """
                    INSERT INTO documents
                        (path, project_id, doc_type, entity_type, title, content, source_path, updated_at)
                    VALUES
                        (:path, :project_id, :doc_type, :entity_type, :title, :content, :source_path, :updated_at)
                    """,
                    documents,
                )
                conn.commit()

        planning_count = self._index_planning_entities()

        self.db.set_index_timestamp(datetime.now(timezone.utc).isoformat())
        total = len(documents) + planning_count
        logger.info(
            "Indexed %d documents (%d knowledge + %d planning entities)",
            total, len(documents), planning_count,
        )
        return total

    # ------------------------------------------------------------------
    # R2 — planning-entity ingestion (closes C4)
    # ------------------------------------------------------------------

    def _index_planning_entities(self) -> int:
        """Ingest epic/quest/feature entities into ``documents`` (R2).

        Planning entities are addressed by a synthetic ``path`` (never a
        real knowledge_root-relative file) so they never collide with a
        knowledge-doc row and stay stable/rowid-preserving across rebuilds:
          - epic:    ``planning/{epic}/epic.json``
          - quest:   ``planning/{epic}/quests/{slug}/quest.json``
          - feature: ``planning/{epic}/features/{slug}/feature.json``

        The synthetic path also lets the search layer parse back
        ``(epic, slug)`` identity for the palette without a further schema
        change (see ``search/fts.py::_parse_planning_identity``).

        Reads ``planning/epics.json`` + each epic's ``epic.json`` directly
        (not via any planning verb) — this is a read-only indexing pass, not
        a planning-store write. Returns the number of planning-entity rows
        written (0 if no planning/ store exists yet).
        """
        planning_root = self.reader.knowledge_root.parent / "planning"
        epics_file = planning_root / "epics.json"
        if not epics_file.exists():
            return 0

        try:
            registry = json.loads(epics_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to read %s: %s", epics_file, exc)
            return 0

        now = datetime.now(timezone.utc).isoformat()
        rows: list[dict] = []

        for entry in registry.get("epics", []):
            epic_slug = entry.get("slug")
            if not epic_slug:
                continue

            epic_json = planning_root / "epics" / epic_slug / "epic.json"
            epic_data: dict = {}
            if epic_json.exists():
                try:
                    epic_data = json.loads(epic_json.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as exc:
                    logger.warning("Failed to read %s: %s", epic_json, exc)
                    epic_data = {}

            epic_name = epic_data.get("name", entry.get("name", epic_slug))
            epic_status = epic_data.get("status", entry.get("status", ""))
            rows.append({
                "path": f"planning/{epic_slug}/epic.json",
                "project_id": None,
                "doc_type": "planning",
                "entity_type": "epic",
                "title": epic_name,
                "content": f"{epic_slug} {epic_name} {epic_status}",
                "source_path": None,
                "updated_at": now,
            })

            for q in epic_data.get("quests", []):
                q_slug = q.get("slug")
                if not q_slug:
                    continue
                q_name = q.get("name", q_slug)
                q_status = q.get("status", "")
                rows.append({
                    "path": f"planning/{epic_slug}/quests/{q_slug}/quest.json",
                    "project_id": None,
                    "doc_type": "planning",
                    "entity_type": "quest",
                    "title": q_name,
                    "content": f"{q_slug} {q_name} {q_status} {epic_slug}",
                    "source_path": None,
                    "updated_at": now,
                })

            for f in epic_data.get("features", []):
                f_slug = f.get("slug")
                if not f_slug:
                    continue
                f_name = f.get("name", f_slug)
                f_status = f.get("status", "")
                rows.append({
                    "path": f"planning/{epic_slug}/features/{f_slug}/feature.json",
                    "project_id": None,
                    "doc_type": "planning",
                    "entity_type": "feature",
                    "title": f_name,
                    "content": f"{f_slug} {f_name} {f_status} {epic_slug}",
                    "source_path": None,
                    "updated_at": now,
                })

        if not rows:
            return 0

        with self.db.connection() as conn:
            conn.executemany(
                """
                INSERT INTO documents
                    (path, project_id, doc_type, entity_type, title, content, source_path, updated_at)
                VALUES
                    (:path, :project_id, :doc_type, :entity_type, :title, :content, :source_path, :updated_at)
                ON CONFLICT(path) DO UPDATE SET
                    project_id  = excluded.project_id,
                    doc_type    = excluded.doc_type,
                    entity_type = excluded.entity_type,
                    title       = excluded.title,
                    content     = excluded.content,
                    source_path = excluded.source_path,
                    updated_at  = excluded.updated_at
                """,
                rows,
            )
            conn.commit()

        return len(rows)

    def index_project(self, project_id: str) -> int:
        """Re-index a single project (replaces its existing documents).

        Returns the number of documents indexed for the project.
        """
        logger.info("Re-indexing project: %s", project_id)

        with self.db.connection() as conn:
            conn.execute("DELETE FROM documents WHERE project_id = ?", [project_id])
            conn.commit()

        project_dir = self.reader.knowledge_root / "projects" / project_id
        if not project_dir.exists():
            logger.warning("Project directory not found: %s", project_dir)
            return 0

        documents = []
        now = datetime.now(timezone.utc).isoformat()

        for md_file in project_dir.rglob("*.md"):
            if md_file.name.startswith("CANDIDATES"):
                continue
            if md_file.name == "README.md":
                continue

            try:
                content = md_file.read_text(encoding="utf-8")
            except Exception as exc:
                logger.warning("Failed to read %s: %s", md_file, exc)
                continue

            rel_path = str(md_file.relative_to(self.reader.knowledge_root))

            documents.append({
                "path": rel_path,
                "project_id": project_id,
                "doc_type": self._classify_doc(rel_path),
                "title": self._extract_title(content),
                "content": content,
                "source_path": self._extract_source_path(rel_path),
                "updated_at": now,
            })

        with self.db.connection() as conn:
            conn.executemany(
                """
                INSERT INTO documents
                    (path, project_id, doc_type, title, content, source_path, updated_at)
                VALUES
                    (:path, :project_id, :doc_type, :title, :content, :source_path, :updated_at)
                """,
                documents,
            )
            conn.commit()

        logger.info("Indexed %d documents for project %s", len(documents), project_id)
        return len(documents)
