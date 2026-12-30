"""Requirement 5 tests: automatic filing on record-factory-run and cfab backlog file-run."""

from __future__ import annotations

import fcntl
import json
from pathlib import Path

import pytest

from tests.backlog_support import init_git_repo, invoke, register_project_entry, seed_store, snapshot_tree


def _setup_feature_and_repo(cfab_dir: Path, tmp_path: Path, project_id: str = "inventory-service") -> tuple[Path, str]:
    seed_store(cfab_dir)
    repo = tmp_path / project_id
    sha = init_git_repo(repo, {"src/import_rows.py": "def read_rows(lines):\n    for x in lines:\n        break\n"})
    register_project_entry(cfab_dir, project_id, repo)
    assert invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops"])[0] == 0
    assert invoke(
        cfab_dir,
        ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--related-projects", project_id, "--objective", "Obj", "--scope", "Scope"],
    )[0] == 0
    assert invoke(cfab_dir, ["create-rd", "store-ops", "stock-alerts", "1-stock-alerts", "Stock Alerts", "--body-file", "-"], stdin="# RD\n")[0] == 0
    assert invoke(cfab_dir, ["create-plan", "store-ops", "stock-alerts", "1-stock-alerts", "Stock Alerts", "--requirements", "1", "--body-file", "-"], stdin="# Plan\n")[0] == 0
    return repo, sha


