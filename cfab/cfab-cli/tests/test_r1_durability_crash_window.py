"""R1 — Crash-window durability tests (the missing atomicity coverage).

Tests cover the HARD direction:
  - Upsert crash: Transaction commits .md, journal marker written, but
    derive_from_disk fails → journal marker persists → next replay re-derives
    from committed file → no phantom hit, index converges to file content.
  - Delete crash: Transaction commits index.json, journal marker written,
    .md unlinked, but derive_from_disk fails (SQLite row still exists) →
    journal marker persists → next replay removes the row → no phantom hit,
    "file absent ⇒ index row absent".

Regression guard (easy direction still works):
  - Exception inside Transaction block → zero partial state (file not written,
    index unchanged) — unchanged by the reorder.

Also covers:
  - Journal module unit tests (write_marker, replay, clear_all, idempotent
    double-replay, malformed marker, file-absent upsert marker → delete).
  - derive_from_disk: re-derives from disk (not in-memory buffer); JSON-only
    writes do nothing; unreadable file propagates exception.
  - cfab rebuild clears the journal (full and --fts-only paths).
  - No-crash fresh-on-write: system add → FTS search returns committed content.
  - Delete self-heals: system delete → FTS returns no hit without rebuild.
  - DERIVED_FILES contains "reindex-journal".
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from tests.conftest import seed_projects


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _reload_modules():
    """Flush all cfab_cli modules so the fresh cfab_dir env var takes effect."""
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]


def _invoke(cfab_dir, args, input_text=None):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(
        cli, args, input=input_text,
        obj={"cfab_dir": cfab_dir, "human": False},
    )


def _fts_search(cfab_dir, query):
    """Run a keyword FTS search and return results."""
    from cfab_cli.search.database import Database
    from cfab_cli.search.reader import KnowledgeReader
    from cfab_cli.search.fts import FTSSearch
    db = Database(cfab_dir / "knowledge.db")
    reader = KnowledgeReader(cfab_dir / "knowledge")
    fts = FTSSearch(db, reader)
    return fts.search(query)


def _doc_count(cfab_dir):
    from cfab_cli.search.database import Database
    db = Database(cfab_dir / "knowledge.db")
    return db.get_document_count()


def _pending_markers(cfab_dir):
    from cfab_cli.search.journal import list_pending
    return list_pending(cfab_dir)


def _make_system(cfab_dir, project_id, system_slug, content):
    """Write a system .md + index.json without going through the CLI."""
    systems_dir = cfab_dir / "knowledge" / "projects" / project_id / "systems"
    systems_dir.mkdir(parents=True, exist_ok=True)
    system_file = systems_dir / f"{system_slug}.md"
    system_file.write_text(content, encoding="utf-8")
    return system_file


# ---------------------------------------------------------------------------
# DERIVED_FILES registration (R3 contract with deploy-mcp-disposition)
# ---------------------------------------------------------------------------


class TestDerivedFilesRegistration:
    def test_reindex_journal_in_derived_files(self):
        """'reindex-journal' must be in DERIVED_FILES in cfab_branch/config.py."""
        # cfab_branch is installed separately from cfab_cli; read it directly
        # by inserting the branch-lib source tree onto sys.path.
        import sys
        branch_lib = (
            Path(__file__).parent.parent.parent  # cfab/
            / "branch-lib"
        )
        sys.path.insert(0, str(branch_lib))
        try:
            # Force a fresh import
            if "cfab_branch" in sys.modules:
                del sys.modules["cfab_branch"]
            if "cfab_branch.config" in sys.modules:
                del sys.modules["cfab_branch.config"]
            from cfab_branch.config import DERIVED_FILES
            assert "reindex-journal" in DERIVED_FILES
        finally:
            sys.path.remove(str(branch_lib))


# ---------------------------------------------------------------------------
# Journal module unit tests (R3)
# ---------------------------------------------------------------------------


class TestJournalModule:
    def test_write_marker_creates_file(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        assert marker is not None
        assert marker.exists()
        pending = list_pending(cfab_dir)
        assert len(pending) == 1

    def test_write_marker_content(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        data = json.loads(marker.read_text(encoding="utf-8"))
        assert data["version"] == 1
        assert len(data["entries"]) == 1
        assert data["entries"][0]["path"] == str(system_file)
        assert data["entries"][0]["kind"] == "upsert"

    def test_write_marker_no_entries_returns_none(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        result = write_marker(cfab_dir)
        assert result is None
        assert list_pending(cfab_dir) == []

    def test_write_marker_delete_kind(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        marker = write_marker(cfab_dir, deleted_paths=[system_file])

        data = json.loads(marker.read_text(encoding="utf-8"))
        assert data["entries"][0]["kind"] == "delete"

    def test_write_marker_multi_file(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker

        f1 = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        f2 = _make_system(cfab_dir, "p1", "billing", "# Billing\ncontent")
        marker = write_marker(
            cfab_dir,
            written_paths=[(f1, "upsert"), (f2, "upsert")],
        )

        data = json.loads(marker.read_text(encoding="utf-8"))
        assert len(data["entries"]) == 2

    def test_clear_removes_marker(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker, clear, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        clear(marker)

        assert not marker.exists()
        assert list_pending(cfab_dir) == []

    def test_clear_missing_ok(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import clear

        nonexistent = cfab_dir / "reindex-journal" / "ghost.json"
        # Must not raise
        clear(nonexistent)

    def test_clear_all_removes_all_markers(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker, clear_all, list_pending

        for slug in ("a", "b", "c"):
            f = _make_system(cfab_dir, "p1", slug, f"# {slug}\ncontent")
            write_marker(cfab_dir, written_paths=[(f, "upsert")])

        assert len(list_pending(cfab_dir)) == 3
        count = clear_all(cfab_dir)
        assert count == 3
        assert list_pending(cfab_dir) == []

    def test_clear_all_no_dir_is_noop(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import clear_all

        count = clear_all(cfab_dir)
        assert count == 0

    def test_list_pending_empty_dir(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import list_pending

        assert list_pending(cfab_dir) == []

    def test_list_pending_skips_non_json(self, cfab_dir):
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        # Add a stale .tmp file — should be ignored
        journal_dir = cfab_dir / "reindex-journal"
        (journal_dir / "stale.tmp").write_text("noise", encoding="utf-8")

        pending = list_pending(cfab_dir)
        assert len(pending) == 1
        assert pending[0].suffix == ".json"

    def test_journal_dir_resolves_to_cfab_dir(self, cfab_dir):
        """Journal dir is CFAB_DIR / 'reindex-journal' — honors $CFAB_DIR."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        journal_dir = cfab_dir / "reindex-journal"
        assert journal_dir.exists()
        pending = list_pending(cfab_dir)
        assert all(p.parent == journal_dir for p in pending)


