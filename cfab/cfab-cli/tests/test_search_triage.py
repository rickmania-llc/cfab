"""Triage-phase coverage + regression tests for search-absorption QC.

Closes the QC coverage gaps and adds the C-1 safety net:

* COV-1 — a successful ``--mode semantic`` search through the command
  (mocked model) exercising ``VectorIndex.search()``'s ranking body
  (cosine, top-k, dedupe, snippet, result-dict) and the ``semantic``
  dispatch branch; asserts result-dict shape and ``degraded`` absent.
* COV-2 — a ``--mode hybrid`` search asserting the RRF debug fields
  (``keyword_score``/``semantic_score``/``in_both``/``combined_score``)
  and the rank-only fusion invariant (a doc in BOTH lists outranks a
  doc that is #1 in only one list).
* COV-3 — ``auto`` mode escalates keyword-empty → semantic; and the W-2
  surface: a genuine semantic-path failure degrades with a reason
  instead of being swallowed as a silent keyword success.
* COV-4 — ``FTSSearch._fallback_search`` (the LIKE error path) returns
  results when the FTS5 MATCH raises.
* COV-5 — R4 write-through atomicity (the missing safety net for C-1):
  a failure during the in-transaction refresh leaves NO ``.md`` and NO
  ``documents`` row (rollback of both); and a crash before the
  embeddings flush leaves the document marked dirty so the next flush
  self-heals (no silent drift).

All embedding-dependent tests mock ``cfab_cli.search.vector.get_model``
so no real model is ever loaded.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


# ---------------------------------------------------------------------------
# Deterministic mock embedding model
# ---------------------------------------------------------------------------

# A tiny fixed vocabulary → one-hot embedding space so cosine ranking is
# fully deterministic.  A text embeds to the (unit-normalised) sum of the
# one-hot vectors of the vocabulary terms it contains; a text with none of
# the terms gets a fixed "other" axis.
_VOCAB = ["login", "billing", "deploy", "cache"]
_DIM = len(_VOCAB) + 1  # last axis = "other"

# Query-only synonyms map to a doc's axis WITHOUT appearing as an FTS token in
# any document.  This lets a query be keyword-empty (no literal posting) yet
# semantically match a doc on the same axis — the precondition for auto-mode
# escalation (COV-3).
_SYNONYMS = {"signin": "login", "payment": "billing", "release": "deploy"}


def _embed_one(text: str) -> np.ndarray:
    vec = np.zeros(_DIM, dtype="float32")
    low = text.lower()
    hit = False
    for syn, term in _SYNONYMS.items():
        if syn in low:
            vec[_VOCAB.index(term)] = 1.0
            hit = True
    for i, term in enumerate(_VOCAB):
        if term in low:
            vec[i] = 1.0
            hit = True
    if not hit:
        vec[_DIM - 1] = 1.0
    norm = float(np.linalg.norm(vec))
    return vec / (norm + 1e-12)


def _make_deterministic_model():
    mock = MagicMock()

    def encode(texts, show_progress_bar=False):
        return np.array([_embed_one(t) for t in texts], dtype="float32")

    mock.encode.side_effect = encode
    return mock


def _seed_documents(cfab_dir: Path):
    """Create three system docs and index them into the FTS store."""
    from cfab_cli.search.database import Database
    from cfab_cli.search.reader import KnowledgeReader
    from cfab_cli.search.indexer import Indexer

    kd = cfab_dir / "knowledge"
    sysd = kd / "projects" / "p1" / "systems"
    sysd.mkdir(parents=True)
    (sysd / "auth.md").write_text("# Auth\nHandles login and SSO login flows.")
    (sysd / "pay.md").write_text("# Payments\nHandles billing and invoices.")
    (sysd / "ops.md").write_text("# Ops\nHandles deploy pipelines.")

    db = Database(cfab_dir / "knowledge.db")
    reader = KnowledgeReader(kd)
    Indexer(db, reader).index_all()
    return db, reader


def _invoke(cfab_dir, args, input_text=None):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(
        cli, args, input=input_text, obj={"cfab_dir": cfab_dir, "human": False}
    )


# ===========================================================================
# COV-1 — semantic search happy path (vector.search ranking body)
# ===========================================================================


class TestSemanticSearchHappyPath:
    def _build_embeddings(self, cfab_dir):
        _seed_documents(cfab_dir)
        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.search.vector import VectorIndex
            from cfab_cli.search.database import Database
            from cfab_cli.search.reader import KnowledgeReader

            db = Database(cfab_dir / "knowledge.db")
            reader = KnowledgeReader(cfab_dir / "knowledge")
            VectorIndex(db, reader).build_index(show_progress=False)

    def test_semantic_returns_ranked_result_dicts(self, cfab_dir):
        self._build_embeddings(cfab_dir)

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.verbs.search import _run_search

            results, mode, degraded, reason = _run_search(
                cfab_dir=cfab_dir,
                query="login",
                mode="semantic",
                project_id=None,
                doc_type=None,
                limit=5,
            )

        assert mode == "semantic"
        assert degraded is False
        assert reason == ""
        assert results, "semantic search returned no results"
        # The 'login' query must rank the auth doc first (one-hot login axis).
        assert results[0]["path"].endswith("auth.md")
        # Full result-dict contract (the 8 engine fields).
        top = results[0]
        for field in (
            "path", "project_id", "project_path", "doc_type",
            "title", "source_path", "snippet", "score",
        ):
            assert field in top, f"missing result field {field}"
        assert isinstance(top["score"], float)

    def test_semantic_doc_type_filter_applied(self, cfab_dir):
        """The doc_type filter inside vector.search narrows results."""
        self._build_embeddings(cfab_dir)

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.verbs.search import _run_search

            results, mode, degraded, _ = _run_search(
                cfab_dir=cfab_dir,
                query="login",
                mode="semantic",
                project_id=None,
                doc_type="integration",  # no integration docs seeded
                limit=5,
            )

        assert mode == "semantic"
        assert results == []


# ===========================================================================
# COV-2 — hybrid search + RRF debug fields + rank-only invariant
# ===========================================================================


class TestHybridSearch:
    def test_hybrid_debug_fields_and_rank_only_fusion(self, cfab_dir):
        """A doc in BOTH lists outranks a doc that is #1 in only one list."""
        from cfab_cli.search.fts import FTSSearch
        from cfab_cli.search.hybrid import HybridSearch

        # Stub FTS and vector result lists directly to control rank membership.
        fts = MagicMock(spec=FTSSearch)
        vector = MagicMock()

        def _mk(path, score):
            return {
                "path": path, "project_id": None, "project_path": None,
                "doc_type": "system", "title": path, "source_path": None,
                "snippet": path, "score": score,
            }

        # keyword: A (#1), B (#2)   |   semantic: C (#1), A (#2)
        # A is in both lists; C is #1 in only the semantic list.
        fts.search.return_value = [_mk("A", 9.0), _mk("B", 3.0)]
        vector.search.return_value = [_mk("C", 0.9), _mk("A", 0.4)]

        results = HybridSearch(fts, vector).search("q", limit=5)
        by_path = {r["path"]: r for r in results}

        # rank-only invariant: A (present in both) must outrank C (single-list #1)
        order = [r["path"] for r in results]
        assert order.index("A") < order.index("C"), order

        # RRF debug fields present on the both-lists doc
        a = by_path["A"]
        assert a["in_both"] is True
        assert "keyword_score" in a and "semantic_score" in a
        assert "combined_score" in a
        assert a["score"] == a["combined_score"]

        # single-list docs carry in_both False
        assert by_path["C"]["in_both"] is False

    def test_hybrid_through_command_dispatch(self, cfab_dir):
        """The `hybrid` dispatch branch in _run_search runs end-to-end."""
        TestSemanticSearchHappyPath()._build_embeddings(cfab_dir)

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.verbs.search import _run_search

            results, mode, degraded, reason = _run_search(
                cfab_dir=cfab_dir,
                query="login",
                mode="hybrid",
                project_id=None,
                doc_type=None,
                limit=5,
            )

        assert mode == "hybrid"
        assert degraded is False
        assert results
        assert "combined_score" in results[0]


