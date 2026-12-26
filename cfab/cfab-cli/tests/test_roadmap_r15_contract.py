"""The read contract of ``show roadmap``: key order, nulls and types, as literals."""

from __future__ import annotations

import re

from tests.roadmap_support import (
    add_run, ask, create, envelope, feature_file, item, lane, roadmap_dir, seed, show, token_of, write_doc, append_log,
)

SHOW_ROADMAP = ("epic", "slug", "name", "summary", "status", "created_at", "updated_at", "last_activity_at", "token",
                "horizons", "columns", "lanes", "items", "asks", "counts", "latest_log", "log_count", "documents",
                "issues")
LANE = ("id", "name", "subtitle", "index")
ITEM = ("id", "title", "lane", "horizon", "order", "size", "note", "brief", "depends_on", "soft_depends_on",
        "feature", "stub_status", "status", "column", "cell_index", "blocked_by", "open_asks", "feature_name",
        "feature_status", "feature_size", "latest_run", "factory_run")
ASK = ("id", "title", "detail", "recommendation", "items", "status", "answer", "opened_at", "closed_at")
COUNTS = ("items", "by_status", "by_column", "open_asks", "documents")
BY_STATUS = ("landed", "ready_to_run", "in_planning", "startable", "waiting", "idea", "parked")
BY_COLUMN = ("landed", "now", "next", "after", "later")
LATEST_RUN = ("run_id", "plan_slug", "status", "qc_status", "triage_status", "test_status", "completed_at",
              "sign_off")
SIGN_OFF = ("outcome", "signed_at")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _basic(cfab_dir, tmp_path, data=None):
    seed(cfab_dir)
    assert create(cfab_dir, tmp_path, data if data is not None else {"lanes": [lane()], "items": [item("A")]})[0] == 0


def test_R5_T1_fr15_envelope_and_data_keys(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path)
    env = envelope(cfab_dir, ["show", "roadmap", "E", "main"])
    assert list(env) == ["ok", "verb", "data"] and env["verb"] == "show roadmap"
    assert tuple(env["data"]) == SHOW_ROADMAP


def test_R5_T2_fr15_constant_horizons_and_columns(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path)
    data = show(cfab_dir)
    assert data["horizons"] == ["now", "next", "after", "later"]
    assert data["columns"] == ["landed", "now", "next", "after", "later"]


def test_R5_T3_fr15_lanes_with_index(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path, {"lanes": [lane(subtitle="invoices"), lane("sms", "SMS")], "items": []})
    billing, sms = show(cfab_dir)["lanes"]
    assert tuple(billing) == LANE and tuple(sms) == LANE
    assert (billing["index"], billing["subtitle"]) == (0, "invoices")
    assert sms["index"] == 1 and "subtitle" in sms and sms["subtitle"] is None
    assert type(billing["index"]) is int and type(sms["index"]) is int


def test_R5_T4_fr15_item_keys(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("L", feature="f"), item("S")]})
    for entry in show(cfab_dir)["items"]:
        assert tuple(entry) == ITEM
        assert type(entry["order"]) is int and type(entry["cell_index"]) is int


