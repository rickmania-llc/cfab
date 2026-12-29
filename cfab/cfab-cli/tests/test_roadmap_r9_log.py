"""append-roadmap-log."""

from __future__ import annotations

import json
import re
import shutil

import pytest

from tests.roadmap_support import (
    append_log, create, edit_roadmap, epic_dir, item, lane, roadmap_dir, seed,
)

RUN_ID = "5a6b7c8d-1e2f-4a3b-8c4d-5e6f7a8b9c0d"


@pytest.fixture
def store(cfab_dir, tmp_path):
    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    return cfab_dir


def log_of(cfab_dir, slug="main"):
    return json.loads((roadmap_dir(cfab_dir, slug) / "log.json").read_text(encoding="utf-8"))


def log_bytes(cfab_dir, slug="main"):
    return (roadmap_dir(cfab_dir, slug) / "log.json").read_bytes()


def refused(result, *expected):
    code, env = result
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR", env
    found = [(p["reason"], p["path"]) for p in env["error"]["details"]["problems"]]
    for pair in expected:
        assert pair in found, found
    return env


def test_R4_T14_fr9_first_append(store, tmp_path):
    code, env = append_log(store, tmp_path, {"summary": "Session one"})
    assert code == 0 and env["post_cascade"]["statuses"] == {"main": "logged"}
    extra = env["post_cascade"]["extra"]
    assert list(extra) == ["seq", "at", "hand_offs_handled"] and extra["seq"] == 1
    entry = log_of(store)["entries"][0]
    assert list(entry) == ["seq", "at", "by", "summary", "changes", "items", "docs", "absorbed", "status_snapshot"]
    assert entry["seq"] == 1 and entry["at"] == extra["at"]
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", entry["at"])
    assert entry["by"] == "cfab-planner"
    assert (entry["changes"], entry["items"], entry["docs"], entry["absorbed"]) == ([], [], [], [])


def test_R4_T15_fr9_second_append(store, tmp_path):
    append_log(store, tmp_path, {"summary": "Session one"})
    first = log_of(store)["entries"][0]
    assert append_log(store, tmp_path, {"summary": "Session two", "by": "me"})[0] == 0
    entries = log_of(store)["entries"]
    assert len(entries) == 2 and entries[0] == first
    assert (entries[1]["seq"], entries[1]["by"]) == (2, "me")


def test_R4_T16_fr9_seq_is_highest_plus_one(store, tmp_path):
    def entry(seq):
        return {"seq": seq, "at": "2026-12-01T10:00:00Z", "by": "x", "summary": "s", "changes": [], "items": [],
                "docs": [], "absorbed": [], "status_snapshot": {}}

    (roadmap_dir(store) / "log.json").write_text(json.dumps({"schema_version": 1, "entries": [entry(1), entry(5), entry(3)]}))
    append_log(store, tmp_path, {"summary": "next"})
    assert log_of(store)["entries"][-1]["seq"] == 6


def _linked_store(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "complete"})
    data = {"lanes": [lane()], "items": [item("F4b", feature="f"), item("F5", stub_status="idea")]}
    assert create(cfab_dir, tmp_path, data)[0] == 0


def test_R4_T17_fr9_status_snapshot(cfab_dir, tmp_path):
    _linked_store(cfab_dir, tmp_path)
    append_log(cfab_dir, tmp_path, {"summary": "s"})
    assert log_of(cfab_dir)["entries"][0]["status_snapshot"] == {
        "F4b": {"status": "ready_to_run", "feature_status": "complete"},
        "F5": {"status": "idea", "feature_status": None},
    }


def test_R4_T18_fr9_missing_linked_feature_reads_idea(cfab_dir, tmp_path):
    _linked_store(cfab_dir, tmp_path)
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "f")
    assert append_log(cfab_dir, tmp_path, {"summary": "s"})[0] == 0
    assert log_of(cfab_dir)["entries"][0]["status_snapshot"]["F4b"] == {"status": "idea", "feature_status": None}


def test_R4_T19_fr9_append_never_touches_roadmap_json(store, tmp_path):
    before = (roadmap_dir(store) / "roadmap.json").read_bytes()
    assert append_log(store, tmp_path, {"summary": "s"})[0] == 0
    assert (roadmap_dir(store) / "roadmap.json").read_bytes() == before


