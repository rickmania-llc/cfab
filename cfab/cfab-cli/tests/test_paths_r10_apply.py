"""`cfab migrate-paths --apply`: legacy paths rewritten to project-id citations."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from tests.paths_support import (
    PROSE_HOME,
    build_keyword_index,
    envelope,
    epic_dir,
    feature_dir,
    invoke,
    knowledge_project_dir,
    put,
    quest_dir,
    seed_prose_base,
    seed_prose_fixture,
    tree_bytes,
)


@pytest.fixture
def prose_store(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", PROSE_HOME)
    seed_prose_base(cfab_dir)
    return cfab_dir


def _apply(store: Path) -> dict:
    result = invoke(store, ["migrate-paths", "--apply"])
    payload = envelope(result)
    assert result.exit_code == 0 and payload["ok"] is True, result.output
    return payload["post_cascade"]


def _frd(store: Path, text: str) -> Path:
    return put(feature_dir(store) / "frd.md", text)


def _apply_frd(store: Path, text: str) -> str:
    frd = _frd(store, text)
    _apply(store)
    return frd.read_text()


class TestRewriteForm:
    def test_R11_T1_mappable_path_becomes_project_id_rel(self, prose_store: Path) -> None:
        text = _apply_frd(prose_store, "Entry: /home/jdoe/Work/meridian-sync/src/api/a.py\n")
        assert "Entry: meridian-sync:src/api/a.py\n" == text

    def test_R11_T2_line_suffix_is_preserved(self, prose_store: Path) -> None:
        assert _apply_frd(prose_store, "/home/jdoe/Work/meridian-sync/src/a.py:42\n") == "meridian-sync:src/a.py:42\n"

    def test_R11_T3_line_range_suffix_is_preserved(self, prose_store: Path) -> None:
        assert _apply_frd(prose_store, "/home/jdoe/Work/meridian-sync/src/a.py:10-20\n") == "meridian-sync:src/a.py:10-20\n"

    def test_R11_T4_root_token_becomes_project_id_dot(self, prose_store: Path) -> None:
        assert _apply_frd(prose_store, "Repo: /home/jdoe/Work/meridian-sync\n") == "Repo: meridian-sync:.\n"

    def test_R11_T5_backticks_are_preserved(self, prose_store: Path) -> None:
        assert _apply_frd(prose_store, "`/home/jdoe/Work/meridian-sync/src/a.py`\n") == "`meridian-sync:src/a.py`\n"

    def test_R11_T6_markdown_link_text_and_target_are_rewritten(self, prose_store: Path) -> None:
        text = _apply_frd(
            prose_store,
            "[/home/jdoe/Work/meridian-sync/src/a.py](/home/jdoe/Work/meridian-sync/src/a.py)\n",
        )
        assert text == "[meridian-sync:src/a.py](meridian-sync:src/a.py)\n"

    def test_R11_T7_table_cell_is_rewritten_keeping_pipes(self, prose_store: Path) -> None:
        text = _apply_frd(prose_store, "| /home/jdoe/Work/meridian-sync/src/a.py | entry |\n")
        assert text == "| meridian-sync:src/a.py | entry |\n"

    def test_R11_T8_fenced_code_is_rewritten_keeping_fences(self, prose_store: Path) -> None:
        text = _apply_frd(prose_store, "```\ncat /home/jdoe/Work/meridian-sync/src/a.py\n```\n")
        assert text.splitlines() == ["```", "cat meridian-sync:src/a.py", "```"]

    def test_R11_T9_trailing_punctuation_stays_outside(self, prose_store: Path) -> None:
        text = _apply_frd(
            prose_store,
            "see /home/jdoe/Work/meridian-sync/src/a.py.\n"
            "see /home/jdoe/Work/meridian-sync/src/b.py, then\n"
            "see /home/jdoe/Work/meridian-sync/src/c.py; done\n",
        )
        assert text.splitlines() == [
            "see meridian-sync:src/a.py.",
            "see meridian-sync:src/b.py, then",
            "see meridian-sync:src/c.py; done",
        ]

    def test_R11_T10_tilde_spelling_rewritten_with_line_suffix(self, prose_store: Path) -> None:
        assert _apply_frd(prose_store, "~/Work/atlas-portal/lib/b.ts:7\n") == "atlas-portal:lib/b.ts:7\n"

    def test_R11_T11_nested_roots_rewrite_with_the_longest(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOME", PROSE_HOME)
        seed_prose_base(cfab_dir, {
            "mono": "/home/jdoe/src/mono",
            "mono-pkg": "/home/jdoe/src/mono/packages/pkg",
        })
        assert _apply_frd(cfab_dir, "/home/jdoe/src/mono/packages/pkg/index.ts\n") == "mono-pkg:index.ts\n"

    def test_R11_T12_two_tokens_on_one_line_are_both_rewritten(self, prose_store: Path) -> None:
        text = _apply_frd(prose_store, "/home/jdoe/Work/meridian-sync/a.py and /home/jdoe/Work/atlas-portal/b.ts\n")
        assert text == "meridian-sync:a.py and atlas-portal:b.ts\n"


class TestResidueAndIdempotence:
    def test_R11_T13_residue_only_file_is_untouched(self, prose_store: Path) -> None:
        description = put(
            feature_dir(prose_store) / "description.md",
            "~/Downloads/a.md\n/home/jdoe/other-repo/x.py\n/home/jdoe/Work/atlas-portal-2/y.py\n",
        )
        before = description.read_bytes()

        cascade = _apply(prose_store)

        assert description.read_bytes() == before
        assert str(description) not in cascade["files_touched"]
        assert cascade["residue_count"] == 3

    def test_R11_T14_residue_sharing_a_line_is_kept_byte_for_byte(self, prose_store: Path) -> None:
        text = _apply_frd(prose_store, "a /home/jdoe/Work/meridian-sync/a.py b ~/Downloads/c.md\n")
        assert text == "a meridian-sync:a.py b ~/Downloads/c.md\n"

    def test_R11_T15_second_apply_rewrites_and_touches_nothing(self, prose_store: Path) -> None:
        seed_prose_fixture(prose_store)
        _apply(prose_store)
        after_first = {k: v for k, v in tree_bytes(prose_store).items() if k.endswith((".md", ".json"))}

        cascade = _apply(prose_store)

        assert cascade["rewrites_total"] == 0
        assert cascade["files_touched"] == []
        after_second = {k: v for k, v in tree_bytes(prose_store).items() if k.endswith((".md", ".json"))}
        assert after_second == after_first

    def test_R11_T16_portable_citations_are_never_altered(self, prose_store: Path) -> None:
        frd = _frd(prose_store, "meridian-sync:src/a.py:42\natlas-portal:.\n")
        before = frd.read_bytes()
        cascade = _apply(prose_store)
        assert frd.read_bytes() == before
        assert cascade["rewrites_total"] == 0


class TestReporting:
    def test_R11_T17_apply_reports_the_dry_run_counts(self, prose_store: Path) -> None:
        seed_prose_fixture(prose_store)
        dry = envelope(invoke(prose_store, ["migrate-paths"]))["data"]

        cascade = _apply(prose_store)

        assert cascade["mode"] == "apply"
        assert cascade["rewrites_total"] == 11
        assert cascade["by_project"] == dry["by_project"]
        assert cascade["by_file_type"] == dry["by_file_type"]

    def test_R11_T18_files_touched_lists_exactly_the_rewritten_files(self, prose_store: Path) -> None:
        with_token = seed_prose_fixture(prose_store)

        cascade = _apply(prose_store)

        assert sorted(cascade["files_touched"]) == sorted(str(p) for p in with_token)
        assert str(knowledge_project_dir(prose_store) / "overview.md") not in cascade["files_touched"]


@pytest.fixture
def indexed_auth_store(prose_store: Path) -> Path:
    put(
        knowledge_project_dir(prose_store) / "systems" / "auth.md",
        "# Auth\nEntry at /home/jdoe/Work/atlas-portal/lib/b.ts",
    )
    build_keyword_index(prose_store)
    return prose_store


class TestSearchConsistency:
    def test_R11_T19_rewritten_knowledge_doc_is_searchable_without_rebuild(self, indexed_auth_store: Path) -> None:
        assert envelope(invoke(indexed_auth_store, ["search", "jdoe"]))["result_count"] >= 1

        _apply(indexed_auth_store)

        auth = knowledge_project_dir(indexed_auth_store) / "systems" / "auth.md"
        assert "atlas-portal:lib/b.ts" in auth.read_text()
        assert envelope(invoke(indexed_auth_store, ["search", "jdoe"]))["result_count"] == 0

    def test_R11_T20_no_journal_marker_is_left_pending(self, indexed_auth_store: Path) -> None:
        _apply(indexed_auth_store)
        journal = indexed_auth_store / "reindex-journal"
        assert not journal.exists() or not any(journal.iterdir())


class TestJsonTargets:
    def test_R11_T21_only_string_values_change(self, prose_store: Path) -> None:
        feature_json = feature_dir(prose_store) / "feature.json"
        put(feature_json, json.dumps({
            "slug": "f1",
            "notes": "see /home/jdoe/Work/meridian-sync/src/a.py:42",
            "count": 3,
            "flags": [True, None],
            "nested": {"paths": ["/home/jdoe/Work/atlas-portal/b.ts"]},
            "updated_at": "2026-01-01T00:00:00Z",
        }, indent=2))

        _apply(prose_store)

        data = json.loads(feature_json.read_text())
        assert list(data) == ["slug", "notes", "count", "flags", "nested", "updated_at"]
        assert data["notes"] == "see meridian-sync:src/a.py:42"
        assert data["nested"]["paths"] == ["atlas-portal:b.ts"]
        assert data["count"] == 3
        assert data["flags"] == [True, None]
        assert data["updated_at"] == "2026-01-01T00:00:00Z"

    def test_R11_T22_json_object_keys_are_never_rewritten(self, prose_store: Path) -> None:
        quest_json = put(quest_dir(prose_store) / "quest.json", json.dumps({
            "slug": "q1",
            "refs": {"/home/jdoe/Work/meridian-sync/x": "/home/jdoe/Work/meridian-sync/x"},
        }))

        _apply(prose_store)

        assert json.loads(quest_json.read_text())["refs"] == {"/home/jdoe/Work/meridian-sync/x": "meridian-sync:x"}

    def test_R11_T23_json_without_tokens_keeps_its_exact_bytes(self, prose_store: Path) -> None:
        feature_json = put(feature_dir(prose_store) / "feature.json", json.dumps({"slug": "f1"}, indent=4))
        before = feature_json.read_bytes()

        text = _apply_frd(prose_store, "/home/jdoe/Work/meridian-sync/a.py\n")

        assert feature_json.read_bytes() == before
        assert text == "meridian-sync:a.py\n"


def _apply_while_locked(store: Path, locked: Path, target: Path) -> None:
    from cfab_cli.engine.transaction import advisory_lock

    before = target.read_bytes()
    outcome: list = []
    with advisory_lock(locked):
        worker = threading.Thread(target=lambda: outcome.append(invoke(store, ["migrate-paths", "--apply"])))
        worker.start()
        time.sleep(0.5)
        assert target.read_bytes() == before
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert outcome[0].exit_code == 0, outcome[0].output
    assert "meridian-sync:a.py" in target.read_text()


class TestEntityLocks:
    TOKEN_LINE = "/home/jdoe/Work/meridian-sync/a.py\n"

    def test_R11_T24_feature_batch_waits_for_feature_json_lock(self, prose_store: Path) -> None:
        frd = _frd(prose_store, self.TOKEN_LINE)
        _apply_while_locked(prose_store, feature_dir(prose_store) / "feature.json", frd)

    def test_R11_T25_quest_batch_waits_for_quest_json_lock(self, prose_store: Path) -> None:
        grail = put(quest_dir(prose_store) / "grail.md", self.TOKEN_LINE)
        _apply_while_locked(prose_store, quest_dir(prose_store) / "quest.json", grail)

    def test_R11_T26_epic_batch_waits_for_epic_json_lock(self, prose_store: Path) -> None:
        description = put(epic_dir(prose_store) / "description.md", self.TOKEN_LINE)
        _apply_while_locked(prose_store, epic_dir(prose_store) / "epic.json", description)

    def test_R11_T27_knowledge_batch_waits_for_index_json_lock(self, prose_store: Path) -> None:
        auth = put(knowledge_project_dir(prose_store) / "systems" / "auth.md", self.TOKEN_LINE)
        _apply_while_locked(prose_store, knowledge_project_dir(prose_store) / "index.json", auth)

    def test_R11_T28_unreleased_lock_fails_with_lock_timeout(
        self, prose_store: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli.engine import transaction

        frd = _frd(prose_store, self.TOKEN_LINE)
        before = frd.read_bytes()
        monkeypatch.setattr(transaction, "_LOCK_TIMEOUT", 0.3)
        with transaction.advisory_lock(feature_dir(prose_store) / "feature.json"):
            result = invoke(prose_store, ["migrate-paths", "--apply"])

        payload = envelope(result)
        assert result.exit_code == 4
        assert payload["ok"] is False
        assert payload["error"]["code"] == "LOCK_TIMEOUT"
        assert frd.read_bytes() == before

    def _apply_with_quest_locked(self, store: Path, monkeypatch: pytest.MonkeyPatch):
        from cfab_cli.engine import transaction

        monkeypatch.setattr(transaction, "_LOCK_TIMEOUT", 0.3)
        with transaction.advisory_lock(quest_dir(store) / "quest.json"):
            return invoke(store, ["migrate-paths", "--apply"])

    def test_locked_entity_is_skipped_and_later_entities_still_apply(
        self, prose_store: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The quest batch runs before the feature batch, so the feature is the entity after the locked one.
        grail = put(quest_dir(prose_store) / "grail.md", self.TOKEN_LINE)
        frd = _frd(prose_store, self.TOKEN_LINE)
        grail_before = grail.read_bytes()

        result = self._apply_with_quest_locked(prose_store, monkeypatch)

        payload = envelope(result)
        assert result.exit_code == 4
        assert payload["error"]["code"] == "LOCK_TIMEOUT"
        details = payload["error"]["details"]
        assert [entry["entity"] for entry in details["failed"]] == ["quest/e1/q1"]
        assert details["failed"][0]["code"] == "LOCK_TIMEOUT"
        assert grail.read_bytes() == grail_before
        assert frd.read_text() == "meridian-sync:a.py\n"
        assert details["files_touched"] == [str(frd)]
        assert details["rewrites_total"] == 1

    def test_rerun_after_a_lock_timeout_finishes_the_skipped_entity(
        self, prose_store: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        grail = put(quest_dir(prose_store) / "grail.md", self.TOKEN_LINE)
        frd = _frd(prose_store, self.TOKEN_LINE)
        self._apply_with_quest_locked(prose_store, monkeypatch)

        post = _apply(prose_store)

        assert grail.read_text() == "meridian-sync:a.py\n"
        assert post["files_touched"] == [str(grail)]
        assert frd.read_text() == "meridian-sync:a.py\n"


def test_transaction_releases_held_locks_when_a_later_lock_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cfab_cli.engine import transaction

    first, second = tmp_path / "a" / "epic.json", tmp_path / "b" / "feature.json"
    monkeypatch.setattr(transaction, "_LOCK_TIMEOUT", 0.2)
    with transaction.advisory_lock(second):
        with pytest.raises(transaction.LockTimeoutError):
            with transaction.Transaction(tmp_path, lock_files=[first, second]):
                pass

    with transaction.advisory_lock(first, timeout=0.2):
        pass


def test_unreadable_file_in_a_rewritten_entity_is_skipped(prose_store: Path) -> None:
    (feature_dir(prose_store) / "description.md").parent.mkdir(parents=True)
    (feature_dir(prose_store) / "description.md").write_bytes(b"\xff\xfe bad utf-8")
    assert _apply_frd(prose_store, "/home/jdoe/Work/meridian-sync/a.py\n") == "meridian-sync:a.py\n"


def test_entity_rewritten_concurrently_is_left_alone(prose_store: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.verbs import migrate_paths

    frd = _frd(prose_store, "/home/jdoe/Work/meridian-sync/a.py\n")
    real_read = migrate_paths.read_scoped
    reads: list[int] = []

    def _read_then_race(scoped):
        reads.append(1)
        if len(reads) == 2:
            frd.write_text("meridian-sync:a.py\n")
        return real_read(scoped)

    monkeypatch.setattr(migrate_paths, "read_scoped", _read_then_race)
    cascade = _apply(prose_store)

    assert cascade["files_touched"] == []
    assert frd.read_text() == "meridian-sync:a.py\n"
