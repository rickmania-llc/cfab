"""The roadmap validator as a pure function."""

from __future__ import annotations

import copy

import pytest

from cfab_cli.views import roadmap_model as rm
from tests.roadmap_support import ask, doc, item, lane, reasons, stored_doc


def check(document, **kwargs):
    kwargs.setdefault("stored", False)
    return rm.validate_roadmap(document, **kwargs)


def test_R1_T13_fr3_valid_stored_document_has_no_problems():
    stored = stored_doc(
        items=[item("A"), item("B", feature="f"), item("C", lane_id="sms", depends_on=["A"])],
        asks=[ask("Q-1", items=["A"])],
    )
    assert rm.validate_roadmap(stored, slug="main", stored=True, features={"f"}) == []


def test_R1_T14_fr3_unknown_key_at_every_level():
    document = doc(colour="red", items=[item("A"), item("B", horizn="now")], asks=[ask("Q-1", foo=1)])
    document["lanes"][0]["colour"] = "blue"
    found = [p["path"] for p in check(document) if p["reason"] == "unknown_field"]
    assert sorted(found) == sorted(["colour", "lanes[0].colour", "items[1].horizn", "asks[0].foo"])


def test_R1_T15_fr3_missing_key_and_empty_text_are_missing_field():
    document = doc(items=[item("A", title="")])
    del document["name"]
    found = reasons(check(document))
    assert ("missing_field", "name") in found
    assert ("missing_field", "items[0].title") in found


def test_R1_T16_fr3_wrong_type_and_order_true_are_bad_type():
    found = reasons(check(doc(items=[item("A", order="3"), item("B", order=True)])))
    assert ("bad_type", "items[0].order") in found
    assert ("bad_type", "items[1].order") in found
    assert not [r for r in found if r[0] == "out_of_range"]


def _at_limits(extra: int = 0, field: str | None = None):
    sizes = {"name": 80, "summary": 200, "lane.name": 60, "lane.subtitle": 120, "item.title": 100,
             "item.note": 120, "item.brief": 4000, "ask.title": 200, "ask.detail": 2000,
             "ask.recommendation": 1000, "ask.answer": 2000}

    def text(key):
        return "x" * (sizes[key] + (extra if key == field or field is None else 0))

    return doc(
        name=text("name"), summary=text("summary"),
        lanes=[lane(name=text("lane.name"), subtitle=text("lane.subtitle"))],
        items=[item("A", title=text("item.title"), note=text("item.note"), brief=text("item.brief"))],
        asks=[ask("Q-1", title=text("ask.title"), detail=text("ask.detail"),
                  recommendation=text("ask.recommendation"), answer=text("ask.answer"), status="answered")],
    )


def test_R1_T17_fr3_every_text_field_accepts_its_limit():
    assert check(_at_limits()) == []


@pytest.mark.parametrize("field,path", [
    ("name", "name"), ("summary", "summary"), ("lane.name", "lanes[0].name"),
    ("lane.subtitle", "lanes[0].subtitle"), ("item.title", "items[0].title"), ("item.note", "items[0].note"),
    ("item.brief", "items[0].brief"), ("ask.title", "asks[0].title"), ("ask.detail", "asks[0].detail"),
    ("ask.recommendation", "asks[0].recommendation"), ("ask.answer", "asks[0].answer"),
])
def test_R1_T18_fr3_one_past_the_limit_is_too_long(field, path):
    assert reasons(check(_at_limits(1, field))) == [("too_long", path)]


def test_R1_T19_fr3_line_break_in_note_is_multiline():
    found = reasons(check(doc(items=[item("A", note="line one\nline two")])))
    assert found == [("multiline", "items[0].note")]


@pytest.mark.parametrize("order,expected", [
    (0, []), (9999, []), (-1, [("out_of_range", "items[0].order")]), (10000, [("out_of_range", "items[0].order")]),
])
def test_R1_T20_fr3_order_range(order, expected):
    assert reasons(check(doc(items=[item("A", order=order)]))) == expected