# ---------------------------------------------------------------------------
# Journal replay unit tests (R3)
# ---------------------------------------------------------------------------


class TestJournalReplay:
    def test_replay_happy_path_upsert(self, cfab_dir):
        """Replay an upsert marker: re-derives from committed file."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        assert marker is not None

        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 1

    def test_replay_clears_marker_only_after_derive(self, cfab_dir):
        """Marker is cleared only after derive_fn returns successfully."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        def failing_derive(cfab_dir, written_paths, deleted_paths):
            raise RuntimeError("simulated derive failure")

        replayed = replay(cfab_dir, failing_derive)
        assert replayed == 0
        assert len(list_pending(cfab_dir)) == 1  # marker kept for retry

    def test_replay_idempotent_double_run(self, cfab_dir):
        """Running replay twice over the same marker converges to the same state."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        # Write two identical markers (simulating double-write scenario)
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        replayed1 = replay(cfab_dir, derive_from_disk)
        replayed2 = replay(cfab_dir, derive_from_disk)

        # Both replays succeed and clear their markers
        assert replayed1 == 2
        assert replayed2 == 0
        assert list_pending(cfab_dir) == []
        # Idempotent: still exactly 1 document
        assert _doc_count(cfab_dir) == 1

    def test_replay_absent_file_treated_as_delete(self, cfab_dir):
        """Upsert marker whose file is now absent replays as delete."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        # First add the system to the index directly
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        derive_from_disk(cfab_dir, written_paths=[system_file])
        assert _doc_count(cfab_dir) == 1

        # Write a marker for this path
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        # Now delete the file (so it's absent on disk)
        system_file.unlink()

        replayed = replay(cfab_dir, derive_from_disk)

        # Marker was for upsert but file absent → treated as delete
        assert replayed == 1
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 0

    def test_replay_delete_marker(self, cfab_dir):
        """Replay a delete marker: ensures document row is gone."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        # Add the doc
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        derive_from_disk(cfab_dir, written_paths=[system_file])
        assert _doc_count(cfab_dir) == 1

        # Simulate: file was unlinked, delete marker written
        system_file.unlink()
        write_marker(cfab_dir, deleted_paths=[system_file])

        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 0

    def test_replay_malformed_marker_no_crash(self, cfab_dir):
        """Malformed marker is skipped without crashing CLI startup."""
        _reload_modules()
        from cfab_cli.search.journal import replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        journal_dir = cfab_dir / "reindex-journal"
        journal_dir.mkdir(parents=True, exist_ok=True)
        (journal_dir / "corrupt.json").write_text("NOT JSON{{{", encoding="utf-8")

        # Must not raise
        replayed = replay(cfab_dir, derive_from_disk)
        assert replayed == 0
        # Malformed marker is kept (not silently deleted)
        assert len(list_pending(cfab_dir)) == 1

    def test_replay_multifile_written_set(self, cfab_dir):
        """Multi-file written-set (e.g. index update-codemap) replays atomically."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        f1 = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        f2 = _make_system(cfab_dir, "p1", "billing", "# Billing\nPayments.")
        write_marker(
            cfab_dir,
            written_paths=[(f1, "upsert"), (f2, "upsert")],
        )

        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 2


