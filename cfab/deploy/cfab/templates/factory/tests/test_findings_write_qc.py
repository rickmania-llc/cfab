"""write_findings --stage qc and the post_qc cross-check."""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path

import pytest

from tests.findings_fixtures import good_merged, merged, qc_input, r10_t1_input, rec

RUN_ID = "run-0001"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _run_dir(cfab: Path, run_id: str = RUN_ID) -> Path:
    return cfab / "factory" / "runs" / run_id


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="qc", project_name="inventory", project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001", plan_path="/work/plan.md", base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return _run_dir(fake_cfab)


def _input(tmp_path: Path, payload, name: str = "findings-input.json") -> Path:
    path = tmp_path / name
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return path


def _write(mods, capsys, tmp_path, payload, *extra: str, run_id: str = RUN_ID) -> tuple[int, dict]:
    path = _input(tmp_path, payload) if not isinstance(payload, Path) else payload
    rc = mods.main.main(["write_findings", "--run-id", run_id, "--stage", "qc", "--input", str(path), *extra])
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _doc(run_dir: Path) -> dict:
    return json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))


def _by_key(document: dict, key: str) -> dict:
    return next(item for item in document["items"] if item["key"] == key)


def _named(errors: list, *words: str) -> bool:
    return any(all(word in json.dumps(error) for word in words) for error in errors)


