"""The stored roadmap form: key order and encoding."""

from __future__ import annotations

import json

from cfab_cli.views import roadmap_model as rm
from tests.roadmap_support import STAMP, item, lane, stored_doc


def test_R1_T7_fr2_canonical_top_level_order_with_null_summary():
    raw = {"schema_version": 1, "slug": "main", "name": "Main", "status": "active", "created_at": STAMP,
           "updated_at": STAMP, "asks": [], "items": [item("A")], "lanes": [lane()]}
    out = rm.canonical(raw)
    assert list(out) == ["schema_version", "slug", "name", "summary", "status", "created_at", "updated_at",
                         "lanes", "items", "asks"]
    assert "summary" in out and out["summary"] is None


def test_R1_T8_fr2_canonical_lane_keeps_null_subtitle():
    out = rm.canonical_lane({"id": "billing", "name": "Billing"})
    assert list(out) == ["id", "name", "subtitle"]
    assert out["subtitle"] is None


def test_R1_T9_fr2_canonical_stub_item_omits_absent_optionals():
    out = rm.canonical_item({"id": "F5", "title": "Retries", "lane": "billing", "horizon": "next", "order": 0,
                             "stub_status": "waiting"})
    assert list(out) == ["id", "title", "lane", "horizon", "order", "depends_on", "soft_depends_on", "stub_status"]
    assert out["depends_on"] == [] and out["soft_depends_on"] == []
    for key in ("size", "note", "brief"):
        assert key not in out


def test_R1_T10_fr2_canonical_linked_item_full_order():
    raw = {"feature": "invoice-delivery", "soft_depends_on": [], "depends_on": ["F4a"], "brief": "text",
           "note": "plan ready", "size": "L", "order": 0, "horizon": "now", "lane": "billing",
           "title": "Invoice delivery", "id": "F4b"}
    out = rm.canonical_item(raw)
    assert list(out) == ["id", "title", "lane", "horizon", "order", "size", "note", "brief", "depends_on",
                         "soft_depends_on", "feature"]


def test_R1_T11_fr2_canonical_ask_has_nine_keys():
    out = rm.canonical_ask({"id": "Q-1", "title": "Limit?", "status": "open"})
    assert list(out) == ["id", "title", "detail", "recommendation", "items", "status", "answer", "opened_at",
                         "closed_at"]
    assert out["detail"] is None and out["recommendation"] is None and out["answer"] is None
    assert out["items"] == []


def test_R1_T12_fr2_encode_is_indented_json_with_newline():
    stored = stored_doc(name="Café")
    data = rm.encode(stored)
    assert data == (json.dumps(stored, indent=2, default=str) + "\n").encode("utf-8")
    assert data.endswith(b"\n")