@pytest.mark.parametrize("entry,expected", [
    ({"changes": []}, ("missing_field", "summary")),
    ({"summary": ""}, ("missing_field", "summary")),
    ({"summary": "a\nb"}, ("multiline", "summary")),
])
def test_R4_T20_fr9_bad_summary(store, tmp_path, entry, expected):
    before = log_bytes(store)
    refused(append_log(store, tmp_path, entry), expected)
    assert log_bytes(store) == before


def test_R4_T21_fr9_summary_limit(store, tmp_path):
    assert append_log(store, tmp_path, {"summary": "x" * 200})[0] == 0
    refused(append_log(store, tmp_path, {"summary": "x" * 201}), ("too_long", "summary"))


def test_R4_T22_fr9_changes_limits(store, tmp_path):
    assert append_log(store, tmp_path, {"summary": "s", "changes": ["c"] * 100})[0] == 0
    refused(append_log(store, tmp_path, {"summary": "s", "changes": ["c"] * 101}), ("too_long", "changes"))
    refused(append_log(store, tmp_path, {"summary": "s", "changes": ["ok", "x" * 301]}), ("too_long", "changes[1]"))
    refused(append_log(store, tmp_path, {"summary": "s", "changes": ["a\nb"]}), ("multiline", "changes[0]"))


def test_R4_T23_fr9_items_need_not_resolve(store, tmp_path):
    assert append_log(store, tmp_path, {"summary": "s", "items": ["NOPE", "F4b"]})[0] == 0
    assert log_of(store)["entries"][-1]["items"] == ["NOPE", "F4b"]
    env = refused(append_log(store, tmp_path, {"summary": "s", "items": ["x" * 33]}))
    assert [p["path"] for p in env["error"]["details"]["problems"]] == ["items[0]"]


def test_R4_T24_fr9_bad_absorbed(store, tmp_path):
    refused(append_log(store, tmp_path, {"summary": "s", "absorbed": [{"run_id": "../x", "signed_at": "2026-12-01T10:00:00Z"}]}),
            ("bad_id", "absorbed[0].run_id"))
    env = refused(append_log(store, tmp_path, {"summary": "s", "absorbed": [{"run_id": RUN_ID, "signed_at": ""}]}))
    assert [p["path"] for p in env["error"]["details"]["problems"]] == ["absorbed[0].signed_at"]


def test_R4_T25_fr9_absorbed_stored_as_given(store, tmp_path):
    absorbed = [{"run_id": RUN_ID, "signed_at": "2026-12-01T10:00:00Z"}]
    assert append_log(store, tmp_path, {"summary": "s", "absorbed": absorbed})[0] == 0
    assert log_of(store)["entries"][-1]["absorbed"] == absorbed


def test_R4_T26_fr9_bad_doc_name(store, tmp_path):
    env = refused(append_log(store, tmp_path, {"summary": "s", "docs": ["Backlog"]}))
    assert [p["path"] for p in env["error"]["details"]["problems"]] == ["docs[0]"]


def test_R4_T27_fr9_unknown_key_and_long_by(store, tmp_path):
    refused(append_log(store, tmp_path, {"summary": "s", "foo": 1}), ("unknown_field", "foo"))
    refused(append_log(store, tmp_path, {"summary": "s", "by": "x" * 61}), ("too_long", "by"))


def test_R4_T28_fr9_bad_json(store, tmp_path):
    code, env = append_log(store, tmp_path, "{oops")
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_json"


def test_R4_T29_fr9_invalid_roadmap_is_integrity_error(store, tmp_path):
    edit_roadmap(store, lambda d: d.update(lanes=[{"id": "billing", "name": "B", "subtitle": None}],
                                           items=[{"id": "A", "title": "A", "lane": "nope", "horizon": "now",
                                                   "order": 0, "depends_on": [], "soft_depends_on": [],
                                                   "stub_status": "idea"}]))
    before = log_bytes(store)
    code, env = append_log(store, tmp_path, {"summary": "s"})
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert "unknown_lane" in [p["reason"] for p in env["error"]["details"]["problems"]]
    assert log_bytes(store) == before


