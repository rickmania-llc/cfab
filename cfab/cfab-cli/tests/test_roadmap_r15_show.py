"""show roadmap: derived statuses, issues, refusals and what it reads."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from tests.bundle_support import tree_without_locks
from tests.roadmap_support import (
    append_log, create, edit_roadmap, envelope, epic_dir, invoke, item, lane, roadmap_dir, seed, set_mtime, show,
    write_doc, write_factory_run_state,
)


def by_id(data):
    return {entry["id"]: entry for entry in data["items"]}


def _linked(cfab_dir, tmp_path, features, items):
    seed(cfab_dir, features)
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": items})[0] == 0


def test_R5_T13_fr15_derived_statuses_from_cli_seeds(cfab_dir, tmp_path):
    features = {"d": "defined", "c": "complete", "x": "executed", "a": "archived"}
    _linked(cfab_dir, tmp_path, features,
            [item(i.upper(), horizon="next", feature=i) for i in ("d", "c", "x", "a")])
    found = by_id(show(cfab_dir))
    assert found["D"]["status"] == "in_planning"
    assert found["C"]["status"] == "ready_to_run"
    assert (found["X"]["status"], found["X"]["column"]) == ("landed", "landed")
    assert (found["A"]["status"], found["A"]["column"]) == ("parked", "next")


def test_R5_T14_fr15_mark_executed_lands_without_a_roadmap_write(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {"c": "complete"}, [item("C", feature="c")])
    assert by_id(show(cfab_dir))["C"]["status"] == "ready_to_run"
    before = (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes()
    envelope(cfab_dir, ["mark-executed", "E", "c"])
    entry = by_id(show(cfab_dir))["C"]
    assert (entry["status"], entry["column"]) == ("landed", "landed")
    assert (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes() == before


def test_R5_T15_fr15_done_stub_reads_landed(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("F7", stub_status="done", note="fixed by hand")])
    data = show(cfab_dir)
    entry = data["items"][0]
    assert (entry["status"], entry["column"], entry["feature"], entry["stub_status"]) == ("landed", "landed", None, "done")
    assert data["counts"]["by_status"]["landed"] == 1


def test_R5_T16_fr15_missing_feature_is_an_issue(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {"f": "ready"}, [item("F4b", feature="f")])
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "f")
    code, env = invoke(cfab_dir, ["show", "roadmap", "E", "main"])
    assert code == 0
    assert env["data"]["issues"] == [{"item": "F4b", "reason": "missing_feature"}]
    assert tuple(env["data"]["issues"][0]) == ("item", "reason")
    assert env["data"]["items"][0]["status"] == "idea"


def test_R5_T17_fr15_unreadable_log(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    append_log(cfab_dir, tmp_path, {"summary": "one"})
    append_log(cfab_dir, tmp_path, {"summary": "two"})
    (roadmap_dir(cfab_dir) / "log.json").write_text("{")
    code, env = invoke(cfab_dir, ["show", "roadmap", "E", "main"])
    assert code == 0
    assert {"item": None, "reason": "log_unreadable"} in env["data"]["issues"]
    assert env["data"]["log_count"] == 0 and env["data"]["latest_log"] is None


def test_R5_T18_fr15_missing_log(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    (roadmap_dir(cfab_dir) / "log.json").unlink()
    data = show(cfab_dir)
    assert (data["log_count"], data["latest_log"], data["issues"]) == (0, None, [])


def test_R5_T19_fr15_broken_roadmap_is_integrity_error(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    (roadmap_dir(cfab_dir) / "roadmap.json").write_text("{")
    from click.testing import CliRunner

    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, ["show", "roadmap", "E", "main"], obj={"human": False, "cfab_dir": cfab_dir})
    env = json.loads(result.output)
    assert result.exit_code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    details = env["error"]["details"]
    assert details["epic"] == "E" and details["roadmap"] == "main"
    assert [(p["reason"], p["path"]) for p in details["problems"]] == [("unreadable", "")]
    assert "Traceback" not in result.output


def test_R5_T20_fr15_newer_roadmap_says_update(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    edit_roadmap(cfab_dir, lambda d: d.update(schema_version=2))
    code, env = invoke(cfab_dir, ["show", "roadmap", "E", "main"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert "newer_schema" in [p["reason"] for p in env["error"]["details"]["problems"]]
    assert "update cfab" in env["error"]["message"]


def test_R5_T21_fr15_invalid_roadmap_names_the_problem(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    edit_roadmap(cfab_dir, lambda d: d["items"][0].update(lane="nope"))
    code, env = invoke(cfab_dir, ["show", "roadmap", "E", "main"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert ("unknown_lane", "items[0].lane") in [(p["reason"], p["path"]) for p in env["error"]["details"]["problems"]]


def _log_entry(at):
    return {"seq": 1, "at": at, "by": "x", "summary": "s", "changes": [], "items": [], "docs": [], "absorbed": [],
            "status_snapshot": {}}


def test_R5_T22_fr15_last_activity_from_log(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    edit_roadmap(cfab_dir, lambda d: d.update(updated_at="2026-12-01T10:00:00Z"))
    (roadmap_dir(cfab_dir) / "log.json").write_text(
        json.dumps({"schema_version": 1, "entries": [_log_entry("2026-12-02T09:00:00Z")]}))
    assert show(cfab_dir)["last_activity_at"] == "2026-12-02T09:00:00Z"


def test_R5_T23_fr15_last_activity_from_document_mtime(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    set_mtime(roadmap_dir(cfab_dir) / "docs" / "backlog.md", "2030-01-01T00:00:00Z")
    assert show(cfab_dir)["last_activity_at"] == "2030-01-01T00:00:00Z"


def test_R5_T24_fr15_last_activity_is_updated_at(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    data = show(cfab_dir)
    assert data["last_activity_at"] == data["updated_at"]


def test_R5_T25_fr15_documents_sorted_with_title_bytes_mtime(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    write_doc(cfab_dir, tmp_path, "decisions", b"# Decisions\nx\n")
    write_doc(cfab_dir, tmp_path, "backlog", b"no heading\n")
    docs = roadmap_dir(cfab_dir) / "docs"
    (docs / "Notes.md").write_text("# N\n")
    (docs / "x.txt").write_text("x\n")
    data = show(cfab_dir)
    assert [(d["name"], d["title"], d["bytes"]) for d in data["documents"]] == [
        ("backlog", "backlog", 11), ("decisions", "Decisions", 14)]
    for entry in data["documents"]:
        assert tuple(entry) == ("name", "title", "bytes", "updated_at")
        assert type(entry["bytes"]) is int
        assert entry["updated_at"].endswith("Z") and len(entry["updated_at"]) == 20
    assert data["counts"]["documents"] == 2


def test_R5_T26_fr15_latest_log_of_any_by(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    append_log(cfab_dir, tmp_path, {"summary": "one"})
    append_log(cfab_dir, tmp_path, {"summary": "Feature f deleted; unlinked F4b", "by": "delete-feature"})
    data = show(cfab_dir)
    at = json.loads((roadmap_dir(cfab_dir) / "log.json").read_text())["entries"][1]["at"]
    assert data["latest_log"] == {"seq": 2, "at": at, "summary": "Feature f deleted; unlinked F4b", "by": "delete-feature"}
    assert tuple(data["latest_log"]) == ("seq", "at", "summary", "by")
    assert data["log_count"] == 2


def test_R5_T27_fr15_unknown_epic(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    for epic in ("nope", "../x"):
        code, env = invoke(cfab_dir, ["show", "roadmap", epic, "main"])
        assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
        assert env["error"]["details"]["available_epics"] == ["E"]


def test_R5_T28_fr15_unknown_roadmap(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    for slug in ("nope", "Main", "old"):
        code, env = invoke(cfab_dir, ["show", "roadmap", "E", slug])
        assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
        assert env["error"]["details"]["available_roadmaps"] == ["main"]


def test_R5_T47_fr15_views_write_nothing(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {"f": "ready"}, [item("A", feature="f")])
    assert create(cfab_dir, tmp_path, slug="bad", name="Bad")[0] == 0
    (roadmap_dir(cfab_dir, "bad") / "roadmap.json").write_text("{")
    write_factory_run_state(cfab_dir, "r1", status="running", epic_slug="E", feature_slug="f")
    before = tree_without_locks(cfab_dir)
    invoke(cfab_dir, ["show", "roadmap", "E", "main"])
    invoke(cfab_dir, ["show", "roadmap", "E", "bad"])
    invoke(cfab_dir, ["list", "roadmaps"])
    assert tree_without_locks(cfab_dir) == before


def test_R5_T48_fr15_cmd_modules_name_no_engine():
    import cfab_cli.views.list_views.cmd as lv
    import cfab_cli.views.show_views.cmd as sv

    for module in (lv, sv):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for banned in ("cfab_cli.engine", "from ...engine", "from ..engine"):
            assert banned not in source, (module.__file__, banned)
    views_root = Path(sv.__file__).parent.parent
    for path in views_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for banned in ("index_engine.progress", "import progress", "index_init"):
            assert banned not in text, (path, banned)


def _swap_back_later(path: Path, aside: Path) -> threading.Thread:
    os.replace(path, aside)

    def restore():
        time.sleep(0.02)
        os.replace(aside, path)

    thread = threading.Thread(target=restore)
    thread.start()
    return thread


@pytest.mark.parametrize("args", [
    ["show", "roadmap", "E", "main"],
    ["context", "roadmap", "E", "main", "--for", "planner"],
    ["list", "roadmaps", "--epic", "E"],
])
def test_R5_T49_fr15_a_roadmap_moved_aside_by_a_writer_is_waited_for(cfab_dir, tmp_path, args):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A")]})
    write_doc(cfab_dir, tmp_path, "notes", b"# N\n")
    folder = roadmap_dir(cfab_dir)
    threads = [_swap_back_later(folder / "roadmap.json", folder / "roadmap.json.1.2.bak"),
               _swap_back_later(folder / "docs" / "notes.md", folder / "docs" / "notes.md.1.3.bak")]
    code, env = invoke(cfab_dir, args)
    for thread in threads:
        thread.join()
    assert code == 0, env
    data = env["data"]
    if args[0] == "list":
        assert [e["slug"] for e in data] == ["main"] and data[0]["documents"] == 1
    else:
        roadmap = data["roadmap"] if args[0] == "context" else data
        assert [d["name"] for d in roadmap["documents"]] == ["notes"]


def test_R5_T50_fr15_a_read_that_keeps_failing_is_io_error(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)

    def denied(self, epic, slug):
        raise PermissionError(13, "Permission denied", str(roadmap_dir(cfab_dir) / "roadmap.json"))

    monkeypatch.setattr("cfab_cli.views.roadmap_reader.RoadmapReader.load", denied)
    for args in (["show", "roadmap", "E", "main"], ["context", "roadmap", "E", "main", "--for", "planner"],
                 ["list", "roadmaps"]):
        code, env = invoke(cfab_dir, args)
        assert code == 2 and env["error"]["code"] == "IO_ERROR", (args, env)
        assert env["error"]["details"]["path"].endswith("roadmap.json")


def test_R5_T51_fr15_documents_sort_by_name_and_a_blank_first_title_is_kept(cfab_dir, tmp_path):
    _linked(cfab_dir, tmp_path, {}, [item("A")])
    write_doc(cfab_dir, tmp_path, "plan-2", b"#  \n# Later\n")
    write_doc(cfab_dir, tmp_path, "plan", b"# Plan\n")
    assert [(d["name"], d["title"]) for d in show(cfab_dir)["documents"]] == [("plan", "Plan"), ("plan-2", "")]