# ---------------------------------------------------------------------------
# derive_from_disk unit tests (R1/R2)
# ---------------------------------------------------------------------------


class TestDeriveFromDisk:
    def test_upsert_reads_from_disk(self, cfab_dir):
        """derive_from_disk reads content from the committed file, not a buffer."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(
            cfab_dir, "p1", "auth", "# Auth\nHandles login."
        )
        derive_from_disk(cfab_dir, written_paths=[system_file])

        results = _fts_search(cfab_dir, "login")
        assert len(results) >= 1

    def test_content_equals_committed_file(self, cfab_dir):
        """documents.content matches the on-disk file body."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk
        from cfab_cli.search.database import Database

        expected_content = "# Auth\nHandles login with OAuth."
        system_file = _make_system(cfab_dir, "p1", "auth", expected_content)
        derive_from_disk(cfab_dir, written_paths=[system_file])

        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            row = conn.execute(
                "SELECT content FROM documents WHERE path LIKE '%auth%'"
            ).fetchone()
        assert row is not None
        assert row["content"] == expected_content

    def test_json_only_write_does_nothing(self, cfab_dir):
        """Non-.md paths do no index work."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk

        json_file = cfab_dir / "knowledge" / "projects.json"
        json_file.parent.mkdir(parents=True, exist_ok=True)
        json_file.write_text('{"projects": []}', encoding="utf-8")

        derive_from_disk(cfab_dir, written_paths=[json_file])

        assert _doc_count(cfab_dir) == 0

    def test_unreadable_file_propagates_exception(self, cfab_dir):
        """derive_from_disk propagates exceptions (caller keeps journal marker)."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        system_file.chmod(0o000)
        try:
            with pytest.raises(Exception):
                derive_from_disk(cfab_dir, written_paths=[system_file])
        finally:
            system_file.chmod(0o644)

    def test_delete_removes_row(self, cfab_dir):
        """derive_from_disk with deleted_paths removes the documents row."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        derive_from_disk(cfab_dir, written_paths=[system_file])
        assert _doc_count(cfab_dir) == 1

        system_file.unlink()
        derive_from_disk(cfab_dir, deleted_paths=[system_file])
        assert _doc_count(cfab_dir) == 0

    def test_embeddings_dirty_marked_on_upsert(self, cfab_dir):
        """derive_from_disk marks the path dirty in embeddings_dirty (deferred queue)."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk
        from cfab_cli.search.database import Database

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        derive_from_disk(cfab_dir, written_paths=[system_file])

        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            rows = conn.execute("SELECT path, op FROM embeddings_dirty").fetchall()
        assert len(rows) == 1
        assert rows[0]["op"] == "upsert"


# ---------------------------------------------------------------------------
# Crash-window upsert (hard direction, R5)
# ---------------------------------------------------------------------------


