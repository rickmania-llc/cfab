"""The derived item view as pure functions."""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from cfab_cli.views import roadmap_model as rm
from tests.roadmap_support import ask, item, lane, stored_doc


def derive(items, features=None, active_runs=None, asks=None, lanes=None):
    document = stored_doc(items=items, asks=asks or [], lanes=lanes or [lane(), lane("sms", "SMS")])
    return rm.derive_items(document, features or {}, active_runs)


def by_id(items):
    return {entry["id"]: entry for entry in items}


def feature(status="defined", **extra):
    return {"name": "F", "status": status, **extra}


def test_R2_T1_fr4_executed_feature_reads_landed():
    items, _ = derive([item("F4b", horizon="now", feature="f")], {"f": feature("executed", size="L")})
    assert (items[0]["status"], items[0]["column"]) == ("landed", "landed")


def test_R2_T2_fr4_complete_feature_reads_ready_to_run():
    items, _ = derive([item("F4b", horizon="next", feature="f")], {"f": feature("complete")})
    assert (items[0]["status"], items[0]["column"]) == ("ready_to_run", "next")


def test_R2_T3_fr4_archived_feature_reads_parked():
    items, _ = derive([item("F4b", horizon="later", feature="f")], {"f": feature("archived")})
    assert (items[0]["status"], items[0]["column"]) == ("parked", "later")


def test_R2_T4_fr4_planning_statuses_read_in_planning():
    statuses = ["defined", "ready", "rds_complete", "planning"]
    entries = [item(f"I{i}", horizon="after", feature=f"f{i}") for i in range(4)]
    items, _ = derive(entries, {f"f{i}": feature(s) for i, s in enumerate(statuses)})
    assert [(e["status"], e["column"]) for e in items] == [("in_planning", "after")] * 4


def _dev(status="dev_frd", rds=(), plans=()):
    return feature(status, type="dev_frd", rds=list(rds), plans=list(plans))


RDS = [{"slug": "1-x"}, {"slug": "2-y"}]
PLANS = [{"slug": "1-x-plan", "rd_slug": "1-x"}, {"slug": "2-y-plan", "rd_slug": "2-y"}]


def test_R2_T5_fr4_dev_frd_without_plans_reads_in_planning():
    items, _ = derive([item("A", feature="f")], {"f": _dev()})
    assert items[0]["status"] == "in_planning"


def test_R2_T6_fr4_dev_frd_with_every_rd_planned_reads_ready_to_run():
    items, _ = derive([item("A", feature="f")], {"f": _dev(rds=RDS, plans=PLANS)})
    assert items[0]["status"] == "ready_to_run"


def test_R2_T7_fr4_dev_frd_with_an_unplanned_rd_reads_in_planning():
    items, _ = derive([item("A", feature="f")], {"f": _dev(rds=RDS, plans=PLANS[:1])})
    assert items[0]["status"] == "in_planning"


def test_R2_T8_fr4_executed_and_archived_dev_frds():
    features = {"f": _dev("executed", RDS, PLANS), "g": _dev("archived", RDS, PLANS)}
    items, _ = derive([item("A", feature="f"), item("B", feature="g")], features)
    assert [e["status"] for e in items] == ["landed", "parked"]


def test_R2_T9_fr4_missing_feature_reads_idea_with_an_issue():
    items, issues = derive([item("F4b", feature="gone")], {"gone": None})
    assert items[0]["status"] == "idea"
    assert issues == [{"item": "F4b", "reason": "missing_feature"}]
    assert items[0]["feature_name"] is None and items[0]["feature_status"] is None
    assert items[0]["feature_size"] is None


def test_R2_T10_fr4_done_stub_reads_landed():
    items, _ = derive([item("F7", horizon="now", stub_status="done", note="fixed by hand in abc123")])
    assert (items[0]["status"], items[0]["column"], items[0]["feature"]) == ("landed", "landed", None)


def test_R2_T11_fr4_other_stub_statuses_read_as_themselves():
    stubs = ["idea", "startable", "waiting", "parked"]
    items, _ = derive([item(f"S{i}", horizon="next", stub_status=s) for i, s in enumerate(stubs)])
    assert [(e["status"], e["column"]) for e in items] == [(s, "next") for s in stubs]


