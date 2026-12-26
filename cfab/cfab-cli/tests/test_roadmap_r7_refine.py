"""refine-roadmap."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.roadmap_support import (
    append_log, ask, create, edit_roadmap, epic_dir, feature_file, item, lane, registries, refine, roadmap_dir, seed,
    show, token_of, write_doc,
)

EMPTY_DIFF = {"items_added": [], "items_removed": [], "items_changed": [], "asks_opened": [], "asks_closed": []}


def roadmap_path(cfab_dir, slug="main"):
    return roadmap_dir(cfab_dir, slug) / "roadmap.json"


def stored(cfab_dir, slug="main"):
    return json.loads(roadmap_path(cfab_dir, slug).read_text(encoding="utf-8"))


def by_id(entries, key="id"):
    return {e[key]: e for e in entries}


@pytest.fixture
def store(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    data = {
        "lanes": [lane(subtitle="invoices"), lane("sms", "SMS")],
        "items": [item("F1", feature="f", size="L"), item("F2", note="n"), item("F3", lane_id="sms"),
                  item("F4b", depends_on=["F1"]), item("F5", horizon="next", brief="b")],
        "asks": [ask("Q-1", items=["F5"]), ask("Q-2", "answered", answer="yes")],
    }
    assert create(cfab_dir, tmp_path, data)[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    return cfab_dir


def refused(result, reason, path=None):
    code, env = result
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR", env
    found = [(p["reason"], p["path"]) for p in env["error"]["details"]["problems"]]
    assert any(r == reason and (path is None or p == path) for r, p in found), found
    return env


def test_R8_T1_fr7_round_trip_has_an_empty_diff(store):
    before = stored(store)
    raw_before = roadmap_path(store).read_bytes()
    data = show(store)
    code, env = refine(store, data, base_token=data["token"])
    assert code == 0 and env["post_cascade"]["statuses"] == {"main": "active"}
    assert env["post_cascade"]["extra"]["diff"] == EMPTY_DIFF
    after = stored(store)
    assert after["created_at"] == before["created_at"]
    restored = dict(after, updated_at=before["updated_at"])
    assert (json.dumps(restored, indent=2) + "\n").encode("utf-8") == raw_before


def test_R8_T3_fr7_moving_one_item(store):
    data = show(store)
    by_id(data["items"])["F5"]["horizon"] = "now"
    code, env = refine(store, data, base_token=data["token"])
    assert code == 0 and env["post_cascade"]["extra"]["diff"] == {**EMPTY_DIFF, "items_changed": ["F5"]}
    moved = by_id(show(store)["items"])["F5"]
    assert (moved["horizon"], moved["column"]) == ("now", "now")


def test_R8_T4_fr7_added_and_removed_items(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F1"), item("F2"), item("F3")]})
    data = show(cfab_dir)
    data["items"] = [i for i in data["items"] if i["id"] != "F2"] + [item("F9")]
    _code, env = refine(cfab_dir, data)
    diff = env["post_cascade"]["extra"]["diff"]
    assert (diff["items_added"], diff["items_removed"], diff["items_changed"]) == (["F9"], ["F2"], [])


def test_R8_T5_fr7_refine_writes_only_roadmap_json(store):
    folder = roadmap_dir(store)
    pinned = [(folder / "log.json").read_bytes(), (folder / "docs" / "backlog.md").read_bytes(), *registries(store)]
    data = show(store)
    data["name"] = "Renamed"
    code, env = refine(store, data)
    assert code == 0 and env["post_cascade"]["files_touched"] == [str(roadmap_path(store))]
    assert [(folder / "log.json").read_bytes(), (folder / "docs" / "backlog.md").read_bytes(), *registries(store)] == pinned


@pytest.mark.parametrize("where,path", [
    ("item", "items[0].horizn"), ("lane", "lanes[0].colour"), ("ask", "asks[0].foo"), ("top", "bar"),
])
def test_R8_T6_fr7_misspelled_keys(store, where, path):
    before = roadmap_path(store).read_bytes()
    data = show(store)
    {"item": lambda: data["items"][0].update(horizn="now"), "lane": lambda: data["lanes"][0].update(colour="red"),
     "ask": lambda: data["asks"][0].update(foo=1), "top": lambda: data.update(bar=1)}[where]()
    refused(refine(store, data), "unknown_field", path)
    assert roadmap_path(store).read_bytes() == before


def test_R8_T7_fr7_missing_asks(store):
    data = show(store)
    del data["asks"]
    refused(refine(store, data), "missing_field", "asks")


@pytest.mark.parametrize("key", ["name", "status", "lanes", "items"])
def test_R8_T8_fr7_missing_required_keys(store, key):
    data = show(store)
    del data[key]
    refused(refine(store, data), "missing_field", key)


def test_R8_T9_fr7_null_summary_stored_as_null(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, extra=("--summary", "S"))
    data = show(cfab_dir)
    data["summary"] = None
    assert refine(cfab_dir, data)[0] == 0
    assert stored(cfab_dir)["summary"] is None


def test_R8_T10_fr7_slug_mismatch(store):
    data = show(store)
    data["slug"] = "other"
    refused(refine(store, data), "slug_mismatch", "slug")


def test_R8_T11_fr7_archived_status_and_bad_status(store):
    data = show(store)
    draft = dict(data, status="draft")
    data["status"] = "archived"
    code, env = refine(store, data)
    assert code == 0 and env["post_cascade"]["statuses"] == {"main": "archived"}
    refused(refine(store, draft), "bad_status", "status")


def test_R8_T12_fr7_new_open_ask(store):
    data = show(store)
    open_before = data["counts"]["open_asks"]
    data["asks"].append({"id": "Q-9", "title": "Limit?", "status": "open", "items": ["F5"]})
    code, env = refine(store, data)
    assert code == 0 and env["post_cascade"]["extra"]["diff"]["asks_opened"] == ["Q-9"]
    saved = stored(store)
    q9 = by_id(saved["asks"])["Q-9"]
    assert q9["opened_at"] == saved["updated_at"] and q9["closed_at"] is None
    after = show(store)
    assert after["counts"]["open_asks"] == open_before + 1
    assert "Q-9" in by_id(after["items"])["F5"]["open_asks"]


def test_R8_T13_fr7_new_answered_ask_gets_both_stamps(store):
    data = show(store)
    data["asks"].append({"id": "Q-8", "title": "Ok?", "status": "answered", "answer": "yes"})
    _code, env = refine(store, data)
    saved = stored(store)
    q8 = by_id(saved["asks"])["Q-8"]
    assert q8["opened_at"] == q8["closed_at"] == saved["updated_at"]
    assert "Q-8" not in env["post_cascade"]["extra"]["diff"]["asks_opened"]


def test_R8_T14_fr7_answering_an_open_ask(store):
    data = show(store)
    assert data["counts"]["open_asks"] == 1
    opened_at = by_id(data["asks"])["Q-1"]["opened_at"]
    by_id(data["asks"])["Q-1"].update(status="answered", answer="3, then email")
    _code, env = refine(store, data)
    assert env["post_cascade"]["extra"]["diff"]["asks_closed"] == ["Q-1"]
    saved = stored(store)
    q1 = by_id(saved["asks"])["Q-1"]
    assert q1["closed_at"] == saved["updated_at"] and q1["opened_at"] == opened_at
    after = show(store)
    assert after["counts"]["open_asks"] == 0 and by_id(after["items"])["F5"]["open_asks"] == []


def test_R8_T15_fr7_withdrawing_an_open_ask(store):
    data = show(store)
    by_id(data["asks"])["Q-1"]["status"] = "withdrawn"
    _code, env = refine(store, data)
    assert by_id(stored(store)["asks"])["Q-1"]["closed_at"] is not None
    assert env["post_cascade"]["extra"]["diff"]["asks_closed"] == ["Q-1"]


def test_R8_T16_fr7_answered_to_withdrawn_keeps_closed_at(store):
    data = show(store)
    closed_at = by_id(data["asks"])["Q-2"]["closed_at"]
    by_id(data["asks"])["Q-2"]["status"] = "withdrawn"
    _code, env = refine(store, data)
    assert by_id(stored(store)["asks"])["Q-2"]["closed_at"] == closed_at
    assert env["post_cascade"]["extra"]["diff"]["asks_closed"] == []


def test_R8_T17_fr7_reopening_clears_closed_at(store):
    data = show(store)
    opened_at = by_id(data["asks"])["Q-2"]["opened_at"]
    by_id(data["asks"])["Q-2"]["status"] = "open"
    _code, env = refine(store, data)
    q2 = by_id(stored(store)["asks"])["Q-2"]
    assert q2["closed_at"] is None and q2["opened_at"] == opened_at
    assert env["post_cascade"]["extra"]["diff"]["asks_opened"] == ["Q-2"]


def test_R8_T18_fr7_input_timestamps_ignored(store):
    data = show(store)
    created_at = data["created_at"]
    opened_at = by_id(data["asks"])["Q-1"]["opened_at"]
    by_id(data["asks"])["Q-1"].update(opened_at="2000-01-01T00:00:00Z", closed_at="2000-01-02T00:00:00Z")
    data["created_at"] = "2000-01-01T00:00:00Z"
    assert refine(store, data)[0] == 0
    saved = stored(store)
    q1 = by_id(saved["asks"])["Q-1"]
    assert q1["opened_at"] == opened_at and q1["closed_at"] is None
    assert saved["created_at"] == created_at


def test_R8_T19_fr7_case_changed_ask_id_is_new(store):
    edit_roadmap(store, lambda d: d["asks"][0].update(opened_at="2001-01-01T00:00:00Z"))
    data = show(store)
    opened_at = by_id(data["asks"])["Q-1"]["opened_at"]
    by_id(data["asks"])["Q-1"]["id"] = "q-1"
    assert refine(store, data)[0] == 0
    saved = stored(store)
    assert by_id(saved["asks"])["q-1"]["opened_at"] == saved["updated_at"] != opened_at


def test_R8_T20_fr7_linking_a_missing_feature(store):
    before = roadmap_path(store).read_bytes()
    data = show(store)
    index = [i["id"] for i in data["items"]].index("F4b")
    data["items"][index].update(stub_status=None, feature="gone")
    refused(refine(store, data), "unknown_feature", f"items[{index}].feature")
    assert roadmap_path(store).read_bytes() == before


def test_R8_T21_fr7_link_then_unlink(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b")]})
    pinned = feature_file(cfab_dir, "f").read_bytes()
    data = show(cfab_dir)
    data["items"][0].update(stub_status=None, feature="f")
    assert refine(cfab_dir, data)[0] == 0
    assert show(cfab_dir)["items"][0]["feature"] == "f"
    data = show(cfab_dir)
    data["items"][0].update(stub_status="idea", feature=None)
    assert refine(cfab_dir, data)[0] == 0
    entry = show(cfab_dir)["items"][0]
    assert entry["feature"] is None and entry["stub_status"] == "idea"
    assert feature_file(cfab_dir, "f").read_bytes() == pinned


def test_R8_T22_fr7_dangling_link_refused_then_repaired(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f")]})
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "f")
    data = show(cfab_dir)
    assert data["issues"] == [{"item": "F4b", "reason": "missing_feature"}]
    before = roadmap_path(cfab_dir).read_bytes()
    refused(refine(cfab_dir, data), "unknown_feature", "items[0].feature")
    assert roadmap_path(cfab_dir).read_bytes() == before
    data["items"][0].update(feature=None, stub_status="idea")
    assert refine(cfab_dir, data)[0] == 0
    assert show(cfab_dir)["issues"] == []


def test_R8_T23_fr7_reference_takes_stored_spelling(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4a"), item("F5")]})
    data = show(cfab_dir)
    data["items"][1]["depends_on"] = ["f4a"]
    assert refine(cfab_dir, data)[0] == 0
    assert stored(cfab_dir)["items"][1]["depends_on"] == ["F4a"]


def test_R8_T24_fr7_three_problems_at_once(store):
    before = roadmap_path(store).read_bytes()
    data = show(store)
    data["items"][0]["lane"] = "nope"
    data["items"][1]["depends_on"] = ["ZZ"]
    data["items"][2]["depends_on"] = [data["items"][3]["id"]]
    data["items"][3]["depends_on"] = [data["items"][2]["id"]]
    env = refused(refine(store, data), "unknown_lane")
    found = {p["reason"] for p in env["error"]["details"]["problems"]}
    assert {"unknown_lane", "unknown_item", "dependency_cycle"} <= found
    assert roadmap_path(store).read_bytes() == before


def test_R8_T25_fr7_soft_cycle_accepted(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A"), item("B")]})
    data = show(cfab_dir)
    data["items"][0]["soft_depends_on"] = ["B"]
    data["items"][1]["soft_depends_on"] = ["A"]
    assert refine(cfab_dir, data)[0] == 0


def test_R8_T26_fr7_stale_base_token(store):
    data = show(store)
    by_id(data["items"])["F5"]["horizon"] = "now"
    assert refine(store, data, base_token=data["token"])[0] == 0
    t2_bytes = roadmap_path(store).read_bytes()
    code, env = refine(store, data, base_token=data["token"])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "stale_base_token"
    assert env["error"]["details"]["current_token"] == token_of(roadmap_path(store))
    assert roadmap_path(store).read_bytes() == t2_bytes


def test_R8_T27_fr7_last_write_wins_without_token(store):
    data = show(store)
    first = json.loads(json.dumps(data))
    by_id(first["items"])["F5"]["horizon"] = "now"
    assert refine(store, first)[0] == 0
    by_id(data["items"])["F5"]["horizon"] = "later"
    assert refine(store, data)[0] == 0
    assert by_id(stored(store)["items"])["F5"]["horizon"] == "later"


def test_R8_T28_fr7_doc_and_log_keep_the_token_valid(store, tmp_path):
    data = show(store)
    assert write_doc(store, tmp_path, "decisions", b"# D\n")[0] == 0
    assert append_log(store, tmp_path, {"summary": "s"})[0] == 0
    assert refine(store, data, base_token=data["token"])[0] == 0


def _valid_input():
    return {"name": "Main", "summary": None, "status": "active", "lanes": [lane()], "items": [item("A")],
            "asks": [ask("Q-1", items=["A"])]}


def test_R8_T29_fr7_broken_file_is_repaired(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    roadmap_path(cfab_dir).write_text("{")
    from cfab_cli.views import roadmap_model as rm

    code, _env = refine(cfab_dir, _valid_input())
    assert code == 0
    saved = stored(cfab_dir)
    assert rm.validate_roadmap(saved, slug="main", stored=True) == []
    assert saved["created_at"] == saved["updated_at"] == saved["asks"][0]["opened_at"]


def test_R8_T30_fr7_token_compares_broken_bytes(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    roadmap_path(cfab_dir).write_bytes(b"{")
    broken = token_of(roadmap_path(cfab_dir))
    code, env = refine(cfab_dir, _valid_input(), base_token="sha256:" + "0" * 64)
    assert code == 1 and env["error"]["details"]["reason"] == "stale_base_token"
    assert env["error"]["details"]["current_token"] == broken
    assert roadmap_path(cfab_dir).read_bytes() == b"{"
    assert refine(cfab_dir, _valid_input(), base_token=broken)[0] == 0


def test_R8_T31_fr7_newer_schema_refused(store):
    edit_roadmap(store, lambda d: d.update(schema_version=2))
    before = roadmap_path(store).read_bytes()
    code, env = refine(store, _valid_input())
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "newer_schema"
    assert "update cfab on this machine" in env["error"]["message"]
    assert roadmap_path(store).read_bytes() == before


def test_R8_T32_fr7_unknown_epic_and_roadmap(store):
    code, env = refine(store, _valid_input(), epic="nope")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_epics"] == ["E"]
    code, env = refine(store, _valid_input(), slug="nope")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_roadmaps"] == ["main"]


def test_R8_T37_fr7_refused_refine_leaves_no_temp_file(store):
    data = show(store)
    data["items"][0]["lane"] = "nope"
    refused(refine(store, data), "unknown_lane")
    assert [p for p in roadmap_dir(store).rglob("*") if p.suffix in (".tmp", ".bak")] == []


@pytest.mark.parametrize("broken", [None, 5])
def test_R8_T38_fr7_refine_repairs_a_malformed_stored_ask_timestamp(store, broken):
    def damage(d):
        for key, value in (("opened_at", broken), ("closed_at", broken)):
            if value is None:
                d["asks"][1].pop(key, None)
                d["asks"][0].pop(key, None)
            else:
                d["asks"][0][key] = value
                d["asks"][1][key] = value

    edit_roadmap(store, damage)
    code, env = refine(store, _valid_input_with_asks())
    assert code == 0, env
    after = stored(store)
    for entry in after["asks"]:
        assert isinstance(entry["opened_at"], str)
    assert isinstance(by_id(after["asks"])["Q-2"]["closed_at"], str)
    assert show(store)["token"] == env["post_cascade"]["extra"]["token"]


def test_R8_T39_fr7_scalar_stored_asks_is_repaired(store):
    edit_roadmap(store, lambda d: d.update(asks=5))
    code, env = refine(store, _valid_input_with_asks())
    assert code == 0, env
    assert env["post_cascade"]["extra"]["diff"]["asks_opened"] == ["Q-1"]
    assert show(store)["token"] == env["post_cascade"]["extra"]["token"]


def _valid_input_with_asks():
    return dict(_valid_input(), asks=[ask("Q-1", items=[]), ask("Q-2", "answered", answer="yes")])


@pytest.mark.parametrize("damage", [
    lambda d: d["asks"][0].update(id=["Q-1"]),
    lambda d: d["items"][1].update(id={"x": 1}),
    lambda d: d["items"][3].update(depends_on=5),
])
def test_R8_T40_fr7_refine_repairs_wrong_typed_stored_ids_and_dependencies(store, damage):
    edit_roadmap(store, damage)
    code, env = refine(store, _valid_input_with_asks())
    assert code == 0, env
    assert show(store)["token"] == env["post_cascade"]["extra"]["token"]
