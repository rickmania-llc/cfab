"""Requirement 7 tests: findings.json schema_version 2 rules, backward-compatible v1, outcomes, and docs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from factory_bookkeeping import findings, outcomes
from tests import findings_fixtures as fx

RUN_ID = "11111111-1111-4111-8111-111111111111"
DEPLOY_ROOT = Path(__file__).resolve().parents[4]
CLI_ROOT = Path(__file__).resolve().parents[5] / "cfab-cli"


def _setup_run(tmp_path: Path, run_id: str = RUN_ID) -> tuple[Path, Path]:
    cfab_dir = tmp_path / "store"
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True)
    return cfab_dir, run_dir


def _qc_payload(merged: list[dict], *, checks: list[dict] | None = None, traceability: list[dict] | None = None) -> dict:
    return {
        "lens_waves": 1,
        "sweep": {"ran": False, "reason": "none"},
        "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": len(merged)}],
        "merged": merged,
        "scope": [],
        "checks": checks or [],
        "traceability": traceability or [{"requirement": "1", "status": "met", "evidence": "src/a.py:1", "gaps": []}],
    }


def _merged_entry(
    key: str,
    *,
    impact: str = "medium",
    origin: str = "pre-existing",
    verdict: str = "real",
    chk_type: str | None = None,
    consequence: str | None = None,
    symbol: str | None = None,
    recommendation: dict | None = None,
    if_unfixed: dict | None = None,
) -> dict:
    chk: dict = {
        "key": key,
        "verdict": verdict,
        "origin": origin,
        "impact": impact,
        "confidence": "high",
        "evidence": [{"ref": "src/import_rows.py:5", "note": "break"}],
    }
    if chk_type is not None:
        chk["type"] = chk_type
    if consequence is not None:
        chk["consequence"] = consequence
    if recommendation is not None:
        chk["recommendation"] = recommendation
    if if_unfixed is not None:
        chk["if_unfixed"] = if_unfixed
    loc: dict = {"path": "src/import_rows.py", "line": 5, "end_line": 5}
    if symbol is not None:
        loc["symbol"] = symbol
    return {
        "key": key,
        "title": f"Finding {key}",
        "location": loc,
        "description": f"Description {key}",
        "found_by": ["lens-A"],
        "lens_impact_guess": impact,
        "check": chk,
    }


def test_R7_T1_write_qc_writes_v2_with_updated_r4_r5_and_new_fields(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    inp = tmp_path / "qc.json"
    inp.write_text(
        json.dumps(_qc_payload([
            _merged_entry("M-1", impact="medium", symbol="read_rows", chk_type="bug", consequence="Rows after blank line are lost."),
            _merged_entry("M-2", impact="high", chk_type="vulnerability", consequence="Unauthenticated read."),
            _merged_entry("M-3", impact="low"),
        ])),
        encoding="utf-8",
    )
    res = findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)
    assert res["ok"] is True, res

    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc["schema_version"] == 2
    by_key = {it["key"]: it for it in doc["items"]}

    m1, m2, m3 = by_key["M-1"], by_key["M-2"], by_key["M-3"]
    assert (m1["rule"], m1["route"], m1["id"], m1["decision_type"], m1["recommendation"]) == ("R4", "backlog", "B-1", None, None)
    assert m1["check"]["type"] == "bug"
    assert m1["check"]["consequence"] == "Rows after blank line are lost."
    assert m1["location"]["symbol"] == "read_rows"

    assert (m2["rule"], m2["route"], m2["id"], m2["decision_type"], m2["recommendation"]) == ("R4", "backlog", "B-2", None, None)
    assert m2["check"]["type"] == "vulnerability"
    assert m2["check"]["consequence"] == "Unauthenticated read."

    assert (m3["rule"], m3["route"], m3["marks"]) == ("R5", "minor", ["pre-existing"])


def test_R7_T2_finalize_marks_v2_r4_filed_and_record_outcomes_accepts_dismiss(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    inp = tmp_path / "qc.json"
    inp.write_text(json.dumps(_qc_payload([_merged_entry("M-1", impact="medium")])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)["ok"] is True

    fin = outcomes.write_factory_outcomes(RUN_ID, cfab_dir=cfab_dir)
    assert fin["ok"] is True, fin
    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    b1 = doc["items"][0]
    assert b1["id"] == "B-1"
    assert b1["outcome"]["value"] == "filed"
    assert b1["outcome"]["by"] == "factory"
    assert b1["outcome"]["note"] is None
    assert b1["outcome"]["at"]

    rec_in = tmp_path / "outcomes.json"
    rec_in.write_text(json.dumps({"by": "cfab-review", "items": [{"id": "B-1", "value": "dismiss", "note": "wontfix"}]}), encoding="utf-8")
    rec_res = outcomes.record_outcomes(RUN_ID, rec_in, cfab_dir=cfab_dir)
    assert rec_res["ok"] is True, rec_res
    doc2 = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc2["items"][0]["outcome"]["value"] == "dismissed"


def test_R7_T4_v1_file_completes_triage_testing_render_finalize_and_outcomes_at_v1(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    v1_doc = {
        "schema_version": 1,
        "run_id": RUN_ID,
        "written_at": fx.AT,
        "stages": {"qc": fx.AT, "contract": None, "triage": None},
        "qc": {
            "qc_status": "clean",
            "lens_waves": 1,
            "sweep": {"ran": False, "reason": "none"},
            "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 2, "merged": 2, "real": 2, "rejected": 0}],
            "checks": [],
            "traceability": [{"requirement": "1", "status": "met", "evidence": "src/a.py:1"}],
        },
        "triage": None,
        "items": [
            fx.item("B-1", "M-1", chk=fx.check("real", "pre-existing", "high"), rule="R4", route="backlog",
                    decision_type="backlog", recommendation=fx.rec("backlog", "file", "checker", priority="P2")),
            fx.item("F-1", "M-2", chk=fx.check("real", "pre-existing", "medium"), rule="R5", route="minor",
                    marks=["pre-existing"]),
        ],
    }
    (run_dir / "findings.json").write_text(json.dumps(v1_doc, indent=2), encoding="utf-8")
    assert findings.validate(v1_doc) == []

    # Triage adds an R4 high finding WITHOUT a recommendation (checker read v2 brief during upgrade)
    tri_in = tmp_path / "triage.json"
    tri_in.write_text(
        json.dumps({"agents": [{"agent": "sc-1", "kind": "lens", "wave": 1, "reported": 1}],
                    "merged": [_merged_entry("M-9", impact="high", origin="pre-existing")], "checks": []}),
        encoding="utf-8",
    )
    tri_res = findings.write_triage(RUN_ID, tri_in, cfab_dir=cfab_dir)
    assert tri_res["ok"] is True, tri_res

    # Testing round 1 writes cleanly and keeps v1
    test_in = tmp_path / "testing.json"
    test_in.write_text(json.dumps({"agents": [], "merged": [], "checks": []}), encoding="utf-8")
    test_res = findings.write_testing(RUN_ID, test_in, 1, cfab_dir=cfab_dir)
    assert test_res["ok"] is True, test_res

    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc["schema_version"] == 1

    # Rendering triage decisions must not print "None" for B-2 (missing recommendation)
    rendered = findings.render(doc, "triage-decisions")
    assert "None" not in rendered

    # Finalize and record_outcomes with "file" on B-1
    assert outcomes.write_factory_outcomes(RUN_ID, cfab_dir=cfab_dir)["ok"] is True
    out_in = tmp_path / "out.json"
    out_in.write_text(json.dumps({"by": "cfab-review", "items": [{"id": "B-1", "value": "file", "note": "keep"}]}), encoding="utf-8")
    out_res = outcomes.record_outcomes(RUN_ID, out_in, cfab_dir=cfab_dir)
    assert out_res["ok"] is True, out_res
    doc_final = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc_final["schema_version"] == 1


def test_R7_T5_schemas_and_briefs_document_v2_rules_and_fields() -> None:
    factory_dir = DEPLOY_ROOT / "cfab" / "templates" / "factory"
    f_schema = (factory_dir / "findings-schema.md").read_text(encoding="utf-8")
    t_schema = (factory_dir / "testing-schema.md").read_text(encoding="utf-8")
    checker = (factory_dir / "prompt_templates" / "checker.md").read_text(encoding="utf-8")
    qc = (factory_dir / "prompt_templates" / "qc.md").read_text(encoding="utf-8")
    test_checker = (factory_dir / "prompt_templates" / "test-checker.md").read_text(encoding="utf-8")

    assert "schema_version" in f_schema and "2" in f_schema and "1" in f_schema
    assert "consequence" in f_schema and "symbol" in f_schema
    assert "2" in t_schema or "version 2" in t_schema.lower()

    assert "symbol" in checker and "consequence" in checker and "vulnerability" in checker
    assert "R4, R6 or R8" not in checker
    assert "R6 or R8" in checker
    assert "R4, R6 or R8" not in qc
    assert "defer" in test_checker


def test_R7_T6_route_check_defaults_to_v1_and_supports_v2() -> None:
    chk = {"verdict": "real", "origin": "pre-existing", "impact": "medium"}
    r1 = findings.route_check(chk)
    assert (r1["rule"], r1["route"], r1["decision_type"]) == ("R5", "minor", None)

    r2 = findings.route_check(chk, schema_version=2)
    assert (r2["rule"], r2["route"], r2["decision_type"]) == ("R4", "backlog", None)


def test_R7_T7_v2_drops_even_malformed_r4_recommendation_without_error(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    broken_rec = {"action": "invalid", "priority": "P99"}
    inp = tmp_path / "qc.json"
    inp.write_text(json.dumps(_qc_payload([_merged_entry("M-1", impact="high", recommendation=broken_rec)])), encoding="utf-8")
    res = findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)
    assert res["ok"] is True, res
    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc["items"][0]["recommendation"] is None
    assert findings.validate(doc) == []


def test_R7_T8_v1_missing_r4_rec_accepted_in_triage_and_testing_but_refused_in_qc() -> None:
    base = fx.well_formed()
    # Replace B-1 in qc with recommendation=None -> refused
    qc_bad = json.loads(json.dumps(base))
    for it in qc_bad["items"]:
        if it["id"] == "B-1":
            it["recommendation"] = None
    errs = findings.validate(qc_bad)
    assert any(e["id"] == "B-1" and e["field"] == "recommendation" for e in errs)

    # Triage stage R4 with recommendation=None -> accepted and renders without "None"
    tri_ok = json.loads(json.dumps(base))
    tri_item = fx.item("B-2", "M-9", stage="triage", chk=fx.check("real", "pre-existing", "high"),
                       rule="R4", route="backlog", decision_type="backlog", recommendation=None)
    tri_ok["items"].append(tri_item)
    assert findings.validate(tri_ok) == []
    assert "None" not in findings.render(tri_ok, "triage-decisions")

    # Testing stage R4 with recommendation=None -> accepted
    test_ok = json.loads(json.dumps(base))
    test_item = fx.item("B-3", "M-10", stage="testing", chk=fx.check("real", "pre-existing", "high"),
                        rule="R4", route="backlog", decision_type="backlog", recommendation=None,
                        extra={"round": 1, "testing": None})
    test_ok["items"].append(test_item)
    assert findings.validate(test_ok) == []


def test_R7_T9_optional_fields_omitted_and_enums_match_backlog(tmp_path: Path) -> None:
    cfab_dir, _ = _setup_run(tmp_path)
    inp = tmp_path / "qc.json"
    inp.write_text(json.dumps(_qc_payload([_merged_entry("M-1", impact="medium")])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)["ok"] is True

    sys.path.insert(0, str(CLI_ROOT))
    try:
        from cfab_cli.engine import backlog as bl
        assert findings.TYPES == bl.TYPES
        assert findings.IMPACTS == bl.IMPACTS
    finally:
        sys.path.remove(str(CLI_ROOT))


def test_R7_T10_unknown_version_and_invalid_type_consequence_symbol_refused(tmp_path: Path) -> None:
    # (a) schema_version 3 and 0
    for bad_ver in (0, 3):
        doc = fx.well_formed()
        doc["schema_version"] = bad_ver
        errs = findings.validate(doc)
        assert any(e["field"] == "schema_version" for e in errs), (bad_ver, errs)

    # (b) check.type "chore", (c) check.consequence 123, (d) location.symbol ["bad"]
    cfab_dir, _ = _setup_run(tmp_path)
    for label, entry, expected_field in [
        ("type", _merged_entry("M-1", impact="medium", chk_type="chore"), "check.type"),
        ("consequence", _merged_entry("M-1", impact="medium", consequence=123), "check.consequence"),  # type: ignore[arg-type]
        ("symbol", _merged_entry("M-1", impact="medium", symbol=["bad"]), "location.symbol"),  # type: ignore[arg-type]
    ]:
        inp = tmp_path / f"bad-{label}.json"
        inp.write_text(json.dumps(_qc_payload([entry])), encoding="utf-8")
        res = findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)
        assert res["ok"] is False, (label, res)
        assert any(expected_field in e["field"] for e in res["errors"]), (label, res)


def test_R7_T11_record_outcomes_refuses_file_on_v2_r4_item(tmp_path: Path) -> None:
    cfab_dir, _ = _setup_run(tmp_path)
    inp = tmp_path / "qc.json"
    inp.write_text(json.dumps(_qc_payload([_merged_entry("M-1", impact="high")])), encoding="utf-8")
    assert findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)["ok"] is True

    out_in = tmp_path / "out.json"
    out_in.write_text(json.dumps({"by": "cfab-review", "items": [{"id": "B-1", "value": "file"}]}), encoding="utf-8")
    res = outcomes.record_outcomes(RUN_ID, out_in, cfab_dir=cfab_dir)
    assert res["ok"] is False
    assert any(e["id"] == "B-1" for e in res["errors"])


def test_R7_T13_later_stages_never_mutate_v1_schema_version(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    v1_doc = fx.well_formed()
    v1_doc["run_id"] = RUN_ID
    (run_dir / "findings.json").write_text(json.dumps(v1_doc, indent=2), encoding="utf-8")

    # write_triage
    f1 = tmp_path / "tri.json"
    f1.write_text(json.dumps({"agents": [], "merged": [], "checks": []}), encoding="utf-8")
    assert findings.write_triage(RUN_ID, f1, cfab_dir=cfab_dir)["ok"] is True
    assert json.loads((run_dir / "findings.json").read_text())["schema_version"] == 1

    # write_testing
    assert findings.write_testing(RUN_ID, f1, 1, cfab_dir=cfab_dir)["ok"] is True
    assert json.loads((run_dir / "findings.json").read_text())["schema_version"] == 1

    # add_contract_decision
    f2 = tmp_path / "contract.json"
    f2.write_text(json.dumps({"key": "C-2", "type": "dispute", "stub_id": "R1-T1", "description": "d",
                              "recommendation": fx.rec("contract", "accept", "contract-checker", by="contract checker C-2")}), encoding="utf-8")
    assert findings.add_contract_decision(RUN_ID, f2, cfab_dir=cfab_dir)["ok"] is True
    assert json.loads((run_dir / "findings.json").read_text())["schema_version"] == 1

    # record_outcomes
    f3 = tmp_path / "out.json"
    f3.write_text(json.dumps({"by": "cfab-review", "items": [{"id": "B-1", "value": "dismiss"}]}), encoding="utf-8")
    assert outcomes.record_outcomes(RUN_ID, f3, cfab_dir=cfab_dir)["ok"] is True
    assert json.loads((run_dir / "findings.json").read_text())["schema_version"] == 1


def test_R7_T14_v2_r4_never_raises_qc_status_or_carries_decision_type(tmp_path: Path) -> None:
    cfab_dir, run_dir = _setup_run(tmp_path)
    inp = tmp_path / "qc.json"
    inp.write_text(json.dumps(_qc_payload([_merged_entry("M-1", impact="critical")])), encoding="utf-8")
    res = findings.write_qc(RUN_ID, inp, cfab_dir=cfab_dir)
    assert res["ok"] is True, res
    assert res["qc_status"] == "clean"
    doc = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert doc["items"][0]["decision_type"] is None
    assert findings.derive_qc_status(doc["items"], doc["qc"]["checks"], doc["qc"]["traceability"], schema_version=2) == "clean"