def test_R2_T12_fr4_cell_index_by_order_then_id():
    entries = [item("C", horizon="next", order=2), item("B", horizon="next", order=0), item("A", horizon="next", order=0)]
    found = {e["id"]: e["cell_index"] for e in derive(entries)[0]}
    assert found == {"A": 0, "B": 1, "C": 2}


def test_R2_T13_fr4_cell_index_counts_one_cell_only():
    entries = [item("A", horizon="next", order=5), item("B", lane_id="sms", horizon="next"), item("C", horizon="now")]
    assert [e["cell_index"] for e in derive(entries)[0]] == [0, 0, 0]


def test_R2_T14_fr4_landed_item_counts_in_landed_cell():
    entries = [item("A", horizon="next", order=0, feature="f"), item("B", horizon="next", order=1)]
    found = by_id(derive(entries, {"f": feature("executed")})[0])
    assert (found["A"]["column"], found["A"]["cell_index"]) == ("landed", 0)
    assert (found["B"]["column"], found["B"]["cell_index"]) == ("next", 0)


def test_R2_T15_fr4_blocked_by_drops_landed_dependency():
    entries = [item("C"), item("A", feature="f"), item("B", stub_status="waiting"), item("D", depends_on=["C", "A", "B"])]
    found = by_id(derive(entries, {"f": feature("executed")})[0])
    assert found["D"]["blocked_by"] == ["C", "B"]


def test_R2_T16_fr4_blocked_by_uses_stored_spelling_and_ignores_soft():
    entries = [item("F4a"), item("Y"), item("X", depends_on=["F4a"], soft_depends_on=["Y"])]
    assert by_id(derive(entries)[0])["X"]["blocked_by"] == ["F4a"]


def test_R2_T17_fr4_done_stub_dependency_does_not_block():
    entries = [item("A", stub_status="done", note="landed"), item("B", depends_on=["A"])]
    assert by_id(derive(entries)[0])["B"]["blocked_by"] == []


def test_R2_T18_fr4_open_asks_in_ask_order():
    asks = [ask("Q-2", items=["F5"]), ask("Q-1", "answered", items=["F5"]), ask("Q-3", items=["F5", "F6"]),
            ask("Q-4", "withdrawn", items=["F5"])]
    found = by_id(derive([item("F5"), item("F6")], asks=asks)[0])
    assert found["F5"]["open_asks"] == ["Q-2", "Q-3"]
    assert found["F6"]["open_asks"] == ["Q-3"]


def test_R2_T19_fr4_feature_fields_from_the_linked_feature():
    items, _ = derive([item("A", feature="f")], {"f": {"name": "Invoice delivery", "status": "planning", "size": "M"}})
    assert (items[0]["feature_name"], items[0]["feature_status"], items[0]["feature_size"]) == (
        "Invoice delivery", "planning", "M")


def test_R2_T20_fr4_feature_size_null_and_stub_fields_null():
    found = by_id(derive([item("A", feature="f"), item("B")], {"f": feature("ready")})[0])
    assert found["A"]["feature_size"] is None
    assert found["A"]["feature_name"] == "F" and found["A"]["feature_status"] == "ready"
    assert (found["B"]["feature_name"], found["B"]["feature_status"], found["B"]["feature_size"]) == (None, None, None)


def _runs(*runs):
    return {"f": feature("complete", factory_runs=list(runs))}


def _latest(*runs):
    return derive([item("A", feature="f")], _runs(*runs))[0][0]["latest_run"]


def test_R2_T21_fr4_latest_run_parses_both_spellings():
    latest = _latest({"run_id": "r1", "started_at": "2026-11-20T10:00:00Z"},
                     {"run_id": "r2", "started_at": "2026-11-20T09:00:00.123456+00:00"})
    assert latest["run_id"] == "r1"


def test_R2_T22_fr4_latest_run_falls_back_to_completed_at():
    latest = _latest({"run_id": "r1", "started_at": "2026-11-20T10:00:00Z"},
                     {"run_id": "r2", "started_at": None, "completed_at": "2026-11-21T08:00:00+00:00"})
    assert latest["run_id"] == "r2"


