"""normalize_input as a pure function."""

from __future__ import annotations

from cfab_cli.views import roadmap_model as rm
from tests.roadmap_support import ask, doc, item, lane, reasons

IGNORED = ("epic", "slug", "schema_version", "created_at", "updated_at", "last_activity_at", "token", "horizons",
           "columns", "counts", "latest_log", "log_count", "documents", "issues")


def test_R1_T49_fr7_ignored_top_level_keys_are_dropped():
    raw = doc(epic="E", slug="main", schema_version=1, created_at="x", updated_at="x", last_activity_at="x",
              token="sha256:0", horizons=[], columns=[], counts={}, latest_log=None, log_count=0, documents=[],
              issues=[])
    out, problems = rm.normalize_input(raw, slug="main")
    assert problems == []
    for key in IGNORED:
        assert key not in out


def test_R1_T50_fr7_input_slug_mismatch():
    _out, problems = rm.normalize_input(doc(slug="other"), slug="main")
    assert reasons(problems) == [("slug_mismatch", "slug")]


def test_R1_T51_fr7_lane_index_derived_item_keys_and_ask_stamps_dropped():
    derived = {"status": "idea", "column": "now", "cell_index": 0, "blocked_by": [], "open_asks": [],
               "feature_name": None, "feature_status": None, "feature_size": None, "latest_run": None,
               "factory_run": None}
    raw = doc(lanes=[lane(index=0)], items=[item("A", **derived)],
              asks=[ask("Q-1", opened_at="2000-01-01T00:00:00Z", closed_at=None)])
    out, problems = rm.normalize_input(raw, slug="main")
    assert problems == []
    assert "index" not in out["lanes"][0]
    for key in derived:
        assert key not in out["items"][0]
    assert "opened_at" not in out["asks"][0] and "closed_at" not in out["asks"][0]


def test_R1_T52_fr7_null_optional_is_absent():
    raw = doc(summary=None, lanes=[lane(subtitle=None)],
              items=[item("A", size=None, note=None, brief=None, feature=None, stub_status="idea")])
    out, problems = rm.normalize_input(raw, slug="main")
    assert problems == []
    for key in ("size", "note", "brief", "feature"):
        assert key not in out["items"][0]
    stored = rm.canonical({"schema_version": 1, "slug": "main", **out})
    assert stored["lanes"][0]["subtitle"] is None
    assert stored["summary"] is None
    for key in ("size", "note", "brief", "feature"):
        assert key not in stored["items"][0]


def test_R1_T53_fr7_other_unknown_key_is_unknown_field():
    _out, problems = rm.normalize_input(doc(items=[item("A", horizn="now")]), slug="main")
    assert ("unknown_field", "items[0].horizn") in reasons(problems)


def test_R1_T54_fr7_references_take_the_stored_spelling():
    raw = doc(items=[item("F4a"), item("F5", depends_on=["f4a"], soft_depends_on=[])],
              asks=[ask("Q-1", items=["f5"])])
    out, _problems = rm.normalize_input(raw, slug="main")
    assert out["items"][1]["depends_on"] == ["F4a"]
    assert out["asks"][0]["items"] == ["F5"]


def test_R1_T60_fr7_normalize_keeps_non_dict_entries_and_derive_skips_them():
    out, problems = rm.normalize_input({"lanes": [1], "items": [2], "asks": [3]}, slug="main")
    assert out == {"lanes": [1], "items": [2], "asks": [3]} and problems == []
    assert rm.factory_run(None) is None and rm.latest_run(None) is None
    assert rm.parsed_time(5) is None
    assert rm.doc_title("n", "#  \n# Real") == ""
