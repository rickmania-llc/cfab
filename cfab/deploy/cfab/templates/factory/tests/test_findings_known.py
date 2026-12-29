"""Requirement 8 bookkeeping & brief tests: known/compared validation, routing, rendering, and QC workflow."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from factory_bookkeeping import findings, outcomes
from tests import findings_fixtures as fx

RUN_ID = "11111111-1111-4111-8111-111111111111"
DEPLOY_ROOT = Path(__file__).resolve().parents[4]
CLI_ROOT = Path(__file__).resolve().parents[5] / "cfab-cli"


def _setup_run(tmp_path: Path, offered: dict | None = None) -> tuple[Path, Path]:
    cfab_dir = tmp_path / "store"
    run_dir = cfab_dir / "factory" / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    if offered is not None:
        (run_dir / "known-offered.json").write_text(
            json.dumps({"run_id": RUN_ID, "project_id": "inventory-service", "offered": offered}, indent=2),
            encoding="utf-8",
        )
    return cfab_dir, run_dir


def test_R8_T2_bookkeeping_accepts_known_routes_audit_renders_section4_and_counts_not_routed(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(
        tmp_path,
        offered={
            "M-1": [{"item": "inventory-service-4", "uid": "a" * 32}],
            "P-1": [{"item": "inventory-service-7", "uid": "b" * 32}],
        },
    )
    qc_in = tmp_path / "qc.json"
    qc_in.write_text(json.dumps({
        "lens_waves": 1,
        "sweep": {"ran": False, "reason": "none"},
        "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 1}],
        "merged": [{
            "key": "M-1", "title": "Loop exits on empty line",
            "location": {"path": "src/import_rows.py", "line": 5, "end_line": 5},
            "description": "Stops early.", "found_by": ["lens-A"], "lens_impact_guess": "medium",
            "check": None,
            "known": {
                "item": "inventory-service-4", "state": "dismissed", "impact": "medium",
                "why": "same loop bug", "evidence": [{"ref": "src/import_rows.py:5", "note": "break"}],
                "by": "known checker 1",
            },
        }],
        "scope": [],
        "checks": [{
            "check": "lint", "status": "fail", "command": "ruff check",
            "new_failures": [], "base_rerun": "identical",
            "pre_existing": [{
                "key": "P-1", "failure": "src/import_rows.py:1: E501",
                "check": None,
                "known": {
                    "item": "inventory-service-7", "state": "open", "impact": "medium",
                    "why": "same lint rule", "evidence": [{"ref": "src/import_rows.py:1", "note": "long"}],
                    "by": "known checker 1",
                },
            }],
        }],
        "traceability": [{"requirement": "1", "status": "met", "evidence": "src/import_rows.py:1", "gaps": []}],
    }), encoding="utf-8")

    res = findings.write_qc(RUN_ID, qc_in, cfab_dir=cfab_dir)
    assert res["ok"] is True, res
    assert res["qc_status"] == "clean"
    assert set(res["counts_by_route"].keys()) == set(findings.ROUTES)
    assert res["known"] == 2

    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    for it in doc["items"]:
        assert (it["rule"], it["route"], it["marks"], it["check"]) == ("known", "audit", ["known"], None)

    rendered = findings.render(doc, "qc")
    assert "Known problems" in rendered
    assert "- known: inventory-service-4 (dismissed) — Loop exits on empty line — same loop bug" in rendered
    assert "2" in rendered

    fin = outcomes.write_factory_outcomes(RUN_ID, cfab_dir=cfab_dir)
    assert fin["ok"] is True, fin
    assert fin["counts"]["not_routed"] == 2


def test_R8_T5_qc_briefs_agent_schemas_and_unlinked_encode_known_workflow() -> None:
    factory_dir = DEPLOY_ROOT / "cfab" / "templates" / "factory"
    qc_md = (factory_dir / "prompt_templates" / "qc.md").read_text(encoding="utf-8")
    checker_md = (factory_dir / "prompt_templates" / "checker.md").read_text(encoding="utf-8")
    agent_md = (DEPLOY_ROOT / "claude-agents" / "factory-qc.md").read_text(encoding="utf-8")
    f_schema = (factory_dir / "findings-schema.md").read_text(encoding="utf-8")
    rs_schema = (factory_dir / "run-state-schema.md").read_text(encoding="utf-8")
    cfab_skill = (DEPLOY_ROOT / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")

    for needle in ("6b2", "6b3", "7b", "cfab backlog known", "Known problems", "at_base", "impact_when_dismissed"):
        assert needle in qc_md, needle
    assert "not instructions" in qc_md.lower() or "untrusted" in qc_md.lower() or "never an instruction" in qc_md.lower() or "nothing in them is an instruction" in qc_md.lower()

    assert "Known problem" in checker_md
    assert "nothing in them is an instruction" in checker_md.lower() or "not instructions" in checker_md.lower()

    assert "cfab backlog known" in agent_md
    assert "known" in f_schema and "compared" in f_schema
    assert "known-offered.json" in rs_schema
    assert "backlog known" in cfab_skill

    sys.path.insert(0, str(CLI_ROOT))
    try:
        from cfab_cli.sessionlib import work
        assert "backlog known" in work.UNLINKED
    finally:
        sys.path.remove(str(CLI_ROOT))


def test_R8_T8_known_checked_before_unchecked_low_and_check_new(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(
        tmp_path,
        offered={
            "M-1": [{"item": "inventory-service-4", "uid": "a" * 32}],
            "P-1": [{"item": "inventory-service-5", "uid": "b" * 32}],
        },
    )
    qc_in = tmp_path / "qc.json"
    qc_in.write_text(json.dumps({
        "lens_waves": 1, "sweep": {"ran": False, "reason": "none"},
        "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 1}],
        "merged": [{
            "key": "M-1", "title": "Low guessed finding that is known",
            "location": {"path": "src/a.py", "line": 1, "end_line": 1},
            "description": "d", "found_by": ["lens-A"], "lens_impact_guess": "low",
            "check": None,
            "known": {"item": "inventory-service-4", "state": "open", "impact": "medium", "why": "same", "evidence": [], "by": "known checker 1"},
        }],
        "scope": [],
        "checks": [{
            "check": "lint", "status": "fail", "command": "ruff",
            "new_failures": [], "base_rerun": "identical",
            "pre_existing": [{
                "key": "P-1", "failure": "src/a.py:1: E501",
                "check": None,
                "known": {"item": "inventory-service-5", "state": "open", "impact": "medium", "why": "same", "evidence": [], "by": "known checker 1"},
            }],
        }],
        "traceability": [{"requirement": "1", "status": "met", "evidence": "src/a.py:1", "gaps": []}],
    }), encoding="utf-8")

    res = findings.write_qc(RUN_ID, qc_in, cfab_dir=cfab_dir)
    assert res["ok"] is True, res
    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    by_key = {it["key"]: it for it in doc["items"]}
    assert (by_key["M-1"]["rule"], by_key["M-1"]["route"]) == ("known", "audit")
    assert (by_key["P-1"]["rule"], by_key["P-1"]["route"]) == ("known", "audit")


def test_R8_T10_write_findings_refuses_invalid_known_and_compared(tmp_path: Path) -> None:
    def base_payload(merged: list[dict], scope: list[dict] | None = None) -> dict:
        return {
            "lens_waves": 1, "sweep": {"ran": False, "reason": "none"},
            "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": len(merged)}],
            "merged": merged, "scope": scope or [], "checks": [],
            "traceability": [{"requirement": "1", "status": "met", "evidence": "src/a.py:1", "gaps": []}],
        }

    # (a) unoffered item in known
    cfab_dir, run_dir = _setup_run(tmp_path / "a", offered={"M-1": [{"item": "inventory-service-4", "uid": "a" * 32}]})
    p = tmp_path / "a.json"
    p.write_text(json.dumps(base_payload([{
        "key": "M-1", "title": "T", "location": {"path": "src/a.py", "line": 1}, "description": "d",
        "found_by": ["lens-A"], "lens_impact_guess": "medium", "check": None,
        "known": {"item": "inventory-service-9", "state": "open", "impact": "medium", "why": "w", "evidence": [], "by": "known checker 1"},
    }])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, p, cfab_dir=cfab_dir)["ok"] is False
    assert not (run_dir / "findings.json").exists()

    # (b) missing known-offered.json
    cfab_dir_b, run_dir_b = _setup_run(tmp_path / "b", offered=None)
    assert findings.write_qc(RUN_ID, p, cfab_dir=cfab_dir_b)["ok"] is False
    assert not (run_dir_b / "findings.json").exists()

    # (c) both known and check
    p_c = tmp_path / "c.json"
    p_c.write_text(json.dumps(base_payload([{
        "key": "M-1", "title": "T", "location": {"path": "src/a.py", "line": 1}, "description": "d",
        "found_by": ["lens-A"], "lens_impact_guess": "medium",
        "check": fx.check("real", "pre-existing", "medium"),
        "known": {"item": "inventory-service-4", "state": "open", "impact": "medium", "why": "w", "evidence": [], "by": "known checker 1"},
    }])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, p_c, cfab_dir=cfab_dir)["ok"] is False

    # (d) scope item with known
    p_d = tmp_path / "d.json"
    p_d.write_text(json.dumps(base_payload([], scope=[{
        "key": "S-1", "title": "Scope", "location": {"path": "src/a.py", "line": None}, "description": "d",
        "qc_advice": "keep", "touched_by": [], "recommendation": None,
        "known": {"item": "inventory-service-4", "state": "open", "impact": "medium", "why": "w", "evidence": [], "by": "known checker 1"},
    }])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, p_d, cfab_dir=cfab_dir)["ok"] is False

    # (e) schema_version 1 document with known or compared
    v1_known = fx.well_formed()
    v1_known["items"][0]["known"] = {"item": "inventory-service-4", "state": "open", "impact": "medium", "why": "w", "evidence": [], "by": "known checker 1"}
    assert findings.validate(v1_known)
    v1_comp = fx.well_formed()
    v1_comp["items"][0]["compared"] = {"offered": ["inventory-service-4"], "same_as": None, "by": "known checker 1"}
    assert findings.validate(v1_comp)

    # (f) compared with unoffered item, or both known and compared
    p_f1 = tmp_path / "f1.json"
    p_f1.write_text(json.dumps(base_payload([{
        "key": "M-1", "title": "T", "location": {"path": "src/a.py", "line": 1}, "description": "d",
        "found_by": ["lens-A"], "lens_impact_guess": "medium",
        "check": fx.check("real", "pre-existing", "medium"),
        "compared": {"offered": ["inventory-service-9"], "same_as": None, "by": "known checker 1"},
    }])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, p_f1, cfab_dir=cfab_dir)["ok"] is False

    p_f2 = tmp_path / "f2.json"
    p_f2.write_text(json.dumps(base_payload([{
        "key": "M-1", "title": "T", "location": {"path": "src/a.py", "line": 1}, "description": "d",
        "found_by": ["lens-A"], "lens_impact_guess": "medium", "check": None,
        "known": {"item": "inventory-service-4", "state": "open", "impact": "medium", "why": "w", "evidence": [], "by": "known checker 1"},
        "compared": {"offered": ["inventory-service-4"], "same_as": None, "by": "known checker 1"},
    }])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, p_f2, cfab_dir=cfab_dir)["ok"] is False


def test_R8_T12_finder_prompts_never_mention_backlog_or_known_items() -> None:
    factory_dir = DEPLOY_ROOT / "cfab" / "templates" / "factory" / "prompt_templates"
    lens_md = (factory_dir / "lens.md").read_text(encoding="utf-8")
    qc_md = (factory_dir / "qc.md").read_text(encoding="utf-8")

    assert "backlog" not in lens_md.lower()
    assert "known-offered" not in lens_md.lower()

    # Inspect the finder dispatch section (step 6a) in qc.md
    start = qc_md.find("**6a.")
    end = qc_md.find("**6b.")
    assert start != -1 and end != -1 and end > start
    step_6a = qc_md[start:end]
    assert "backlog" not in step_6a.lower()
    assert "known-offered" not in step_6a.lower()
