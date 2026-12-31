"""delete-feature unlinks roadmap items."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import pytest

from tests.index_engine_support import cli_process
from tests.roadmap_support import (
    append_log, create, edit_roadmap, epic_dir, feature_file, invoke, item, lane, refine, roadmap_dir, seed, show,
)


def log_entries(cfab_dir, slug="main"):
    return json.loads((roadmap_dir(cfab_dir, slug) / "log.json").read_text())["entries"]


def stored_item(cfab_dir, item_id, slug="main"):
    data = json.loads((roadmap_dir(cfab_dir, slug) / "roadmap.json").read_text())
    return next(e for e in data["items"] if e["id"] == item_id)


def files(cfab_dir, slug):
    return [(roadmap_dir(cfab_dir, slug) / n).read_bytes() for n in ("roadmap.json", "log.json")]


def linked(cfab_dir, tmp_path, slug, item_id="F4b", feature="f", extra_items=()):
    data = {"lanes": [lane()], "items": [item(item_id, feature=feature), *extra_items]}
    assert create(cfab_dir, tmp_path, data, slug=slug, name=slug)[0] == 0


def delete(cfab_dir, feature="f"):
    return invoke(cfab_dir, ["delete-feature", "E", feature])


def test_R10_T1_fr12_unlink_and_log(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")
    append_log(cfab_dir, tmp_path, {"summary": "one"})
    code, env = delete(cfab_dir)
    assert code == 0 and not (epic_dir(cfab_dir) / "features" / "f").exists()
    entry = stored_item(cfab_dir, "F4b")
    assert entry["stub_status"] == "idea" and "feature" not in entry
    second = log_entries(cfab_dir)[1]
    assert (second["seq"], second["by"], second["summary"], second["items"]) == (
        2, "delete-feature", "Feature f deleted; unlinked F4b", ["F4b"])
    assert second["changes"] == second["docs"] == second["absorbed"] == []
    assert env["post_cascade"]["extra"]["unlinked_items"] == [{"roadmap": "main", "item": "F4b"}]


def test_R10_T2_fr12_snapshot_after_the_unlink(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main", extra_items=[item("F5", stub_status="waiting", depends_on=["F4b"])])
    assert delete(cfab_dir)[0] == 0
    snapshot = log_entries(cfab_dir)[-1]["status_snapshot"]
    assert snapshot["F4b"] == {"status": "idea", "feature_status": None}
    assert snapshot["F5"] == {"status": "waiting", "feature_status": None}


def test_R10_T3_fr12_two_roadmaps_in_slug_order(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "beta", item_id="A1")
    linked(cfab_dir, tmp_path, "alpha")
    _code, env = delete(cfab_dir)
    extra = env["post_cascade"]["extra"]
    assert extra["unlinked_items"] == [{"roadmap": "alpha", "item": "F4b"}, {"roadmap": "beta", "item": "A1"}]
    assert extra["roadmaps_skipped"] == []
    assert stored_item(cfab_dir, "F4b", "alpha")["stub_status"] == "idea"
    assert stored_item(cfab_dir, "A1", "beta")["stub_status"] == "idea"
    for slug in ("alpha", "beta"):
        assert [e["by"] for e in log_entries(cfab_dir, slug)] == ["delete-feature"]


def test_R10_T4_fr12_files_touched_names_staged_roadmaps(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready", "g": "ready"})
    linked(cfab_dir, tmp_path, "alpha")
    linked(cfab_dir, tmp_path, "beta")
    linked(cfab_dir, tmp_path, "gamma", feature="g")
    _code, env = delete(cfab_dir)
    touched = env["post_cascade"]["files_touched"]
    for slug in ("alpha", "beta"):
        for name in ("roadmap.json", "log.json"):
            assert str(roadmap_dir(cfab_dir, slug) / name) in touched
    assert not any("/gamma/" in path for path in touched)


def test_R10_T5_fr12_unlinked_roadmap_untouched(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready", "g": "ready"})
    linked(cfab_dir, tmp_path, "gamma", feature="g")
    before = files(cfab_dir, "gamma")
    assert delete(cfab_dir)[0] == 0
    assert files(cfab_dir, "gamma") == before


def test_R10_T6_fr12_no_roadmaps(cfab_dir):
    seed(cfab_dir, {"f": "ready"})
    code, env = delete(cfab_dir)
    assert code == 0 and env["post_cascade"]["extra"] == {
        "unlinked_items": [], "roadmaps_skipped": [], "reopened_items": [], "backlogs_skipped": []}


def test_R10_T7_fr12_unparseable_roadmap_skipped(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "alpha")
    linked(cfab_dir, tmp_path, "beta", item_id="B1")
    (roadmap_dir(cfab_dir, "beta") / "roadmap.json").write_text("{")
    code, env = delete(cfab_dir)
    assert code == 0 and not (epic_dir(cfab_dir) / "features" / "f").exists()
    assert env["post_cascade"]["extra"]["roadmaps_skipped"] == [{"roadmap": "beta", "reason": "unreadable"}]
    assert stored_item(cfab_dir, "F4b", "alpha")["stub_status"] == "idea"
    assert (roadmap_dir(cfab_dir, "beta") / "roadmap.json").read_text() == "{"


def _skipped(cfab_dir, tmp_path, breakage, reason):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "beta", extra_items=[item("X")])
    breakage()
    before = files(cfab_dir, "beta")
    code, env = delete(cfab_dir)
    assert code == 0
    assert env["post_cascade"]["extra"] == {
        "unlinked_items": [], "roadmaps_skipped": [{"roadmap": "beta", "reason": reason}],
        "reopened_items": [], "backlogs_skipped": []}
    assert files(cfab_dir, "beta") == before


def test_R10_T8_fr12_newer_roadmap_skipped(cfab_dir, tmp_path):
    _skipped(cfab_dir, tmp_path, lambda: edit_roadmap(cfab_dir, lambda d: d.update(schema_version=2), slug="beta"),
             "newer_schema")


def test_R10_T9_fr12_unreadable_log_skipped(cfab_dir, tmp_path):
    _skipped(cfab_dir, tmp_path, lambda: (roadmap_dir(cfab_dir, "beta") / "log.json").write_text("{"),
             "log_unreadable")


def test_R10_T10_fr12_roadmap_invalid_after_unlink_skipped(cfab_dir, tmp_path):
    _skipped(cfab_dir, tmp_path,
             lambda: edit_roadmap(cfab_dir, lambda d: d["items"][1].update(lane="nope"), slug="beta"), "invalid")


def _long_slug(length):
    return "f" + "x" * (length - 1)


def test_R10_T11_fr12_long_summary_is_cut(cfab_dir, tmp_path):
    slug = _long_slug(190)
    seed(cfab_dir, {slug: "ready"})
    linked(cfab_dir, tmp_path, "main", feature=slug)
    full = f"Feature {slug} deleted; unlinked F4b"
    assert len(full) > 200
    assert delete(cfab_dir, slug)[0] == 0
    entry = log_entries(cfab_dir)[-1]
    assert len(entry["summary"]) == 200 and entry["summary"][:199] == full[:199] and entry["summary"].endswith("…")
    assert entry["items"] == ["F4b"]


def test_R10_T12_fr12_summary_of_exactly_200_kept(cfab_dir, tmp_path):
    overhead = len("Feature  deleted; unlinked F4b")
    slug = _long_slug(200 - overhead)
    seed(cfab_dir, {slug: "ready"})
    linked(cfab_dir, tmp_path, "main", feature=slug)
    full = f"Feature {slug} deleted; unlinked F4b"
    assert len(full) == 200
    assert delete(cfab_dir, slug)[0] == 0
    assert log_entries(cfab_dir)[-1]["summary"] == full


def test_R10_T13_fr12_missing_log_starts_at_one(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")
    (roadmap_dir(cfab_dir) / "log.json").unlink()
    assert delete(cfab_dir)[0] == 0
    entries = log_entries(cfab_dir)
    assert [(e["seq"], e["by"]) for e in entries] == [(1, "delete-feature")]


def relink(cfab_dir, tmp_path, feature="f"):
    """Link F4b to *feature* again without a base token, as a session holding an old copy would."""
    data = show(cfab_dir)
    data["items"][0].update(stub_status=None, feature=feature)
    return refine(cfab_dir, data)


def test_R10_T14_fr12_no_relink_while_the_folder_is_being_removed(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.verbs.planning import delete as delete_verbs

    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")
    remove = delete_verbs._rmtree_or_io_error

    with ThreadPoolExecutor(max_workers=1) as other:
        answers = []

        def racing(verb, path):
            data = show(cfab_dir)
            data["items"][0].update(stub_status=None, feature="f")
            answers.append(other.submit(cli_process, "refine-roadmap", "E", "main", "--roadmap-file", "-",
                                        input=json.dumps(data)))
            # It waits for its turn, so it has no answer while the folder is still there.
            with pytest.raises(FutureTimeout):
                answers[0].result(timeout=1.5)
            remove(verb, path)

        monkeypatch.setattr(delete_verbs, "_rmtree_or_io_error", racing)
        assert delete(cfab_dir)[0] == 0
        code, env = answers[0].result(timeout=30)
    assert code == 1
    assert [p["reason"] for p in env["error"]["details"]["problems"]] == ["unknown_feature"]
    assert "feature" not in stored_item(cfab_dir, "F4b") and invoke(cfab_dir, ["validate"])[0] == 0


def test_R10_T15_fr12_no_link_to_a_folder_a_failed_removal_left_behind(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.verbs.planning import delete as delete_verbs

    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")

    def failing(path):
        raise OSError("busy")

    monkeypatch.setattr(delete_verbs.shutil, "rmtree", failing)
    assert delete(cfab_dir)[0] == 2
    assert feature_file(cfab_dir, "f").is_file()
    assert relink(cfab_dir, tmp_path)[0] == 1
    seeded = {"lanes": [lane()], "items": [item("F4b", feature="f")]}
    assert create(cfab_dir, tmp_path, seeded, slug="second", name="Second")[0] == 1


def test_R10_T16_fr12_malformed_epic_entries_do_not_break_a_refine(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")
    path = epic_dir(cfab_dir) / "epic.json"
    data = json.loads(path.read_text())
    data["features"] += [None, "x", {"slug": ["y"]}, {}]
    path.write_text(json.dumps(data))
    assert refine(cfab_dir, show(cfab_dir))[0] == 0


def test_R10_T17_fr12_a_damaged_epic_json_refuses_the_refine(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    linked(cfab_dir, tmp_path, "main")
    data, stored = show(cfab_dir), (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes()
    (epic_dir(cfab_dir) / "epic.json").write_text("{")
    code, env = refine(cfab_dir, data)
    assert code != 0 and "epic.json" in env["error"]["message"]
    assert (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes() == stored
