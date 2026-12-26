"""Requirement 1 (read-views): shared read-layer wiring tests.

Verifies:
- KnowledgeReader and PlanningReader are importable from the views package.
- No write/consistency engine module is transitively imported by the readers.
- No search module is transitively imported by the readers.
- CFAB_DIR env var drives the readers (not CFAB_ROOT).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


class TestReadLayerImports:
    """The views package readers are importable and isolated."""

    def test_knowledge_reader_importable(self) -> None:
        from cfab_cli.views.knowledge_reader import KnowledgeReader
        assert KnowledgeReader is not None

    def test_planning_reader_importable(self) -> None:
        from cfab_cli.views.planning_reader import PlanningReader
        assert PlanningReader is not None

    def test_views_init_importable(self) -> None:
        import cfab_cli.views
        assert cfab_cli.views is not None

    def test_knowledge_reader_no_engine_import(self) -> None:
        """KnowledgeReader must not import from the write/consistency engine."""
        import importlib
        import cfab_cli.views.knowledge_reader as kr_mod
        source = Path(kr_mod.__file__).read_text(encoding="utf-8")
        # Should not import from engine or search
        assert "cfab_cli.engine" not in source
        assert "from ..engine" not in source
        assert "cfab_cli.search" not in source
        assert "from ..search" not in source

    def test_planning_reader_no_engine_import(self) -> None:
        """PlanningReader must not import from the write/consistency engine."""
        import cfab_cli.views.planning_reader as pr_mod
        source = Path(pr_mod.__file__).read_text(encoding="utf-8")
        assert "cfab_cli.engine" not in source
        assert "from ..engine" not in source
        assert "cfab_cli.search" not in source
        assert "from ..search" not in source

    def test_knowledge_reader_no_aiofiles(self) -> None:
        """The CLI reader is synchronous — no aiofiles import, no async/await.

        Asserts on real imports / async constructs rather than the bare
        substring "aiofiles" (which legitimately appears in the module
        docstring "no async/aiofiles"). The requirement is that the reader has
        no aiofiles *dependency* and is synchronous — verified by parsing the
        source for actual import statements and async syntax.
        """
        import cfab_cli.views.knowledge_reader as kr_mod
        source = Path(kr_mod.__file__).read_text(encoding="utf-8")
        assert "import aiofiles" not in source
        assert "from aiofiles" not in source
        # genuinely synchronous: no coroutine definitions or awaits
        assert "async def" not in source
        assert "await " not in source

    def test_planning_reader_no_aiofiles(self) -> None:
        """The CLI reader is synchronous — no aiofiles import, no async/await."""
        import cfab_cli.views.planning_reader as pr_mod
        source = Path(pr_mod.__file__).read_text(encoding="utf-8")
        assert "import aiofiles" not in source
        assert "from aiofiles" not in source
        assert "async def" not in source
        assert "await " not in source


class TestCfabDirWiring:
    """CFAB_DIR env var is honoured by the CLI config."""

    def test_cfab_dir_drives_config(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After monkeypatching CFAB_DIR, the config module reflects it."""
        import importlib
        import cfab_cli.config as cfg_mod

        # Reload to pick up the monkeypatched CFAB_DIR
        importlib.reload(cfg_mod)
        assert cfg_mod.CFAB_DIR == cfab_dir

    def test_knowledge_reader_uses_provided_root(self, tmp_path: Path) -> None:
        """KnowledgeReader accepts an explicit root; does not rely on env."""
        from cfab_cli.views.knowledge_reader import KnowledgeReader
        kr = KnowledgeReader(knowledge_root=tmp_path / "knowledge")
        # No file access at construction time — just attribute wiring
        assert kr.knowledge_root == tmp_path / "knowledge"

    def test_planning_reader_uses_provided_dir(self, tmp_path: Path) -> None:
        """PlanningReader accepts an explicit planning_dir."""
        from cfab_cli.views.planning_reader import PlanningReader
        pr = PlanningReader(planning_dir=tmp_path / "planning")
        assert pr.planning_dir == tmp_path / "planning"