def test_R1_T21_fr3_bad_ids():
    document = doc(lanes=[lane("Billing")], items=[item("a..b", lane_id="Billing")], asks=[ask("-q")])
    found = reasons(check(document))
    for path in ("items[0].id", "asks[0].id", "lanes[0].id"):
        assert ("bad_id", path) in found


def test_R1_T22_fr3_item_ids_equal_ignoring_case_are_duplicate():
    found = [r for r in reasons(check(doc(items=[item("F4b"), item("f4b")]))) if r[0] == "duplicate_id"]
    assert found == [("duplicate_id", "items[1].id")]


def test_R1_T23_fr3_item_and_ask_id_equal_ignoring_case_are_duplicate():
    found = [r for r in reasons(check(doc(items=[item("F4b")], asks=[ask("f4b")]))) if r[0] == "duplicate_id"]
    assert found == [("duplicate_id", "asks[0].id")]


def test_R1_T24_fr3_two_lanes_with_one_id_are_duplicate_lane():
    found = reasons(check(doc(lanes=[lane(), lane(name="Other")])))
    assert found == [("duplicate_lane", "lanes[1].id")]


def test_R1_T25_fr3_item_naming_no_lane_is_unknown_lane():
    found = reasons(check(doc(lanes=[lane()], items=[item("A", lane_id="sms")])))
    assert found == [("unknown_lane", "items[0].lane")]


def test_R1_T26_fr3_out_of_set_values():
    document = doc(items=[item("A", horizon="soon"), item("B", size="XXL"), item("C", stub_status="blocked")])
    found = reasons(check(document))
    assert ("bad_horizon", "items[0].horizon") in found
    assert ("bad_size", "items[1].size") in found
    assert ("bad_stub_status", "items[2].stub_status") in found


def test_R1_T27_fr3_bad_roadmap_and_ask_status():
    found = reasons(check(doc(status="draft", asks=[ask("Q-1", status="closed")])))
    assert ("bad_status", "status") in found
    assert ("bad_status", "asks[0].status") in found


def test_R1_T28_fr3_neither_feature_nor_stub_status():
    entry = item("A")
    del entry["stub_status"]
    found = [p for p in check(doc(items=[entry])) if p["reason"] == "stub_status_required"]
    assert len(found) == 1 and found[0]["path"].startswith("items[0]")


def test_R1_T29_fr3_both_feature_and_stub_status():
    found = [p for p in check(doc(items=[item("A", feature="f", stub_status="idea")]), features={"f"})
             if p["reason"] == "stub_status_on_linked_item"]
    assert len(found) == 1 and found[0]["path"].startswith("items[0]")


def test_R1_T30_fr3_done_stub_needs_a_note():
    first = check(doc(items=[item("A", stub_status="done")]))
    assert [p["reason"] for p in first] == ["done_note_required"]
    assert first[0]["path"].startswith("items[0]")
    assert check(doc(items=[item("A", stub_status="done", note="landed in abc123")])) == []


def test_R1_T31_fr3_dependency_naming_no_item():
    found = reasons(check(doc(items=[item("A"), item("B", depends_on=["ZZ"], soft_depends_on=["YY"])])))
    assert ("unknown_item", "items[1].depends_on[0]") in found
    assert ("unknown_item", "items[1].soft_depends_on[0]") in found


def test_R1_T32_fr3_ask_link_to_an_ask_is_unknown_item():
    found = reasons(check(doc(items=[item("A")], asks=[ask("Q-1"), ask("Q-2", items=["A", "Q-1"])])))
    assert found == [("unknown_item", "asks[1].items[1]")]


def test_R1_T33_fr3_self_dependency():
    found = reasons(check(doc(items=[item("A", depends_on=["A"]), item("B", soft_depends_on=["b"])])))
    assert ("self_dependency", "items[0].depends_on[0]") in found
    assert ("self_dependency", "items[1].soft_depends_on[0]") in found