def test_R5_T5_fr15_bare_stub_nulls(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F5", stub_status="idea")]})
    entry = show(cfab_dir)["items"][0]
    for key in ("size", "note", "brief", "feature", "feature_name", "feature_status", "feature_size", "latest_run",
                "factory_run"):
        assert key in entry and entry[key] is None, key
    assert entry["stub_status"] == "idea"
    assert entry["depends_on"] == entry["soft_depends_on"] == entry["blocked_by"] == entry["open_asks"] == []


def test_R5_T6_fr15_linked_item_nulls(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f")]})
    entry = show(cfab_dir)["items"][0]
    for key in ("stub_status", "feature_size", "latest_run", "factory_run"):
        assert key in entry and entry[key] is None, key
    assert entry["feature"] == "f" and entry["feature_name"] == "F"


def test_R5_T7_fr15_latest_run_and_sign_off_keys(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "complete", "g": "complete"})
    add_run(feature_file(cfab_dir, "f"), run_id="r1", plan_slug="1-x-plan", status="completed",
            completed_at="2026-12-01T10:00:00Z", sign_off={"outcome": "approved", "signed_at": "2026-12-01T11:00:00Z"})
    add_run(feature_file(cfab_dir, "g"), run_id="r2", plan_slug="1-x-plan", status="completed",
            completed_at="2026-12-01T10:00:00Z")
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A", feature="f"), item("B", feature="g")]})
    first, second = show(cfab_dir)["items"]
    assert tuple(first["latest_run"]) == LATEST_RUN
    assert tuple(first["latest_run"]["sign_off"]) == SIGN_OFF
    assert "sign_off" in second["latest_run"] and second["latest_run"]["sign_off"] is None


def test_R5_T8_fr15_ask_keys_and_nulls(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A")], "asks": [{"id": "Q-1", "title": "T", "status": "open"}]})
    entry = show(cfab_dir)["asks"][0]
    assert tuple(entry) == ASK
    for key in ("detail", "recommendation", "answer", "closed_at"):
        assert key in entry and entry[key] is None
    assert entry["items"] == [] and STAMP_RE.match(entry["opened_at"])


def test_R5_T9_fr15_counts_zero_filled(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("D", stub_status="done", note="landed")]})
    counts = show(cfab_dir)["counts"]
    assert tuple(counts) == COUNTS
    assert tuple(counts["by_status"]) == BY_STATUS and tuple(counts["by_column"]) == BY_COLUMN
    assert counts["by_status"] == {"landed": 1, "ready_to_run": 0, "in_planning": 0, "startable": 0, "waiting": 0,
                                   "idea": 0, "parked": 0}
    assert counts["by_column"] == {"landed": 1, "now": 0, "next": 0, "after": 0, "later": 0}
    values = [counts["items"], counts["open_asks"], counts["documents"], *counts["by_status"].values(),
              *counts["by_column"].values()]
    assert all(type(v) is int for v in values)


def test_R5_T10_fr15_empty_roadmap_nulls(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    data = show(cfab_dir)
    assert data["summary"] is None and data["latest_log"] is None
    assert data["log_count"] == 0 and type(data["log_count"]) is int
    assert data["documents"] == [] and data["issues"] == []


def test_R5_T11_fr15_token_and_timestamp_formats(cfab_dir, tmp_path):
    _basic(cfab_dir, tmp_path)
    data = show(cfab_dir)
    assert re.match(r"^sha256:[0-9a-f]{64}$", data["token"])
    assert data["token"] == token_of(roadmap_dir(cfab_dir) / "roadmap.json")
    assert STAMP_RE.match(data["created_at"]) and STAMP_RE.match(data["updated_at"])


def _keys(data):
    return {
        "data": tuple(data),
        "lanes": {tuple(x) for x in data["lanes"]},
        "items": {tuple(x) for x in data["items"]},
        "asks": {tuple(x) for x in data["asks"]},
        "counts": tuple(data["counts"]),
        "by_status": tuple(data["counts"]["by_status"]),
        "by_column": tuple(data["counts"]["by_column"]),
    }


def test_R5_T12_fr15_shape_does_not_depend_on_content(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "complete"})
    add_run(feature_file(cfab_dir, "f"), run_id="r1", plan_slug="1-x-plan", status="completed",
            completed_at="2026-12-01T10:00:00Z", sign_off={"outcome": "approved", "signed_at": "2026-12-01T11:00:00Z"})
    bare = {"lanes": [lane()], "items": [item("A")], "asks": [{"id": "Q-1", "title": "T", "status": "open"}]}
    full = {
        "summary": "Everything",
        "lanes": [lane(subtitle="sub")],
        "items": [item("A", size="M", note="n", brief="b", feature="f"), item("B", size="S", note="n", brief="b")],
        "asks": [ask("Q-1", detail="d", recommendation="r", answer="a", items=["A"], status="answered")],
    }
    assert create(cfab_dir, tmp_path, bare, slug="bare", name="Bare")[0] == 0
    assert create(cfab_dir, tmp_path, full, slug="full", name="Full")[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n", roadmap="full")
    append_log(cfab_dir, tmp_path, {"summary": "s"}, roadmap="full")
    bare_keys, full_keys = _keys(show(cfab_dir, "bare")), _keys(show(cfab_dir, "full"))
    assert bare_keys == full_keys
    assert bare_keys["items"] == {ITEM} and bare_keys["lanes"] == {LANE} and bare_keys["asks"] == {ASK}