def test_R4_T30_fr9_unreadable_and_missing_log(store, tmp_path):
    assert create(store, tmp_path, slug="beta", name="Beta")[0] == 0
    (roadmap_dir(store) / "log.json").write_text("{")
    (roadmap_dir(store, "beta") / "log.json").unlink()
    code, env = append_log(store, tmp_path, {"summary": "s"})
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert env["error"]["details"]["reason"] == "log_unreadable"
    assert (roadmap_dir(store) / "log.json").read_text() == "{"
    assert append_log(store, tmp_path, {"summary": "s"}, roadmap="beta")[0] == 0
    entries = log_of(store, "beta")["entries"]
    assert len(entries) == 1 and entries[0]["seq"] == 1


def test_R4_T31_fr9_newer_roadmap_or_log(store, tmp_path):
    assert create(store, tmp_path, slug="beta", name="Beta")[0] == 0
    (roadmap_dir(store) / "log.json").write_text(json.dumps({"schema_version": 2, "entries": []}))
    edit_roadmap(store, lambda d: d.update(schema_version=2), slug="beta")
    before = [log_bytes(store), log_bytes(store, "beta")]
    for slug in ("main", "beta"):
        code, env = append_log(store, tmp_path, {"summary": "s"}, roadmap=slug)
        assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
        assert env["error"]["details"]["reason"] == "newer_schema"
    assert [log_bytes(store), log_bytes(store, "beta")] == before


def test_R5_T38_fr9_snapshot_equals_show_items(cfab_dir, tmp_path):
    from tests.roadmap_support import show

    seed(cfab_dir, {"f": "complete", "g": "ready"})
    data = {"lanes": [lane()], "items": [item("F4b", feature="f"), item("G", feature="g"), item("S1"),
                                         item("S2", stub_status="waiting")]}
    assert create(cfab_dir, tmp_path, data)[0] == 0
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "g")
    assert append_log(cfab_dir, tmp_path, {"summary": "s"})[0] == 0
    snapshot = log_of(cfab_dir)["entries"][0]["status_snapshot"]
    items = show(cfab_dir)["items"]
    assert snapshot == {i["id"]: {"status": i["status"], "feature_status": i["feature_status"]} for i in items}


def test_R4_T39_fr9_items_and_changes_have_only_upper_limits(store, tmp_path):
    assert append_log(store, tmp_path, {"summary": "s", "items": [""], "changes": ["", "  "]})[0] == 0
    entry = log_of(store)["entries"][-1]
    assert entry["items"] == [""] and entry["changes"] == ["", "  "]
    env = refused(append_log(store, tmp_path, {"summary": "s", "items": [3], "changes": [None]}))
    assert sorted((p["reason"], p["path"]) for p in env["error"]["details"]["problems"]) == [
        ("bad_type", "changes[0]"), ("bad_type", "items[0]")]


def test_R4_T40_fr9_log_input_shapes():
    from cfab_cli.views import roadmap_model as rm
    from tests.roadmap_support import reasons

    found = reasons(rm.validate_log_input({"summary": 3, "changes": "x", "items": [3], "absorbed": [1, {"x": 1}],
                                           "docs": "y"}))
    for pair in (("bad_type", "summary"), ("bad_type", "changes"), ("bad_type", "items[0]"),
                 ("bad_type", "absorbed[0]"), ("unknown_field", "absorbed[1].x"),
                 ("missing_field", "absorbed[1].run_id"), ("missing_field", "absorbed[1].signed_at"),
                 ("bad_type", "docs")):
        assert pair in found, pair
    assert rm.parse_log(b"\xff") is None and rm.parse_log(b"[]") is None
    assert rm.next_seq([{"seq": True}, "x"]) == 1


def test_R4_T41_fr9_absorbed_run_id_with_a_trailing_newline_is_refused(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    before = (roadmap_dir(cfab_dir) / "log.json").read_bytes()
    entry = {"summary": "s", "absorbed": [{"run_id": "abc\n", "signed_at": "2026-12-01T10:00:00Z"}]}
    code, env = append_log(cfab_dir, tmp_path, entry)
    assert code == 1
    assert [(p["reason"], p["path"]) for p in env["error"]["details"]["problems"]] == [("bad_id", "absorbed[0].run_id")]
    assert (roadmap_dir(cfab_dir) / "log.json").read_bytes() == before
