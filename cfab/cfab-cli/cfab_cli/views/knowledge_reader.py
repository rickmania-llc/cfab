"""Lifted KnowledgeReader for the cfab CLI read layer.

This is the single copy shared by read-views and search-absorption.
It reads from CFAB_DIR (canonical env var; CFAB_ROOT is the deprecated
legacy fallback used by the knowledge-mcp package — not imported here).

All reads are synchronous (no async/aiofiles) — the CLI is a subprocess, not
a web server.  No write path is imported; all methods are read-only.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .. import local_config, project_resolver

logger = logging.getLogger("cfab.views.knowledge_reader")


# ---------------------------------------------------------------------------
# Data models (parallel to cfab_mcp/data/models.py but owned by CLI)
# ---------------------------------------------------------------------------


@dataclass
class Component:
    """A project component (e.g., frontend, backend, worker)."""
    name: str
    type: str
    technology: str
    description: str


@dataclass
class SystemSummary:
    """Summary info for a system (from project index)."""
    slug: str
    name: str
    description: str
    entry_points: list[str] = field(default_factory=list)


@dataclass
class Project:
    """Full project details."""
    id: str
    name: str
    description: str
    path: Optional[str]
    branch: str
    indexed_at: Optional[str] = None
    status: Optional[str] = None
    git_commit: Optional[str] = None
    components: list[Component] = field(default_factory=list)
    systems: list[SystemSummary] = field(default_factory=list)
    overview: Optional[str] = None
    tech_stack: Optional[str] = None
    # R4/4a: archive lifecycle flag (separate from the `status` indexing
    # field — see verbs/knowledge/project.py). Defaults to False so a
    # pre-refine store with no `archived` key reads as not-archived.
    archived: bool = False
    folder: str = ""
    path_source: str = project_resolver.SOURCE_UNRESOLVED


@dataclass
class System:
    """Full system documentation."""
    project_id: str
    slug: str
    name: str
    description: str
    content: str
    entry_points: list[str] = field(default_factory=list)


@dataclass
class Integration:
    """Cross-project integration documentation."""
    id: str
    name: str
    type: str
    status: str
    description: str
    projects: list[str] = field(default_factory=list)
    documented_at: Optional[str] = None
    content: Optional[str] = None


@dataclass
class CodeMap:
    """Code-map documentation for a source directory."""
    project_id: str
    source_path: str
    content: str
    parent: Optional[str] = None
    children: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------


class KnowledgeReader:
    """Reads and parses the knowledge layer from ~/.cfab/knowledge/.

    Instantiate with the knowledge_root path (defaults to
    ``{cfab_dir}/knowledge``).  All methods are synchronous and read-only.
    """

    def __init__(self, knowledge_root: Path) -> None:
        self.knowledge_root = knowledge_root
        self.projects_file = knowledge_root / "projects.json"
        self.integrations_dir = knowledge_root / "integrations"
        self._cfg: Optional[local_config.LocalConfig] = None

    def machine_config(self) -> local_config.LocalConfig:
        """Return the machine config, loaded once per reader (i.e. once per command)."""
        if self._cfg is None:
            self._cfg = local_config.load()
        return self._cfg

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _read_json(self, path: Path) -> Optional[dict]:
        if not path.exists():
            logger.debug("JSON file not found: %s", path)
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to read JSON %s: %s", path, exc)
            return None

    def _read_markdown(self, path: Path) -> Optional[str]:
        if not path.exists():
            logger.debug("Markdown file not found: %s", path)
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error("Failed to read markdown %s: %s", path, exc)
            return None

    def _extract_title(self, content: str) -> str:
        for line in content.split("\n"):
            if line.startswith("# "):
                return line[2:].strip()
        return "Untitled"

    def _extract_description(self, content: str) -> str:
        lines = content.split("\n")
        for i, line in enumerate(lines):
            if line.startswith("# "):
                for j in range(i + 1, len(lines)):
                    stripped = lines[j].strip()
                    if stripped and not stripped.startswith("#"):
                        return stripped
                break
        return ""

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------

    def list_projects(self) -> list[dict]:
        """Get list of all projects with summary info."""
        data = self._read_json(self.projects_file)
        if not data:
            return []

        cfg = self.machine_config()
        projects = []
        for p in data.get("projects", []):
            project_dir = self.knowledge_root / "projects" / p["id"]
            index_data = self._read_json(project_dir / "index.json") or {}
            resolved = project_resolver.resolve(p["id"], p, cfg)
            projects.append({
                "id": p["id"],
                "name": p.get("display_name", p["id"]),
                "description": index_data.get("description", ""),
                "path": resolved["path"],
                "folder": resolved["folder"],
                "path_source": resolved["source"],
                "branch": p.get("branch", "main"),
                "indexed_at": p.get("indexed_at", ""),
                "status": p.get("status", ""),
                "git_commit": p.get("git_commit", ""),
                # R4/4a: default False for a pre-refine store with no
                # `archived` key.
                "archived": p.get("archived", False),
                "stats": {
                    "systems": len(index_data.get("systems", [])),
                    "components": len(index_data.get("components", [])),
                    "code_map_files": len([
                        f for f in index_data.get("files", [])
                        if "code-map" in f
                    ]),
                },
            })
        return projects

    def get_project(self, project_id: str) -> Optional[Project]:
        """Get full project details."""
        project_dir = self.knowledge_root / "projects" / project_id
        index_data = self._read_json(project_dir / "index.json") if project_dir.exists() else None
        if not index_data:
            # A registered project with no index.json yet is answered from the registry alone.
            registered = any(
                p.get("id") == project_id
                for p in (self._read_json(self.projects_file) or {}).get("projects", [])
            )
            if not registered:
                return None
            index_data = {}

        components = [
            Component(
                name=c.get("name", ""),
                type=c.get("type", ""),
                technology=c.get("technology", ""),
                description=c.get("description", ""),
            )
            for c in index_data.get("components", [])
        ]
        systems = [
            SystemSummary(
                slug=s.get("slug", ""),
                name=s.get("name", ""),
                description=s.get("description", ""),
                entry_points=s.get("entry_points", []),
            )
            for s in index_data.get("systems", [])
        ]

        overview = self._read_markdown(project_dir / "overview.md")
        tech_stack = self._read_markdown(project_dir / "tech-stack.md")

        projects_data = self._read_json(self.projects_file) or {}
        project_meta: dict = {}
        for p in projects_data.get("projects", []):
            if p["id"] == project_id:
                project_meta = p
                break
        # index.json may still carry a pre-migration machine path; never trust it.
        resolved = project_resolver.resolve(project_id, project_meta, self.machine_config())

        return Project(
            id=index_data.get("id", project_id),
            name=index_data.get(
                "name", project_meta.get("display_name", project_id)
            ),
            description=index_data.get("description", ""),
            path=resolved["path"],
            branch=index_data.get("branch", project_meta.get("branch", "main")),
            indexed_at=project_meta.get("indexed_at"),
            status=project_meta.get("status"),
            git_commit=project_meta.get("git_commit"),
            components=components,
            systems=systems,
            overview=overview,
            tech_stack=tech_stack,
            archived=project_meta.get("archived", False),
            folder=resolved["folder"],
            path_source=resolved["source"],
        )

    def get_project_path(self, project_id: str) -> Optional[dict]:
        """Return ``{project_id, path, branch, exists, folder, source}``, or None if unregistered."""
        return project_resolver.resolve_from_store(
            self.knowledge_root, project_id, cfg=self.machine_config()
        )

    def list_projects_raw(self) -> list[dict]:
        """Return the raw projects list from projects.json."""
        data = self._read_json(self.projects_file)
        if not data:
            return []
        return data.get("projects", [])

    # ------------------------------------------------------------------
    # Code maps
    # ------------------------------------------------------------------

    def get_code_map(self, project_id: str, source_path: str) -> Optional[CodeMap]:
        """Get code-map for a specific directory."""
        project_dir = self.knowledge_root / "projects" / project_id
        if source_path.startswith("/"):
            source_path = source_path[1:]

        if source_path:
            code_map_path = project_dir / "code-map" / source_path / "index.md"
        else:
            code_map_path = project_dir / "code-map" / "index.md"

        if not code_map_path.exists():
            code_map_path = project_dir / "code-map" / f"{source_path}.md"

        if not code_map_path.exists():
            return None

        content = self._read_markdown(code_map_path)
        if not content:
            return None

        parent = None
        if "/" in source_path:
            parent = "/".join(source_path.split("/")[:-1])
        elif source_path:
            parent = ""

        children: list[str] = []
        if source_path:
            source_dir = project_dir / "code-map" / source_path
        else:
            source_dir = project_dir / "code-map"

        if source_dir.is_dir():
            for child_dir in source_dir.iterdir():
                if child_dir.is_dir() and (child_dir / "index.md").exists():
                    children.append(child_dir.name)

        return CodeMap(
            project_id=project_id,
            source_path=source_path or "",
            content=content,
            parent=parent,
            children=sorted(children),
        )

    def get_code_map_toc(self, project_id: str) -> dict:
        """Get table of contents for project's code-map."""
        code_map_dir = self.knowledge_root / "projects" / project_id / "code-map"
        if not code_map_dir.exists():
            return {}

        toc: dict = {}
        for md_file in code_map_dir.rglob("index.md"):
            rel_path = md_file.parent.relative_to(code_map_dir)
            path_str = str(rel_path) if str(rel_path) != "." else ""
            children: list[str] = []
            for child in md_file.parent.iterdir():
                if child.is_dir() and (child / "index.md").exists():
                    children.append(child.name)
            toc[path_str] = {"has_index": True, "children": sorted(children)}

        return toc

    # ------------------------------------------------------------------
    # Systems
    # ------------------------------------------------------------------

    def list_systems(self, project_id: Optional[str] = None) -> list[dict]:
        """List systems, optionally filtered by project."""
        if project_id:
            project_ids = [project_id]
        else:
            projects_data = self._read_json(self.projects_file)
            if not projects_data:
                return []
            project_ids = [p["id"] for p in projects_data.get("projects", [])]

        systems: list[dict] = []
        for pid in project_ids:
            systems_dir = self.knowledge_root / "projects" / pid / "systems"
            if not systems_dir.exists():
                continue
            for system_file in systems_dir.glob("*.md"):
                if system_file.name.upper().startswith("CANDIDATES"):
                    continue
                content = self._read_markdown(system_file)
                if not content:
                    continue
                systems.append({
                    "project_id": pid,
                    "slug": system_file.stem,
                    "name": self._extract_title(content),
                    "description": self._extract_description(content),
                })
        return systems

    def get_system(self, project_id: str, slug: str) -> Optional[System]:
        """Get full system documentation."""
        system_path = (
            self.knowledge_root / "projects" / project_id / "systems" / f"{slug}.md"
        )
        if not system_path.exists():
            return None

        content = self._read_markdown(system_path)
        if not content:
            return None

        project_dir = self.knowledge_root / "projects" / project_id
        index_data = self._read_json(project_dir / "index.json") or {}
        entry_points: list[str] = []
        for s in index_data.get("systems", []):
            if s.get("slug") == slug:
                entry_points = s.get("entry_points", [])
                break

        return System(
            project_id=project_id,
            slug=slug,
            name=self._extract_title(content),
            description=self._extract_description(content),
            content=content,
            entry_points=entry_points,
        )

    def list_candidates(self, project_id: str) -> list[dict]:
        """List knowledge candidates from CANDIDATES.json for a project."""
        candidates_file = (
            self.knowledge_root / "projects" / project_id / "systems" / "CANDIDATES.json"
        )
        if not candidates_file.exists():
            return []
        data = self._read_json(candidates_file)
        if not data:
            return []
        # Support both {"candidates": [...]} and a bare list
        if isinstance(data, list):
            return data
        return data.get("candidates", [])

    # ------------------------------------------------------------------
    # Integrations
    # ------------------------------------------------------------------

    def list_integrations(self) -> list[dict]:
        """List all integrations."""
        index_path = self.integrations_dir / "index.json"
        data = self._read_json(index_path)
        if not data:
            return []
        return [
            {
                "id": i.get("id", ""),
                "name": i.get("name", ""),
                "type": i.get("type", ""),
                "status": i.get("status", ""),
                "description": i.get("description", ""),
                "projects": i.get("projects", []),
                "documented_at": i.get("documented_at", ""),
            }
            for i in data.get("integrations", [])
        ]

    def get_integration(self, integration_id: str) -> Optional[Integration]:
        """Get full integration documentation."""
        index_data = self._read_json(self.integrations_dir / "index.json") or {}
        integration_meta: dict = {}
        for i in index_data.get("integrations", []):
            if i.get("id") == integration_id:
                integration_meta = i
                break

        if not integration_meta:
            return None

        integration_path = self.integrations_dir / f"{integration_id}.md"
        content = self._read_markdown(integration_path)

        return Integration(
            id=integration_id,
            name=integration_meta.get("name", ""),
            type=integration_meta.get("type", ""),
            status=integration_meta.get("status", ""),
            description=integration_meta.get("description", ""),
            projects=integration_meta.get("projects", []),
            documented_at=integration_meta.get("documented_at"),
            content=content,
        )

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def knowledge_exists(self) -> bool:
        """Check if knowledge base exists and has projects."""
        return self.knowledge_root.exists() and self.projects_file.exists()