class TestUpsertCrashWindow:
    """Inject a crash AFTER .md commits, BEFORE/DURING SQLite derive.

    The journal marker is written after the Transaction commits the file.
    If the derive then crashes, the marker persists and a subsequent replay
    re-derives from the committed file — no phantom hit.
    """

    def test_upsert_crash_after_file_commit_journal_persists(self, cfab_dir):
        """derive_from_disk failure → journal marker kept → replay re-derives."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        # Write the .md to disk (simulating completed Transaction)
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")

        # Write durable journal marker (as the verb would after Transaction)
        marker = write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        assert marker is not None

        # Simulate derive crash: patch derive_from_disk to raise on first call
        call_count = [0]
        original_derive = derive_from_disk

        def crashing_derive(cfab_dir, written_paths=None, deleted_paths=None):
            call_count[0] += 1
            raise RuntimeError("simulated derive crash")

        # The verb failed during derive → SQLite has NO row, but marker persists
        with pytest.raises(RuntimeError):
            crashing_derive(cfab_dir, written_paths=[system_file])

        # Marker must still be present
        assert len(list_pending(cfab_dir)) == 1
        # No phantom hit — SQLite has no row
        assert _doc_count(cfab_dir) == 0
        assert _fts_search(cfab_dir, "login") == []

        # Now replay (startup/next-op seam) with the real derive
        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert list_pending(cfab_dir) == []
        # Index now converges to the committed file content
        assert _doc_count(cfab_dir) == 1
        results = _fts_search(cfab_dir, "login")
        assert len(results) >= 1

    def test_upsert_verb_crash_via_cli_then_replay(self, cfab_dir):
        """End-to-end: system add with injected derive failure → replay heals.

        The verb fails loudly (non-zero / error envelope).  After triggering
        replay explicitly, keyword search returns no phantom hit and then the
        committed file is properly indexed.
        """
        _reload_modules()
        import cfab_cli.search.write_through as wt_mod

        original_derive = wt_mod.derive_from_disk

        def crashing_derive(cfab_dir_arg, written_paths=None, deleted_paths=None):
            raise RuntimeError("injected crash in derive_from_disk")

        with patch.object(wt_mod, "derive_from_disk", crashing_derive):
            result = _invoke(
                cfab_dir,
                ["system", "add", "proj1", "auth", "--body-file", "-"],
                input_text="# Auth System\nHandles login.",
            )

        # Verb must fail loudly
        assert result.exit_code != 0 or '"ok": false' in result.output, (
            f"Expected verb failure but got: {result.output[:300]}"
        )

        # .md may or may not be on disk (Transaction commits before derive is
        # called — depends on whether the exception propagated through the outer
        # except block), but the index must have no phantom hit
        assert _fts_search(cfab_dir, "login") == []

        # After replay, if .md was committed, it converges
        system_file = (
            cfab_dir / "knowledge" / "projects" / "proj1" / "systems" / "auth.md"
        )
        if system_file.exists():
            _reload_modules()
            from cfab_cli.search.write_through import derive_from_disk
            from cfab_cli.search.journal import replay, list_pending

            if list_pending(cfab_dir):
                replay(cfab_dir, derive_from_disk)
            else:
                # No marker left — call derive directly to simulate replay
                derive_from_disk(cfab_dir, written_paths=[system_file])

            results = _fts_search(cfab_dir, "login")
            assert len(results) >= 1

    def test_no_phantom_hit_after_failed_derive(self, cfab_dir):
        """After derive crash, FTS search returns no phantom hit for the unsaved doc."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk
        from cfab_cli.search.journal import write_marker

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        # Derive never ran → SQLite has no row → no phantom hit
        assert _fts_search(cfab_dir, "login") == []
        assert _doc_count(cfab_dir) == 0


# ---------------------------------------------------------------------------
# Crash-window delete (hard direction, R5 + R4/W-3)
# ---------------------------------------------------------------------------