class TestQcWrite:
    def test_R10_T1_fr27_writes_routed_items_and_maps_merge_keys(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        rc, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        assert rc == 0 and payload["ok"] is True
        assert payload["ids"] == {"M-1": "F-1", "M-2": "B-1", "M-3": "F-2"}
        assert [item["route"] for item in _doc(run)["items"]] == ["triage", "backlog", "audit"]

    def test_R10_T2_fr29_file_has_two_space_indent_and_trailing_newline(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        text = (run / "findings.json").read_text(encoding="utf-8")
        assert text.endswith("}\n")
        second = text.splitlines()[1]
        assert second.startswith("  ") and not second.startswith("   ")

    def test_R10_T3_fr29_sets_the_top_level_stage_fields(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        document = _doc(run)
        assert document["schema_version"] == 2 and document["run_id"] == RUN_ID
        assert ISO.match(document["written_at"]) and ISO.match(document["stages"]["qc"])
        assert document["stages"]["contract"] is None and document["stages"]["triage"] is None
        assert document["triage"] is None

    def test_R10_T10_fr27_maps_touched_by_keys_to_ids(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        scope = [{"key": "S-1", "title": "Unplanned CSV export", "location": {"path": "src/export.py", "line": None},
                  "qc_advice": "keep", "touched_by": ["M-1"],
                  "recommendation": rec("scope", "keep", "scope-checker", by="scope checker S-1")}]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path,
                            qc_input(merged_items=[good_merged("M-1", "real", "new", "high")], scope=scope))

        item = _by_key(_doc(run), "S-1")
        assert item["touched_by"] == ["F-1"] and item["route"] == "decision"
        assert payload["ids"]["S-1"] == item["id"]

    def test_R10_T12_fr27_new_check_failures_become_k_items(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        checks = [{"check": "unit_tests", "status": "fail", "command": "pytest", "base_rerun": "differs",
                   "new_failures": ["tests/test_a.py::test_x", "tests/test_b.py::test_y"], "pre_existing": []}]

        _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=checks))

        document = _doc(run)
        for key, failure in (("K-1", "tests/test_a.py::test_x"), ("K-2", "tests/test_b.py::test_y")):
            item = _by_key(document, key)
            assert (item["kind"], item["rule"], item["route"], item["check"]) == ("check_failure", "check-new", "triage", None)
            assert failure in item["title"] + item["description"]
        assert _by_key(document, "K-1")["location"]["path"] == "tests/test_a.py"

    def test_R10_T13_fr27_preexisting_failures_become_p_items_routed_by_their_checker(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        p1 = {"key": "P-1", "failure": "src/a.py:3: E501 line too long", "check": {
            **merged("P-1", "real", "pre-existing", "high")["check"],
            "recommendation": rec("backlog", "file", "checker", by="checker P-1", priority="P3")}}
        p2 = {"key": "P-2", "failure": "src/b.py:9: W291 trailing whitespace",
              "check": merged("P-2", "real", "pre-existing", "low")["check"]}
        checks = [{"check": "lint", "status": "fail", "command": "ruff check", "new_failures": [],
                   "base_rerun": "identical", "pre_existing": [p1, p2]}]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=checks))

        document = _doc(run)
        first, second = _by_key(document, "P-1"), _by_key(document, "P-2")
        assert first["route"] == "backlog" and first["id"].startswith("B-")
        assert second["route"] == "minor" and second["marks"] == ["pre-existing"]
        assert first["check"]["checker"] == "checker P-1"
        assert first["location"] == {"path": "src/a.py", "line": 3, "end_line": 3}
        assert document["qc"]["checks"][0]["pre_existing_failures"] == [p1["failure"], p2["failure"]]
        assert payload["qc_status"] == "clean"

    def test_R10_T14_fr27_unmet_requirements_become_g_items(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        trace = [{"requirement": "3", "status": "partially_met", "evidence": "src/a.py:5", "gaps": ["wrong order"]},
                 {"requirement": "4", "status": "met", "evidence": "src/b.py:1"},
                 {"requirement": 5, "status": "not_addressed", "evidence": None, "gaps": ["no export route"]}]

        _write(bookkeeping_modules, capsys, tmp_path, qc_input(traceability=trace))

        gaps = [item for item in _doc(run)["items"] if item["kind"] == "requirement_gap"]
        assert [(item["key"], item["rule"], item["route"]) for item in gaps] == [
            ("G-1", "requirement-gap", "triage"), ("G-2", "requirement-gap", "triage"),
        ]
        assert "3" in gaps[0]["title"] and "5" in gaps[1]["title"]
        assert gaps[0]["location"]["path"] == "src/a.py" and gaps[1]["location"]["path"] is None

    def test_R10_T15_fr28_prints_qc_status_and_counts_by_route(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        assert payload["qc_status"] == _doc(run)["qc"]["qc_status"] == "warnings"
        counts = payload["counts_by_route"]
        assert (counts["triage"], counts["backlog"], counts["audit"]) == (1, 1, 1)
        assert sum(counts.values()) == 3

    def test_R10_T16_fr29_computes_each_lens_tally(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = qc_input(
            merged_items=[good_merged("M-1", "real", "new", "high"),
                          good_merged("M-2", "real", "pre-existing", "high", found_by=("lens-B",)),
                          good_merged("M-3", "rejected", "new", "medium")],
            agents=[{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 6}],
        )

        _write(bookkeeping_modules, capsys, tmp_path, payload)

        assert _doc(run)["qc"]["agents"] == [
            {"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 6, "merged": 2, "real": 1, "rejected": 1},
        ]

    def test_R10_T17_fr29_a_second_qc_write_replaces_the_file(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())
        document = _doc(run)
        document["items"].append({"id": "F-9", "key": "C-1", "stage": "contract", "kind": "contract"})
        (run / "findings.json").write_text(json.dumps(document), encoding="utf-8")

        _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[good_merged("M-1", "real", "new", "low")]))

        items = _doc(run)["items"]
        assert [(item["key"], item["route"]) for item in items] == [("M-1", "minor")]

    def test_R10_T20_fr28_nothing_found_writes_an_empty_clean_file(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input())

        assert payload["ok"] is True and payload["qc_status"] == "clean"
        assert _doc(run)["items"] == []

    def test_fr29_sweep_tallies_and_wave_2_agents_are_kept(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = qc_input(
            merged_items=[good_merged("M-1", "real", "new", "high", found_by=("lens-A2", "sweep"))],
            agents=[{"agent": "lens-A2", "kind": "lens", "wave": 2, "reported": 1},
                    {"agent": "sweep", "kind": "cross_check", "wave": 1, "reported": 2}],
            lens_waves=2,
        )
        payload["sweep"] = {"ran": True, "reason": None}

        _write(bookkeeping_modules, capsys, tmp_path, payload)

        document = _doc(run)
        assert document["qc"]["lens_waves"] == 2 and document["qc"]["sweep"]["ran"] is True
        assert [(a["agent"], a["merged"], a["real"]) for a in document["qc"]["agents"]] == [("lens-A2", 1, 1), ("sweep", 1, 1)]

    def test_fr27_a_checker_recommendation_off_its_route_is_dropped(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entry = good_merged("M-1", "real", "new", "low")
        entry["check"]["recommendation"] = rec("rd-conflict", "fix", "checker")
        entry["check"]["if_unfixed"] = rec("unresolved", "fix", "checker")

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        item = _doc(run)["items"][0]
        assert payload["ok"] is True
        assert item["recommendation"] is None and item["if_unfixed"] is None

    def test_fr27_contested_scope_without_a_recommendation_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        scope = [{"key": "S-1", "title": "Unplanned export", "location": {"path": "src/export.py"},
                  "qc_advice": "remove", "touched_by": [], "recommendation": None}]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(scope=scope))

        assert payload["ok"] is False and _named(payload["errors"], "S-1", "recommendation")

    def test_fr27_accepted_scope_drops_a_supplied_recommendation(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        scope = [{"key": "S-1", "title": "Helper rename", "location": {"path": "src/util.py"}, "qc_advice": "track",
                  "touched_by": [], "recommendation": rec("scope", "keep", "scope-checker", by="scope checker S-1")}]

        _write(bookkeeping_modules, capsys, tmp_path, qc_input(scope=scope))

        item = _by_key(_doc(run), "S-1")
        assert item["route"] == "audit" and item["recommendation"] is None and item["qc_advice"] == "track"


class TestQcWriteRejects:
    def _assert_rejected(self, payload: dict, run: Path, *words: str) -> None:
        assert payload["ok"] is False
        if words:
            assert _named(payload["errors"], *words), payload["errors"]
        assert not (run / "findings.json").exists()

    def test_R10_T4_ac13_merged_finding_without_a_check_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entry = good_merged("M-1", "real", "new", "high")
        del entry["check"]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        self._assert_rejected(payload, run, "M-1", "check")

    def test_R10_T5_fr26_r2_record_without_if_unfixed_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[merged("M-1", "real", "new", "high")]))

        self._assert_rejected(payload, run, "M-1", "if_unfixed")

    def test_R10_T6_fr26_r4_record_without_a_recommendation_is_accepted_in_v2_and_rejected_in_v1(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path,
                            qc_input(merged_items=[merged("M-1", "real", "pre-existing", "critical")]))
        assert payload["ok"] is True
        doc = _doc(run)
        assert doc["items"][0]["rule"] == "R4" and doc["items"][0]["recommendation"] is None

        # v1 documents still reject a QC-stage R4 item lacking a recommendation.
        from tests.findings_fixtures import well_formed
        v1 = well_formed()
        for it in v1["items"]:
            if it["id"] == "B-1":
                it["recommendation"] = None
        errs = bookkeeping_modules.findings.validate(v1)
        assert any(e["id"] == "B-1" and e["field"] == "recommendation" for e in errs)

    def test_R10_T7_fr26_r6_record_without_a_recommendation_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path,
                            qc_input(merged_items=[merged("M-1", "real", "rd-required", "medium")]))

        self._assert_rejected(payload, run, "M-1", "recommendation")

    def test_R10_T8_fr27_input_claiming_another_route_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entry = good_merged("M-1", "real", "new", "high")
        entry["route"] = "minor"

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        self._assert_rejected(payload, run, "M-1", "route")

    def test_R10_T9_fr33_rejected_write_keeps_the_prior_file(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())
        before = (run / "findings.json").read_bytes()
        entry = good_merged("M-1", "real", "new", "high")
        del entry["check"]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        assert payload["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_R10_T11_fr27_touched_by_naming_no_merged_finding_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        scope = [{"key": "S-1", "title": "Export", "location": {"path": "src/export.py"}, "qc_advice": "keep",
                  "touched_by": ["M-9"], "recommendation": None}]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(scope=scope))

        self._assert_rejected(payload, run, "S-1", "M-9")

    def test_R10_T19_fr33_lock_timeout_writes_nothing(self, bookkeeping_modules, run, tmp_path, capsys, monkeypatch) -> None:
        @contextlib.contextmanager
        def timed_out(target, **kwargs):
            yield False

        monkeypatch.setattr(bookkeeping_modules.findings, "acquire_advisory_lock", timed_out)

        rc, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        assert rc == 0
        self._assert_rejected(payload, run)

    @pytest.mark.parametrize("payload_text", [None, "{", json.dumps({**qc_input(), "merged": {"M-1": {}}})])
    def test_R10_T21_fr33_unreadable_or_wrong_shaped_input_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys, payload_text) -> None:
        path = tmp_path / "input.json"
        if payload_text is not None:
            path.write_text(payload_text, encoding="utf-8")

        rc, payload = _write(bookkeeping_modules, capsys, tmp_path, path)

        assert rc == 0
        self._assert_rejected(payload, run)

    def test_R10_T22_fr33_merge_key_used_twice_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entries = [good_merged("M-1", "real", "new", "high"), good_merged("M-1", "real", "new", "low")]

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=entries))

        self._assert_rejected(payload, run, "M-1")

    @pytest.mark.parametrize(
        "mutate,word",
        [
            (lambda p: p.update(lens_waves=3), "lens_waves"),
            (lambda p: p.update(sweep=None), "sweep"),
            (lambda p: p.update(agents=[{"agent": "lens-A", "kind": "skeptic", "wave": 1, "reported": 1}]), "agents"),
            (lambda p: p.update(agents="lens-A"), "agents"),
            (lambda p: p.update(scope=[{"key": "S-1", "title": "x", "qc_advice": "drop", "touched_by": []}]), "qc_advice"),
            (lambda p: p.update(scope=["S-1"]), "scope"),
            (lambda p: p.update(checks=[{"check": "style", "status": "fail", "new_failures": [], "base_rerun": "identical"}]), "check"),
            (lambda p: p.update(checks=[{"check": "lint", "status": "fail", "new_failures": "x", "base_rerun": "identical"}]), "new_failures"),
            (lambda p: p.update(checks=[{"check": "lint", "status": "fail", "new_failures": [], "base_rerun": "identical",
                                         "pre_existing": [{"key": "P-1", "failure": "x"}]}]), "P-1"),
            (lambda p: p.update(checks=["lint"]), "checks"),
            (lambda p: p.update(traceability=[{"requirement": "1", "status": "done"}]), "traceability"),
            (lambda p: p.update(traceability=["1"]), "traceability"),
            (lambda p: p.update(merged=[{**good_merged("M-1", "real", "new", "high"), "title": ""}]), "title"),
            (lambda p: p.update(merged=[{**good_merged("M-1", "real", "new", "high"), "found_by": "lens-A"}]), "found_by"),
            (lambda p: p.update(merged=["M-1"]), "merged"),
            (lambda p: p.update(merged=[{**good_merged("M-1", "real", "new", "high"), "key": ""}]), "key"),
            (lambda p: p["merged"][0]["check"].update(evidence="none"), "evidence"),
            (lambda p: p["merged"][0]["check"].update(verdict="maybe"), "verdict"),
            (lambda p: p.update(scope=[{"key": "S-1", "title": "x", "qc_advice": "keep", "touched_by": "M-1"}]), "touched_by"),
            (lambda p: p.update(checks=[{"check": "lint", "status": "fail", "new_failures": [], "base_rerun": "identical",
                                         "pre_existing": "P-1"}]), "pre_existing"),
            (lambda p: p.update(checks=[{"check": "lint", "status": "fail", "new_failures": [], "base_rerun": "identical",
                                         "pre_existing": ["P-1"]}]), "pre_existing[0]"),
            (lambda p: p.update(agents=[{"kind": "lens"}]), "agents[0]"),
        ],
    )
    def test_fr33_malformed_input_parts_are_named(self, bookkeeping_modules, run, tmp_path, capsys, mutate, word) -> None:
        payload = qc_input(merged_items=[good_merged("M-1", "real", "new", "high")])
        mutate(payload)

        _, result = _write(bookkeeping_modules, capsys, tmp_path, payload)

        self._assert_rejected(result, run, word)

    def test_fr33_input_that_is_not_an_object_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, "[1, 2]")

        self._assert_rejected(payload, run, "input")

    def test_fr33_an_unexpected_build_error_is_reported_not_raised(self, bookkeeping_modules, run, tmp_path, capsys, monkeypatch) -> None:
        def boom(*_a, **_k):
            raise KeyError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.findings, "_qc_document", boom)

        rc, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        assert rc == 0
        self._assert_rejected(payload, run, "synthetic")

    def test_fr33_a_run_that_does_not_exist_is_rejected(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input(), run_id="run-missing")

        assert payload["ok"] is False
        assert not _run_dir(fake_cfab, "run-missing").exists()

    def test_fr33_a_document_the_validator_rejects_is_not_written(self, bookkeeping_modules, run, tmp_path, capsys, monkeypatch) -> None:
        monkeypatch.setattr(bookkeeping_modules.findings, "validate",
                            lambda document: [{"id": None, "field": "x", "message": "synthetic"}])

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, r10_t1_input())

        self._assert_rejected(payload, run, "synthetic")


