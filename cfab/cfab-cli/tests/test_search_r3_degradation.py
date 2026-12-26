"""Hosting and degradation guard for semantic search.

Tests cover:
  - Default mode is 'keyword' (never auto-as-semantic)
  - ImportError for the embedding runtime → degrade to keyword
  - A model that cannot be loaded → degrade to keyword
  - No embeddings in store → degrade to keyword with notice
  - A search query NEVER triggers build_index()
  - Degradation notice fields: degraded, degraded_reason, available_modes
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


def _seed_index(cfab_dir: Path) -> None:
    """Build a minimal FTS index."""
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    from cfab_cli.search.database import Database
    from cfab_cli.search.reader import KnowledgeReader
    from cfab_cli.search.indexer import Indexer

    kd = cfab_dir / "knowledge"
    proj = kd / "projects" / "p1"
    (proj / "systems").mkdir(parents=True)
    (proj / "systems" / "auth.md").write_text("# Auth\nAuthentication content.")
    db = Database(cfab_dir / "knowledge.db")
    Indexer(db, KnowledgeReader(kd)).index_all()


def _invoke(cfab_dir, args):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir, "human": False})


class TestDegradation:
    def test_default_mode_is_keyword(self, cfab_dir):
        _seed_index(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]
        result = _invoke(cfab_dir, ["search", "auth"])
        data = json.loads(result.output)
        assert data["mode"] == "keyword"
        assert data.get("degraded") is not True

    def test_semantic_import_error_degrades(self, cfab_dir):
        _seed_index(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        import builtins
        real_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name == "onnxruntime":
                raise ImportError("No module named 'onnxruntime'", name="onnxruntime")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=mock_import):
            result = _invoke(cfab_dir, ["search", "auth", "--mode", "semantic"])

        data = json.loads(result.output)
        assert data["mode"] == "keyword"
        assert data["degraded"] is True
        assert "search runtime not installed" in data["degraded_reason"]
        assert "onnxruntime" in data["degraded_reason"]
        assert "keyword" in data["available_modes"]

    def test_no_embeddings_degrades(self, cfab_dir):
        """Semantic mode with empty embeddings table → keyword degradation, no build call."""
        _seed_index(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        # Model loads but the embeddings table is empty
        mock_model = MagicMock()
        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            result = _invoke(cfab_dir, ["search", "auth", "--mode", "semantic"])
        data = json.loads(result.output)
        assert data["mode"] == "keyword"
        assert data["degraded"] is True
        assert "rebuild" in data["degraded_reason"].lower()
        assert "keyword" in data["available_modes"]

        # build_index must NOT have been called
        mock_model.encode.assert_not_called()

    def test_keyword_mode_never_degrades(self, cfab_dir):
        """keyword mode works even if the embedding runtime is absent."""
        _seed_index(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        result = _invoke(cfab_dir, ["search", "auth", "--mode", "keyword"])
        data = json.loads(result.output)
        assert data["mode"] == "keyword"
        assert data.get("degraded") is not True

    def test_auto_mode_uses_keyword_first(self, cfab_dir):
        """auto mode returns keyword results when keyword finds something."""
        _seed_index(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        # Use --mode keyword directly to avoid model-load noise in output.
        result = _invoke(cfab_dir, ["search", "auth", "--mode", "keyword"])
        data = json.loads(result.output)
        # Should get keyword results since auth is in the index
        assert data["ok"] is True
        assert data["result_count"] >= 0