def test_R1_T34_fr3_hard_and_soft():
    found = [p for p in check(doc(items=[item("A"), item("B", depends_on=["A"], soft_depends_on=["a"])]))
             if p["reason"] == "hard_and_soft"]
    assert len(found) == 1 and found[0]["path"].startswith("items[1]")


def test_R1_T35_fr3_duplicate_reference_ignoring_case():
    found = [r for r in reasons(check(doc(items=[item("A"), item("B", depends_on=["A", "a"])])))
             if r[0] == "duplicate_reference"]
    assert found == [("duplicate_reference", "items[1].depends_on[1]")]


def test_R1_T36_fr3_two_item_hard_cycle():
    found = [p for p in check(doc(items=[item("A", depends_on=["B"]), item("B", depends_on=["A"])]))
             if p["reason"] == "dependency_cycle"]
    assert len(found) == 1
    assert found[0]["path"] == "items[0].depends_on"
    assert found[0]["cycle"] == ["A", "B"]
    assert list(found[0]) == ["path", "reason", "message", "cycle"]


def test_R1_T37_fr3_three_item_cycle_in_dependency_order():
    document = doc(items=[item("A", depends_on=["C"]), item("B", depends_on=["A"]), item("C", depends_on=["B"])])
    found = [p for p in check(document) if p["reason"] == "dependency_cycle"]
    assert [(p["path"], p["cycle"]) for p in found] == [("items[0].depends_on", ["A", "C", "B"])]


def test_R1_T38_fr3_two_separate_cycles():
    document = doc(items=[item("A", depends_on=["B"]), item("B", depends_on=["A"]),
                          item("C", depends_on=["D"]), item("D", depends_on=["C"])])
    found = [p["cycle"] for p in check(document) if p["reason"] == "dependency_cycle"]
    assert found == [["A", "B"], ["C", "D"]]


def test_R1_T39_fr3_soft_cycle_is_accepted():
    assert check(doc(items=[item("A", soft_depends_on=["B"]), item("B", soft_depends_on=["A"])])) == []


def test_R1_T40_fr3_unknown_feature_only_with_a_feature_set():
    document = doc(items=[item("A", feature="gone")])
    assert check(document, features=None) == []
    assert reasons(check(document, features={"f"})) == [("unknown_feature", "items[0].feature")]


def test_R1_T41_fr3_feature_linked_twice():
    found = reasons(check(doc(items=[item("A", feature="f"), item("B", feature="f")]), features={"f"}))
    assert found == [("feature_linked_twice", "items[1].feature")]


def test_R1_T42_fr3_stored_slug_mismatch():
    found = reasons(rm.validate_roadmap(stored_doc(slug="other"), slug="main", stored=True))
    assert found == [("slug_mismatch", "slug")]


def test_R1_T43_fr3_newer_schema():
    found = reasons(rm.validate_roadmap(stored_doc(schema_version=2), slug="main", stored=True))
    assert ("newer_schema", "schema_version") in found


@pytest.mark.parametrize("data", [b"{not json", b"[1, 2]", b"\xff\xfe"])
def test_R1_T44_fr3_unreadable_bytes(data):
    _doc, problems = rm.validate_bytes(data, slug="main")
    assert [(p["reason"], p["path"]) for p in problems] == [("unreadable", "")]


def test_R1_T45_fr3_stored_requires_engine_fields():
    document = stored_doc()
    for key in ("schema_version", "created_at", "updated_at"):
        del document[key]
    stored = reasons(rm.validate_roadmap(document, slug="main", stored=True))
    for key in ("schema_version", "created_at", "updated_at"):
        assert ("missing_field", key) in stored
    loose = [p["path"] for p in rm.validate_roadmap(document, slug="main", stored=False)]
    for key in ("schema_version", "created_at", "updated_at"):
        assert key not in loose