class TestPostQcCrossCheck:
    def _seed(self, run: Path, heading: str, findings_text: str | None) -> None:
        (run / "qc-report.md").write_text(f"# QC Report\n\n## Verdict: {heading}\n", encoding="utf-8")
        if findings_text is not None:
            (run / "findings.json").write_text(findings_text, encoding="utf-8")

    def _post_qc(self, mods, capsys) -> dict:
        assert mods.main.main(["post_qc", "--run-id", RUN_ID, "--plan-path", "/work/plan.md"]) == 0
        return json.loads(capsys.readouterr().out.strip())

    def _state(self, run: Path) -> dict:
        return json.loads((run / "run-state.json").read_text(encoding="utf-8"))

    def test_R10_T23_fr29_matching_heading_records_nothing(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "warnings", json.dumps({"qc": {"qc_status": "warnings"}}))

        self._post_qc(bookkeeping_modules, capsys)

        data = self._state(run)
        assert data["qc_status"] == "warnings" and "qc_verdict_mismatch" not in data

    def test_R10_T24_ac17_disagreeing_heading_records_a_mismatch(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "clean", json.dumps({"qc": {"qc_status": "blockers"}}))

        self._post_qc(bookkeeping_modules, capsys)

        data = self._state(run)
        assert data["qc_verdict_mismatch"] == {"report": "clean", "findings": "blockers"}
        assert data["qc_status"] == "clean"

    def test_R10_T25_fr29_no_findings_file_records_nothing(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "clean", None)

        self._post_qc(bookkeeping_modules, capsys)

        data = self._state(run)
        assert data["qc_status"] == "clean" and "qc_verdict_mismatch" not in data

    def test_R10_T26_fr29_post_qc_never_edits_either_file(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "clean", json.dumps({"qc": {"qc_status": "blockers"}}))
        before = {name: (run / name).read_bytes() for name in ("qc-report.md", "findings.json")}

        self._post_qc(bookkeeping_modules, capsys)

        assert {name: (run / name).read_bytes() for name in before} == before

    def test_R10_T27_fr29_unreadable_findings_file_is_tolerated(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "warnings", "{")

        payload = self._post_qc(bookkeeping_modules, capsys)

        assert payload["ok"] is True and payload["qc_status"] == "warnings"
        assert "qc_verdict_mismatch" not in self._state(run)

    def test_fr29_a_report_without_a_heading_is_a_mismatch(self, bookkeeping_modules, run, capsys) -> None:
        (run / "qc-report.md").write_text("# QC Report\n\nno verdict here\n", encoding="utf-8")
        (run / "findings.json").write_text(json.dumps({"qc": {"qc_status": "warnings"}}), encoding="utf-8")

        payload = self._post_qc(bookkeeping_modules, capsys)

        assert payload["qc_status"] is None
        assert self._state(run)["qc_verdict_mismatch"] == {"report": None, "findings": "warnings"}

    def test_fr29_a_later_match_clears_an_earlier_mismatch(self, bookkeeping_modules, run, capsys) -> None:
        self._seed(run, "clean", json.dumps({"qc": {"qc_status": "blockers"}}))
        self._post_qc(bookkeeping_modules, capsys)
        self._seed(run, "blockers", None)

        self._post_qc(bookkeeping_modules, capsys)

        assert self._state(run)["qc_verdict_mismatch"] is None


