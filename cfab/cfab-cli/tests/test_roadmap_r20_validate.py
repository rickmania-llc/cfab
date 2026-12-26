"""cfab validate covers roadmaps."""

from __future__ import annotations

import json
import shutil

from tests.bundle_support import tree_without_locks
from tests.roadmap_support import (
    append_log, create, edit_roadmap, epic_dir, invoke, item, lane, roadmap_dir, seed, write_doc,
)


def validate(cfab_dir):
    return invoke(cfab_dir, ["validate"])


def issues(cfab_dir):
    code, env = validate(cfab_dir)
    return code, env["result"]["issues"]


def full_roadmap(cfab_dir, tmp_path, slug, feature):
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A", feature=feature)]},
                  slug=slug, name=slug)[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n", roadmap=slug)
    append_log(cfab_dir, tmp_path, {"summary": "one"}, roadmap=slug)
    append_log(cfab_dir, tmp_path, {"summary": "two"}, roadmap=slug)


def test_R12_T1_fr20_valid_roadmaps_are_clean(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready", "g": "ready"})
    full_roadmap(cfab_dir, tmp_path, "alpha", "f")
    full_roadmap(cfab_dir, tmp_path, "main", "g")
    code, env = validate(cfab_dir)
    assert code == 0 and env["result"] == {"clean": True, "issues": []}


def test_R12_T2_fr20_leftover_folder(cfab_dir):
    seed(cfab_dir)
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    (roadmap_dir(cfab_dir, "old") / "docs" / "backlog.md").write_text("# B\n")
    code, found = issues(cfab_dir)
    assert code == 1 and "epic/E/roadmap/old: roadmap.json missing" in found


def test_R12_T3_fr20_unreadable_roadmap(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir) / "roadmap.json").write_text("{")
    code, found = issues(cfab_dir)
    assert code == 1
    assert len([i for i in found if i.startswith("epic/E/roadmap/main: roadmap.json unreadable: ")]) == 1


def test_R12_T4_fr20_validation_problem(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A")]})
    edit_roadmap(cfab_dir, lambda d: d["items"][0].update(lane="nope"))
    code, found = issues(cfab_dir)
    assert code == 1
    assert len([i for i in found if i.startswith("epic/E/roadmap/main: unknown_lane at items[0].lane: ")]) == 1


def test_R12_T5_fr20_json_that_is_not_an_object(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir) / "roadmap.json").write_text("[1]")
    code, found = issues(cfab_dir)
    assert code == 1
    assert any(i.startswith("epic/E/roadmap/main: roadmap.json unreadable: ") for i in found)
    assert not any(" at : " in i for i in found)


def test_R12_T6_fr20_dangling_link(cfab_dir, tmp_path):
    seed(cfab_dir, {"gone": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="gone")]})
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "gone")
    edit_epic_features(cfab_dir, [])
    code, found = issues(cfab_dir)
    assert code == 1 and "epic/E/roadmap/main: item F4b links missing feature gone" in found


def edit_epic_features(cfab_dir, features):
    path = epic_dir(cfab_dir) / "epic.json"
    data = json.loads(path.read_text())
    data["features"] = features
    path.write_text(json.dumps(data, indent=2))


def test_R12_T7_fr20_log_problems(cfab_dir, tmp_path):
    seed(cfab_dir)
    for slug in ("a", "b", "c"):
        create(cfab_dir, tmp_path, slug=slug, name=slug)
    (roadmap_dir(cfab_dir, "a") / "log.json").unlink()
    (roadmap_dir(cfab_dir, "b") / "log.json").write_text("{")
    append_log(cfab_dir, tmp_path, {"summary": "s"}, roadmap="c")
    log_path = roadmap_dir(cfab_dir, "c") / "log.json"
    log = json.loads(log_path.read_text())
    del log["entries"][0]["seq"]
    log_path.write_text(json.dumps(log))
    code, found = issues(cfab_dir)
    assert code == 1
    assert "epic/E/roadmap/a: log.json missing" in found
    assert any(i.startswith("epic/E/roadmap/b: log.json unreadable: ") for i in found)
    assert "epic/E/roadmap/c: log entry 0 lacks seq" in found


def test_R12_T8_fr20_entries_lacking_at_or_summary(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    for n in range(3):
        append_log(cfab_dir, tmp_path, {"summary": f"s{n}"})
    log_path = roadmap_dir(cfab_dir) / "log.json"
    log = json.loads(log_path.read_text())
    del log["entries"][1]["at"]
    del log["entries"][2]["summary"]
    log_path.write_text(json.dumps(log))
    _code, found = issues(cfab_dir)
    assert "epic/E/roadmap/main: log entry 1 lacks at" in found
    assert "epic/E/roadmap/main: log entry 2 lacks summary" in found


def test_R12_T9_fr20_broken_and_dangling_both_named(cfab_dir, tmp_path):
    seed(cfab_dir, {"gone": "ready"})
    create(cfab_dir, tmp_path, slug="bad", name="Bad")
    (roadmap_dir(cfab_dir, "bad") / "roadmap.json").write_text("{")
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="gone")]})
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "gone")
    edit_epic_features(cfab_dir, [])
    code, found = issues(cfab_dir)
    assert code == 1
    bad = next(i for i, text in enumerate(found) if text.startswith("epic/E/roadmap/bad: "))
    main = next(i for i, text in enumerate(found) if text.startswith("epic/E/roadmap/main: "))
    assert bad < main


def test_R12_T10_fr20_plain_file_ignored(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    (epic_dir(cfab_dir) / "roadmaps" / "README.md").write_text("# Roadmaps\n")
    code, env = validate(cfab_dir)
    assert code == 0 and env["result"]["clean"] is True


def test_R12_T12_fr20_store_without_roadmaps_unchanged(cfab_dir):
    seed(cfab_dir, {"f": "ready"})
    from cfab_cli.verbs import diagnostic

    expected = []
    diagnostic._check_epic(epic_dir(cfab_dir), "E", expected)
    code, env = validate(cfab_dir)
    assert code == 0 and expected == []
    assert env == {"ok": True, "verb": "validate", "result": {"clean": True, "issues": []}}


def test_R12_T13_fr20_validate_writes_nothing(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir) / "roadmap.json").write_text("{")
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    before = tree_without_locks(cfab_dir)
    validate(cfab_dir)
    assert tree_without_locks(cfab_dir) == before


def test_R12_T14_fr20_scalar_items_is_reported_not_raised(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A")]})
    for value in (5, True, 1.5):
        edit_roadmap(cfab_dir, lambda d: d.update(items=value))
        code, found = issues(cfab_dir)
        assert code == 1
        assert any(i.startswith("epic/E/roadmap/main: bad_type at items: ") for i in found), found