def test_R1_T46_fr3_three_problems_in_check_order():
    document = doc(items=[item("A", lane_id="nope"), item("B", depends_on=["ZZ"]),
                          item("C", depends_on=["D"]), item("D", depends_on=["C"])])
    first = check(document)
    assert [p["reason"] for p in first] == ["unknown_lane", "unknown_item", "dependency_cycle"]
    assert check(document) == first


def test_R1_T47_fr3_reference_check_skipped_for_non_list():
    found = check(doc(items=[item("A", depends_on="A")]))
    assert reasons(found) == [("bad_type", "items[0].depends_on")]
    assert not [p for p in found if p["reason"] in ("unknown_item", "self_dependency", "dependency_cycle")]


def test_R1_T48_fr3_validation_does_not_change_the_document():
    document = doc(name="", items=[item("F4a"), item("B", depends_on=["f4a"], lane_id="zz", horizon="soon")])
    before = copy.deepcopy(document)
    assert len(check(document)) >= 3
    assert document == before


def test_R1_T55_fr3_wrong_types_everywhere_are_bad_type():
    document = doc(name=5, summary=3, status=1, lanes=[7, {"id": 3, "name": "N", "subtitle": 4}],
                   items=[9, {"id": 1, "title": "T", "lane": 2, "horizon": 3, "order": 0, "size": 4,
                              "depends_on": [1], "soft_depends_on": [], "feature": 5, "stub_status": 6}],
                   asks=[8, {"id": 2, "title": "T", "status": 3, "items": "x", "detail": 1}])
    found = reasons(rm.validate_roadmap(document, stored=False))
    for path in ("name", "summary", "status", "lanes[0]", "lanes[1].id", "lanes[1].subtitle", "items[0]",
                 "items[1].id", "items[1].lane", "items[1].horizon", "items[1].size", "items[1].depends_on[0]",
                 "items[1].feature", "items[1].stub_status", "asks[0]", "asks[1].id", "asks[1].status",
                 "asks[1].items", "asks[1].detail"):
        assert ("bad_type", path) in found, path


def test_R1_T56_fr3_missing_pieces_are_missing_field():
    document = {"lanes": [{"name": "N"}], "items": [{"title": "T"}], "asks": [{"title": "T"}]}
    found = reasons(rm.validate_roadmap(document, stored=True))
    for path in ("schema_version", "slug", "name", "status", "created_at", "lanes[0].id", "items[0].id",
                 "items[0].lane", "items[0].horizon", "items[0].order", "items[0].depends_on", "asks[0].id",
                 "asks[0].status", "asks[0].items", "asks[0].opened_at"):
        assert ("missing_field", path) in found, path


def test_R1_T57_fr3_stored_engine_fields_of_the_wrong_type():
    found = reasons(rm.validate_roadmap(stored_doc(schema_version="1", slug=3, created_at=5), slug="main"))
    assert ("bad_type", "schema_version") in found and ("bad_type", "slug") in found
    assert ("bad_type", "created_at") in found
    assert rm.validate_roadmap([1]) == [rm.problem("", "unreadable", "not a JSON object but list")]


def test_R1_T58_fr3_lists_of_the_wrong_type_and_unsafe_feature():
    found = reasons(rm.validate_roadmap(doc(lanes="x", items={"a": 1}, asks=None), stored=False))
    assert ("bad_type", "lanes") in found and ("bad_type", "items") in found and ("missing_field", "asks") in found
    found = reasons(rm.validate_roadmap(doc(items=[item("A", feature="../x")]), stored=False))
    assert ("bad_id", "items[0].feature") in found


def test_R1_T59_fr3_ask_duplicate_reference_and_non_string_refs():
    found = reasons(rm.validate_roadmap(doc(items=[item("A")], asks=[{"id": "Q", "title": "T", "status": "open",
                                                                       "items": ["A", "a", 3]}]), stored=False))
    assert ("duplicate_reference", "asks[0].items[1]") in found and ("bad_type", "asks[0].items[2]") in found