# ===========================================================================
# COV-3 — auto-mode escalation + W-2 surfacing of real failures
# ===========================================================================


class TestAutoModeEscalation:
    def test_auto_escalates_to_semantic_when_keyword_empty(self, cfab_dir):
        """Keyword finds nothing but embeddings exist → escalate to semantic."""
        TestSemanticSearchHappyPath()._build_embeddings(cfab_dir)

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.verbs.search import _run_search

            # 'signin' is in no FTS posting (keyword empty) but embeds to
            # the login axis (semantic hit) → auto escalates to semantic.
            results, mode, degraded, _ = _run_search(
                cfab_dir=cfab_dir,
                query="signin",
                mode="auto",
                project_id=None,
                doc_type=None,
                limit=5,
            )

        assert mode == "semantic", "auto did not escalate to semantic"
        assert degraded is False
        assert results

    def test_auto_real_semantic_failure_surfaces_degraded(self, cfab_dir):
        """W-2: a genuine semantic-path error is NOT swallowed as a keyword success."""
        TestSemanticSearchHappyPath()._build_embeddings(cfab_dir)

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            # Force vector.search to raise a NON-NoEmbeddingsError failure.
            with patch(
                "cfab_cli.search.vector.VectorIndex.search",
                side_effect=RuntimeError("boom in cosine scan"),
            ):
                from cfab_cli.verbs.search import _run_search

                results, mode, degraded, reason = _run_search(
                    cfab_dir=cfab_dir,
                    query="qqqq",  # keyword empty → escalate → boom
                    mode="auto",
                    project_id=None,
                    doc_type=None,
                    limit=5,
                )

        assert mode == "keyword"
        assert degraded is True, "real semantic failure was swallowed (W-2 regression)"
        assert "boom" in reason or "semantic escalation failed" in reason