def test_R2_T23_fr4_no_time_sorts_first_and_ties_go_later():
    r1 = {"run_id": "r1"}
    r2 = {"run_id": "r2", "started_at": "2026-11-20T10:00:00Z"}
    r3 = {"run_id": "r3", "started_at": "2026-11-20T10:00:00+00:00"}
    assert _latest(r1, r2, r3)["run_id"] == "r3"
    assert _latest(r2, r1)["run_id"] == "r2"


def test_R2_T24_fr4_latest_run_shape_and_sign_off_from_history():
    latest = _latest({
        "run_id": "r1", "plan_slug": "1-x-plan", "status": "completed", "qc_status": "pass",
        "triage_status": "fixed", "test_status": "pass", "completed_at": "2026-11-20T11:00:00Z",
        "sign_off_history": [{"outcome": "changes-requested", "signed_at": "S1"},
                             {"outcome": "approved", "signed_at": "S2"}],
    })
    assert list(latest) == ["run_id", "plan_slug", "status", "qc_status", "triage_status", "test_status",
                            "completed_at", "sign_off"]
    assert latest["sign_off"] == {"outcome": "approved", "signed_at": "S2"}
    assert list(latest["sign_off"]) == ["outcome", "signed_at"]


def test_R2_T25_fr4_latest_run_null_and_sign_off_null():
    features = {"f": feature("complete", factory_runs=[]),
                "g": feature("complete", factory_runs=[{"run_id": "r1", "status": "completed"}])}
    found = by_id(derive([item("A", feature="f"), item("B", feature="g")], features)[0])
    assert found["A"]["latest_run"] is None
    assert found["B"]["latest_run"]["sign_off"] is None


RUN = {"run_id": "r9", "status": "running", "phase": "execute", "started_at": "2026-12-01T09:00:00+00:00"}


def test_R2_T26_fr4_factory_run_from_active_runs():
    items, _ = derive([item("A", feature="f")], {"f": feature("complete")}, {"f": dict(RUN)})
    assert items[0]["factory_run"] == RUN
    assert list(items[0]["factory_run"]) == ["run_id", "status", "phase", "started_at"]


def test_R2_T27_fr4_factory_run_null_without_a_matching_run():
    features = {"f": feature("complete")}
    assert derive([item("A", feature="f")], features, None)[0][0]["factory_run"] is None
    assert derive([item("A", feature="f")], features, {"g": dict(RUN)})[0][0]["factory_run"] is None


def test_R2_T28_fr4_counts_zero_fill_and_done_is_landed():
    document = stored_doc(items=[item("D", horizon="now", stub_status="done", note="x"),
                                 item("W", horizon="next", stub_status="waiting")],
                          asks=[ask("Q-1", items=["W"])])
    items, _ = rm.derive_items(document, {}, None)
    found = rm.counts(items, document, 0)
    assert found["items"] == 2 and found["open_asks"] == 1
    assert found["by_status"] == {"landed": 1, "ready_to_run": 0, "in_planning": 0, "startable": 0, "waiting": 1,
                                  "idea": 0, "parked": 0}
    assert list(found["by_status"]) == ["landed", "ready_to_run", "in_planning", "startable", "waiting", "idea",
                                        "parked"]
    assert found["by_column"] == {"landed": 1, "now": 0, "next": 1, "after": 0, "later": 0}
    assert list(found["by_column"]) == ["landed", "now", "next", "after", "later"]


def test_R2_T29_fr4_status_snapshot():
    items, _ = derive([item("F4b", feature="f"), item("F5", stub_status="waiting")], {"f": feature("complete")})
    assert rm.status_snapshot(items) == {
        "F4b": {"status": "ready_to_run", "feature_status": "complete"},
        "F5": {"status": "waiting", "feature_status": None},
    }


def test_R2_T30_fr4_parsed_time():
    expected = datetime(2026, 11, 20, 15, 58, 56, tzinfo=timezone.utc)
    for value in ("2026-11-20T15:58:56Z", "2026-11-20T15:58:56+00:00", "2026-11-20T15:58:56"):
        parsed = rm.parsed_time(value)
        assert parsed == expected and parsed.tzinfo is not None
    for value in ("garbage", "", None):
        assert rm.parsed_time(value) is None


def test_R2_T31_fr4_doc_title():
    assert rm.doc_title("a", "intro\n#  Real Title  \n# Second") == "Real Title"
    assert rm.doc_title("b", "## Sub only\ntext") == "b"
    assert rm.doc_title("c", "") == "c"


