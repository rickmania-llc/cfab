"""Requirement 6 tests: cfab backlog file-review, review/planner skills, and hand-off state."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store
from tests.test_backlog_filing import _finding, _make_run_dir, _setup_feature_and_repo


def _make_dev_run(cfab_dir: Path, tmp_path: Path, run_id: str) -> tuple[Path, str, str, Path]:
    repo, c0 = _setup_feature_and_repo(cfab_dir, tmp_path)
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "dev-a"], check=True)
    (repo / "src" / "import_rows.py").write_text("# shift\n# shift2\ndef read_rows(lines):\n    for x in lines:\n        break\n", encoding="utf-8")
    c2 = commit_changes(repo, "dev work")

    items = [
        _finding("F-7", "M-1", verdict="real", origin="new", impact="low", title="Minor new bug", path="src/import_rows.py", line=4, rule="R3", route="minor"),
        _finding("B-1", "M-2", verdict="real", origin="pre-existing", impact="high", title="Pre-existing high bug", path="src/import_rows.py", line=5, rule="R4", route="backlog"),
    ]
    run_dir = _make_run_dir(cfab_dir, run_id, repo, items)
    # Patch run-state dev_branch to dev-a
    rs_path = run_dir / "run-state.json"
    rs = json.loads(rs_path.read_text(encoding="utf-8"))
    rs["dev_branch"] = "dev-a"
    rs_path.write_text(json.dumps(rs, indent=2), encoding="utf-8")

    # Add e2e-results.json with P0 failing case T-1
    e2e = {
        "schema_version": 1,
        "run_id": run_id,
        "status": "failing",
        "cases": [{"id": "M-1", "title": "Export case", "priority": "P0", "status": "fail"}],
        "items": [{
            "id": "T-1",
            "kind": "failing-case",
            "case": "M-1",
            "priority": "P0",
            "title": "Export case fails on empty input",
            "description": "Empty CSV returns 500.",
            "location": {"path": "src/import_rows.py", "line": 4},
            "evidence": [{"ref": "src/import_rows.py:4", "note": "500 response"}],
        }],
    }
    (run_dir / "e2e-results.json").write_text(json.dumps(e2e, indent=2), encoding="utf-8")
    return repo, c0, c2, run_dir


def test_R6_T1_file_review_approved_files_all_with_commits_and_types(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    repo, c0, c2, run_dir = _make_dev_run(cfab_dir, tmp_path, run_id)

    payload = {
        "disposition": "approved",
        "by": "cfab-review",
        "items": [
            {"id": "F-7", "note": "defer low"},
            {"id": "B-1", "note": "keep"},
            {"id": "T-1", "note": "defer test"},
            {"extra": {"n": 1, "title": "Extra bug", "description": "desc", "impact": "low", "place": {"path": "src/import_rows.py", "line": 3}, "pre_existing": False}},
        ],
    }
    inp = tmp_path / "review-input.json"
    inp.write_text(json.dumps(payload), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(inp)])
    assert code == 0, env
    assert len(env["post_cascade"]["backlog"]["filed"]) == 4
    assert env["post_cascade"]["not_filed"] == []

    items_by_finding = {}
    for n in range(1, 5):
        raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / f"{n}.json").read_text(encoding="utf-8"))
        items_by_finding[raw["sightings"][0]["source"]["finding"]] = raw

    assert items_by_finding["F-7"]["place"]["commit"] == c2
    assert items_by_finding["extra-1"]["place"]["commit"] == c2
    assert items_by_finding["B-1"]["place"]["commit"] == c0

    t1 = items_by_finding["T-1"]
    assert t1["impact"] == "high"
    assert t1["type"] == "bug" and t1["type_sure"] is False
    assert t1["sightings"][0]["source"]["kind"] == "review"
    assert t1["sightings"][0]["source"]["finding"] == "T-1"

    ex1 = items_by_finding["extra-1"]
    assert ex1["type"] == "bug" and ex1["type_sure"] is False
    assert ex1["sightings"][0]["source"]["kind"] == "review"
    assert ex1["sightings"][0]["source"]["finding"] == "extra-1"


def test_R6_T2_file_review_changes_requested_files_only_preexisting(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    _make_dev_run(cfab_dir, tmp_path, run_id)

    payload = {
        "disposition": "changes-requested",
        "by": "cfab-review",
        "items": [
            {"id": "B-1", "note": "old"},
            {"id": "F-7", "note": "new"},
            {"id": "T-1", "note": "test"},
            {"extra": {"n": 1, "title": "New extra", "description": "d1", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3}, "pre_existing": False}},
            {"extra": {"n": 2, "title": "Old extra", "description": "d2", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3}, "pre_existing": True}},
        ],
    }
    inp = tmp_path / "review-input.json"
    inp.write_text(json.dumps(payload), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(inp)])
    assert code == 0, env
    assert len(env["post_cascade"]["backlog"]["filed"]) == 2
    not_filed_ids = {item["id"] for item in env["post_cascade"]["not_filed"]}
    assert not_filed_ids == {"F-7", "T-1", "extra-1"}
    for nf in env["post_cascade"]["not_filed"]:
        assert nf.get("title")


def test_R6_T3_review_skills_cover_both_versions_and_finish_sequence() -> None:
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    review = (deploy / "claude-skills" / "cfab-review" / "SKILL.md").read_text(encoding="utf-8")
    codex_review = (deploy / "codex" / "review.md").read_text(encoding="utf-8")
    agy_review = (deploy / "agy" / "review.md").read_text(encoding="utf-8")

    for text in (review, codex_review, agy_review):
        assert "cfab backlog list --run" in text
        assert "cfab backlog file-run" in text
        assert "cfab backlog file-review" in text
        assert "Filed in the backlog" in text
        assert "(none)" in text

    assert "Backlog:" in review
    assert "schema_version" in review or "version 2" in review.lower()
    assert "version 1" in review.lower()
    assert "cfab backlog dismiss" in review
    assert "cfab backlog change" in review


def test_R6_T4_planner_skill_unlinked_and_cfab_skill_updated() -> None:
    from cfab_cli.sessionlib import work

    assert "backlog file-review" in work.UNLINKED
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    cfab_skill = (deploy / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    assert "backlog file-review" in cfab_skill

    planner = (deploy / "claude-skills" / "cfab-planner" / "SKILL.md").read_text(encoding="utf-8")
    assert "Filed in the backlog" in planner
    assert "cfab backlog add --items-file" in planner


def test_R6_T5_file_review_twice_is_idempotent(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    _make_dev_run(cfab_dir, tmp_path, run_id)

    payload = {
        "disposition": "approved",
        "by": "cfab-review",
        "items": [
            {"id": "F-7", "note": "defer"},
            {"id": "T-1", "note": "defer"},
            {"extra": {"n": 1, "title": "Extra bug", "description": "desc", "impact": "medium", "place": None, "pre_existing": False}},
        ],
    }
    inp = tmp_path / "review.json"
    inp.write_text(json.dumps(payload), encoding="utf-8")

    c1, e1 = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(inp)])
    assert c1 == 0 and len(e1["post_cascade"]["backlog"]["filed"]) == 3

    c2, e2 = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(inp)])
    assert c2 == 0, e2
    assert e2["post_cascade"]["backlog"]["filed"] == []
    assert e2["post_cascade"]["backlog"]["already_there"] == 3


def test_R6_T6_extra_finding_without_place_gets_empty_place(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    _, _, c2, _ = _make_dev_run(cfab_dir, tmp_path, run_id)

    payload = {
        "disposition": "approved",
        "by": "cfab-review",
        "items": [
            {"extra": {"n": 1, "title": "General issue", "description": "No single file", "impact": "medium", "place": None, "pre_existing": False}},
        ],
    }
    inp = tmp_path / "review.json"
    inp.write_text(json.dumps(payload), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(inp)])
    assert code == 0, env
    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw["place"] == {"path": None, "line": None, "symbol": None, "commit": c2}


def test_R6_T7_priority_impact_matches_outcomes_module() -> None:
    from cfab_cli.engine import problem_filing as pf

    factory_root = Path(__file__).resolve().parents[2] / "deploy" / "cfab" / "templates" / "factory"
    sys.path.insert(0, str(factory_root))
    try:
        from factory_bookkeeping import outcomes
        assert pf.PRIORITY_IMPACT == outcomes.PRIORITY_IMPACT
        assert pf.PRIORITY_IMPACT == {"P0": "high", "P1": "medium", "P2": "low"}
    finally:
        sys.path.remove(str(factory_root))


def test_R6_T8_file_review_refuses_unknown_ids_bad_disposition_and_unknown_run(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    _make_dev_run(cfab_dir, tmp_path, run_id)

    for idx, (rid, payload) in enumerate([
        (run_id, {"disposition": "approved", "by": "cfab-review", "items": [{"id": "F-999"}]}),
        (run_id, {"disposition": "approved", "by": "cfab-review", "items": [{"id": "T-99"}]}),
        (run_id, {"disposition": "maybe", "by": "cfab-review", "items": [{"id": "F-7"}]}),
        ("99999999-9999-4999-8999-999999999999", {"disposition": "approved", "by": "cfab-review", "items": []}),
    ]):
        f = tmp_path / f"bad-{idx}.json"
        f.write_text(json.dumps(payload), encoding="utf-8")
        c, e = invoke(cfab_dir, ["backlog", "file-review", rid, "--input", str(f)])
        assert c == 1, (idx, e)
        assert e["ok"] is False

    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R6_T9_non_approved_disposition_never_files_new_findings(cfab_dir: Path, tmp_path: Path) -> None:
    run_id = "11111111-1111-4111-8111-111111111111"
    _make_dev_run(cfab_dir, tmp_path, run_id)

    payload = {
        "disposition": "changes-requested",
        "by": "cfab-review",
        "items": [
            {"id": "F-7"},
            {"extra": {"n": 1, "title": "New extra", "description": "d", "impact": "high", "place": None, "pre_existing": False}},
        ],
    }
    f = tmp_path / "cr.json"
    f.write_text(json.dumps(payload), encoding="utf-8")
    c, e = invoke(cfab_dir, ["backlog", "file-review", run_id, "--input", str(f)])
    assert c == 0, e
    assert e["post_cascade"]["backlog"]["filed"] == []
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R6_T10_none_handoff_reports_hand_off_state_none(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.verbs.planning.hand_off import state_of

    run_id = "11111111-1111-4111-8111-111111111111"
    _, _, _, run_dir = _make_dev_run(cfab_dir, tmp_path, run_id)
    assert invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])[0] == 0

    (run_dir / "backlog-handoff.md").write_text("(none)\n", encoding="utf-8")
    assert state_of("(none)\n") == "none"

    waivers = tmp_path / "waivers.json"
    waivers.write_text(json.dumps([{"case": "M-1", "note": "deferred to backlog"}]), encoding="utf-8")
    c, e = invoke(
        cfab_dir,
        [
            "record-sign-off", "store-ops", "stock-alerts", "1-stock-alerts",
            "--run-id", run_id, "--outcome", "approved", "--reports", str(run_dir),
            "--waivers-file", str(waivers),
        ],
    )
    assert c == 0, e
    feat = json.loads((cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json").read_text(encoding="utf-8"))
    assert feat["factory_runs"][0]["hand_off"]["state"] == "none"