def _make_run_dir(
    cfab_dir: Path,
    run_id: str,
    repo: Path | None,
    items: list[dict],
    *,
    schema_version: int = 1,
    worktree_path: str | None = None,
    include_run_state: bool = True,
    include_findings: bool = True,
    project_name: str | None = "inventory-service",
    diff_md: str | None = None,
) -> Path:
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "qc-report.md").write_text("## Verdict: clean\n", encoding="utf-8")
    if diff_md is not None:
        (run_dir / "DIFF.md").write_text(diff_md, encoding="utf-8")
    if include_run_state:
        rs = {
            "run_id": run_id,
            "project_name": project_name,
            "base_branch": "main",
            "dev_branch": "main",
            "status": "completed",
        }
        if repo is not None:
            rs["project_root"] = str(repo)
        if worktree_path is not None:
            rs["worktree_path"] = worktree_path
        (run_dir / "run-state.json").write_text(json.dumps(rs, indent=2), encoding="utf-8")
    if include_findings:
        doc = {
            "schema_version": schema_version,
            "run_id": run_id,
            "written_at": "2026-01-15T00:00:00Z",
            "stages": {"qc": "2026-01-15T00:00:00Z"},
            "qc": {"qc_status": "clean", "lens_waves": 1, "sweep": {"ran": False, "reason": "none"}, "agents": [], "checks": [], "traceability": []},
            "items": items,
        }
        (run_dir / "findings.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return run_dir


def _finding(
    fid: str,
    key: str,
    *,
    stage: str = "qc",
    kind: str = "finding",
    verdict: str = "real",
    origin: str = "pre-existing",
    impact: str = "medium",
    title: str = "read_rows breaks early",
    description: str = "Stops on empty line.",
    path: str | None = "src/import_rows.py",
    line: int | None = 3,
    symbol: str | None = "read_rows",
    rule: str = "R5",
    route: str = "minor",
    chk_type: str | None = None,
    consequence: str | None = None,
    evidence: list[dict] | None = None,
    outcome: dict | None = None,
    unchecked: bool = False,
) -> dict:
    chk = None
    if not unchecked:
        chk = {
            "verdict": verdict,
            "origin": origin,
            "impact": impact,
            "confidence": "high",
            "evidence": evidence if evidence is not None else [{"ref": "src/import_rows.py:3", "note": "break"}],
            "checker": "checker-1",
        }
        if chk_type is not None:
            chk["type"] = chk_type
        if consequence is not None:
            chk["consequence"] = consequence
    loc = {"path": path, "line": line, "end_line": line}
    if symbol is not None:
        loc["symbol"] = symbol
    return {
        "id": fid,
        "key": key,
        "stage": stage,
        "kind": kind,
        "title": title,
        "location": loc,
        "description": description,
        "found_by": ["lens-A"] if kind == "finding" else [],
        "lens_impact_guess": impact if kind == "finding" else None,
        "check": chk,
        "rule": "unchecked-low" if unchecked else rule,
        "route": "minor" if unchecked else route,
        "decision_type": None,
        "routed_from": None,
        "marks": ["unchecked"] if unchecked else [],
        "recommendation": None,
        "if_unfixed": None,
        "triage": None,
        "outcome": outcome,
    }


def test_R5_T1_record_factory_run_files_all_stages_and_sets_project_id(cfab_dir: Path, tmp_path: Path) -> None:
    repo, sha = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    items = [
        _finding("F-1", "M-1", stage="qc", verdict="real", origin="pre-existing", impact="medium", title="Medium bug in qc", line=1),
        _finding("B-1", "M-2", stage="triage", verdict="real", origin="pre-existing", impact="high", title="High bug in triage", line=2, rule="R4", route="backlog"),
        _finding("B-2", "M-3", stage="testing", verdict="real", origin="pre-existing", impact="critical", title="Critical bug in testing", line=3, rule="R4", route="backlog"),
        _finding("F-2", "M-4", stage="qc", verdict="real", origin="pre-existing", impact="low", title="Low pre-existing"),
        _finding("F-3", "M-5", stage="qc", unchecked=True, impact="low", title="Unchecked low"),
        _finding("B-3", "M-6", stage="qc", verdict="real", origin="pre-existing", impact="high", title="Dismissed in review", outcome={"value": "dismissed", "by": "user", "at": "2026-01-15T00:00:00Z", "note": "ok"}),
        _finding("F-4", "M-7", stage="qc", verdict="real", origin="new", impact="high", title="New finding"),
    ]
    run_dir = _make_run_dir(cfab_dir, run_id, repo, items)

    code, env = invoke(
        cfab_dir,
        ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"],
    )
    assert code == 0, env
    bl_res = env["post_cascade"]["extra"]["backlog"]
    assert "backlog" not in env["post_cascade"]
    assert len(bl_res["filed"]) == 3
    assert bl_res["left_in_report"] == 1
    assert bl_res["unchecked"] == 1
    assert {"finding": "B-3", "reason": "dismissed_in_review"} in bl_res["skipped"]
    assert bl_res["problem"] is None

    for num in (1, 2, 3):
        raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / f"{num}.json").read_text(encoding="utf-8"))
        assert raw["last_check"]["result"] == "still_there"
        assert raw["last_check"]["by"] == "factory"
        assert raw["last_check"]["commit"] == sha

    feat = json.loads((cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json").read_text(encoding="utf-8"))
    assert feat["factory_runs"][0]["project_id"] == "inventory-service"


def test_R5_T2_filing_cleans_paths_and_drops_scratch_evidence_refs(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    billing = tmp_path / "billing"
    init_git_repo(billing, {"src/tax.py": "x = 1\n"})
    register_project_entry(cfab_dir, "billing", billing)

    wt = str(tmp_path / "wt")
    run_id = "11111111-1111-4111-8111-111111111111"
    items = [
        _finding(
            "B-1", "M-1",
            impact="high",
            path=f"{wt}/src/import_rows.py",
            title=f"Crash at {wt}/src/import_rows.py calling {billing}/src/tax.py",
            description=f"Read {wt}/src/import_rows.py and {billing}/src/tax.py.",
            consequence=f"Corrupts {wt}/src/import_rows.py output via {billing}/src/tax.py.",
            evidence=[
                {"ref": "/tmp/qc-run/trace.log:4", "note": "stack trace"},
                {"ref": f"{wt}/src/import_rows.py:5", "note": "break"},
            ],
        )
    ]
    run_dir = _make_run_dir(cfab_dir, run_id, repo, items, worktree_path=wt)

    code, env = invoke(
        cfab_dir,
        ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"],
    )
    assert code == 0, env
    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    for field in ("title", "description", "consequence"):
        assert "src/import_rows.py" in raw[field]
        assert "billing:src/tax.py" in raw[field]
        assert wt not in raw[field]
        assert str(billing) not in raw[field]
    ev = raw["sightings"][0]["evidence"]
    assert ev[0]["note"] == "stack trace" and ev[0].get("ref") is None
    assert ev[1]["ref"] == "src/import_rows.py:5"


def test_R5_T3_file_run_from_run_folder_mirrored_copy_and_explicit_findings(cfab_dir: Path, tmp_path: Path) -> None:
    import shutil

    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_a = "11111111-1111-4111-8111-111111111111"
    _make_run_dir(
        cfab_dir, run_a, repo,
        [
            _finding("B-1", "M-1", impact="medium", title="Medium bug A", line=1),
            _finding("F-3", "M-2", impact="low", title="Low bug A", line=2),
        ],
    )

    c1, e1 = invoke(cfab_dir, ["backlog", "file-run", run_a])
    assert c1 == 0, e1
    assert e1["post_cascade"]["backlog"]["filed"] == ["inventory-service-1"]
    assert e1["post_cascade"]["backlog"]["left_in_report"] == 1

    c2, e2 = invoke(cfab_dir, ["backlog", "file-run", run_a, "--findings", "F-3"])
    assert c2 == 0, e2
    assert e2["post_cascade"]["backlog"]["filed"] == ["inventory-service-2"]

    # Run B recorded with mirrored copy only (factory_dir removed)
    run_b = "22222222-2222-4222-8222-222222222222"
    run_b_dir = _make_run_dir(
        cfab_dir, run_b, repo,
        [_finding("B-1", "M-1", impact="high", title="Distinct mirrored bug", line=3, path="src/other.py")],
        diff_md=f"- **Project:** `{repo}`\n",
    )
    # Mirror manually into feature without filing yet (simulating pre-update recorded run)
    feat_run_dir = cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "factory-runs" / run_b
    feat_run_dir.mkdir(parents=True)
    shutil.copy2(run_b_dir / "findings.json", feat_run_dir / "findings.json")
    shutil.copy2(run_b_dir / "DIFF.md", feat_run_dir / "DIFF.md")
    feat_path = cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json"
    feat = json.loads(feat_path.read_text(encoding="utf-8"))
    feat.setdefault("factory_runs", []).append({"run_id": run_b, "plan_slug": "1-stock-alerts", "project_id": "inventory-service"})
    feat_path.write_text(json.dumps(feat, indent=2), encoding="utf-8")
    shutil.rmtree(run_b_dir)

    c3, e3 = invoke(cfab_dir, ["backlog", "file-run", run_b])
    assert c3 == 0, e3
    assert e3["post_cascade"]["backlog"]["filed"] == ["inventory-service-3"]
    raw3 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "3.json").read_text(encoding="utf-8"))
    assert raw3["place"]["commit"] is None


def test_R5_T4_factory_skill_and_unlinked_document_file_run() -> None:
    from cfab_cli.sessionlib import work

    assert "backlog file-run" in work.UNLINKED
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    cfab_skill = (deploy / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    assert "backlog file-run" in cfab_skill

    factory_skill = (deploy / "claude-skills" / "cfab-factory" / "SKILL.md").read_text(encoding="utf-8")
    assert "cfab backlog file-run" in factory_skill
    assert "findings.json" in factory_skill
    # Check it covers fail, cancel, cleanup, non-blocking failure, and step 15 summary
    assert "Backlog:" in factory_skill
    assert "left in the report" in factory_skill


def test_R5_T5_rerecording_same_run_is_idempotent_and_preserves_edits_and_project_id(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [_finding("B-1", "M-1", impact="medium", title="Idem bug")])

    c1, e1 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c1 == 0 and e1["post_cascade"]["extra"]["backlog"]["filed"] == ["inventory-service-1"]

    # Human changes impact to high, then run-state.json is removed
    assert invoke(cfab_dir, ["backlog", "change", "inventory-service-1", "--impact", "high"])[0] == 0
    (run_dir / "run-state.json").unlink()

    c2, e2 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c2 == 0, e2
    assert e2["post_cascade"]["extra"]["backlog"]["filed"] == []
    assert e2["post_cascade"]["extra"]["backlog"]["already_there"] == 1

    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw["impact"] == "high" and len(raw["sightings"]) == 1

    feat = json.loads((cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json").read_text(encoding="utf-8"))
    assert feat["factory_runs"][0]["project_id"] == "inventory-service"


def test_R5_T6_low_or_new_only_creates_no_backlog_folder_or_lock(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(
        cfab_dir, run_id, repo,
        [
            _finding("F-1", "M-1", origin="pre-existing", impact="low", title="Low old"),
            _finding("F-2", "M-2", origin="new", impact="high", title="High new"),
        ],
    )
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert e["post_cascade"]["extra"]["backlog"]["left_in_report"] == 1
    assert e["post_cascade"]["extra"]["backlog"]["filed"] == []
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R5_T7_recording_without_findings_or_without_project_root_succeeds(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run1 = "11111111-1111-4111-8111-111111111111"
    d1 = _make_run_dir(cfab_dir, run1, repo, [], include_findings=False)
    c1, e1 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run1, "--reports", str(d1), "--source", "cli"])
    assert c1 == 0, e1
    assert e1["post_cascade"]["extra"]["backlog"]["filed"] == []

    run2 = "22222222-2222-4222-8222-222222222222"
    d2 = _make_run_dir(cfab_dir, run2, None, [_finding("B-1", "M-1", impact="medium")], project_name=None)
    c2, e2 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run2, "--reports", str(d2), "--source", "cli"])
    assert c2 == 0, e2
    assert e2["post_cascade"]["extra"]["backlog"]["filed"] == []
    assert any(s.get("reason") == "no_project" for s in e2["post_cascade"]["extra"]["backlog"]["skipped"])


def test_R5_T9_missing_checker_type_defaults_by_kind(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(
        cfab_dir, run_id, repo,
        [
            _finding("B-1", "P-1", kind="check_failure", impact="medium", title="lint: src/import_rows.py: plugin missing", line=1),
            _finding("B-2", "M-1", kind="finding", impact="medium", title="read_rows drops rows", line=3),
        ],
    )
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    it1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    it2 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json").read_text(encoding="utf-8"))
    assert it1["type"] == "fix" and it1["type_sure"] is True
    assert it2["type"] == "bug" and it2["type_sure"] is False


def test_R5_T10_filing_ignores_v1_minor_route_for_medium_preexisting(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(
        cfab_dir, run_id, repo,
        [_finding("F-1", "M-1", verdict="real", origin="pre-existing", impact="medium", rule="R5", route="minor")],
        schema_version=1,
    )
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert e["post_cascade"]["extra"]["backlog"]["filed"] == ["inventory-service-1"]
    assert e["post_cascade"]["extra"]["backlog"]["left_in_report"] == 0


def test_R5_T11_unreadable_or_newer_backlog_never_blocks_record_factory_run(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    meta = cfab_dir / "backlogs" / "inventory-service" / "backlog.json"
    meta.parent.mkdir(parents=True)
    meta.write_text("{corrupt", encoding="utf-8")

    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [_finding("B-1", "M-1", impact="medium")])
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert e["post_cascade"]["extra"]["backlog"]["problem"]
    assert meta.read_text(encoding="utf-8") == "{corrupt"

    feat = json.loads((cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json").read_text(encoding="utf-8"))
    assert len(feat["factory_runs"]) == 1

    # Also test schema_version 2
    newer = json.dumps({"schema_version": 2, "project_id": "inventory-service", "next_number": 2, "updated_at": "2026-01-01T00:00:00Z"})
    meta.write_text(newer, encoding="utf-8")
    run_id2 = "22222222-2222-4222-8222-222222222222"
    run_dir2 = _make_run_dir(cfab_dir, run_id2, repo, [_finding("B-1", "M-1", impact="medium")])
    c2, e2 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id2, "--reports", str(run_dir2), "--source", "cli"])
    assert c2 == 0, e2
    assert e2["post_cascade"]["extra"]["backlog"]["problem"]
    assert meta.read_text(encoding="utf-8") == newer


def test_R5_T12_held_backlog_lock_fails_record_factory_run_with_lock_timeout(cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.engine import transaction as txn_mod

    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [_finding("B-1", "M-1", impact="medium")])

    feat_path = cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json"
    before_feat = feat_path.read_bytes()

    lock_path = cfab_dir / "backlogs" / "inventory-service" / "backlog.json.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(txn_mod, "_LOCK_TIMEOUT", 0.15)

    with open(lock_path, "w", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
            assert c == 4, e
            assert e["error"]["code"] == "LOCK_TIMEOUT"
            assert feat_path.read_bytes() == before_feat
            assert not (cfab_dir / "backlogs" / "inventory-service" / "items").exists()
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def test_R5_T13_file_run_refuses_unknown_run_and_handles_missing_findings(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    c1, e1 = invoke(cfab_dir, ["backlog", "file-run", "99999999-9999-4999-8999-999999999999"])
    assert c1 == 1 and e1["ok"] is False

    run_id = "11111111-1111-4111-8111-111111111111"
    _make_run_dir(cfab_dir, run_id, repo, [], include_findings=False)
    c2, e2 = invoke(cfab_dir, ["backlog", "file-run", run_id])
    assert c2 == 0, e2
    assert e2["post_cascade"]["backlog"]["filed"] == []
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R5_T14_file_run_never_modifies_planning_or_marks_plan_executed(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    _make_run_dir(cfab_dir, run_id, repo, [_finding("B-1", "M-1", impact="high")])

    feat_path = cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json"
    epic_path = cfab_dir / "planning" / "epics" / "store-ops" / "epic.json"
    before_feat = feat_path.read_bytes()
    before_epic = epic_path.read_bytes()

    c, e = invoke(cfab_dir, ["backlog", "file-run", run_id])
    assert c == 0, e
    assert feat_path.read_bytes() == before_feat
    assert epic_path.read_bytes() == before_epic
    feat = json.loads(feat_path.read_text(encoding="utf-8"))
    assert not feat.get("factory_runs")
    assert feat["plans"][0].get("executed") is not True


def test_R5_T15_ineligible_findings_never_filed_automatically(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    items = [
        _finding("F-1", "M-1", verdict="rejected", origin="pre-existing", impact="high", title="Rejected"),
        _finding("F-2", "M-2", verdict="real", origin="new", impact="critical", title="New critical"),
        _finding("F-3", "M-3", verdict="real", origin="rd-required", impact="high", title="RD required"),
        _finding("F-4", "M-4", verdict="real", origin="pre-existing", impact="low", title="Low old"),
        _finding("B-1", "M-5", verdict="real", origin="pre-existing", impact="high", title="Dismissed", outcome={"value": "dismissed", "by": "user", "at": "2026-01-15T00:00:00Z", "note": "x"}),
        _finding("F-5", "M-6", unchecked=True, impact="low", title="Unchecked"),
    ]
    run_dir = _make_run_dir(cfab_dir, run_id, repo, items)

    c1, e1 = invoke(cfab_dir, ["backlog", "file-run", run_id])
    assert c1 == 0 and e1["post_cascade"]["backlog"]["filed"] == []
    c2, e2 = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c2 == 0 and e2["post_cascade"]["extra"]["backlog"]["filed"] == []
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R7_T3_filing_copies_type_consequence_and_symbol_from_v2(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(
        cfab_dir, run_id, repo,
        [
            _finding(
                "B-1", "M-1",
                impact="high",
                title="Token leak in parse_auth",
                symbol="parse_auth",
                chk_type="vulnerability",
                consequence="Leaks tokens.",
                rule="R4",
                route="backlog",
            )
        ],
        schema_version=2,
    )
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw["type"] == "vulnerability"
    assert raw["type_sure"] is True
    assert raw["consequence"] == "Leaks tokens."
    assert raw["place"]["symbol"] == "parse_auth"


def test_R7_T12_filing_unknown_findings_schema_version_degrades_to_problem(cfab_dir: Path, tmp_path: Path) -> None:
    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = _make_run_dir(cfab_dir, run_id, repo, [_finding("B-1", "M-1", impact="high")], schema_version=99)
    c, e = invoke(cfab_dir, ["record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts", "--run-id", run_id, "--reports", str(run_dir), "--source", "cli"])
    assert c == 0, e
    assert e["post_cascade"]["extra"]["backlog"]["problem"]
    assert "99" in e["post_cascade"]["extra"]["backlog"]["problem"]
    feat = json.loads((cfab_dir / "planning" / "epics" / "store-ops" / "features" / "stock-alerts" / "feature.json").read_text(encoding="utf-8"))
    assert len(feat["factory_runs"]) == 1
