"""cfab import --preview of an epic bundle: what each item would do, and what blocks it; nothing is written."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, create_feature, create_quest, edit_json, envelope, epic_path, export_bundle, file_item,
    invoke, make_epic_bundle, ok, preview, put_text, read_zip, seed_epic_source, seed_epics, seed_store, tamper,
    tree_bytes, write_run,
)


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


@pytest.fixture
def bundle_v(source: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(source, tmp_path / "V.zip")


def _local_epic(root: Path, name: str = "Local E") -> Path:
    ok(invoke(root, ["create-epic", "E", name]))
    return epic_path(root)


def _preview_data(recipient: Path, bundle_path: Path) -> dict:
    return ok(preview(recipient, bundle_path))["data"]


def _row(rows: list, slug: str) -> dict:
    return next(r for r in rows if r["slug"] == slug)


def _set_updated(root: Path, kind: str, slug: str, value) -> None:
    def change(d):
        if value is None:
            d.pop("updated_at", None)
        else:
            d["updated_at"] = value

    edit_json(epic_path(root) / f"{kind}s" / slug / f"{kind}.json", change)


def _io_refused(result) -> dict:
    assert result.exit_code == 2, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "IO_ERROR"
    assert "repair it and retry" in error["message"]
    return error


def test_R6_T1_fr8_preview_writes_nothing(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    before = tree_bytes(cfab_dir)
    _preview_data(cfab_dir, bundle_v)
    assert tree_bytes(cfab_dir) == before
    assert not (cfab_dir / ".import-staging").exists()


def test_R6_T2_fr8_preview_into_a_store_without_the_epic_reports_create(cfab_dir: Path, bundle_v: Path):
    data = _preview_data(cfab_dir, bundle_v)
    assert (data["mode"], data["content"], data["encrypted"]) == ("preview", ["epic"], False)
    assert data["epic"] == {"slug": "E", "name": "Epic E", "action": "create", "local": None}
    [feature] = data["features"]
    assert (feature["slug"], feature["action"], feature["local_updated_at"], feature["local_newer"],
            feature["blocked_by_runs"]) == ("f", "new", None, False, [])
    assert [q["slug"] for q in data["quests"]] == ["q1", "q2"]
    for quest in data["quests"]:
        assert (quest["action"], quest["local_updated_at"], quest["local_newer"], quest["local_referenced_by"]) == (
            "new", None, False, [])
    assert data["blocked_by_runs"] == []


def test_R6_T3_fr8_preview_into_an_existing_epic_reports_update_with_local(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    epic = _preview_data(cfab_dir, bundle_v)["epic"]
    assert epic["action"] == "update"
    assert epic["local"] == {"name": "Local E", "status": "active"}
    assert epic["name"] == "Epic E"


def test_R6_T4_fr8_archived_local_epic_previews_its_status(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    ok(invoke(cfab_dir, ["archive-epic", "E"]))
    assert _preview_data(cfab_dir, bundle_v)["epic"]["local"]["status"] == "archived"


def test_R6_T5_fr8_feature_with_a_local_feature_json_previews_replace(cfab_dir: Path, bundle_v: Path, source: Path):
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    row = _row(_preview_data(cfab_dir, bundle_v)["features"], "f")
    local = json.loads((epic_path(cfab_dir) / "features" / "f" / "feature.json").read_text())
    incoming = json.loads(read_zip(bundle_v)["epic/features/f/feature.json"])
    assert row["action"] == "replace"
    assert row["local_updated_at"] == local["updated_at"]
    assert row["incoming_updated_at"] == incoming["updated_at"]


def test_R6_T6_fr8_quest_with_a_local_quest_json_previews_replace(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    create_quest(cfab_dir, "E", "q1")
    quests = _preview_data(cfab_dir, bundle_v)["quests"]
    assert _row(quests, "q1")["action"] == "replace"
    assert _row(quests, "q2")["action"] == "new"


def test_R6_T7_fr8_feature_folder_without_feature_json_previews_new(cfab_dir: Path, bundle_v: Path):
    put_text(_local_epic(cfab_dir) / "features" / "f" / "rds" / "x.md", "# x\n")
    assert _row(_preview_data(cfab_dir, bundle_v)["features"], "f")["action"] == "new"


def test_R6_T8_fr8_local_newer_when_the_local_item_is_later(cfab_dir: Path, source: Path, tmp_path: Path):
    _set_updated(source, "quest", "q1", "2026-11-01T10:00:00Z")
    bundle_path = make_epic_bundle(source, tmp_path / "t.zip")
    _local_epic(cfab_dir)
    create_quest(cfab_dir, "E", "q1")
    _set_updated(cfab_dir, "quest", "q1", "2026-11-05T10:00:00Z")
    assert _row(_preview_data(cfab_dir, bundle_path)["quests"], "q1")["local_newer"] is True


def test_R6_T9_fr8_local_newer_is_false_when_the_local_item_is_older(cfab_dir: Path, source: Path, tmp_path: Path):
    _set_updated(source, "feature", "f", "2026-11-05T10:00:00Z")
    bundle_path = make_epic_bundle(source, tmp_path / "t.zip")
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    _set_updated(cfab_dir, "feature", "f", "2026-11-01T10:00:00Z")
    row = _row(_preview_data(cfab_dir, bundle_path)["features"], "f")
    assert (row["action"], row["local_newer"]) == ("replace", False)


def test_R6_T10_fr8_local_newer_is_false_for_equal_timestamps(cfab_dir: Path, source: Path, tmp_path: Path):
    _set_updated(source, "feature", "f", "2026-11-05T10:00:00Z")
    bundle_path = make_epic_bundle(source, tmp_path / "t.zip")
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    _set_updated(cfab_dir, "feature", "f", "2026-11-05T10:00:00Z")
    assert _row(_preview_data(cfab_dir, bundle_path)["features"], "f")["local_newer"] is False


def _bundle_with_null_updated_at(bundle_v: Path, dst: Path) -> Path:
    name = "epic/features/f/feature.json"
    data = json.loads(read_zip(bundle_v)[name])
    data["updated_at"] = None
    raw = (json.dumps(data, indent=2) + "\n").encode()
    delta = len(raw) - len(read_zip(bundle_v)[name])

    def edit(m):
        m["files"][name] = file_item(raw)
        m["epic"]["features"][0].update(updated_at=None, bytes=m["epic"]["features"][0]["bytes"] + delta)

    return tamper(bundle_v, dst, replace={name: raw}, manifest=edit)


@pytest.mark.parametrize("case", ["local_missing", "local_unparseable", "incoming_null"])
def test_R6_T11_fr8_local_newer_is_false_when_a_timestamp_is_missing(cfab_dir: Path, bundle_v: Path,
                                                                     tmp_path: Path, case: str):
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f")
    bundle_path = bundle_v
    if case == "local_missing":
        _set_updated(cfab_dir, "feature", "f", None)
    elif case == "local_unparseable":
        _set_updated(cfab_dir, "feature", "f", "not-a-date")
    else:
        _set_updated(cfab_dir, "feature", "f", "2099-01-01T00:00:00Z")
        bundle_path = _bundle_with_null_updated_at(bundle_v, tmp_path / "null.zip")
    assert _row(_preview_data(cfab_dir, bundle_path)["features"], "f")["local_newer"] is False


def test_R6_T12_fr8_local_referenced_by_names_outside_features_sorted(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    create_quest(cfab_dir, "E", "q1")
    create_feature(cfab_dir, "E", "zeta", "q1")
    create_feature(cfab_dir, "E", "alpha", "q1")
    create_feature(cfab_dir, "E", "mid")
    assert _row(_preview_data(cfab_dir, bundle_v)["quests"], "q1")["local_referenced_by"] == ["alpha", "zeta"]


def test_R6_T13_fr8_local_referenced_by_never_names_a_bundled_feature(cfab_dir: Path, bundle_v: Path):
    _local_epic(cfab_dir)
    create_quest(cfab_dir, "E", "q1")
    create_feature(cfab_dir, "E", "f", "q1")
    create_feature(cfab_dir, "E", "h", "q1")
    referenced = _row(_preview_data(cfab_dir, bundle_v)["quests"], "q1")["local_referenced_by"]
    assert referenced == ["h"] and "f" not in referenced


def test_R6_T14_fr8_item_name_and_status_come_from_the_manifest(cfab_dir: Path, source: Path, tmp_path: Path):
    edit_json(epic_path(source) / "features" / "f" / "feature.json", lambda d: d.update(status="ready"))
    bundle_path = make_epic_bundle(source, tmp_path / "t.zip")
    _local_epic(cfab_dir)
    create_feature(cfab_dir, "E", "f", name="Old F")
    row = _row(_preview_data(cfab_dir, bundle_path)["features"], "f")
    assert (row["name"], row["status"]) == ("F", "ready")


def test_R6_T17_fr8_knowledge_preview_carries_content_knowledge(cfab_dir: Path, tmp_path: Path):
    other = tmp_path / "k-source"
    other.mkdir()
    seed_store(other, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    data = _preview_data(cfab_dir, export_bundle(other, tmp_path / "k.zip", ["alpha"]))
    assert data["content"] == ["knowledge"]
    assert "projects" in data and "integrations" in data


def test_R6_T18_fr8_planning_only_preview_carries_content_planning(cfab_dir: Path, tmp_path: Path):
    other = tmp_path / "p-source"
    other.mkdir()
    seed_epics(other, [{"slug": "e1", "name": "E1", "status": "active"}])
    data = _preview_data(cfab_dir, export_bundle(other, tmp_path / "p.zip", planning=True))
    assert data["content"] == ["planning"]


def test_R6_T19_fr8_unreadable_epics_json_fails_with_io_error(cfab_dir: Path, bundle_v: Path):
    put_text(cfab_dir / "planning" / "epics.json", "{oops")
    before = tree_bytes(cfab_dir)
    _io_refused(preview(cfab_dir, bundle_v))
    assert tree_bytes(cfab_dir) == before


def test_R6_T20_fr8_epics_json_without_an_epics_list_fails_with_io_error(cfab_dir: Path, bundle_v: Path):
    put_text(cfab_dir / "planning" / "epics.json", '{"version": "1.0", "epics": "E"}')
    _io_refused(preview(cfab_dir, bundle_v))


@pytest.mark.parametrize("epic_json", [None, "[1"], ids=["missing", "unparseable"])
def test_R6_T21_fr8_local_epic_without_a_readable_epic_json_fails(cfab_dir: Path, bundle_v: Path, epic_json):
    epic = cfab_dir / "planning" / "epics" / "E"
    epic.mkdir(parents=True)
    if epic_json is not None:
        put_text(epic / "epic.json", epic_json)
    _io_refused(preview(cfab_dir, bundle_v))


def test_R6_T22_fr8_missing_epics_json_is_not_an_error(cfab_dir: Path, bundle_v: Path):
    assert not (cfab_dir / "planning").exists()
    assert _preview_data(cfab_dir, bundle_v)["epic"]["action"] == "create"


@pytest.fixture
def encrypted(source: Path, tmp_path: Path) -> tuple[Path, str]:
    out = tmp_path / "e.zip"
    password = ok(invoke(source, ["export", "--epic", "E", "--features", "f", "--encrypt", "--out", str(out)]))[
        "data"]["password"]
    return out, password


def _no_decrypted_copy(store: Path) -> None:
    assert not list((store / ".import-staging").glob("decrypt-*.zip"))


def test_R6_T23_fr8_encrypted_preview_without_password_is_password_required(cfab_dir: Path, encrypted):
    result = preview(cfab_dir, encrypted[0])
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR" and error["details"]["reason"] == "password_required"
    _no_decrypted_copy(cfab_dir)


def test_R6_T24_fr8_encrypted_preview_with_wrong_password_is_bad_password(cfab_dir: Path, encrypted, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "wrong-password")
    result = preview(cfab_dir, encrypted[0])
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR" and error["details"]["reason"] == "bad_password"
    assert "wrong-password" not in result.stdout
    _no_decrypted_copy(cfab_dir)


def test_R6_T25_fr8_encrypted_preview_with_the_right_password(cfab_dir: Path, encrypted, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", encrypted[1])
    data = _preview_data(cfab_dir, encrypted[0])
    assert data["encrypted"] is True and data["content"] == ["epic"]
    _no_decrypted_copy(cfab_dir)
