"""cfab export --epic: refusals, --out handling and failure cleanup; the store is never written."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, edit_json, envelope, epic_path, export_epic, invoke, ok, preview, put_text,
    seed_epic_source, seed_store, tree_bytes,
)


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    path = tmp_path / "out"
    path.mkdir()
    return path


def _refused(result, *needles: str) -> dict:
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR", error
    for needle in needles:
        assert needle in error["message"], error
    return error


def _drop_g_entry(data):
    data["features"] = [e for e in data["features"] if e["slug"] != "g"]


def _symlink_g(source: Path) -> None:
    features = epic_path(source) / "features"
    outside = source.parent / "outside-g"
    shutil.copytree(features / "g", outside)
    shutil.rmtree(features / "g")
    (features / "g").symlink_to(outside, target_is_directory=True)


REFUSALS = {
    "projects": (None, ["--features", "f", "--projects", "alpha"]),
    "all_projects": (None, ["--features", "f", "--all-projects"]),
    "include_planning": (None, ["--features", "f", "--include-planning"]),
    "allow_residue": (None, ["--features", "f", "--allow-residue"]),
    "empty": (None, []),
    "empty_lists": (None, ["--features", "", "--quests", " , "]),
    "unknown_feature": (None, ["--features", "zz"]),
    "unknown_quest": (None, ["--quests", "zz"]),
    "symlinked_feature": (_symlink_g, ["--features", "g"]),
    "slug_differs": (lambda s: edit_json(epic_path(s) / "features" / "g" / "feature.json",
                                         lambda d: d.update(slug="other")), ["--features", "g"]),
    "no_epic_entry": (lambda s: edit_json(epic_path(s) / "epic.json", _drop_g_entry), ["--features", "g"]),
    "no_quest_json": (lambda s: (epic_path(s) / "quests" / "q3" / "quest.json").unlink(), ["--quests", "q3"]),
    "missing_quest": (lambda s: shutil.rmtree(epic_path(s) / "quests" / "q2"), ["--features", "f"]),
}


def test_R2_T27_fr4_store_is_byte_identical_after_an_epic_export(source: Path, out_dir: Path):
    before = tree_bytes(source)
    ok(export_epic(source, out_dir / "x.zip", "--features", "f"))
    assert tree_bytes(source) == before


def test_R2_T28_fr4_epic_with_projects_is_refused(source: Path, out_dir: Path):
    seed_store(source, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    _refused(export_epic(source, out_dir / "x.zip", "--features", "f", "--projects", "alpha"), "--projects")
    assert not (out_dir / "x.zip").exists()


def test_R2_T29_fr4_epic_with_all_projects_is_refused(source: Path, out_dir: Path):
    _refused(export_epic(source, out_dir / "x.zip", "--features", "f", "--all-projects"), "--all-projects")
    assert not (out_dir / "x.zip").exists()


def test_R2_T30_fr4_epic_with_include_planning_is_refused(source: Path, out_dir: Path):
    _refused(export_epic(source, out_dir / "x.zip", "--features", "f", "--include-planning"), "--include-planning")
    assert not (out_dir / "x.zip").exists()


def test_R2_T31_fr4_epic_with_allow_residue_is_refused(source: Path, out_dir: Path):
    _refused(export_epic(source, out_dir / "x.zip", "--features", "f", "--allow-residue"), "--allow-residue")
    assert not (out_dir / "x.zip").exists()


def test_R2_T32_fr4_features_without_epic_is_refused(source: Path, out_dir: Path):
    error = _refused(invoke(source, ["export", "--features", "f", "--out", str(out_dir / "x.zip")]), "--epic")
    assert "Nothing to export" not in error["message"]


def test_R2_T33_fr4_quests_without_epic_is_refused(source: Path, out_dir: Path):
    _refused(invoke(source, ["export", "--quests", "q1", "--out", str(out_dir / "x.zip")]), "--epic")


def test_R2_T34_fr4_epic_with_no_features_and_no_quests_is_refused(source: Path, out_dir: Path):
    _refused(export_epic(source, out_dir / "x.zip"), "Nothing to export")
    assert not (out_dir / "x.zip").exists()


def test_R2_T35_fr4_lists_naming_nothing_are_an_empty_selection(source: Path, out_dir: Path):
    empty = _refused(export_epic(source, out_dir / "a.zip"))
    named_nothing = _refused(export_epic(source, out_dir / "b.zip", "--features", "", "--quests", " , "))
    assert named_nothing["message"] == empty["message"]


def test_R2_T36_fr4_unsafe_epic_is_refused_before_any_lookup(source: Path, out_dir: Path, monkeypatch):
    from cfab_cli.verbs import bundle_export

    def no_lookup(*args):
        raise AssertionError("the epic was looked up")

    monkeypatch.setattr(bundle_export, "_readable_epic", no_lookup)
    monkeypatch.setattr(bundle_export, "_readable_epics", no_lookup)
    result = invoke(source, ["export", "--epic", "../E", "--features", "f", "--out", str(out_dir / "x.zip")])
    _refused(result, "../E")


def test_R2_T37_fr4_unknown_epic_lists_the_readable_epics(source: Path, out_dir: Path):
    ok(invoke(source, ["create-epic", "A", "Epic A"]))
    (source / "planning" / "epics" / "broken").mkdir()
    result = invoke(source, ["export", "--epic", "nope", "--features", "f", "--out", str(out_dir / "x.zip")])
    assert _refused(result, "nope")["details"]["available_epics"] == ["A", "E"]


def test_R2_T38_fr4_unknown_feature_lists_the_selectable_features(source: Path, out_dir: Path):
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "zz"), "zz")
    assert error["details"]["available_features"] == ["f", "g"]


def test_R2_T39_fr4_unknown_quest_lists_the_selectable_quests(source: Path, out_dir: Path):
    error = _refused(export_epic(source, out_dir / "x.zip", "--quests", "zz"), "zz")
    assert error["details"]["available_quests"] == ["q1", "q2", "q3"]


def test_R2_T40_fr4_symlinked_feature_folder_is_not_selectable(source: Path, out_dir: Path):
    _symlink_g(source)
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "g"), "Unknown feature")
    assert error["details"]["available_features"] == ["f"]
    assert not (out_dir / "x.zip").exists()


def test_R2_T41_fr4_feature_whose_slug_differs_from_its_folder_is_not_selectable(source: Path, out_dir: Path):
    edit_json(epic_path(source) / "features" / "g" / "feature.json", lambda d: d.update(slug="other"))
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "g"), "Unknown feature")
    assert error["details"]["available_features"] == ["f"]


def test_R2_T42_fr4_feature_without_epic_json_entry_is_not_selectable(source: Path, out_dir: Path):
    edit_json(epic_path(source) / "epic.json", _drop_g_entry)
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "g"), "Unknown feature")
    assert error["details"]["available_features"] == ["f"]


def test_R2_T43_fr4_quest_folder_without_quest_json_is_not_selectable(source: Path, out_dir: Path):
    (epic_path(source) / "quests" / "q3" / "quest.json").unlink()
    error = _refused(export_epic(source, out_dir / "x.zip", "--quests", "q3"), "Unknown quest")
    assert error["details"]["available_quests"] == ["q1", "q2"]


def test_R2_T44_fr4_feature_needing_an_unselectable_quest_reports_missing_quests(source: Path, out_dir: Path):
    shutil.rmtree(epic_path(source) / "quests" / "q2")
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"))
    assert error["details"]["missing_quests"] == [{"feature": "f", "quests": ["q2"]}]
    assert not (out_dir / "x.zip").exists()


def test_R2_T45_fr4_epic_refusals_come_before_the_project_checks(source: Path, out_dir: Path):
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f", "--projects", "nope"), "--projects")
    assert "Unknown project" not in error["message"]
    assert error["details"] == {"option": "--projects"}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_R2_T46_fr4_store_is_byte_identical_after_every_refusal(source: Path, out_dir: Path, case: str):
    setup, flags = REFUSALS[case]
    if case == "projects":
        seed_store(source, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    if setup is not None:
        setup(source)
    before = tree_bytes(source)
    _refused(export_epic(source, out_dir / "x.zip", *flags))
    assert tree_bytes(source) == before
    assert not (out_dir / "x.zip").exists()


def test_R2_T47_fr4_existing_out_is_refused_without_force_and_kept(source: Path, out_dir: Path):
    out = out_dir / "x.zip"
    out.write_bytes(b"old")
    _refused(export_epic(source, out, "--features", "f"), "--force")
    assert out.read_bytes() == b"old"


def test_R2_T48_fr4_force_replaces_an_existing_out(source: Path, out_dir: Path):
    from cfab_cli.engine import bundle

    out = out_dir / "x.zip"
    out.write_bytes(b"old")
    ok(export_epic(source, out, "--features", "f", "--force"))
    assert bundle.open_bundle(out).manifest.content == ["epic"]


def test_R2_T49_fr4_out_inside_the_store_is_refused(source: Path):
    _refused(export_epic(source, source / "x.zip", "--features", "f"), "inside the store")
    assert not (source / "x.zip").exists()


def test_R2_T50_fr4_writer_failure_leaves_no_out_and_no_temp(source: Path, out_dir: Path, monkeypatch):
    from cfab_cli.verbs import bundle_export

    real, calls = bundle_export._add_file, []

    def failing(zf, state, name, path):
        calls.append(name)
        if len(calls) == 3:
            raise OSError("disk full")
        return real(zf, state, name, path)

    monkeypatch.setattr(bundle_export, "_add_file", failing)
    before = tree_bytes(source)
    result = export_epic(source, out_dir / "x.zip", "--features", "f")
    assert envelope(result)["ok"] is False
    assert sorted(p.name for p in out_dir.iterdir()) == []
    assert tree_bytes(source) == before


def test_R2_T51_fr4_encrypt_failure_leaves_no_plaintext_on_disk(source: Path, out_dir: Path, monkeypatch):
    from cfab_cli.engine import bundle_crypto

    def failing(plain, out, password):
        raise OSError("cannot write the wrapper")

    temp_root = Path(tempfile.gettempdir())
    private_before = {p.name for p in temp_root.glob("cfab-export-*")}
    monkeypatch.setattr(bundle_crypto, "write_encrypted", failing)
    result = export_epic(source, out_dir / "e.zip", "--features", "f", "--encrypt")
    assert envelope(result)["ok"] is False
    assert list(out_dir.iterdir()) == []
    assert {p.name for p in temp_root.glob("cfab-export-*")} <= private_before


def test_R2_T52_fr4_feature_whose_feature_json_does_not_parse_is_not_selectable(source: Path, out_dir: Path):
    put_text(epic_path(source) / "features" / "g" / "feature.json", "{oops")
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "g"), "Unknown feature")
    assert error["details"]["available_features"] == ["f"]


def test_R2_T53_fr4_store_without_an_epics_directory_lists_no_epics(cfab_dir: Path, out_dir: Path):
    result = invoke(cfab_dir, ["export", "--epic", "E", "--features", "f", "--out", str(out_dir / "x.zip")])
    assert _refused(result, "Unknown epic")["details"]["available_epics"] == []


def _g_json(text: str):
    return lambda source: put_text(epic_path(source) / "features" / "g" / "feature.json", text)


def _symlink_g_json(source: Path) -> None:
    path = epic_path(source) / "features" / "g" / "feature.json"
    path.rename(source.parent / "outside-g.json")
    path.symlink_to(source.parent / "outside-g.json")


RULES = {
    "unknown_feature": (None, ["--features", "zz"], "epic_entry"),
    "symlinked_feature": (_symlink_g, ["--features", "g"], "layout"),
    "slug_differs": (REFUSALS["slug_differs"][0], ["--features", "g"], "epic_entry"),
    "no_epic_entry": (REFUSALS["no_epic_entry"][0], ["--features", "g"], "epic_entry"),
    "no_quest_json": (REFUSALS["no_quest_json"][0], ["--quests", "q3"], "layout"),
    "missing_quest": (REFUSALS["missing_quest"][0], ["--features", "f"], "quest_closure"),
    "feature_json_does_not_parse": (_g_json("{oops"), ["--features", "g"], "epic_entry"),
    "feature_json_is_not_an_object": (_g_json('["g"]'), ["--features", "g"], "epic_entry"),
    "symlinked_feature_json": (_symlink_g_json, ["--features", "g"], "layout"),
}


@pytest.mark.parametrize("case", sorted(RULES))
def test_R2_T54_fr4_item_refusals_name_the_import_rule_they_mirror(source: Path, out_dir: Path, case: str):
    setup, flags, rule = RULES[case]
    if setup is not None:
        setup(source)
    assert _refused(export_epic(source, out_dir / "x.zip", *flags))["details"]["rule"] == rule


def test_R2_T55_fr4_unsafe_and_unknown_epics_name_their_rule(source: Path, out_dir: Path):
    unsafe = invoke(source, ["export", "--epic", "../E", "--features", "f", "--out", str(out_dir / "x.zip")])
    unknown = invoke(source, ["export", "--epic", "nope", "--features", "f", "--out", str(out_dir / "x.zip")])
    assert _refused(unsafe)["details"]["rule"] == "unsafe_id"
    assert _refused(unknown)["details"]["rule"] == "layout"


@pytest.mark.parametrize("text", ["{oops", "[]", '{"slug": "other", "features": [], "quests": []}'])
def test_R2_T60_fr4_epic_json_that_is_not_the_epic_names_the_import_rule(source: Path, out_dir: Path, text: str):
    put_text(epic_path(source) / "epic.json", text)
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"), "Unknown epic")
    assert error["details"]["rule"] == "epic_entry"


@pytest.mark.parametrize("kind, slug, change, fields", [
    ("feature", "f", lambda d: d.pop("name") and None, ["name"]),
    ("feature", "f", lambda d: d.update(status=None), ["status"]),
    ("quest", "q2", lambda d: d.update(status={"x": 1}), ["status"]),
    ("quest", "q1", lambda d: d.update(updated_at=42), ["updated_at"]),
])
def test_R2_T56_fr4_item_json_a_manifest_cannot_carry_is_refused(source: Path, out_dir: Path, kind: str, slug: str,
                                                                 change, fields: list):
    folder = "features" if kind == "feature" else "quests"
    edit_json(epic_path(source) / folder / slug / f"{kind}.json", change)
    before = tree_bytes(source)
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"), slug)
    assert error["details"] == {kind: slug, "fields": fields, "rule": "manifest_entry"}
    assert tree_bytes(source) == before and not (out_dir / "x.zip").exists()


def test_R2_T57_fr4_epic_json_without_a_string_name_is_refused(source: Path, out_dir: Path):
    edit_json(epic_path(source) / "epic.json", lambda d: d.update(name=42))
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"), "name")
    assert error["details"]["rule"] == "epic_entry"
    assert not (out_dir / "x.zip").exists()


@pytest.mark.parametrize("target", ["features/f/feature.json", "quests/q1/quest.json", "epic.json"])
def test_R2_T58_fr4_nested_unsafe_slug_in_a_bundled_json_is_refused(source: Path, out_dir: Path, target: str):
    edit_json(epic_path(source) / target, lambda d: d.update(parent_slug="../x"))
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"), "../x")
    assert error["details"] == {"path": target, "slug": "../x", "rule": "unsafe_slug"}
    assert not (out_dir / "x.zip").exists()


def test_R2_T59_fr4_nested_unsafe_slug_on_an_unbundled_epic_entry_is_not_exported(source: Path, out_dir: Path):
    def unsafe_g(data):
        next(e for e in data["features"] if e["slug"] == "g")["parent_slug"] = "../x"

    edit_json(epic_path(source) / "epic.json", unsafe_g)
    ok(export_epic(source, out_dir / "x.zip", "--features", "f"))


NESTED = ["features/f/notes/feature.json", "quests/q1/old/deep/quest.json", "features/f/epic.json", "quests/q1/epics.json"]


@pytest.mark.parametrize("target", NESTED)
def test_R2_T61_fr4_unsafe_slug_in_a_nested_registry_file_is_refused(source: Path, out_dir: Path, target: str):
    put_text(epic_path(source) / target, json.dumps({"items": [{"parent_slug": "../x"}]}))
    before = tree_bytes(source)
    error = _refused(export_epic(source, out_dir / "x.zip", "--features", "f"), "../x")
    assert error["details"] == {"path": target, "slug": "../x", "rule": "unsafe_slug"}
    assert tree_bytes(source) == before and list(out_dir.iterdir()) == []


def test_R2_T62_fr4_nested_files_import_does_not_check_still_export(source: Path, out_dir: Path, cfab_dir: Path):
    put_text(epic_path(source) / "features/f/notes/data.json", json.dumps({"slug": "../x"}))
    put_text(epic_path(source) / "features/f/notes/feature.json", "{oops")
    put_text(epic_path(source) / "features/g/notes/feature.json", json.dumps({"slug": "../x"}))
    ok(export_epic(source, out_dir / "x.zip", "--features", "f"))
    ok(preview(cfab_dir, out_dir / "x.zip"))