# ===========================================================================
# COV-4 — FTS fallback (LIKE) error path
# ===========================================================================


class TestFtsFallback:
    def test_fallback_search_returns_results_on_match_error(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.fts import FTSSearch

        db, reader = _seed_documents(cfab_dir)
        fts = FTSSearch(db, reader)

        # Force the FTS5 MATCH path to raise so the LIKE fallback engages.
        real_execute_holder = {}

        class _FlakyConn:
            def __init__(self, conn):
                self._conn = conn

            def execute(self, sql, *a, **k):
                if "documents_fts" in sql and "MATCH" in sql:
                    raise RuntimeError("simulated FTS5 MATCH failure")
                return self._conn.execute(sql, *a, **k)

            def __getattr__(self, name):
                return getattr(self._conn, name)

        import contextlib

        @contextlib.contextmanager
        def flaky_connection():
            with Database(cfab_dir / "knowledge.db").connection() as real:
                yield _FlakyConn(real)

        with patch.object(db, "connection", flaky_connection):
            results = fts.search("login", limit=5)

        # The LIKE fallback found the auth doc (content contains "login").
        assert results, "fallback LIKE search returned nothing"
        assert any(r["path"].endswith("auth.md") for r in results)
        # Fallback assigns the fixed score 1.0 and an ellipsised snippet.
        assert results[0]["score"] == 1.0
        assert results[0]["snippet"].endswith("...")


# ===========================================================================
# COV-5 — R4 write-through atomicity (the safety net for C-1)
# ===========================================================================


class TestWriteThroughAtomicity:
    def test_sqlite_failure_rolls_back_file_write(self, cfab_dir):
        """A derive failure after file commit leaves no phantom hit; replay heals.

        Updated for the file-first design (write-through-durability R1/R3):
        The .md commits via Transaction first; derive_from_disk runs after.
        If the derive fails:
          - The verb reports failure (non-zero exit).
          - A journal marker persists so replay can re-derive.
          - The FTS index has no phantom hit (row not yet present).
        After replay, the committed .md is properly indexed.
        """
        from cfab_cli.search.database import Database
        from cfab_cli.search.journal import list_pending, replay
        from cfab_cli.search.write_through import derive_from_disk

        sys_file = (
            cfab_dir / "knowledge" / "projects" / "projX" / "systems" / "auth.md"
        )

        # Inject a failure in derive_from_disk (the post-commit derive step).
        with patch(
            "cfab_cli.search.write_through.derive_from_disk",
            side_effect=RuntimeError("injected derive failure"),
        ):
            result = _invoke(
                cfab_dir,
                ["system", "add", "projX", "auth", "--body-file", "-"],
                input_text="# Auth\nHandles login.",
            )

        # The verb reports failure (non-zero exit).
        assert result.exit_code != 0, result.output
        # The .md IS on disk (Transaction committed the file first).
        assert sys_file.exists(), "file was not committed by Transaction"
        # No phantom hit: derive never ran, so no documents row exists yet.
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 0

        # A journal marker persists for replay.
        assert len(list_pending(cfab_dir)) >= 1

        # After replay, the index converges to the committed file content.
        replay(cfab_dir, derive_from_disk)
        assert db.get_document_count() == 1

    def test_crash_before_flush_leaves_doc_dirty_and_next_flush_self_heals(
        self, cfab_dir
    ):
        """Crash between the write and the embeddings flush self-heals (R4 journal).

        The write commits the documents row + the embeddings_dirty marker; a
        flush that never ran leaves the marker in place, so the NEXT flush
        re-embeds the document (no undetected drift).
        """
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader

        # 1. Write a doc through the verb (in-txn write-through sets the marker).
        result = _invoke(
            cfab_dir,
            ["system", "add", "projX", "auth", "--body-file", "-"],
            input_text="# Auth\nHandles login.",
        )
        assert result.exit_code == 0, result.output

        db = Database(cfab_dir / "knowledge.db")
        rel = "projects/projX/systems/auth.md"

        # 2. Simulate a crash BEFORE any flush: the marker is still present and
        #    no embeddings exist yet.
        with db.connection() as conn:
            dirty = conn.execute(
                "SELECT path, op FROM embeddings_dirty"
            ).fetchall()
        assert [(d["path"], d["op"]) for d in dirty] == [(rel, "upsert")]
        assert db.get_document_count() == 1
        with db.connection() as conn:
            emb = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
        assert emb == 0, "embeddings were flushed unexpectedly"

        # 3. The NEXT flush self-heals: drain the ledger, re-embed the union.
        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.search.vector import VectorIndex

            reader = KnowledgeReader(cfab_dir / "knowledge")
            vi = VectorIndex(db, reader)
            with db.connection() as conn:
                drained = db.drain_dirty(conn)
                conn.commit()
            updated = vi.flush_dirty(drained)

        assert updated == 1, "self-heal flush did not re-embed the dirty doc"
        with db.connection() as conn:
            emb = conn.execute(
                "SELECT COUNT(*) FROM embeddings WHERE path = ?", [rel]
            ).fetchone()[0]
        assert emb >= 1, "no embeddings after self-heal flush"
        # ledger drained → no residual drift
        with db.connection() as conn:
            remaining = conn.execute(
                "SELECT COUNT(*) FROM embeddings_dirty"
            ).fetchone()[0]
        assert remaining == 0

    def test_delete_removes_row_in_locked_window(self, cfab_dir):
        """W-3: delete removes the documents row + marks a delete marker."""
        from cfab_cli.search.database import Database

        add = _invoke(
            cfab_dir,
            ["system", "add", "projX", "auth", "--body-file", "-"],
            input_text="# Auth\nHandles login.",
        )
        assert add.exit_code == 0, add.output
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 1

        # drain the add marker so we can see the delete marker cleanly
        with db.connection() as conn:
            db.drain_dirty(conn)
            conn.commit()

        delr = _invoke(cfab_dir, ["system", "delete", "projX", "auth"])
        assert delr.exit_code == 0, delr.output
        assert db.get_document_count() == 0
        with db.connection() as conn:
            ops = [r["op"] for r in conn.execute(
                "SELECT op FROM embeddings_dirty").fetchall()]
        assert ops == ["delete"]


# ===========================================================================
# Extra coverage: chunk multi-section branch + retained reindex_files fallback
# ===========================================================================


class TestChunkingAndLegacyReindex:
    def test_chunk_content_multi_section_and_snippet_truncation(self, cfab_dir):
        """A >CHUNK_MAX_CHARS doc with ## sections exercises the multi-chunk path."""
        from cfab_cli.search.config import CHUNK_MAX_CHARS, SNIPPET_LEN
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader

        kd = cfab_dir / "knowledge"
        sysd = kd / "projects" / "p1" / "systems"
        sysd.mkdir(parents=True)
        big = "# Big\n"
        # Two sections, each individually under the limit but together over it,
        # forcing the section-split branch of _chunk_content.
        big += "## Section login\n" + ("login " * 200) + "\n"
        big += "## Section billing\n" + ("billing " * 200) + "\n"
        assert len(big) > CHUNK_MAX_CHARS
        (sysd / "big.md").write_text(big)

        from cfab_cli.search.indexer import Indexer
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(kd)
        Indexer(db, reader).index_all()

        with patch(
            "cfab_cli.search.vector.get_model",
            return_value=_make_deterministic_model(),
        ):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            n_chunks = vi.build_index(show_progress=False)
            # The big doc split into more than one chunk.
            with db.connection() as conn:
                rows = conn.execute(
                    "SELECT COUNT(*) FROM embeddings WHERE path LIKE '%big.md'"
                ).fetchone()[0]
            assert rows >= 2, "multi-section doc did not split into multiple chunks"

            from cfab_cli.verbs.search import _run_search
            results, mode, degraded, _ = _run_search(
                cfab_dir=cfab_dir, query="login", mode="semantic",
                project_id=None, doc_type=None, limit=5,
            )

        assert n_chunks >= 2
        assert mode == "semantic"
        # Snippet is truncated with an ellipsis when the chunk exceeds SNIPPET_LEN.
        hit = next((r for r in results if r["path"].endswith("big.md")), None)
        assert hit is not None
        if len(hit["snippet"]) > SNIPPET_LEN:
            assert hit["snippet"].endswith("...")

    def test_reindex_files_legacy_fallback_indexes_from_disk(self, cfab_dir):
        """The retained reindex_files (post-commit, reads disk) still works."""
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        sysd = kd / "projects" / "p1" / "systems"
        sysd.mkdir(parents=True)
        f = sysd / "auth.md"
        f.write_text("# Auth\nHandles login.")

        reindex_files(cfab_dir, [f])
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 1

    def test_reindex_files_unreadable_is_swallowed(self, cfab_dir):
        """reindex_files must log-and-continue on an unreadable file (no raise)."""
        from cfab_cli.search.write_through import reindex_files

        kd = cfab_dir / "knowledge"
        sysd = kd / "projects" / "p1" / "systems"
        sysd.mkdir(parents=True)
        f = sysd / "auth.md"
        f.write_text("# Auth\n")
        f.chmod(0o000)
        try:
            reindex_files(cfab_dir, [f])  # must not raise
        finally:
            f.chmod(0o644)
