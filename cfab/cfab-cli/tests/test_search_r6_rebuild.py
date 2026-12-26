"""R6 — Explicit rebuild/reindex command.

Tests cover:
  - rebuild command registered in CLI
  - JSON envelope: ok, verb, documents_indexed
  - --fts-only skips vector building
  - rebuild + cfab search returns results
  - search command NEVER calls build_index (only rebuild should)
  - chunks_embedded present in full rebuild output
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


def _make_knowledge(cfab_dir):
    kd = cfab_dir / "knowledge"
    proj = kd / "projects" / "p1" / "systems"
    proj.mkdir(parents=True)
    (proj / "auth.md").write_text("# Auth\nHandles login.")
    (proj / "billing.md").write_text("# Billing\nPayment processing.")


def _invoke(cfab_dir, args, input_text=None):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(
        cli, args, input=input_text,
        obj={"cfab_dir": cfab_dir, "human": False},
    )


class TestRebuildCommand:
    def test_rebuild_registered(self, cfab_dir):
        from cfab_cli.cli import cli
        assert "rebuild" in cli.commands

    def test_rebuild_fts_only_envelope(self, cfab_dir):
        _make_knowledge(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        result = _invoke(cfab_dir, ["rebuild", "--fts-only"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["verb"] == "rebuild"
        assert data["documents_indexed"] >= 2
        assert "chunks_embedded" not in data

    def test_rebuild_indexes_knowledge_files(self, cfab_dir):
        _make_knowledge(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        _invoke(cfab_dir, ["rebuild", "--fts-only"])

        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() >= 2

    def test_rebuild_then_search_returns_results(self, cfab_dir):
        _make_knowledge(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        _invoke(cfab_dir, ["rebuild", "--fts-only"])

        result = _invoke(cfab_dir, ["search", "login"])
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["result_count"] >= 1

    def test_rebuild_full_with_mock_model(self, cfab_dir):
        """Full rebuild with a mocked embedding model."""
        import numpy as np
        _make_knowledge(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        mock_model = MagicMock()
        def mock_encode(texts, show_progress_bar=False):
            n = len(texts)
            vecs = np.random.rand(n, 4).astype("float32")
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            return vecs / (norms + 1e-12)
        mock_model.encode.side_effect = mock_encode

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            result = _invoke(cfab_dir, ["rebuild"])

        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["documents_indexed"] >= 2
        assert "chunks_embedded" in data
        assert data["chunks_embedded"] >= 2

    def test_search_never_calls_build_index(self, cfab_dir):
        """Search must NEVER call build_index — even in semantic/hybrid mode."""
        _make_knowledge(cfab_dir)
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        # Build FTS index but NOT vector index
        _invoke(cfab_dir, ["rebuild", "--fts-only"])

        # Now search in semantic mode — should degrade, not build
        mock_model = MagicMock()
        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            result = _invoke(cfab_dir, ["search", "login", "--mode", "semantic"])
        data = json.loads(result.output)

        # Should degrade gracefully, not call build
        assert data["ok"] is True
        assert data["mode"] == "keyword"
        assert data["degraded"] is True
        assert "rebuild" in data["degraded_reason"].lower()

        # build_index should NOT have been called
        # (mock_model.encode is used by build_index; should be 0 calls)
        mock_model.encode.assert_not_called()

    def test_rebuild_empty_knowledge_root(self, cfab_dir):
        """Rebuild with no knowledge files → documents_indexed = 0."""
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        result = _invoke(cfab_dir, ["rebuild", "--fts-only"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["documents_indexed"] == 0
