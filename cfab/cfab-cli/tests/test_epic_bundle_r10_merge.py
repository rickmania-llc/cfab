"""cfab import --replace-all of an epic bundle: the merged epic directory and its epic.json."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    EPIC_DESCRIPTION, apply, clean_bundle_env, create_feature, create_quest, edit_json, envelope, epic_path, fix_now,
    invoke, make_epic_bundle, ok, post_cascade, put_text, read_json_file, read_zip, seeded_epic_source, tree_bytes,
    tree_without_locks, validate_clean,
)

T = "2026-11-18T12:00:00Z"


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    return seeded_epic_source(tmp_path)


@pytest.fixture
def bundle_v(source: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(source, tmp_path / "V.zip")


def _local_epic(root: Path, name: str = "Local E") -> Path:
    ok(invoke(root, ["create-epic", "E", name]))
    return epic_path(root)


def _import(root: Path, bundle_path: Path) -> dict:
    cascade = post_cascade(apply(root, bundle_path, "--replace-all"))
    assert cascade["statuses"].get("E") in ("created", "updated"), cascade
    return cascade


def _bundled(bundle_path: Path, prefix: str) -> dict:
    return {n[len(prefix):]: d for n, d in read_zip(bundle_path).items() if n.startswith(prefix)}


def _epic_json(root: Path) -> dict:
    return read_json_file(epic_path(root) / "epic.json")


def _epics_entry(root: Path, slug: str = "E"):
    return next((e for e in read_json_file(root / "planning" / "epics.json")["epics"] if e["slug"] == slug), None)


def test_R7_T6_fr10_new_epic_holds_only_the_bundled_items(cfab_dir: Path, source: Path, tmp_path: Path):
    # Without g the bundled back-refs name only bundled features, so no file needs the back-ref sync.
    ok(invoke(source, ["delete-feature", "E", "g"]))
    bundle_v = make_epic_bundle(source, tmp_path / "no-g.zip")
    ok(invoke(cfab_dir, ["create-epic", "A", "Epic A"]))
    a_before = tree_bytes(epic_path(cfab_dir, "A"))
    _import(cfab_dir, bundle_v)
    epic = epic_path(cfab_dir)
    assert sorted(p.name for p in (epic / "features").iterdir()) == ["f"]
    assert sorted(p.name for p in (epic / "quests").iterdir()) == ["q1", "q2"]
    for prefix, folder in (("epic/features/f/", "features/f"), ("epic/quests/q1/", "quests/q1"),
                           ("epic/quests/q2/", "quests/q2")):
        assert tree_without_locks(epic / folder) == _bundled(bundle_v, prefix)
    assert tree_bytes(epic_path(cfab_dir, "A")) == a_before


def test_R7_T7_fr10_new_epic_takes_the_bundle_name_description_and_created_at(cfab_dir: Path, bundle_v: Path,
                                                                             source: Path, monkeypatch):
    created = _epic_json(source)["created_at"]
    fix_now(monkeypatch, T)
    _import(cfab_dir, bundle_v)
    epic_json = _epic_json(cfab_dir)
    assert (epic_json["name"], epic_json["created_at"], epic_json["updated_at"]) == ("Epic E", created, T)
    assert (epic_path(cfab_dir) / "description.md").read_text() == EPIC_DESCRIPTION


def test_R7_T8_fr10_new_epic_gets_an_epics_json_entry_from_the_bundle(cfab_dir: Path, bundle_v: Path,
                                                                     source: Path, monkeypatch):
    created = _epic_json(source)["created_at"]
    fix_now(monkeypatch, T)
    _import(cfab_dir, bundle_v)
    assert _epics_entry(cfab_dir) == {"slug": "E", "name": "Epic E", "status": "active", "created_at": created,
                                        "updated_at": T}


def test_R7_T9_fr10_new_epic_entry_statuses_follow_the_bundled_json(cfab_dir: Path, source: Path, tmp_path: Path):
    edit_json(epic_path(source) / "features" / "f" / "feature.json", lambda d: d.update(status="ready"))
    assert next(e for e in _epic_json(source)["features"] if e["slug"] == "f")["status"] == "defined"
    _import(cfab_dir, make_epic_bundle(source, tmp_path / "drift.zip"))
    assert next(e for e in _epic_json(cfab_dir)["features"] if e["slug"] == "f")["status"] == "ready"
    validate_clean(cfab_dir)


def test_R7_T10_fr10_local_only_items_are_kept_byte_for_byte(cfab_dir: Path, bundle_v: Path):
    epic = _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "h")
    create_quest(cfab_dir, "E", "q9")
    before = {folder: tree_without_locks(epic / folder) for folder in ("features/h", "quests/q9")}
    _import(cfab_dir, bundle_v)
    for folder, files in before.items():
        assert tree_without_locks(epic / folder) == files


def test_R7_T11_fr10_replaced_feature_loses_a_file_only_its_local_copy_had(cfab_dir: Path, bundle_v: Path):
    epic = _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    put_text(epic / "features" / "f" / "notes" / "local-only.md", "mine\n")
    _import(cfab_dir, bundle_v)
    assert not (epic / "features" / "f" / "notes" / "local-only.md").exists()
    assert tree_without_locks(epic / "features" / "f") == _bundled(bundle_v, "epic/features/f/")


def test_R7_T12_fr10_existing_epic_keeps_its_name_status_and_description(cfab_dir: Path, source: Path,
                                                                        tmp_path: Path):
    put_text(epic_path(source) / "description.md", "# Epic E\n")
    bundle_path = make_epic_bundle(source, tmp_path / "d.zip")
    epic = _local_epic(cfab_dir)
    ok(invoke(cfab_dir, ["archive-epic", "E"]))
    put_text(epic / "description.md", "# Local\n")
    _import(cfab_dir, bundle_path)
    epic_json = _epic_json(cfab_dir)
    assert (epic_json["name"], epic_json["status"]) == ("Local E", "archived")
    assert (epic / "description.md").read_text() == "# Local\n"
    entry = _epics_entry(cfab_dir)
    assert (entry["name"], entry["status"]) == ("Local E", "archived")


def test_R7_T13_fr10_bundled_entries_are_upserted_in_place_or_appended(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    create_quest(cfab_dir, "E", "q9")
    create_quest(cfab_dir, "E", "q1")
    create_feature(cfab_dir, "E", "h")
    create_feature(cfab_dir, "E", "f")
    incoming = next(e for e in json.loads(read_zip(bundle_v)["epic/epic.json"])["features"] if e["slug"] == "f")
    _import(cfab_dir, bundle_v)
    epic_json = _epic_json(cfab_dir)
    assert [e["slug"] for e in epic_json["features"]] == ["h", "f"]
    merged_f = next(e for e in epic_json["features"] if e["slug"] == "f")
    assert {k: v for k, v in merged_f.items() if k != "status"} == {k: v for k, v in incoming.items() if k != "status"}
    assert [e["slug"] for e in epic_json["quests"]] == ["q9", "q1", "q2"]


def _related(root: Path, value) -> None:
    def change(d):
        if value is None:
            d.pop("related_projects", None)
        else:
            d["related_projects"] = value

    edit_json(epic_path(root) / "epic.json", change)


def test_R7_T14_fr10_related_projects_gains_only_new_values(cfab_dir: Path, source: Path, tmp_path: Path):
    _related(source, ["cfab", "other"])
    bundle_path = make_epic_bundle(source, tmp_path / "r.zip")
    _local_epic(cfab_dir)
    _related(cfab_dir, ["cfab"])
    _import(cfab_dir, bundle_path)
    assert _epic_json(cfab_dir)["related_projects"] == ["cfab", "other"]


@pytest.mark.parametrize("incoming", [None, []], ids=["absent", "empty"])
def test_R7_T15_fr10_related_projects_is_not_created_when_nothing_is_added(cfab_dir: Path, source: Path,
                                                                          tmp_path: Path, incoming):
    _related(source, incoming)
    bundle_path = make_epic_bundle(source, tmp_path / "r.zip")
    _local_epic(cfab_dir)
    _related(cfab_dir, None)
    _import(cfab_dir, bundle_path)
    assert "related_projects" not in _epic_json(cfab_dir)


def test_R7_T16_fr10_related_projects_is_created_when_the_bundle_adds_a_value(cfab_dir: Path, source: Path,
                                                                             tmp_path: Path):
    _related(source, ["x"])
    bundle_path = make_epic_bundle(source, tmp_path / "r.zip")
    _local_epic(cfab_dir)
    _related(cfab_dir, None)
    _import(cfab_dir, bundle_path)
    assert _epic_json(cfab_dir)["related_projects"] == ["x"]


def test_R7_T17_fr10_every_other_local_epic_json_key_is_kept(cfab_dir: Path, source: Path, tmp_path: Path):
    edit_json(epic_path(source) / "epic.json", lambda d: d.update(owner="team-a"))
    bundle_path = make_epic_bundle(source, tmp_path / "o.zip")
    _local_epic(cfab_dir)
    edit_json(epic_path(cfab_dir) / "epic.json", lambda d: d.update(owner="team-b"))
    created = _epic_json(cfab_dir)["created_at"]
    _import(cfab_dir, bundle_path)
    epic_json = _epic_json(cfab_dir)
    assert (epic_json["owner"], epic_json["created_at"]) == ("team-b", created)


def test_R7_T18_fr10_existing_epics_json_entry_gets_the_import_time_in_place(cfab_dir: Path, bundle_v: Path,
                                                                            monkeypatch):
    for slug in ("A", "E", "Z"):
        ok(invoke(cfab_dir, ["create-epic", slug, f"Epic {slug}"]))
    before = _epics_entry(cfab_dir)
    fix_now(monkeypatch, T)
    _import(cfab_dir, bundle_v)
    assert [e["slug"] for e in read_json_file(cfab_dir / "planning" / "epics.json")["epics"]] == ["A", "E", "Z"]
    assert _epics_entry(cfab_dir) == {**before, "updated_at": T}
    assert _epic_json(cfab_dir)["updated_at"] == T


def test_R7_T19_fr10_epic_directory_without_an_epics_json_entry_gets_one(cfab_dir: Path, bundle_v: Path,
                                                                        monkeypatch):
    _local_epic(cfab_dir)
    created = _epic_json(cfab_dir)["created_at"]
    edit_json(cfab_dir / "planning" / "epics.json", lambda d: d.update(epics=[]))
    fix_now(monkeypatch, T)
    _import(cfab_dir, bundle_v)
    assert _epics_entry(cfab_dir) == {"slug": "E", "name": "Local E", "status": "active", "created_at": created,
                                        "updated_at": T}


def test_R7_T20_fr10_lock_sidecars_and_symlinks_are_not_carried(cfab_dir: Path, bundle_v: Path, tmp_path: Path):
    epic = _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "h")
    create_quest(cfab_dir, "E", "q9")
    put_text(epic / "features" / "h" / "feature.json.lock", "")
    put_text(epic / "quests" / "q9" / "x.tmp", "tmp\n")
    (epic / "features" / "h" / "link.md").symlink_to(put_text(tmp_path / "outside.md", "outside\n"))
    kept = {folder: {r: d for r, d in tree_bytes(epic / folder).items()
                     if not r.endswith((".lock", ".tmp")) and r != "link.md"} for folder in ("features/h", "quests/q9")}
    _import(cfab_dir, bundle_v)
    for rel in ("features/h/feature.json.lock", "quests/q9/x.tmp", "features/h/link.md"):
        assert not os.path.lexists(epic / rel)
    for folder, files in kept.items():
        assert tree_bytes(epic / folder) == files


def test_R7_T21_fr10_merged_epic_json_uses_the_store_json_format(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    _import(cfab_dir, bundle_v)
    raw = (epic_path(cfab_dir) / "epic.json").read_text(encoding="utf-8")
    assert raw == json.dumps(json.loads(raw), indent=2, default=str) + "\n"


def test_R7_T22_fr10_live_epic_is_untouched_while_the_merge_is_staged(cfab_dir: Path, bundle_v: Path,
                                                                     monkeypatch):
    from cfab_cli.engine import tree_swap

    epic = _local_epic(cfab_dir)
    live = epic / "epic.json"
    original = live.read_bytes()
    seen = []

    def at_staged(name):
        if name == "staged":
            [staged] = list((cfab_dir / ".import-staging").glob("*/new/epic.json"))
            seen.append((live.read_bytes(), os.stat(staged).st_ino != os.stat(live).st_ino))

    monkeypatch.setattr(tree_swap, "_checkpoint", at_staged)
    _import(cfab_dir, bundle_v)
    assert seen == [(original, True)]


def test_R7_T23_fr10_validate_is_clean_after_new_and_existing_epic_imports(cfab_dir: Path, bundle_v: Path,
                                                                          tmp_path: Path):
    _import(cfab_dir, bundle_v)
    validate_clean(cfab_dir)
    other = tmp_path / "other-recipient"
    other.mkdir()
    _local_epic(other)
    create_feature(other, "E", "h")
    _import(other, bundle_v)
    validate_clean(other)


def test_R7_T39_fr10_encrypted_apply_leaves_the_same_tree_as_the_plain_one(cfab_dir: Path, source: Path,
                                                                          tmp_path: Path, monkeypatch):
    plain = make_epic_bundle(source, tmp_path / "plain.zip")
    out = tmp_path / "enc.zip"
    password = ok(invoke(source, ["export", "--epic", "E", "--features", "f", "--encrypt", "--out", str(out)]))[
        "data"]["password"]
    second = tmp_path / "second-recipient"
    second.mkdir()
    fix_now(monkeypatch, T)
    _import(cfab_dir, plain)
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    _import(second, out)
    assert tree_without_locks(epic_path(cfab_dir)) == tree_without_locks(epic_path(second))
    assert (cfab_dir / "planning" / "epics.json").read_bytes() == (second / "planning" / "epics.json").read_bytes()
    for root in (cfab_dir, second):
        assert not list((root / ".import-staging").glob("decrypt-*.zip"))


def test_R7_T40_fr10_staging_failure_leaves_the_old_epic_and_no_staging(cfab_dir: Path, bundle_v: Path,
                                                                       monkeypatch):
    from cfab_cli.engine import bundle

    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "h")
    before = tree_without_locks(cfab_dir / "planning")
    locks_before = sorted((cfab_dir / "planning").rglob("*.lock"))
    real = bundle.ValidatedBundle.extract

    def failing(self, prefix, dest):
        if prefix == bundle.EPIC_QUESTS_PREFIX:
            raise OSError("disk full")
        return real(self, prefix, dest)

    monkeypatch.setattr(bundle.ValidatedBundle, "extract", failing)
    assert envelope(apply(cfab_dir, bundle_v, "--replace-all"))["ok"] is False
    assert tree_without_locks(cfab_dir / "planning") == before
    assert sorted((cfab_dir / "planning").rglob("*.lock")) == locks_before
    staging = cfab_dir / ".import-staging"
    assert not staging.exists() or list(staging.iterdir()) == []