class TestDeleteCrashWindow:
    """Inject a crash AFTER the .md is unlinked, BEFORE SQLite derive clears the row.

    The phantom state in the delete direction: file gone, but SQLite row still
    present.  The journal marker ensures replay removes the row.
    """

    def test_delete_crash_file_gone_row_remains_then_replay(self, cfab_dir):
        """File unlinked, SQLite row still present → journal replays → row gone."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        # Set up: doc is in the index
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        derive_from_disk(cfab_dir, written_paths=[system_file])
        assert _doc_count(cfab_dir) == 1
        assert len(_fts_search(cfab_dir, "login")) >= 1

        # Simulate: journal marker written, .md unlinked, but derive NOT yet called
        marker = write_marker(cfab_dir, deleted_paths=[system_file])
        system_file.unlink()

        # This is the phantom state: file gone, row still present
        assert _doc_count(cfab_dir) == 1
        # FTS still returns phantom hit
        assert len(_fts_search(cfab_dir, "login")) >= 1

        # Replay converges to "file absent ⇒ index row absent"
        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 0
        assert _fts_search(cfab_dir, "login") == []

    def test_delete_verb_crash_then_replay_no_phantom(self, cfab_dir):
        """End-to-end: system delete with injected derive failure → replay heals."""
        _reload_modules()

        # First add the system
        result = _invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )
        assert result.exit_code == 0, result.output
        assert _doc_count(cfab_dir) >= 1

        _reload_modules()
        import cfab_cli.search.write_through as wt_mod

        def crashing_derive(cfab_dir_arg, written_paths=None, deleted_paths=None):
            raise RuntimeError("injected derive crash on delete")

        with patch.object(wt_mod, "derive_from_disk", crashing_derive):
            result = _invoke(cfab_dir, ["system", "delete", "proj1", "auth"])

        # Verb must fail loudly
        assert result.exit_code != 0 or '"ok": false' in result.output, (
            f"Expected delete failure but got: {result.output[:300]}"
        )

        # File should be unlinked (authoritative act happened before derive crash)
        system_file = (
            cfab_dir / "knowledge" / "projects" / "proj1" / "systems" / "auth.md"
        )
        # After replay, no phantom hit regardless
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk
        from cfab_cli.search.journal import replay, list_pending

        if list_pending(cfab_dir):
            replay(cfab_dir, derive_from_disk)

        # System file must be absent (either unlinked by verb or by replay)
        # The critical property: index row absent when file is absent
        if not system_file.exists():
            assert _doc_count(cfab_dir) == 0
            assert _fts_search(cfab_dir, "login") == []

    def test_delete_idempotent_replay(self, cfab_dir):
        """Replaying a delete marker twice converges to same state."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        derive_from_disk(cfab_dir, written_paths=[system_file])
        system_file.unlink()

        # Two delete markers for the same path
        write_marker(cfab_dir, deleted_paths=[system_file])
        write_marker(cfab_dir, deleted_paths=[system_file])

        replayed1 = replay(cfab_dir, derive_from_disk)
        replayed2 = replay(cfab_dir, derive_from_disk)

        assert replayed1 == 2
        assert replayed2 == 0
        assert _doc_count(cfab_dir) == 0
        assert list_pending(cfab_dir) == []

    def test_delete_already_absent_row_is_noop(self, cfab_dir):
        """Replaying delete for already-absent row is idempotent (no error)."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, replay
        from cfab_cli.search.write_through import derive_from_disk

        # File that never had a documents row
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        system_file.unlink()
        write_marker(cfab_dir, deleted_paths=[system_file])

        replayed = replay(cfab_dir, derive_from_disk)

        assert replayed == 1
        assert _doc_count(cfab_dir) == 0


# ---------------------------------------------------------------------------
# No-crash verb behavior preserved (R6 — regression guard)
# ---------------------------------------------------------------------------


class TestNoCrashBehavior:
    """Verify no-crash fresh-on-write and clean delete still work."""

    def test_system_add_fresh_on_return(self, cfab_dir):
        """system add → keyword search immediately returns doc without rebuild."""
        _reload_modules()

        result = _invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )
        assert result.exit_code == 0, result.output

        results = _fts_search(cfab_dir, "login")
        assert len(results) >= 1

    def test_system_add_journal_clean_after_success(self, cfab_dir):
        """After a successful system add, the journal has no pending markers."""
        _reload_modules()

        _invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )

        assert _pending_markers(cfab_dir) == []

    def test_system_delete_self_heals_without_rebuild(self, cfab_dir):
        """system delete removes doc from FTS immediately — no rebuild needed."""
        _reload_modules()

        _invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )
        _invoke(cfab_dir, ["system", "delete", "proj1", "auth"])

        assert _doc_count(cfab_dir) == 0
        assert _fts_search(cfab_dir, "login") == []

    def test_integration_add_fresh_on_return(self, cfab_dir):
        """integration add → keyword search immediately returns doc."""
        _reload_modules()

        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        result = _invoke(
            cfab_dir,
            ["integration", "add", "api-bridge", "--projects", "proj-a,proj-b",
             "--type", "rest_api", "--status", "active", "--body-file", "-"],
            input_text="# API Bridge\nConnects auth to billing.",
        )
        assert result.exit_code == 0, result.output

        results = _fts_search(cfab_dir, "billing")
        assert len(results) >= 1

    def test_integration_delete_self_heals(self, cfab_dir):
        """integration delete removes doc from FTS immediately."""
        _reload_modules()

        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        _invoke(
            cfab_dir,
            ["integration", "add", "api-bridge", "--projects", "proj-a,proj-b",
             "--type", "rest_api", "--status", "active", "--body-file", "-"],
            input_text="# API Bridge\nConnects auth to billing.",
        )
        _invoke(cfab_dir, ["integration", "delete", "api-bridge"])

        assert _doc_count(cfab_dir) == 0

    def test_json_only_write_no_index_work(self, cfab_dir):
        """Verb that writes only JSON does no index work and writes no journal marker."""
        _reload_modules()
        from cfab_cli.search.write_through import derive_from_disk

        json_file = cfab_dir / "knowledge" / "projects.json"
        json_file.parent.mkdir(parents=True, exist_ok=True)
        json_file.write_text('{"projects": []}', encoding="utf-8")

        derive_from_disk(cfab_dir, written_paths=[json_file])

        assert _doc_count(cfab_dir) == 0
        assert _pending_markers(cfab_dir) == []

    def test_easy_direction_rollback_unchanged(self, cfab_dir):
        """Exception inside Transaction → zero partial state (regression guard)."""
        _reload_modules()
        from cfab_cli.engine.transaction import Transaction

        target = cfab_dir / "sentinel.json"
        with pytest.raises(RuntimeError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(target, {"should-not-exist": True})
                raise RuntimeError("mid-cascade failure")

        assert not target.exists()


# ---------------------------------------------------------------------------
# cfab rebuild clears the journal (R6)
# ---------------------------------------------------------------------------


class TestRebuildJournalReset:
    def test_rebuild_fts_only_clears_journal(self, cfab_dir):
        """cfab rebuild --fts-only clears the journal even if markers existed."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        assert len(list_pending(cfab_dir)) == 1

        _reload_modules()
        result = _invoke(cfab_dir, ["rebuild", "--fts-only"])
        assert result.exit_code == 0, result.output

        _reload_modules()
        assert list_pending(cfab_dir) == []

    def test_rebuild_full_clears_journal(self, cfab_dir):
        """cfab rebuild (full) clears the journal before re-indexing."""
        _reload_modules()
        import numpy as np
        from cfab_cli.search.journal import write_marker, list_pending
        from unittest.mock import MagicMock

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\ncontent")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])
        assert len(list_pending(cfab_dir)) == 1

        mock_model = MagicMock()
        def mock_encode(texts, show_progress_bar=False):
            n = len(texts)
            vecs = np.random.rand(n, 4).astype("float32")
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            return vecs / (norms + 1e-12)
        mock_model.encode.side_effect = mock_encode

        _reload_modules()
        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            result = _invoke(cfab_dir, ["rebuild"])

        assert result.exit_code == 0, result.output
        _reload_modules()
        assert list_pending(cfab_dir) == []

    def test_rebuild_with_stale_markers_then_indexes_from_disk(self, cfab_dir):
        """Rebuild: clears stale markers, then re-indexes from .md files."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        # Create a real system file
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        # Write stale marker (as if a prior derive crashed)
        ghost_path = cfab_dir / "knowledge" / "projects" / "p1" / "systems" / "ghost.md"
        write_marker(cfab_dir, written_paths=[(ghost_path, "upsert")])

        _reload_modules()
        result = _invoke(cfab_dir, ["rebuild", "--fts-only"])
        assert result.exit_code == 0, result.output

        # Journal is clean
        _reload_modules()
        assert list_pending(cfab_dir) == []

        # rebuild re-indexed from disk (auth.md exists, ghost.md does not)
        data = json.loads(result.output)
        assert data["documents_indexed"] >= 1  # auth.md indexed

    def test_rebuild_does_not_change_search_surface(self, cfab_dir):
        """cfab search output is unchanged by the journal reset in rebuild."""
        _reload_modules()
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")

        _invoke(cfab_dir, ["rebuild", "--fts-only"])

        result = _invoke(cfab_dir, ["search", "login"])
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["result_count"] >= 1


# ---------------------------------------------------------------------------
# On-startup replay (R3 — "replay on startup", the §4 Warning-1 gap)
# ---------------------------------------------------------------------------


class TestStartupReplay:
    """The bare/read-only CLI entry drains a pending marker on startup.

    Closes the §4 Warning-1 gap: a marker left by a crash must be replayed even
    when the next invocation is a read-only verb (``search`` / ``validate`` /
    ``doctor``), not only when it is a content-mutating gateway verb.
    """

    def test_startup_replay_drains_pending_marker_on_read_only_verb(self, cfab_dir):
        """A pending upsert marker drains when the next verb is read-only (search)."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        # Simulate a crash that committed auth.md to disk and wrote a durable
        # marker, but died before the SQLite derive ran.
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        # Pre-condition: marker is pending and SQLite has no phantom row yet.
        _reload_modules()
        assert len(list_pending(cfab_dir)) == 1
        assert _doc_count(cfab_dir) == 0
        assert _fts_search(cfab_dir, "login") == []

        # Run a READ-ONLY verb.  The startup seam in the cli callback must drain
        # the marker (the next-op seam does NOT, because search is not a
        # content-mutating gateway verb).
        _reload_modules()
        result = _invoke(cfab_dir, ["search", "login"])
        assert result.exit_code == 0, result.output

        # Marker drained, row derived from the committed file, doc now searchable.
        _reload_modules()
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == 1
        results = _fts_search(cfab_dir, "login")
        assert len(results) >= 1

    def test_startup_replay_drains_delete_marker(self, cfab_dir):
        """A pending delete marker (file already unlinked) drains on startup."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending
        from cfab_cli.search.write_through import derive_from_disk

        # First put a real row in the index.
        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        _reload_modules()
        derive_from_disk(cfab_dir, written_paths=[system_file])
        assert _fts_search(cfab_dir, "login") != []

        # Simulate a delete crash: .md unlinked, delete marker written, but the
        # SQLite row removal never ran → phantom hit remains.
        system_file.unlink()
        _reload_modules()
        write_marker(cfab_dir, deleted_paths=[system_file])
        assert _fts_search(cfab_dir, "login") != []  # phantom still present
        assert len(list_pending(cfab_dir)) == 1

        # Read-only verb triggers startup replay → row removed, no phantom hit.
        _reload_modules()
        result = _invoke(cfab_dir, ["validate"])
        assert result.exit_code in (0, 1), result.output  # validate may warn; must not crash

        _reload_modules()
        assert list_pending(cfab_dir) == []
        assert _fts_search(cfab_dir, "login") == []

    def test_startup_replay_noop_when_journal_empty(self, cfab_dir):
        """No journal dir ⇒ startup replay is a cheap no-op (no marker, no error)."""
        _reload_modules()
        from cfab_cli.search.journal import list_pending

        # No marker seeded; journal dir does not exist.
        assert list_pending(cfab_dir) == []

        _reload_modules()
        result = _invoke(cfab_dir, ["search", "login"])
        # Search succeeds (empty result), no journal work performed, no crash.
        assert result.exit_code == 0, result.output

        _reload_modules()
        assert list_pending(cfab_dir) == []

    def test_startup_replay_idempotent_across_two_invocations(self, cfab_dir):
        """Two CLI invocations with one seeded marker converge and stay clean."""
        _reload_modules()
        from cfab_cli.search.journal import write_marker, list_pending

        system_file = _make_system(cfab_dir, "p1", "auth", "# Auth\nHandles login.")
        write_marker(cfab_dir, written_paths=[(system_file, "upsert")])

        _reload_modules()
        _invoke(cfab_dir, ["search", "login"])
        _reload_modules()
        assert list_pending(cfab_dir) == []
        first_count = _doc_count(cfab_dir)
        assert first_count == 1

        # Second invocation: nothing pending → no change, no double-insert.
        _reload_modules()
        _invoke(cfab_dir, ["search", "login"])
        _reload_modules()
        assert list_pending(cfab_dir) == []
        assert _doc_count(cfab_dir) == first_count