def test_R2_T32_fr4_archived_matched_as_string():
    items, _ = derive([item("A", feature="f")], {"f": feature("archived", type="standard")})
    assert items[0]["status"] == "parked"


def test_R2_T33_fr4_derivation_changes_nothing_it_is_given():
    document = stored_doc(items=[item("A", feature="f"), item("B", depends_on=["a"])], asks=[ask("Q-1", items=["A"])])
    features = {"f": feature("complete", factory_runs=[{"run_id": "r1", "started_at": "2026-11-20T10:00:00Z"}])}
    runs = {"f": dict(RUN)}
    before = copy.deepcopy((document, features, runs))
    rm.derive_items(document, features, runs)
    assert (document, features, runs) == before
    for entry in document["items"]:
        assert "status" not in entry and "column" not in entry


def _run_store(cfab_dir, tmp_path):
    from tests.roadmap_support import create, seed

    seed(cfab_dir, {"f": "complete", "g": "ready"})
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f")]})[0] == 0


def _factory_run(cfab_dir):
    from tests.roadmap_support import show

    return show(cfab_dir)["items"][0]["factory_run"]


R1 = "11111111-1111-4111-8111-111111111111"
R2 = "22222222-2222-4222-8222-222222222222"
R3 = "33333333-3333-4333-8333-333333333333"


def test_R5_T29_fr4_running_run_mapped_by_slugs(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    write_factory_run_state(cfab_dir, R1, status="running", phase="execute", started_at="2026-12-01T09:00:00+00:00",
                            epic_slug="E", feature_slug="f")
    found = _factory_run(cfab_dir)
    assert found == {"run_id": R1, "status": "running", "phase": "execute", "started_at": "2026-12-01T09:00:00+00:00"}
    assert list(found) == ["run_id", "status", "phase", "started_at"]


def test_R5_T30_fr4_running_run_mapped_by_plan_path(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    plan_path = str(cfab_dir / "planning" / "epics" / "E" / "features" / "f" / "plans" / "1-x-plan.md")
    write_factory_run_state(cfab_dir, R1, status="running", plan_path=plan_path)
    assert _factory_run(cfab_dir)["run_id"] == R1


def test_R5_T31_fr4_terminal_runs_do_not_set_factory_run(cfab_dir, tmp_path):
    from tests.roadmap_support import add_run, feature_file, show, write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    for run_id, status in ((R1, "completed"), (R2, "failed"), (R3, "cancelled")):
        write_factory_run_state(cfab_dir, run_id, status=status, epic_slug="E", feature_slug="f")
    add_run(feature_file(cfab_dir, "f"), run_id=R1, plan_slug="1-x-plan", status="completed",
            completed_at="2026-12-01T10:00:00Z")
    entry = show(cfab_dir)["items"][0]
    assert entry["factory_run"] is None
    assert entry["latest_run"]["run_id"] == R1


def test_R5_T32_fr4_run_of_another_feature(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    write_factory_run_state(cfab_dir, R1, status="running", epic_slug="E", feature_slug="g")
    assert _factory_run(cfab_dir) is None


def test_R5_T33_fr4_bad_run_folder_name_skipped(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    write_factory_run_state(cfab_dir, R1, folder="not a run", status="running", epic_slug="E", feature_slug="f")
    assert _factory_run(cfab_dir) is None


def test_R5_T34_fr4_newer_running_run_wins(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    write_factory_run_state(cfab_dir, R1, status="running", started_at="2026-12-01T09:00:00Z", epic_slug="E",
                            feature_slug="f")
    write_factory_run_state(cfab_dir, R2, status="running", started_at="2026-12-01T10:00:00.5+00:00", epic_slug="E",
                            feature_slug="f")
    assert _factory_run(cfab_dir)["run_id"] == R2


def test_R5_T35_fr4_run_id_falls_back_to_folder(cfab_dir, tmp_path):
    from tests.roadmap_support import write_factory_run_state

    _run_store(cfab_dir, tmp_path)
    write_factory_run_state(cfab_dir, None, folder=R3, status="running", epic_slug="E", feature_slug="f")
    assert _factory_run(cfab_dir)["run_id"] == R3
