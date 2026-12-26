"""The envelope of an epic import: statuses, files_touched and the extra report."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, create_feature, create_quest, invoke, make_epic_bundle, ok, post_cascade,
    read_json_file, seeded_epic_source,
)

HINT = "Run `cfab rebuild --fts-only` to re-index the replaced planning documents."
EXTRA_KEYS = {"features", "quests", "local_features_updated", "back_refs_removed", "warnings", "hint"}


@pytest.fixture
def bundle_v(cfab_dir: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(seeded_epic_source(tmp_path), tmp_path / "V.zip")


def _import(root: Path, bundle_path: Path) -> dict:
    return post_cascade(apply(root, bundle_path, "--replace-all"))


def test_R7_T25_fr14_repeat_apply_reports_replaced(cfab_dir: Path, bundle_v: Path):
    _import(cfab_dir, bundle_v)
    cascade = _import(cfab_dir, bundle_v)
    assert cascade["statuses"] == {"E": "updated"}
    assert cascade["extra"]["features"] == {"f": "replaced"}
    assert cascade["extra"]["quests"] == {"q1": "replaced", "q2": "replaced"}
    epics = read_json_file(cfab_dir / "planning" / "epics.json")["epics"]
    assert [e["slug"] for e in epics].count("E") == 1


def test_R7_T26_fr14_new_epic_result_lists_every_item_as_added(cfab_dir: Path, bundle_v: Path):
    cascade = _import(cfab_dir, bundle_v)
    assert cascade["statuses"] == {"E": "created"}
    assert cascade["files_touched"] == [f"{cfab_dir}/planning/epics/E", f"{cfab_dir}/planning/epics.json"]
    extra = cascade["extra"]
    assert set(extra) == EXTRA_KEYS
    assert extra["features"] == {"f": "added"}
    assert extra["quests"] == {"q1": "added", "q2": "added"}
    assert (extra["local_features_updated"], extra["back_refs_removed"], extra["warnings"]) == ([], [], [])
    assert extra["hint"] == HINT


def test_R7_T27_fr14_existing_epic_result_marks_replaced_and_added(cfab_dir: Path, bundle_v: Path):
    ok(invoke(cfab_dir, ["create-epic", "E", "Local E"]))
    create_quest(cfab_dir, "E", "q1")
    create_feature(cfab_dir, "E", "f")
    cascade = _import(cfab_dir, bundle_v)
    assert cascade["statuses"] == {"E": "updated"}
    assert cascade["extra"]["features"] == {"f": "replaced"}
    assert cascade["extra"]["quests"] == {"q1": "replaced", "q2": "added"}
    assert set(cascade["extra"]) == EXTRA_KEYS


def test_R7_T28_fr14_import_never_runs_a_rebuild(cfab_dir: Path, bundle_v: Path, monkeypatch):
    from cfab_cli.search.indexer import Indexer
    from cfab_cli.verbs import rebuild

    calls = []
    monkeypatch.setattr(rebuild.rebuild_cmd, "callback", lambda *a, **k: calls.append("rebuild"))
    monkeypatch.setattr(Indexer, "index_all", lambda self, *a, **k: calls.append("index_all"))
    assert _import(cfab_dir, bundle_v)["statuses"] == {"E": "created"}
    assert calls == []
