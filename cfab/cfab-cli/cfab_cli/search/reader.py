"""Minimal KnowledgeReader for the CLI search engine.

No mcp.* imports — fully standalone.  Project paths come from the shared
resolver, which is itself free of click/rich/MCP imports.
"""

import logging
from pathlib import Path
from typing import Optional

from .. import local_config, project_resolver
from .config import KNOWLEDGE_ROOT

logger = logging.getLogger("cfab.search.reader")


class KnowledgeReader:
    """Reads knowledge layer files needed by the search engine."""

    def __init__(self, knowledge_root: Optional[Path] = None) -> None:
        self.knowledge_root = knowledge_root if knowledge_root is not None else KNOWLEDGE_ROOT
        self._cfg: Optional[local_config.LocalConfig] = None

    def get_project_path(self, project_id: str) -> Optional[dict]:
        """Return the resolver's path record for a project, or None if it is not registered."""
        # Called once per search hit, so the machine config is loaded once per reader.
        if self._cfg is None:
            self._cfg = local_config.load()
        return project_resolver.resolve_from_store(self.knowledge_root, project_id, cfg=self._cfg)
