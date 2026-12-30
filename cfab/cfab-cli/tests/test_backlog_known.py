"""Requirement 8 CLI tests: cfab backlog known, known-offered.json, and filing of known/compared items."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store
from tests.test_backlog_filing import _finding, _make_run_dir, _setup_feature_and_repo

FACTORY_ROOT = Path(__file__).resolve().parents[2] / "deploy" / "cfab" / "templates" / "factory"


def test_R8_T1_known_selects_top3_truncates_and_appends_known_offered(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [], include_findings=False)

    # Create 5 matching open/planned/dismissed items + 1 matching fixed item + 1 merged item into item 1
    long_desc = "D" * 2000
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {
                "title": "readRows stops at the first empty line, so every later row is lost",
                "type": "bug", "impact": "medium", "description": long_desc,
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
                "sightings": [
                    {"at": f"2026-01-0{i}T00:00:00Z", "source": {"kind": "run", "run_id": f"old-{i}", "finding": "B-1"}, "how": "like", "check": None, "title": f"Distinct sighting title {i}", "description": "", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha}, "evidence": []}
                    for i in range(1, 6)
                ],
            },
            {
                "title": "readRows stops at the first empty line and skips remaining rows",
                "type": "bug", "impact": "medium", "description": "Dismissed match",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
            {
                "title": "readRows drops each row after empty line",
                "type": "bug", "impact": "high", "description": "Planned match",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
            {
                "title": "readRows loses lines on empty separator",
                "type": "bug", "impact": "medium", "description": "Open match 4",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
            {
                "title": "readRows breaks early on blank input",
                "type": "bug", "impact": "low", "description": "Open match 5",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
            {
                "title": "readRows stops at the first empty line, so every later row is lost",
                "type": "bug", "impact": "high", "description": "Fixed item must be excluded",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
            {
                "title": "readRows stops at the first empty line duplicate merged",
                "type": "bug", "impact": "medium", "description": "Merged into 1",
                "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
            },
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.dismiss_item(loaded.items[2], reason="ok", by="user")
    bl.plan_item(loaded.items[3], "store-ops", "stock-alerts", by="user")
    bl.close_item(loaded.items[6], commit=sha, feature=None, by="user")
    bl.join_items(loaded.items[7], loaded.items[1], by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2], 3: loaded.items[3], 6: loaded.items[6], 7: loaded.items[7]})

    in1 = tmp_path / "known1.json"
    in1.write_text(json.dumps({
        "findings": [{
            "key": "M-1", "kind": "finding", "check": None,
            "title": "readRows drops each row after the first empty line",
            "description": "Stops early", "path": "src/import_rows.py", "line": 3, "symbol": "readRows", "impact_guess": "medium",
        }]
    }), encoding="utf-8")

    c1, e1 = invoke(cfab_dir, ["backlog", "known", "--run-id", run_id, "--input", str(in1)])
    assert c1 == 0, e1
    d1 = e1["data"]
    assert d1["project_id"] == "inventory-service"
    assert d1["asked"] == 1
    assert d1["with_candidates"] == 1
    cand_items = d1["candidates"][0]["items"]
    assert len(cand_items) == 3
    returned_names = [it["item"] for it in cand_items]
    assert "inventory-service-6" not in returned_names  # fixed excluded
    assert "inventory-service-7" not in returned_names  # merged resolved to standing item 1
    assert "inventory-service-1" in returned_names
    it1_cand = next(it for it in cand_items if it["item"] == "inventory-service-1")
    assert len(it1_cand["description"]) == 1500
    assert len(it1_cand["other_titles"]) == 3
    for it in cand_items:
        if it["state"] == "dismissed":
            assert it["impact_when_dismissed"] == "medium"

    offered_path = run_dir / "known-offered.json"
    assert offered_path.is_file()
    offered1 = json.loads(offered_path.read_text(encoding="utf-8"))
    assert "M-1" in offered1["offered"]
    assert len(offered1["offered"]["M-1"]) == 3
    assert all("item" in e and "uid" in e for e in offered1["offered"]["M-1"])

    # Second call for P-1 appends without erasing M-1
    in2 = tmp_path / "known2.json"
    in2.write_text(json.dumps({
        "findings": [{
            "key": "P-1", "kind": "check_failure", "check": "lint",
            "title": "lint: src/import_rows.py: readRows error",
            "description": "Lint fail", "path": "src/import_rows.py", "line": 3, "symbol": None, "impact_guess": "medium",
        }]
    }), encoding="utf-8")
    c2, e2 = invoke(cfab_dir, ["backlog", "known", "--run-id", run_id, "--input", str(in2)])
    assert c2 == 0, e2
    offered2 = json.loads(offered_path.read_text(encoding="utf-8"))
    assert "M-1" in offered2["offered"]
    assert "P-1" in offered2["offered"]


def test_R8_T3_bookkeeping_accepts_compared_against_cli_written_known_offered(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [], include_findings=False)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{
            "title": "readRows drops each row after empty line",
            "type": "bug", "impact": "medium",
            "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha},
        }],
        by="factory",
    )
    in_k = tmp_path / "known.json"
    in_k.write_text(json.dumps({
        "findings": [{
            "key": "M-2", "kind": "finding", "check": None,
            "title": "readRows stops at empty line", "description": "d",
            "path": "src/import_rows.py", "line": 3, "symbol": "readRows", "impact_guess": "medium",
        }]
    }), encoding="utf-8")
    c, e = invoke(cfab_dir, ["backlog", "known", "--run-id", run_id, "--input", str(in_k)])
    assert c == 0 and e["data"]["with_candidates"] == 1

    # Now invoke factory_bookkeeping.findings.write_qc with M-2 carrying compared
    sys.path.insert(0, str(FACTORY_ROOT))
    try:
        from factory_bookkeeping import findings as fb_findings

        qc_in = tmp_path / "qc-in.json"
        qc_in.write_text(json.dumps({
            "lens_waves": 1,
            "sweep": {"ran": False, "reason": "none"},
            "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 1}],
            "merged": [{
                "key": "M-2", "title": "readRows stops at empty line",
                "location": {"path": "src/import_rows.py", "line": 3, "end_line": 3, "symbol": "readRows"},
                "description": "Stops early.", "found_by": ["lens-A"], "lens_impact_guess": "medium",
                "check": {"verdict": "real", "origin": "pre-existing", "impact": "medium", "confidence": "high",
                          "type": "bug", "consequence": "Lost rows.", "evidence": [{"ref": "src/import_rows.py:3", "note": "break"}]},
                "compared": {"offered": ["inventory-service-1"], "same_as": None, "by": "known checker 1"},
            }],
            "scope": [], "checks": [],
            "traceability": [{"requirement": "1", "status": "met", "evidence": "src/import_rows.py:1", "gaps": []}],
        }), encoding="utf-8")
        res = fb_findings.write_qc(run_id, qc_in, cfab_dir=cfab_dir)
        assert res["ok"] is True, res
        written = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
        assert written["items"][0]["compared"] == {"offered": ["inventory-service-1"], "same_as": None, "by": "known checker 1"}
    finally:
        sys.path.remove(str(FACTORY_ROOT))


def test_R8_T4_filing_records_known_sightings_and_honours_compared(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Existing open bug", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 1, "symbol": "fn1", "commit": sha}},
            {"title": "readRows stops at the first empty line, so every later row is lost", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": sha}},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.dismiss_item(loaded.items[2], reason="ok", by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {2: loaded.items[2]})

    run_id = "22222222-2222-4222-8222-222222222222"
    m1_known = {
        "id": "F-1", "key": "M-1", "stage": "qc", "kind": "finding",
        "title": "Existing open bug reworded", "location": {"path": "src/import_rows.py", "line": 1, "end_line": 1},
        "description": "Same issue", "found_by": ["lens-A"], "lens_impact_guess": "medium",
        "check": None,
        "known": {"item": "inventory-service-1", "state": "open", "impact": "medium", "why": "same", "evidence": [{"ref": "src/import_rows.py:1", "note": "x"}], "by": "known checker 1"},
        "rule": "known", "route": "audit", "decision_type": None, "routed_from": None, "marks": ["known"],
        "recommendation": None, "if_unfixed": None, "triage": None, "outcome": None,
    }
    m2_comp = _finding(
        "B-1", "M-2", impact="medium",
        title="readRows drops each row after the first empty line",
        path="src/import_rows.py", line=3, symbol="readRows", rule="R4", route="backlog",
    )
    m2_comp["compared"] = {"offered": ["inventory-service-2"], "same_as": None, "by": "known checker 1"}

    run_dir = _make_run_dir(cfab_dir, run_id, repo, [m1_known, m2_comp], schema_version=2)
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert "inventory-service-1" in e["post_cascade"]["extra"]["backlog"]["seen_again"]
    assert e["post_cascade"]["extra"]["backlog"]["filed"] == ["inventory-service-3"]

    it1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert it1["sightings"][-1]["how"] == "known"

    it2 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json").read_text(encoding="utf-8"))
    assert it2["state"] == "dismissed" and len(it2["sightings"]) == 0  # original sightings untouched

    it3 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "3.json").read_text(encoding="utf-8"))
    assert it3["state"] == "open" and it3["maybe_same_as"] == [2]


def test_R8_T6_candidate_lookup_follows_moved_files_and_excludes_fixed(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c0 = init_git_repo(repo, {"src/old_rows.py": "def read_rows():\n    pass\n"}, branch="main")
    (repo / "src" / "old_rows.py").rename(repo / "src" / "import_rows.py")
    c1 = commit_changes(repo, "rename old_rows to import_rows")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Parser truncation problem", "type": "bug", "impact": "medium", "place": {"path": "src/old_rows.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Parser truncation fixed", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 1, "symbol": None, "commit": c0}},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.close_item(loaded.items[2], commit=c1, feature=None, by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {2: loaded.items[2]})

    run_id = "11111111-1111-4111-8111-111111111111"
    _make_run_dir(cfab_dir, run_id, repo, [], include_findings=False)
    inp = tmp_path / "k.json"
    inp.write_text(json.dumps({
        "findings": [{
            "key": "M-1", "kind": "finding", "check": None,
            "title": "Parser fails on empty lines", "description": "d",
            "path": "src/import_rows.py", "line": 1, "symbol": None, "impact_guess": "medium",
        }]
    }), encoding="utf-8")

    c, e = invoke(cfab_dir, ["backlog", "known", "--run-id", run_id, "--input", str(inp)])
    assert c == 0, e
    names = [it["item"] for it in e["data"]["candidates"][0]["items"]]
    assert "inventory-service-1" in names
    assert "inventory-service-2" not in names


def test_R8_T7_filing_handles_deleted_or_merged_known_item(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Standing item", "type": "bug", "impact": "medium"},
            {"title": "Merged item", "type": "bug", "impact": "medium"},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.join_items(loaded.items[2], loaded.items[1], by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]})

    run_id = "11111111-1111-4111-8111-111111111111"
    m1 = {
        "id": "F-1", "key": "M-1", "stage": "qc", "kind": "finding",
        "title": "Brand new deleted target", "location": {"path": "src/import_rows.py", "line": 2, "end_line": 2},
        "description": "d", "found_by": ["lens-A"], "lens_impact_guess": "medium", "check": None,
        "known": {"item": "inventory-service-99", "state": "open", "impact": "medium", "why": "same", "evidence": [], "by": "known checker 1"},
        "rule": "known", "route": "audit", "decision_type": None, "routed_from": None, "marks": ["known"],
        "recommendation": None, "if_unfixed": None, "triage": None, "outcome": None,
    }
    m2 = {
        "id": "F-2", "key": "M-2", "stage": "qc", "kind": "finding",
        "title": "Known on merged item", "location": {"path": "src/import_rows.py", "line": 3, "end_line": 3},
        "description": "d", "found_by": ["lens-A"], "lens_impact_guess": "medium", "check": None,
        "known": {"item": "inventory-service-2", "state": "open", "impact": "medium", "why": "same", "evidence": [], "by": "known checker 1"},
        "rule": "known", "route": "audit", "decision_type": None, "routed_from": None, "marks": ["known"],
        "recommendation": None, "if_unfixed": None, "triage": None, "outcome": None,
    }
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [m1, m2], schema_version=2)
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert "inventory-service-3" in e["post_cascade"]["extra"]["backlog"]["filed"]
    assert "inventory-service-1" in e["post_cascade"]["extra"]["backlog"]["seen_again"]


def test_R8_T9_known_returns_exit_0_with_problem_on_errors(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    inp = tmp_path / "k.json"
    inp.write_text(json.dumps({"findings": [{"key": "M-1", "kind": "finding", "check": None, "title": "x", "description": "y", "path": "a.py", "line": 1, "symbol": None, "impact_guess": "medium"}]}), encoding="utf-8")

    # (a) unknown run
    c1, e1 = invoke(cfab_dir, ["backlog", "known", "--run-id", "99999999-9999-4999-8999-999999999999", "--input", str(inp)])
    assert c1 == 0 and e1["data"]["candidates"] == [] and e1["data"]["with_candidates"] == 0 and e1["data"]["problem"]

    # (b) unregistered project
    run_b = "22222222-2222-4222-8222-222222222222"
    _make_run_dir(cfab_dir, run_b, tmp_path / "unreg", [], include_findings=False, project_name="unreg")
    c2, e2 = invoke(cfab_dir, ["backlog", "known", "--run-id", run_b, "--input", str(inp)])
    assert c2 == 0 and e2["data"]["candidates"] == [] and e2["data"]["problem"]

    # (c) corrupt backlog.json
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)
    run_c = "33333333-3333-4333-8333-333333333333"
    _make_run_dir(cfab_dir, run_c, repo, [], include_findings=False)
    meta = cfab_dir / "backlogs" / "inventory-service" / "backlog.json"
    meta.parent.mkdir(parents=True)
    meta.write_text("{corrupt", encoding="utf-8")
    c3, e3 = invoke(cfab_dir, ["backlog", "known", "--run-id", run_c, "--input", str(inp)])
    assert c3 == 0 and e3["data"]["candidates"] == [] and e3["data"]["problem"]


def test_R8_T11_known_offered_never_mirrored_and_uid_never_in_findings_or_report(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    uid = "7f3c9a52b1e84d0c9b6a2f1d8e4c7a90"
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Known defect", "type": "bug", "impact": "medium", "uid": uid, "place": {"path": "src/import_rows.py", "line": 3, "symbol": "read_rows", "commit": sha}}],
        by="factory",
    )

    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [], include_findings=False)
    inp = tmp_path / "k.json"
    inp.write_text(json.dumps({
        "findings": [{"key": "M-1", "kind": "finding", "check": None, "title": "Known defect", "description": "d", "path": "src/import_rows.py", "line": 3, "symbol": "read_rows", "impact_guess": "medium"}]
    }), encoding="utf-8")
    assert invoke(cfab_dir, ["backlog", "known", "--run-id", run_id, "--input", str(inp)])[0] == 0
    assert uid in (run_dir / "known-offered.json").read_text(encoding="utf-8")

    sys.path.insert(0, str(FACTORY_ROOT))
    try:
        from factory_bookkeeping import findings as fb_findings

        qc_in = tmp_path / "qc.json"
        qc_in.write_text(json.dumps({
            "lens_waves": 1, "sweep": {"ran": False, "reason": "none"},
            "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 1}],
            "merged": [{
                "key": "M-1", "title": "Known defect",
                "location": {"path": "src/import_rows.py", "line": 3, "end_line": 3},
                "description": "d", "found_by": ["lens-A"], "lens_impact_guess": "medium",
                "check": None,
                "known": {"item": "inventory-service-1", "state": "open", "impact": "medium", "why": "same", "evidence": [{"ref": "src/import_rows.py:3", "note": "x"}], "by": "known checker 1"},
            }],
            "scope": [], "checks": [],
            "traceability": [{"requirement": "1", "status": "met", "evidence": "src/import_rows.py:1", "gaps": []}],
        }), encoding="utf-8")
        assert fb_findings.write_qc(run_id, qc_in, cfab_dir=cfab_dir)["ok"] is True
        doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
        rendered = fb_findings.render(doc, "qc")
        (run_dir / "qc-report.md").write_text("## Verdict: clean\n\n" + rendered, encoding="utf-8")
    finally:
        sys.path.remove(str(FACTORY_ROOT))

    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    mirror_dir = cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "factory-runs" / run_id
    assert not (mirror_dir / "known-offered.json").exists()
    assert uid not in (mirror_dir / "findings.json").read_text(encoding="utf-8")
    assert uid not in (mirror_dir / "qc-report.md").read_text(encoding="utf-8")
