"""context roadmap --for planner."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.bundle_support import tree_without_locks
from tests.roadmap_support import (
    add_run, append_log, create, edit_roadmap, envelope, epic_dir, feature_file, invoke, item, lane, refine,
    roadmap_dir, seed, show, write_doc,
)

BUNDLE = ("roadmap", "log_recent", "documents", "since")
SINCE = ("at", "status_changes", "runs", "handoffs", "new_features", "unblocked_stubs")
LOG_ENTRY = ("seq", "at", "by", "summary", "changes", "items", "docs", "absorbed", "status_snapshot")
HANDOFF = ("item", "feature", "run_id", "plan_slug", "rd_slug", "signed_at", "outcome", "body", "missing")
RUN = ("item", "feature", "run_id", "plan_slug", "status", "qc_status", "triage_status", "test_status",
       "completed_at", "sign_off")


def bundle(cfab_dir, slug="main"):
    return envelope(cfab_dir, ["context", "roadmap", "E", slug, "--for", "planner"])["data"]


def linked_store(cfab_dir, tmp_path, status="complete", extra_items=()):
    seed(cfab_dir, {"f": status})
    data = {"lanes": [lane()], "items": [item("F4b", feature="f"), *extra_items]}
    assert create(cfab_dir, tmp_path, data)[0] == 0


def sign(cfab_dir, tmp_path, run_id="r1", handoff=None, signed_at=None, outcome="approved", record=True):
    """Record a run of f and sign it off with record-sign-off --reports, as review does."""
    if record:
        add_run(feature_file(cfab_dir, "f"), run_id=run_id, plan_slug="1-x-plan", status="completed",
                completed_at="2026-12-01T10:00:00Z")
    reports = tmp_path / f"reports-{run_id}-{signed_at or 'now'}"
    reports.mkdir()
    if handoff is not None:
        (reports / "backlog-handoff.md").write_text(handoff, encoding="utf-8")
    args = ["record-sign-off", "E", "f", "1-x", "--run-id", run_id, "--outcome", outcome, "--reports", str(reports)]
    if signed_at is not None:
        args += ["--signed-at", signed_at]
    return envelope(cfab_dir, args)


def latest_signed_at(cfab_dir, run_id="r1"):
    data = json.loads(feature_file(cfab_dir, "f").read_text())
    run = next(r for r in data["factory_runs"] if r["run_id"] == run_id)
    return run["sign_off"]["signed_at"]


def handoff_runs(data):
    return [h["run_id"] for h in data["since"]["handoffs"]]


def test_R11_T1_fr19_envelope_and_keys(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    env = envelope(cfab_dir, ["context", "roadmap", "E", "main", "--for", "planner"])
    assert list(env) == ["ok", "verb", "data"] and env["verb"] == "context roadmap --for planner"
    assert tuple(env["data"]) == BUNDLE and tuple(env["data"]["since"]) == SINCE


def test_R11_T2_fr19_roadmap_equals_show(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path, extra_items=[item("F5")])
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    append_log(cfab_dir, tmp_path, {"summary": "s"})
    roadmap = bundle(cfab_dir)["roadmap"]
    shown = show(cfab_dir)
    assert roadmap == shown and list(roadmap) == list(shown)


def test_R11_T3_fr19_documents_with_bodies(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    write_doc(cfab_dir, tmp_path, "decisions", b"# Decisions\n")
    write_doc(cfab_dir, tmp_path, "backlog", b"# Backlog\r\nx\r\n")
    docs = bundle(cfab_dir)["documents"]
    assert [d["name"] for d in docs] == ["backlog", "decisions"]
    assert (docs[0]["title"], docs[0]["bytes"], docs[0]["body"]) == ("Backlog", 14, "# Backlog\r\nx\r\n")
    assert all(tuple(d) == ("name", "title", "bytes", "updated_at", "body") for d in docs)


def test_R11_T4_fr19_log_recent_five_newest(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    for n in range(7):
        append_log(cfab_dir, tmp_path, {"summary": f"s{n}"})
    recent = bundle(cfab_dir)["log_recent"]
    assert [e["seq"] for e in recent] == [7, 6, 5, 4, 3]
    assert all(tuple(e) == LOG_ENTRY for e in recent)


def test_R11_T5_fr19_empty_log(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    data = bundle(cfab_dir)
    assert data["since"]["at"] == data["roadmap"]["created_at"]
    assert data["since"]["status_changes"] == [] and data["log_recent"] == []


def test_R11_T6_fr19_complete_to_executed(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    append_log(cfab_dir, tmp_path, {"summary": "s"})
    envelope(cfab_dir, ["mark-executed", "E", "f"])
    changes = bundle(cfab_dir)["since"]["status_changes"]
    assert changes == [{"item": "F4b", "from": {"status": "ready_to_run", "feature_status": "complete"},
                        "to": {"status": "landed", "feature_status": "executed"}}]
    assert tuple(changes[0]) == ("item", "from", "to")


def test_R11_T7_fr19_unchanged_items_not_listed(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F5"), item("F6", stub_status="waiting")]})
    append_log(cfab_dir, tmp_path, {"summary": "s"})
    assert bundle(cfab_dir)["since"]["status_changes"] == []


def test_R11_T8_fr19_added_and_removed_items(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F1"), item("F2", stub_status="waiting")]})
    append_log(cfab_dir, tmp_path, {"summary": "s"})
    data = show(cfab_dir)
    data["items"] = [data["items"][0], item("F9")]
    assert refine(cfab_dir, data)[0] == 0
    assert bundle(cfab_dir)["since"]["status_changes"] == [
        {"item": "F9", "from": None, "to": {"status": "idea", "feature_status": None}},
        {"item": "F2", "from": {"status": "waiting", "feature_status": None}, "to": None},
    ]


def test_R11_T9_fr19_delete_feature_entry_does_not_move_since(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready", "g": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f"), item("G", feature="g")]})
    append_log(cfab_dir, tmp_path, {"summary": "planner"})
    planner_at = json.loads((roadmap_dir(cfab_dir) / "log.json").read_text())["entries"][0]["at"]
    envelope(cfab_dir, ["delete-feature", "E", "g"])
    data = bundle(cfab_dir)
    assert data["since"]["at"] == planner_at
    assert data["log_recent"][0]["by"] == "delete-feature"


def test_R11_T10_fr19_signed_off_handoff(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    sign(cfab_dir, tmp_path, handoff="## A-1\nAmend R-3\n")
    handoffs = bundle(cfab_dir)["since"]["handoffs"]
    assert handoffs == [{"item": "F4b", "feature": "f", "run_id": "r1", "plan_slug": "1-x-plan", "rd_slug": "1-x",
                         "signed_at": latest_signed_at(cfab_dir), "outcome": "approved",
                         "body": "## A-1\nAmend R-3\n", "missing": False}]
    assert tuple(handoffs[0]) == HANDOFF


def test_R11_T11_fr19_absorbed_then_re_signed(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    sign(cfab_dir, tmp_path, handoff="## A-1\nx\n", signed_at="2030-01-01T10:00:00Z")
    s1 = latest_signed_at(cfab_dir)
    assert handoff_runs(bundle(cfab_dir)) == ["r1"]
    append_log(cfab_dir, tmp_path, {"summary": "absorbed", "absorbed": [{"run_id": "r1", "signed_at": s1}]})
    assert handoff_runs(bundle(cfab_dir)) == []
    sign(cfab_dir, tmp_path, handoff="## A-1\nx\n", signed_at="2030-01-02T10:00:00Z", record=False)
    handoffs = bundle(cfab_dir)["since"]["handoffs"]
    assert [(h["run_id"], h["signed_at"]) for h in handoffs] == [("r1", "2030-01-02T10:00:00Z")]


def test_R11_T12_fr19_none_handoff_skipped(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    sign(cfab_dir, tmp_path, handoff="  (none)\n")
    assert handoff_runs(bundle(cfab_dir)) == []


def test_R11_T13_fr19_read_from_the_mirror_after_cleanup(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    run_dir = cfab_dir / "factory" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "backlog-handoff.md").write_text("## A-1\nrun dir\n")
    sign(cfab_dir, tmp_path, handoff="## A-1\nmirror\n")
    shutil.rmtree(run_dir)
    handoff = bundle(cfab_dir)["since"]["handoffs"][0]
    assert (handoff["body"], handoff["missing"]) == ("## A-1\nmirror\n", False)


def _approved_run(cfab_dir, run_id="r1", signed_at="2030-01-01T10:00:00Z", plan_slug="1-x-plan"):
    add_run(feature_file(cfab_dir, "f"), run_id=run_id, plan_slug=plan_slug, status="completed",
            completed_at="2030-01-01T09:00:00Z", sign_off={"outcome": "approved", "signed_at": signed_at})


def test_R11_T14_fr19_read_from_the_run_dir(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _approved_run(cfab_dir)
    run_dir = cfab_dir / "factory" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "backlog-handoff.md").write_text("## B-1\nx\n")
    handoff = bundle(cfab_dir)["since"]["handoffs"][0]
    assert (handoff["body"], handoff["missing"]) == ("## B-1\nx\n", False)


def test_R11_T15_fr19_neither_copy(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _approved_run(cfab_dir)
    handoff = bundle(cfab_dir)["since"]["handoffs"][0]
    assert (handoff["body"], handoff["missing"]) == (None, True)


def test_R11_T16_fr19_unsafe_run_id_never_joined(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _approved_run(cfab_dir, run_id="../../x")
    secret = epic_dir(cfab_dir) / "features" / "x" / "backlog-handoff.md"
    secret.parent.mkdir(parents=True)
    secret.write_text("secret")
    code, env = invoke(cfab_dir, ["context", "roadmap", "E", "main", "--for", "planner"])
    assert code == 0
    handoffs = env["data"]["since"]["handoffs"]
    assert all(h["body"] != "secret" for h in handoffs)
    for handoff in handoffs:
        if handoff["run_id"] == "../../x":
            assert (handoff["body"], handoff["missing"]) == (None, True)


def test_R11_T17_fr19_sign_off_before_created_at_excluded(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _approved_run(cfab_dir, signed_at="2020-01-01T00:00:00Z")
    assert handoff_runs(bundle(cfab_dir)) == []


def test_R11_T18_fr19_handoffs_oldest_first(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    edit_roadmap(cfab_dir, lambda d: d.update(created_at="2026-12-01T00:00:00Z"))
    _approved_run(cfab_dir, "r1", "2026-12-02T10:00:00.5+00:00")
    _approved_run(cfab_dir, "r2", "2026-12-02T09:00:00Z")
    assert handoff_runs(bundle(cfab_dir)) == ["r2", "r1"]


def test_R11_T19_fr19_rd_slug_null_without_a_plan(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _approved_run(cfab_dir, plan_slug="9-gone-plan")
    assert bundle(cfab_dir)["since"]["handoffs"][0]["rd_slug"] is None


A = "2030-01-01T12:00:00Z"


def _anchor(cfab_dir, at=A):
    entry = {"seq": 1, "at": at, "by": "cfab-planner", "summary": "s", "changes": [], "items": [], "docs": [],
             "absorbed": [], "status_snapshot": {}}
    (roadmap_dir(cfab_dir) / "log.json").write_text(json.dumps({"schema_version": 1, "entries": [entry]}))


def _run(run_id, completed_at, signed_at=None):
    entry = {"run_id": run_id, "plan_slug": "1-x-plan", "status": "completed", "completed_at": completed_at}
    if signed_at is not None:
        entry["sign_off"] = {"outcome": "approved", "signed_at": signed_at}
    return entry


def test_R11_T20_fr19_runs_after_since(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _anchor(cfab_dir)
    add_run(feature_file(cfab_dir, "f"), **_run("r0", "2030-01-01T11:00:00Z"))
    add_run(feature_file(cfab_dir, "f"), **_run("r1", "2030-01-01T13:00:00Z"))
    runs = bundle(cfab_dir)["since"]["runs"]
    assert [r["run_id"] for r in runs] == ["r1"]
    assert tuple(runs[0]) == RUN and runs[0]["sign_off"] is None


def test_R11_T21_fr19_signed_after_since(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _anchor(cfab_dir)
    add_run(feature_file(cfab_dir, "f"), **_run("r0", "2030-01-01T11:00:00Z", "2030-01-01T14:00:00Z"))
    runs = bundle(cfab_dir)["since"]["runs"]
    assert [r["run_id"] for r in runs] == ["r0"]
    assert runs[0]["sign_off"] == {"outcome": "approved", "signed_at": "2030-01-01T14:00:00Z"}


def test_R11_T22_fr19_runs_by_the_later_time(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    _anchor(cfab_dir)
    add_run(feature_file(cfab_dir, "f"), **_run("r1", "2030-01-01T13:00:00Z"))
    add_run(feature_file(cfab_dir, "f"), **_run("r2", "2030-01-01T12:10:00Z", "2030-01-01T14:00:00Z"))
    assert [r["run_id"] for r in bundle(cfab_dir)["since"]["runs"]] == ["r1", "r2"]


def _set_created(cfab_dir, slug, stamp):
    path = feature_file(cfab_dir, slug)
    data = json.loads(path.read_text())
    data["created_at"] = stamp
    path.write_text(json.dumps(data, indent=2))


def test_R11_T23_fr19_new_features(cfab_dir, tmp_path):
    seed(cfab_dir, {"o": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F9")]})
    _anchor(cfab_dir)
    seed(cfab_dir, {"n": "ready"})
    envelope(cfab_dir, ["create-feature", "E", "m", "M", "--roadmap-item", "main/F9"])
    _set_created(cfab_dir, "o", "2030-01-01T11:00:00Z")
    _set_created(cfab_dir, "n", "2030-01-01T13:00:00Z")
    _set_created(cfab_dir, "m", "2030-01-01T13:00:00Z")
    found = bundle(cfab_dir)["since"]["new_features"]
    assert found == [{"slug": "n", "name": "N", "status": "ready", "created_at": "2030-01-01T13:00:00Z"}]
    assert tuple(found[0]) == ("slug", "name", "status", "created_at")


def test_R11_T24_fr19_unblocked_stubs(cfab_dir, tmp_path):
    seed(cfab_dir, {"x": "executed"})
    items = [item("X", feature="x"), item("Y"), item("W1", stub_status="waiting", depends_on=["X"]),
             item("W2", stub_status="waiting"), item("I1", depends_on=["X"]),
             item("W3", stub_status="waiting", depends_on=["X", "Y"])]
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": items})
    assert bundle(cfab_dir)["since"]["unblocked_stubs"] == ["W1"]


@pytest.mark.parametrize("args", [["--for", "other"], []])
def test_R11_T25_fr19_bad_or_missing_for(cfab_dir, tmp_path, args):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    code, env = invoke(cfab_dir, ["context", "roadmap", "E", "main", *args])
    assert code == 5 and env["error"]["code"] == "USAGE_ERROR"


def test_R11_T26_fr19_for_ignores_case(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    env = envelope(cfab_dir, ["context", "roadmap", "E", "main", "--for", "PLANNER"])
    assert env["verb"] == "context roadmap --for planner"


def test_R11_T27_fr19_refusals_as_show(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    create(cfab_dir, tmp_path, slug="bad", name="Bad")
    (roadmap_dir(cfab_dir, "bad") / "roadmap.json").write_text("{")
    code, env = invoke(cfab_dir, ["context", "roadmap", "nope", "main", "--for", "planner"])
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["available_epics"] == ["E"]
    code, env = invoke(cfab_dir, ["context", "roadmap", "E", "nope", "--for", "planner"])
    assert code == 1 and env["error"]["details"]["available_roadmaps"] == ["bad", "main"]
    code, env = invoke(cfab_dir, ["context", "roadmap", "E", "bad", "--for", "planner"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert set(env["error"]["details"]) == {"epic", "roadmap", "problems"}


def test_R11_T28_fr19_bundle_writes_nothing(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    sign(cfab_dir, tmp_path, handoff="## A-1\nx\n")
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    before = tree_without_locks(cfab_dir)
    invoke(cfab_dir, ["context", "roadmap", "E", "main", "--for", "planner"])
    assert tree_without_locks(cfab_dir) == before


def test_R11_T29_fr19_bundle_documents_sort_by_name(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    write_doc(cfab_dir, tmp_path, "plan-2", b"# Two\n")
    write_doc(cfab_dir, tmp_path, "plan", b"# One\n")
    assert [d["name"] for d in bundle(cfab_dir)["documents"]] == ["plan", "plan-2"]


@pytest.mark.parametrize("log, reason, message", [
    ('{"schema_version": 2, "entries": []}', "newer_schema", "update cfab on this machine"),
    ("{", "log_unreadable", "cannot be read"),
])
def test_R11_T30_fr19_a_log_that_cannot_be_read_is_refused(cfab_dir, tmp_path, log, reason, message):
    linked_store(cfab_dir, tmp_path)
    sign(cfab_dir, tmp_path, handoff="# Hand-off\n")
    absorbed = [{"run_id": "r1", "signed_at": latest_signed_at(cfab_dir)}]
    assert append_log(cfab_dir, tmp_path, {"summary": "s", "absorbed": absorbed})[0] == 0
    assert bundle(cfab_dir)["since"]["handoffs"] == []
    (roadmap_dir(cfab_dir) / "log.json").write_text(log)
    code, env = invoke(cfab_dir, ["context", "roadmap", "E", "main", "--for", "planner"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR" and message in env["error"]["message"]
    assert env["error"]["details"] == {"reason": reason, "epic": "E", "roadmap": "main"}


def test_R11_T31_fr19_a_missing_log_still_reads_empty(cfab_dir, tmp_path):
    linked_store(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir) / "log.json").unlink()
    data = bundle(cfab_dir)
    assert data["log_recent"] == [] and data["since"]["at"] == data["roadmap"]["created_at"]