def _crash(base_rerun: str, **extra) -> dict:
    return {"check": "unit_tests", "status": "crashed", "command": "pytest -q", "new_failures": [],
            "base_rerun": base_rerun, "pre_existing": [], **extra}


class TestChecksWithoutAFailureIdentity:
    @pytest.mark.parametrize("base_rerun", ["differs", "crashed", "not_run"])
    def test_fr28_a_blocking_crash_becomes_a_k_item_routed_to_triage(self, bookkeeping_modules, run, tmp_path, capsys, base_rerun) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=[_crash(base_rerun)]))

        assert payload["ok"] is True and payload["qc_status"] == "blockers"
        assert payload["counts_by_route"]["triage"] == 1
        item = _by_key(_doc(run), "K-1")
        assert (item["kind"], item["rule"], item["route"], item["check"]) == ("check_failure", "check-new", "triage", None)
        assert item["title"] == "unit_tests: crashed" and "pytest -q" in item["description"]
        assert payload["ids"]["K-1"] == item["id"]

    def test_fr28_a_crash_with_named_failures_gets_no_extra_item(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        check = _crash("differs", new_failures=["tests/test_a.py::test_x"])

        _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=[check]))

        assert [item["key"] for item in _doc(run)["items"] if item["kind"] == "check_failure"] == ["K-1"]
        assert _by_key(_doc(run), "K-1")["title"] == "unit_tests: tests/test_a.py::test_x"

    def test_fr28_a_crash_repeated_identically_on_base_adds_no_item(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=[_crash("identical")]))

        assert payload["ok"] is True and payload["qc_status"] == "clean"
        assert not [item for item in _doc(run)["items"] if item["kind"] == "check_failure"]

    @pytest.mark.parametrize("base_rerun,with_pre_existing", [
        ("differs", False), ("identical", False), ("not_run", False), ("differs", True),
    ])
    def test_fr28_a_failing_check_that_names_no_new_failure_is_rejected(
        self, bookkeeping_modules, run, tmp_path, capsys, base_rerun, with_pre_existing
    ) -> None:
        pre = {"key": "P-1", "failure": "src/a.py:3: E501 line too long",
               "check": merged("P-1", "real", "pre-existing", "low")["check"]}
        check = {"check": "lint", "status": "fail", "command": "ruff", "new_failures": [], "base_rerun": base_rerun,
                 "pre_existing": [pre] if with_pre_existing else []}

        _, payload = _write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=[check]))

        assert payload["ok"] is False
        assert _named(payload["errors"], "checks[0].new_failures"), payload["errors"]
        assert not (run / "findings.json").exists()
