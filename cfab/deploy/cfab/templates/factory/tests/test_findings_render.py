"""render_findings: QC report Section 4 and the triage report sections, rendered from findings.json."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.findings_fixtures import AT, check, item, rec, triage_state

RUN_ID = "run-0001"
TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
QC_HEADINGS = ["### Triage fixes these (R2, R8)", "### Decisions for the user", "### Backlog proposals", "### Minor list",
               "### Audit list", "### Configured checks and requirements"]
SECTIONS = ["qc", "triage-disposition", "triage-self-check", "triage-decisions", "triage-unresolved", "triage-actions"]


def _document(items, *, lens_waves=1, sweep=None, agents=None, checks=None, triage=None) -> dict:
    return {
        "schema_version": 1, "run_id": RUN_ID, "written_at": AT, "stages": {"qc": AT, "contract": None, "triage": None},
        "qc": {"qc_status": "warnings", "lens_waves": lens_waves,
               "sweep": sweep or {"ran": False, "reason": "no cross_check model configured"},
               "agents": agents or [], "checks": checks or [], "traceability": []},
        "triage": triage, "items": items,
    }


def _r2(item_id, impact="high", finders=("lens-A",), **kwargs):
    return item(item_id, f"M-{item_id}", chk=check("real", "new", impact), rule="R2", route="triage",
                if_unfixed=rec("unresolved", "fix", "checker"), found_by=finders, **kwargs)


def _r3(item_id, **kwargs):
    return item(item_id, f"M-{item_id}", chk=check("real", "new", "low"), rule="R3", route="minor", **kwargs)


def _r1(item_id, **kwargs):
    return item(item_id, f"M-{item_id}", chk=check("rejected", "new", "high"), rule="R1", route="audit", **kwargs)


def _r4(item_id="B-1", **kwargs):
    return item(item_id, f"M-{item_id}", chk=check("real", "pre-existing", "high"), rule="R4", route="backlog",
                decision_type="backlog", recommendation=rec("backlog", "file", "checker", priority="P2"), **kwargs)


def _r6(item_id, why="The RD caps a batch at 500 items", **kwargs):
    recommendation = rec("rd-conflict", "fix", "checker")
    recommendation["why"] = why
    return item(item_id, f"M-{item_id}", chk=check("real", "rd-required", "high"), rule="R6", route="decision",
                decision_type="rd-conflict", recommendation=recommendation, **kwargs)


def _scope(item_id, advice, *, contested=False, title="Scope change"):
    if contested:
        return item(item_id, "S-1", kind="scope", rule="scope-contested", route="decision", decision_type="scope",
                    title=title, recommendation=rec("scope", "remove", "scope-checker"),
                    extra={"qc_advice": advice, "touched_by": []})
    return item(item_id, "S-1", kind="scope", rule="scope-accepted", route="audit", marks=["accepted-automatically"],
                title=title, extra={"qc_advice": advice, "touched_by": []})


def _contract(item_id, contract_type, stub_id):
    titles = {"dispute": f"Dispute on {stub_id}", "uncovered": f"Uncovered stub {stub_id}", "hash": "Contract changed after lock"}
    return item(item_id, f"C-{item_id}", kind="contract", stage="contract", rule="contract", route="decision",
                decision_type="contract", title=titles[contract_type], path=None, line=None,
                recommendation=rec("contract", "accept", "contract-checker"),
                extra={"contract_ref": {"type": contract_type, "stub_id": stub_id}})


def _unresolved(item_id):
    return item(item_id, f"M-{item_id}", chk=check("real", "new", "medium"), rule="R2", route="decision",
                decision_type="unresolved", routed_from="triage", recommendation=rec("unresolved", "defer", "checker"),
                if_unfixed=rec("unresolved", "defer", "checker"), triage=triage_state("attempted_unsuccessful"),
                title=f"Open {item_id}")


def _k(item_id, **kwargs):
    return item(item_id, "K-1", kind="check_failure", rule="check-new", route="triage", title="unit_tests: tests/t.py::x",
                **kwargs)


def _render(mods, capsys, document: dict, section: str, tmp_path: Path) -> str:
    run_dir = tmp_path / "factory" / "runs" / RUN_ID
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "findings.json").write_text(json.dumps(document), encoding="utf-8")
    assert mods.main.main(["render_findings", "--run-id", RUN_ID, "--section", section]) == 0
    return capsys.readouterr().out


def _block(text: str, heading: str) -> str:
    start = text.index(heading) + len(heading)
    rest = text[start:]
    following = [rest.index(h) for h in ("\n### ",) if h in rest]
    return rest[: following[0]] if following else rest


def _item_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- ")]


@pytest.fixture
def render(bookkeeping_modules, fake_cfab, capsys):
    return lambda document, section: _render(bookkeeping_modules, capsys, document, section, fake_cfab)


class TestQcSection:
    def test_R14_T1_fr15_header_states_one_set_and_the_skipped_sweep(self, render) -> None:
        out = render(_document([]), "qc")

        assert out.splitlines()[0] == ("Finding wave: lenses A–D on the lens tier, 1 set(s); sweep: skipped — no cross_check "
                                       "model configured. Every merged finding was checked by its own checker.")

    def test_R14_T2_ac16_header_states_two_sets_and_a_sweep_that_ran(self, render) -> None:
        out = render(_document([], lens_waves=2, sweep={"ran": True, "reason": None}), "qc")

        assert out.splitlines()[0] == ("Finding wave: lenses A–D on the lens tier, 2 set(s); sweep: ran. "
                                       "Every merged finding was checked by its own checker.")

    def test_R14_T3_ac17_tallies_recompute_real_and_rejected(self, render) -> None:
        agents = [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 6, "merged": 2, "real": 9, "rejected": 9}]

        out = render(_document([_r2("F-1"), _r1("F-2")], agents=agents), "qc")

        block = _block(out, "### Agent tallies")
        assert "| Agent | Wave | Reported | Merged into | Real | Rejected |" in block
        assert "| lens-A | 1 | 6 | 2 | 1 | 1 |" in block

    def test_R14_T4_fr29_one_subheading_per_route_in_order(self, render) -> None:
        items = [_r2("F-1"), _r6("F-2"), _r4(), _r3("F-3"), _r1("F-4"), _k("F-5")]

        out = render(_document(items), "qc")

        positions = [out.index(heading) for heading in QC_HEADINGS]
        assert positions == sorted(positions)
        assert all(out.count(heading) == 1 for heading in QC_HEADINGS)

    def test_R14_T5_fr29_finding_line_format(self, render) -> None:
        entry = _r2("F-3", impact="medium", finders=("lens-A", "lens-D"), title="Empty batch dereferences None",
                    path="src/a.py", line=42)
        entry["description"] = "import_batch reads items[0] before the length check"

        out = render(_document([entry]), "qc")

        assert ("- **F-3** · impact medium · origin new · confidence high · found by lens-A, lens-D — Empty batch "
                "dereferences None — `src/a.py:42` — import_batch reads items[0] before the length check") in _item_lines(
            _block(out, "### Triage fixes these (R2, R8)"))

    def test_R14_T6_fr29_human_routed_line_carries_the_recommendation(self, render) -> None:
        out = render(_document([_r6("F-4")]), "qc")

        line = _item_lines(_block(out, "### Decisions for the user"))[0]
        assert "Recommendation: **fix** (high) — The RD caps a batch at 500 items" in line

    def test_R14_T7_fr25_items_rank_by_finder_count_then_impact(self, render) -> None:
        items = [_r2("F-1", "critical"), _r2("F-2", "medium", ("lens-A", "lens-B")), _r2("F-3", "high"), _r2("F-4", "medium")]

        out = render(_document(items), "qc")

        order = [line.split("**")[1] for line in _item_lines(_block(out, "### Triage fixes these (R2, R8)"))]
        assert order == ["F-2", "F-1", "F-3", "F-4"]

    def test_R14_T8_fr34_never_says_info(self, render) -> None:
        items = [_r2("F-1"), _r6("F-2"), _r4(), _r3("F-3"), _r1("F-4"), _k("F-5"), _scope("F-6", "keep")]

        out = render(_document(items), "qc")

        assert "Info" not in out and "Informational" not in out

    def test_R14_T9_ac18_kept_untouched_scope_is_audit_only(self, render) -> None:
        out = render(_document([_scope("F-1", "keep", title="Reformatted the README table")]), "qc")

        audit = _block(out, "### Audit list")
        assert any("Reformatted the README table" in line and "accepted automatically" in line for line in _item_lines(audit))
        assert "Reformatted the README table" not in _block(out, "### Decisions for the user")

    def test_R14_T10_fr27_tracked_scope_notes_the_tracking(self, render) -> None:
        out = render(_document([_scope("F-1", "track", title="Added a retry helper")]), "qc")

        line = next(line for line in _item_lines(_block(out, "### Audit list")) if "Added a retry helper" in line)
        assert "accepted automatically" in line and "track" in line

    def test_R14_T11_fr28_configured_checks_block_lists_outcomes_and_items(self, render) -> None:
        checks = [
            {"check": "unit_tests", "status": "fail", "command": "pytest", "new_failures": ["tests/t.py::x"],
             "pre_existing_failures": [], "base_rerun": "differs"},
            {"check": "lint", "status": "fail", "command": "ruff", "new_failures": [], "pre_existing_failures": ["src/a.py:1: E1"],
             "base_rerun": "identical"},
        ]
        p_item = item("F-6", "P-1", kind="check_failure", chk=check("real", "pre-existing", "medium"), rule="R5",
                      route="minor", marks=["pre-existing"], title="lint: src/a.py:1: E1")
        g_item = item("F-7", "G-1", kind="requirement_gap", rule="requirement-gap", route="triage",
                      title="Requirement 3 is partially met")

        out = render(_document([_k("F-5"), p_item, g_item], checks=checks), "qc")

        block = _block(out, "### Configured checks and requirements")
        assert any("unit_tests" in line and "differs" in line for line in block.splitlines())
        assert any("lint" in line and "identical" in line for line in block.splitlines())
        for item_id in ("F-5", "F-6", "F-7"):
            assert f"**{item_id}**" in block

    def test_R14_T12_fr29_null_line_renders_the_bare_path(self, render) -> None:
        out = render(_document([_r3("F-1", path="docs/guide.md", line=None)]), "qc")

        line = _item_lines(_block(out, "### Minor list"))[0]
        assert "`docs/guide.md`" in line and "None" not in line and "null" not in line

    def test_fr29_empty_routes_render_none(self, render) -> None:
        out = render(_document([]), "qc")

        assert _item_lines(_block(out, "### Minor list")) == ["- None"]

    def test_fr29_only_qc_stage_items_are_rendered(self, render) -> None:
        later = _r2("F-9", title="Self-check finding")
        later["stage"] = "triage"

        out = render(_document([later, _contract("F-8", "hash", None)]), "qc")

        assert "Self-check finding" not in out and "Contract changed after lock" not in out


class TestTriageDisposition:
    ITEMS = staticmethod(lambda: [
        _r2("F-1", triage=triage_state("fixed")), _unresolved("F-2"), _k("F-3", triage=triage_state("fixed")),
        {**_r2("F-7"), "stage": "triage"}, _r3("F-4"), _r4(), _r6("F-5"),
    ])

    def test_R14_T14_fr34_one_row_per_item_routed_to_triage(self, render) -> None:
        out = render(_document(self.ITEMS()), "triage-disposition")

        assert "| ID | Source | Impact | Route | Outcome | Resolution Notes |" in out
        rows = [line for line in out.splitlines() if line.startswith("| ") and not line.startswith("| ID") and "---" not in line]
        assert [row.split("|")[1].strip() for row in rows] == ["F-1", "F-2", "F-3", "F-7"]

    def test_R14_T15_fr34_summary_line_counts_qc_items_not_routed_to_triage(self, render) -> None:
        out = render(_document(self.ITEMS()), "triage-disposition")

        assert "3 QC items not routed to triage — see QC report §4" in out.splitlines()

    def test_fr34_requirement_gaps_and_findings_without_finders_name_their_source(self, render) -> None:
        gap = item("F-1", "G-1", kind="requirement_gap", rule="requirement-gap", route="triage",
                   title="Requirement 3 is partially met")
        lone = _r2("F-2", finders=())

        out = render(_document([gap, lone]), "triage-disposition")

        assert "| F-1 | QC traceability |" in out and "| F-2 | QC |" in out

    def test_fr34_notes_escape_table_pipes(self, render) -> None:
        entry = _r2("F-1", triage={"status": "fixed", "commits": ["abc1234def"], "note": "guarded a|b\nnext"})

        out = render(_document([entry]), "triage-disposition")

        row = next(line for line in out.splitlines() if line.startswith("| F-1"))
        assert "a\\|b" in row and "abc1234" in row and "\n" not in row


class TestTriageSelfCheck:
    def test_R14_T16_fr36_run_line_and_three_subheadings(self, render) -> None:
        items = [{**_r2("F-7", title="Self-check R2"), "stage": "triage"},
                 {**_r1("F-8", title="Self-check refuted"), "stage": "triage"},
                 {**_r3("F-9", title="Self-check minor"), "stage": "triage"}]
        triage = {"triage_status": "partial", "self_check": {"ran": True, "reason": None, "agents": []}}

        out = render(_document(items, triage=triage), "triage-self-check")

        assert "- **Run:** yes" in out.splitlines()
        headings = ["### Confirmed findings & resolution", "### Refuted (Verified False Positives)", "### Not routed to triage"]
        positions = [out.index(heading) for heading in headings]
        assert positions == sorted(positions)
        assert "Self-check refuted" in _block(out, "### Refuted (Verified False Positives)")
        assert "Self-check minor" in _block(out, "### Not routed to triage")
        assert "### Informational (not acted on)" not in out

    def test_fr36_skipped_self_check_says_why(self, render) -> None:
        triage = {"triage_status": "clean", "self_check": {"ran": False, "reason": "triage made no commits", "agents": []}}

        out = render(_document([], triage=triage), "triage-self-check")

        assert "- **Run:** skipped (triage made no commits)" in out.splitlines()
        assert _item_lines(_block(out, "### Confirmed findings & resolution")) == ["- None"]


class TestTriageDecisions:
    ITEMS = staticmethod(lambda: [
        _r6("F-4", title="Batch cap ignored"), _scope("F-8", "remove", contested=True, title="Unplanned export"),
        _contract("F-9", "dispute", "R2-T3"), _r4(title="Retry loop never backs off"), _unresolved("F-2"),
        _r2("F-1", triage=triage_state("fixed")),
    ])

    def test_R14_T17_ac35_decisions_list_exactly_the_four_decision_types(self, render) -> None:
        out = render(_document(self.ITEMS()), "triage-decisions")

        lines = _item_lines(out)
        assert len(lines) == 4
        for item_id in ("F-4", "F-8", "F-9", "B-1"):
            assert sum(f" · {item_id}" in line for line in lines) == 1

    def test_R14_T18_ac35_decision_line_format_with_priority(self, render) -> None:
        backlog = _r4(title="Retry loop never backs off", path="src/retry.py", line=12)
        backlog["recommendation"].update(confidence="medium", why="Present since the base commit")

        out = render(_document([backlog]), "triage-decisions")

        assert _item_lines(out) == ["- **Retry loop never backs off** — backlog · B-1 · `src/retry.py:12` · impact high — "
                                    "Recommendation: **file** (P2) (medium): Present since the base commit"]

    def test_R14_T19_ac35_contract_titles_match_review(self, render) -> None:
        items = [_contract("F-1", "dispute", "R2-T3"), _contract("F-2", "uncovered", "R4-T1"), _contract("F-3", "hash", None)]

        lines = _item_lines(render(_document(items), "triage-decisions"))

        assert [line.split(" —")[0] for line in lines] == [
            "- **Dispute on R2-T3**", "- **Uncovered stub R4-T1**", "- **Contract changed after lock**",
        ]

    def test_R14_T20_ac35_unresolved_lists_exactly_the_unresolved_items(self, render) -> None:
        lines = _item_lines(render(_document(self.ITEMS()), "triage-unresolved"))

        assert len(lines) == 1 and " · F-2" in lines[0]
        assert "Recommendation: **defer** (high): The change breaks the documented import limit." in lines[0]

    @pytest.mark.parametrize("section", ["triage-decisions", "triage-unresolved"])
    def test_R14_T21_ac35_empty_sections_render_none(self, render, section) -> None:
        assert render(_document([_r3("F-1")]), section).strip() == "- None"

    def test_R14_T22_ac35_actions_restate_human_routed_items_decisions_first(self, render) -> None:
        document = _document(self.ITEMS())
        decision_ids = [re.search(r" · ([FB]-\d+)\b", line).group(1) for line in _item_lines(render(document, "triage-decisions"))]

        lines = render(document, "triage-actions").strip().splitlines()

        assert len(lines) == 5
        assert [line.split("Decide ")[1].split(":")[0] for line in lines] == decision_ids + ["F-2"]
        assert all(line.startswith("- [ ] Decide ") for line in lines)
        assert lines[0] == "- [ ] Decide F-4: Batch cap ignored"

    def test_R14_T23_ac35_actions_render_none_without_decisions(self, render) -> None:
        assert render(_document([_r3("F-1")]), "triage-actions").strip() == "- [ ] None"


class TestRenderSafety:
    def test_R14_T24_fr29_rendering_never_changes_the_file(self, bookkeeping_modules, fake_cfab, capsys) -> None:
        document = _document(TestTriageDecisions.ITEMS())
        run_dir = fake_cfab / "factory" / "runs" / RUN_ID
        run_dir.mkdir(parents=True)
        path = run_dir / "findings.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        before = path.read_bytes()

        for section in SECTIONS:
            assert bookkeeping_modules.main.main(["render_findings", "--run-id", RUN_ID, "--section", section]) == 0

        assert path.read_bytes() == before

    def test_R14_T25_fr29_missing_file_exits_0_without_a_traceback(self, fake_cfab) -> None:
        (fake_cfab / "factory" / "runs" / RUN_ID).mkdir(parents=True)
        env = {"PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "CFAB_DIR": str(fake_cfab), "PATH": "/usr/bin:/bin"}

        proc = subprocess.run([sys.executable, "-m", "factory_bookkeeping", "render_findings", "--run-id", RUN_ID,
                               "--section", "qc"], env=env, capture_output=True, text=True, timeout=60)

        assert proc.returncode == 0 and "Traceback" not in proc.stderr
        assert "findings.json" in proc.stdout

    def test_fr29_missing_file_is_reported_in_process(self, bookkeeping_modules, fake_cfab, capsys) -> None:
        assert bookkeeping_modules.main.main(["render_findings", "--run-id", RUN_ID, "--section", "qc"]) == 0

        assert "findings.json is missing or unreadable" in capsys.readouterr().out

    def test_fr29_render_failure_is_reported_not_raised(self, bookkeeping_modules, fake_cfab, capsys, monkeypatch) -> None:
        run_dir = fake_cfab / "factory" / "runs" / RUN_ID
        run_dir.mkdir(parents=True)
        (run_dir / "findings.json").write_text(json.dumps(_document([])), encoding="utf-8")

        def boom(*_a, **_k):
            raise KeyError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.findings, "render", boom)

        assert bookkeeping_modules.main.main(["render_findings", "--run-id", RUN_ID, "--section", "qc"]) == 0
        assert "synthetic" in capsys.readouterr().out
