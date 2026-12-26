"""Replayed cases in the testing results: how a case was run, its spec, and what a replay may claim."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_test_results import (
    RUN_ID, _add_round_fix, _bug, _case, _case_of, _evidence, _input, _report_results, _result, _results,
    _results_doc, _seed_run, _six_results, _validate, _write, _write_doc,
)

SEVEN = tuple((number, "P1", "#3", "new", None) for number in range(1, 8))
SPEC_TEXT = b"test('M-4', async () => {});\n"
RESULTS_BEFORE = Path(__file__).resolve().parent / "fixtures" / "results-before-replays.json"
ZEROS = "0" * 64
REPORT_BEFORE_SHA256 = "b38ae1d12c8acd9e217f5f9bc68a3f529c7d51aaa830ee36be5887efa441a75b"


def _spec_file(run_dir: Path, case_id: str = "M-4", data: bytes = SPEC_TEXT) -> str:
    target = run_dir / "specs" / f"{case_id}.spec.ts"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _spec(sha256: str, case_id: str = "M-4", verdict: str = "confirmed", **fields) -> dict:
    return {"path": f"specs/{case_id}.spec.ts", "look": [],
            "check": {"verdict": verdict, "by": f"test checker spec {case_id}", "why": "asserts every result",
                      "sha256": sha256}, **fields}


def _replay(run_dir: Path, case_id: str = "M-4", shot: str = "p2-01-saved.png", **fields) -> dict:
    return {**_result(run_dir, case_id, "pass", shot=shot), "method": "replay", "observed": "Saved row listed", **fields}


def _manual(run_dir: Path, case_id: str = "M-4", result: str = "pass", **fields) -> dict:
    return _result(run_dir, case_id, result, **{"method": "manual", **fields})


def _bytes(run_dir: Path) -> dict[str, bytes]:
    return {str(path.relative_to(run_dir)): path.read_bytes() for path in run_dir.rglob("*")
            if path.is_file() and "evidence/M-" not in str(path) and not path.name.endswith(".lock")}


@pytest.fixture
def run(bookkeeping_modules, capsys, tmp_path, fake_cfab):
    """A locked run of seven cases with a writer that returns the command's answer."""

    class Run:
        mods = bookkeeping_modules
        dir = _seed_run(bookkeeping_modules, fake_cfab, cases=SEVEN)

        def write(self, stage: str, *cases: dict, review: bool = False, **extra) -> dict:
            return _write(self.mods, capsys, tmp_path, stage, _input(cases, **extra), review=review)

        def record_pass(self, spec: dict | None = None, case_id: str = "M-4", **fields) -> None:
            entry = _manual(self.dir, case_id, **fields)
            if spec is not None:
                entry["spec"] = spec
            assert self.write("initial", entry)["ok"] is True

        def record_confirmed(self) -> dict:
            spec = _spec(_spec_file(self.dir))
            self.record_pass(spec)
            return spec

        def refused(self, prefix: str, stage: str, *cases: dict, review: bool = False, case_id: str = "M-4") -> None:
            before = _bytes(self.dir)
            output = self.write(stage, *cases, review=review)
            assert output["ok"] is False
            assert any(e["id"] == case_id and e["message"].startswith(prefix) for e in output["errors"]), output
            assert _bytes(self.dir) == before

        def shape_refused(self, word: str, **fields) -> None:
            output = self.write("initial", _manual(self.dir, **fields))
            assert output["ok"] is False
            assert any(e["id"] == "M-4" and word in e["field"] for e in output["errors"]), output
            assert not (self.dir / "e2e-results.json").exists()

    return Run()


def _rerun_case(run_dir: Path, case_id: str) -> dict:
    document = json.loads((run_dir / "review-reruns.json").read_text(encoding="utf-8"))
    return next(case for case in document["reruns"][-1]["cases"] if case["id"] == case_id)


class TestOldResultsStayValid:
    def _replayed(self, run) -> None:
        run.record_confirmed()
        assert run.write("final", _replay(run.dir))["ok"] is True

    def test_R5_T39_a_spec_change_does_not_block_a_later_write(self, run) -> None:
        self._replayed(run)
        _spec_file(run.dir, data=b"edited\n")

        assert run.write("final", _manual(run.dir, "M-7"))["ok"] is True
        assert (_case_of(run.dir, "M-4")["result"], _case_of(run.dir, "M-4")["method"]) == ("pass", "replay")

    def test_R5_T40_a_deleted_spec_does_not_block_finalize(self, run) -> None:
        run.record_confirmed()
        others = [_manual(run.dir, f"M-{number}", shot="p2-01-ok.png") for number in (1, 2, 3, 5, 6, 7)]
        assert run.write("final", _replay(run.dir), *others)["ok"] is True
        (run.dir / "specs" / "M-4.spec.ts").unlink()

        result = run.mods.testing.finalize_results(RUN_ID)

        assert result["ok"] is True and result["errors"] == []
        assert result["test_status"] == "pass"

    def test_R5_T41_a_mirrored_file_validates_without_specs(self, run, capsys, tmp_path) -> None:
        self._replayed(run)
        mirror = tmp_path / "mirror"
        shutil.copytree(run.dir / "evidence", mirror / "evidence")
        shutil.copy(run.dir / "e2e-results.json", mirror)

        assert _validate(run.mods, capsys, mirror / "e2e-results.json") == (0, {"ok": True, "errors": []})

    def test_R5_T49_a_file_without_the_new_fields_validates_and_renders_as_before(
        self, bookkeeping_modules, capsys, tmp_path
    ) -> None:
        document = _report_results()
        for case in document["cases"]:
            assert "method" not in case and "spec" not in case
            for path in case["evidence"]:
                _evidence(tmp_path, path)

        assert _validate(bookkeeping_modules, capsys, _write_doc(tmp_path, document))[0] == 0
        report = bookkeeping_modules.testing.render_test_report(document)
        assert hashlib.sha256(report.encode("utf-8")).hexdigest() == REPORT_BEFORE_SHA256


class TestAccepted:
    def test_R5_T1_a_manual_pass_records_its_confirmed_spec(self, run) -> None:
        spec = run.record_confirmed()

        assert _case_of(run.dir, "M-4")["method"] == "manual"
        assert _case_of(run.dir, "M-4")["spec"] == spec

    def test_R5_T2_a_later_replay_uses_the_recorded_spec(self, run) -> None:
        spec = run.record_confirmed()

        output = run.write("final", _replay(run.dir))

        assert output["ok"] is True, output
        assert (_case_of(run.dir, "M-4")["method"], _case_of(run.dir, "M-4")["spec"]) == ("replay", spec)

    def test_R5_T3_a_replay_with_its_spec_in_the_same_input(self, run) -> None:
        spec = _spec(_spec_file(run.dir))

        assert run.write("initial", _replay(run.dir, shot="p1-01-saved.png", spec=spec))["ok"] is True
        assert _case_of(run.dir, "M-4")["method"] == "replay"

    def test_R5_T4_a_case_records_why_it_has_no_spec(self, run) -> None:
        spec = {"path": None, "reason": "a person has to listen to the audio"}

        run.record_pass(spec)

        assert _case_of(run.dir, "M-4")["spec"] == spec

    def test_R5_T5_a_valid_replay_in_review(self, run) -> None:
        run.record_confirmed()
        before = (run.dir / "e2e-results.json").read_bytes()

        output = run.write("final", _replay(run.dir, shot="r1-01-saved.png"), review=True)

        assert output["ok"] is True, output
        assert _rerun_case(run.dir, "M-4")["method"] == "replay"
        assert (run.dir / "e2e-results.json").read_bytes() == before

    def test_fr12_a_review_replay_uses_a_spec_checked_in_an_earlier_rerun(self, run) -> None:
        run.record_pass()
        spec = _spec(_spec_file(run.dir))
        assert run.write("final", _manual(run.dir, spec=spec), review=True)["ok"] is True

        assert run.write("final", _replay(run.dir, shot="r2-01-saved.png"), review=True)["ok"] is True

    def test_R5_T6_a_rerun_stores_a_spec_only_when_given(self, run) -> None:
        spec = _spec(_spec_file(run.dir))

        assert run.write("final", _manual(run.dir, spec=spec), _manual(run.dir, "M-7"), review=True)["ok"] is True

        assert _rerun_case(run.dir, "M-4")["spec"] == spec
        assert "spec" not in _rerun_case(run.dir, "M-7")

    def test_R5_T7_a_replayed_pass_after_a_fix_round_is_fixed(self, run) -> None:
        spec = _spec(_spec_file(run.dir))
        assert run.write("initial", _bug(run.dir, "M-4", method="manual", spec=spec))["ok"] is True
        _add_round_fix(run.dir)

        assert run.write("round-1", _replay(run.dir))["ok"] is True

        case = _case_of(run.dir, "M-4")
        assert (case["result"], case["fixed_in_round"], case["method"]) == ("pass", 1, "replay")


class TestReplayRefusals:
    def test_R5_T8_anything_but_a_pass_is_refused_in_the_phase(self, run) -> None:
        run.record_confirmed()
        deferred = {"reason": "needs SMS", "human_action": "enter code"}

        for fields in ({"result": "fail"}, {"result": "flaky"}, {"result": "deferred", "deferred": deferred}):
            run.refused("replay_not_pass", "final", _replay(run.dir, **fields))

    def test_R5_T9_anything_but_a_pass_is_refused_in_review(self, run) -> None:
        run.record_confirmed()

        run.refused("replay_not_pass", "final", _replay(run.dir, shot="r1-01-saved.png", result="fail"), review=True)

    def test_R5_T10_no_observation_is_refused_in_the_phase(self, run) -> None:
        run.record_confirmed()
        missing = _replay(run.dir)
        del missing["observed"]

        for entry in (*(_replay(run.dir, observed=value) for value in ("", "   ", None)), missing):
            run.refused("replay_unobserved", "final", entry)

    def test_R5_T11_no_observation_is_refused_in_review(self, run) -> None:
        run.record_confirmed()

        run.refused("replay_unobserved", "final", _replay(run.dir, shot="r1-01-saved.png", observed=""), review=True)

    def test_R5_T12_a_screenshot_from_an_earlier_pass_is_refused(self, run) -> None:
        run.record_confirmed()

        run.refused("stale_evidence", "final", _replay(run.dir, shot="p1-01-saved.png"))

    def test_R5_T13_a_phase_screenshot_is_refused_in_review(self, run) -> None:
        run.record_confirmed()

        run.refused("stale_evidence", "final", _replay(run.dir), review=True)
        assert not (run.dir / "review-reruns.json").exists()

    def _with_evidence(self, run, *paths: str) -> dict:
        return _replay(run.dir, evidence=[_evidence(run.dir, path) for path in paths])

    def test_R5_T14_a_screenshot_in_another_cases_folder_is_refused(self, run) -> None:
        run.record_confirmed()

        run.refused("stale_evidence", "final", self._with_evidence(run, "evidence/M-7/p2-01-saved.png"))

    def test_R5_T15_the_pass_number_is_compared_whole(self, run) -> None:
        run.record_confirmed()

        run.refused("stale_evidence", "final", self._with_evidence(run, "evidence/M-4/p21-01-saved.png"))

    def test_R5_T16_a_fresh_text_file_is_no_screenshot(self, run) -> None:
        run.record_confirmed()

        run.refused("stale_evidence", "final", self._with_evidence(
            run, "evidence/M-4/p2-01-saved.txt", "evidence/M-4/p1-01-saved.png"))

    def test_R5_T17_a_zero_padded_folder_is_the_cases_own(self, run) -> None:
        run.record_confirmed()

        assert run.write("final", self._with_evidence(run, "evidence/M-004/p2-01-saved.png"))["ok"] is True

    def test_R5_T18_one_fresh_screenshot_is_enough(self, run) -> None:
        run.record_confirmed()

        assert run.write("final", self._with_evidence(
            run, "evidence/M-4/p1-01-saved.png", "evidence/M-4/p2-01-saved.png"))["ok"] is True

    @pytest.mark.parametrize("stored", ["absent", "reason", "rejected"])
    def test_R5_T19_no_usable_spec_is_refused_in_the_phase(self, run, stored) -> None:
        sha256 = _spec_file(run.dir)
        run.record_pass({"absent": None, "reason": {"path": None, "reason": "needs a phone"},
                         "rejected": _spec(sha256, verdict="rejected")}[stored])

        run.refused("unchecked_spec", "final", _replay(run.dir))

    def test_R5_T20_no_usable_spec_is_refused_in_review(self, run) -> None:
        run.record_pass()

        run.refused("unchecked_spec", "final", _replay(run.dir, shot="r1-01-saved.png"), review=True)
        assert not (run.dir / "review-reruns.json").exists()

    def test_R5_T21_a_rejected_spec_in_the_input_overrides_the_stored_one(self, run) -> None:
        spec = run.record_confirmed()

        run.refused("unchecked_spec", "final",
                    _replay(run.dir, spec=_spec(spec["check"]["sha256"], verdict="rejected")))

    def test_R5_T22_a_spec_edited_after_its_check_is_refused(self, run) -> None:
        run.record_confirmed()
        _spec_file(run.dir, data=SPEC_TEXT + b"x")

        run.refused("unchecked_spec", "final", _replay(run.dir))

    def test_R5_T23_a_new_check_of_the_edited_spec_is_accepted(self, run) -> None:
        run.record_confirmed()
        sha256 = _spec_file(run.dir, data=SPEC_TEXT + b"x")

        assert run.write("final", _replay(run.dir, spec=_spec(sha256)))["ok"] is True
        assert _case_of(run.dir, "M-4")["spec"]["check"]["sha256"] == sha256


class TestCheckedFile:
    def test_R5_T24_another_files_hash_is_refused_for_a_manual_result(self, run) -> None:
        run.record_pass()
        _spec_file(run.dir)

        run.refused("unchecked_spec", "final", _manual(run.dir, spec=_spec(ZEROS)))

    def test_R5_T25_another_files_hash_is_refused_in_review(self, run) -> None:
        run.record_pass()
        _spec_file(run.dir)
        assert run.write("final", _manual(run.dir, "M-7"), review=True)["ok"] is True

        run.refused("unchecked_spec", "final", _manual(run.dir, spec=_spec(ZEROS)), review=True)

    def test_R5_T26_a_missing_file_is_refused(self, run) -> None:
        run.refused("unchecked_spec", "initial",
                    _bug(run.dir, "M-4", method="manual", spec=_spec(hashlib.sha256(SPEC_TEXT).hexdigest())))

    def test_R5_T27_a_symlinked_spec_is_refused(self, run, tmp_path) -> None:
        real = tmp_path / "real.spec.ts"
        real.write_bytes(SPEC_TEXT)
        (run.dir / "specs").mkdir()
        (run.dir / "specs" / "M-4.spec.ts").symlink_to(real)

        run.refused("unchecked_spec", "initial",
                    _manual(run.dir, spec=_spec(hashlib.sha256(SPEC_TEXT).hexdigest())))

    def test_fr10_a_symlinked_specs_folder_is_refused(self, run, tmp_path) -> None:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "M-4.spec.ts").write_bytes(SPEC_TEXT)
        (run.dir / "specs").symlink_to(elsewhere)

        run.refused("unchecked_spec", "initial",
                    _manual(run.dir, spec=_spec(hashlib.sha256(SPEC_TEXT).hexdigest())))

    def test_R5_T28_a_rejected_check_is_recorded_without_comparing(self, run) -> None:
        _spec_file(run.dir)

        run.record_pass(_spec(ZEROS, verdict="rejected"))

        assert _case_of(run.dir, "M-4")["spec"]["check"]["verdict"] == "rejected"

    def test_R5_T38_one_refused_case_keeps_the_others_out(self, run) -> None:
        run.record_pass()

        run.refused("unchecked_spec", "final", _manual(run.dir, "M-1"), _replay(run.dir))
        assert [case["id"] for case in _results_doc(run.dir)["cases"]] == ["M-4"]


class TestShape:
    def test_R5_T29_an_unknown_method(self, run) -> None:
        run.shape_refused("method", method="auto")

    def test_R5_T30_a_path_without_a_look_list(self, run) -> None:
        spec = _spec(_spec_file(run.dir))
        del spec["look"]

        run.shape_refused("look", spec=spec)

    @pytest.mark.parametrize("path", [
        "M-4.spec.ts", "specs/sub/M-4.spec.ts", "specs/../M-4.spec.ts", "/tmp/specs/M-4.spec.ts", "specs/M-5.spec.ts",
        "specs/M-44.spec.ts", "specs/M-004.spec.ts", "specs/M-4",
    ])
    def test_R5_T31_a_path_that_is_not_the_cases_own(self, run, path) -> None:
        run.shape_refused("spec.path", spec=_spec(_spec_file(run.dir), path=path))

    @pytest.mark.parametrize("change", [{"verdict": "approved"}, {"by": ""}, {"why": 3}, None])
    def test_R5_T32_a_malformed_check(self, run, change) -> None:
        spec = _spec(_spec_file(run.dir))
        if change is None:
            del spec["check"]
        else:
            spec["check"].update(change)

        run.shape_refused("spec.check", spec=spec)

    @pytest.mark.parametrize("sha256", ["AB" * 32, "a" * 63, "a" * 65, "g" * 64, "a" * 64 + "\n"])
    def test_R5_T33_a_malformed_hash(self, run, sha256) -> None:
        run.shape_refused("sha256", spec=_spec(sha256))

    @pytest.mark.parametrize("look", ["the chart", [""], [3], None])
    def test_R5_T34_a_look_that_is_no_list_of_texts(self, run, look) -> None:
        run.shape_refused("look", spec=_spec(_spec_file(run.dir), look=look))

    @pytest.mark.parametrize("spec", [{"path": None}, {"path": None, "reason": ""}, {"path": None, "reason": "  "}])
    def test_R5_T35_a_null_path_without_a_reason(self, run, spec) -> None:
        run.shape_refused("reason", spec=spec)

    def test_R5_T36_a_spec_that_is_no_object(self, run) -> None:
        run.shape_refused("spec", spec="specs/M-4.spec.ts")

    def test_R5_T37_the_shape_rules_hold_for_a_stored_file(self, bookkeeping_modules, capsys, tmp_path) -> None:
        document = _results([_case("M-4", "pass", [_evidence(tmp_path, "evidence/M-4/p1-01-ok.png")], method="auto")])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(tmp_path, document))

        assert rc == 1
        assert [(entry["id"], entry["field"]) for entry in output["errors"]] == [("M-4", "method")]


class TestStored:
    def test_R5_T42_a_case_changed_after_the_lock_is_a_replayed_fail(self, run) -> None:
        run.record_confirmed()
        plan = run.dir / "e2e.md"
        os.chmod(plan, 0o644)
        plan.write_text(plan.read_text(encoding="utf-8").replace("Page 4 shows", "Page 4 shows more"), encoding="utf-8")

        assert run.write("final", _replay(run.dir))["ok"] is True

        case = _case_of(run.dir, "M-4")
        assert (case["result"], case["method"]) == ("fail", "replay")
        assert run.mods.testing.LOCK_VIOLATION_NOTE in case["observed"]

    def test_R5_T43_method_defaults_to_manual_for_a_case_that_ran(self, run) -> None:
        assert run.write("initial", _result(run.dir, "M-1", "pass"), _bug(run.dir, "M-2"),
                         _result(run.dir, "M-3", "flaky", failure_class="flaky"))["ok"] is True

        assert [_case_of(run.dir, case_id)["method"] for case_id in ("M-1", "M-2", "M-3")] == ["manual"] * 3

    def test_R5_T44_method_is_null_for_a_case_that_did_not_run(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, cases=(
            (1, "P0", "#3", "new", None), (2, "P1", "#3", "new", "a person has to listen"),
            (3, "P1", "#5", "obsolete", None), (4, "P2", "#7", "new", None)))
        deferred = {"reason": "needs SMS", "human_action": "enter code"}
        cases = [_manual(run_dir, "M-1", "deferred", deferred=deferred), _manual(run_dir, "M-2", "human-only"),
                 _manual(run_dir, "M-3", "obsolete"), _manual(run_dir, "M-4", "not-run")]

        assert _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(cases))["ok"] is True

        assert [case["method"] for case in _results_doc(run_dir)["cases"]] == [None] * 4

    def test_R5_T45_history_keeps_the_method(self, run) -> None:
        run.record_confirmed()

        assert run.write("final", _replay(run.dir))["ok"] is True

        last = _case_of(run.dir, "M-4")["history"][-1]
        assert (last["pass"], last["result"], last["method"]) == (1, "pass", "manual")

    def test_R5_T46_a_write_without_a_spec_keeps_the_stored_one(self, run) -> None:
        spec = run.record_confirmed()

        for fields in ({}, {"spec": None}):
            assert run.write("final", _manual(run.dir, **fields))["ok"] is True
            assert _case_of(run.dir, "M-4")["spec"] == spec

    def test_R5_T47_a_confirmed_spec_never_closes_a_failing_case(self, run) -> None:
        assert run.write("initial", _bug(run.dir, "M-4"))["ok"] is True
        spec = _spec(_spec_file(run.dir))

        run.refused("unjustified_close", "final", _manual(run.dir, spec=spec))

    def test_R5_T48_a_confirmed_spec_never_closes_a_failing_case_in_review(self, run) -> None:
        assert run.write("initial", _bug(run.dir, "M-4"))["ok"] is True
        spec = _spec(_spec_file(run.dir))

        run.refused("unjustified_close", "final", _manual(run.dir, spec=spec), review=True)

    def test_R5_T50_a_case_stored_without_a_method_has_a_null_one_in_history(self, run) -> None:
        run.record_pass()
        document = _results_doc(run.dir)
        del document["cases"][0]["method"]
        _write_doc(run.dir, document)

        assert run.write("final", _manual(run.dir))["ok"] is True
        assert _case_of(run.dir, "M-4")["history"][-1]["method"] is None


class TestPassRecord:
    def _entry(self, run) -> dict:
        return _results_doc(run.dir)["passes"][-1]

    def test_R7_T1_replayed_and_driven_cases_are_counted(self, run) -> None:
        for case_id in ("M-1", "M-3"):
            run.record_pass(_spec(_spec_file(run.dir, case_id), case_id), case_id)

        assert run.write("final", _replay(run.dir, "M-1", "p3-01-ok.png"), _replay(run.dir, "M-3", "p3-01-ok.png"),
                         _manual(run.dir, "M-2"), _bug(run.dir, "M-4", method="manual"))["ok"] is True

        assert (self._entry(run)["replayed"], self._entry(run)["driven"]) == (2, 2)

    def test_R7_T2_cases_that_did_not_run_are_in_neither_count(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, cases=(
            (1, "P0", "#3", "new", None), (5, "P1", "#3", "new", "a person has to listen"),
            (6, "P1", "#5", "new", None), (7, "P2", "#7", "new", None)))
        deferred = {"reason": "needs SMS", "human_action": "enter code"}
        cases = [_result(run_dir, "M-1", "pass"), _result(run_dir, "M-5", "human-only"),
                 _result(run_dir, "M-6", "deferred", deferred=deferred), _result(run_dir, "M-7", "not-run")]

        assert _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(cases, kind="full"))["ok"] is True

        entry = _results_doc(run_dir)["passes"][-1]
        assert entry["cases"] == ["M-1", "M-5", "M-6", "M-7"]
        assert (entry["replayed"], entry["driven"]) == (0, 1)

    def test_R7_T3_a_replay_failed_by_the_lock_counts_as_replayed(self, run) -> None:
        run.record_confirmed()
        plan = run.dir / "e2e.md"
        os.chmod(plan, 0o644)
        plan.write_text(plan.read_text(encoding="utf-8").replace("Page 4 shows", "Page 4 shows more"), encoding="utf-8")

        assert run.write("final", _replay(run.dir))["ok"] is True

        assert _case_of(run.dir, "M-4")["result"] == "fail"
        assert (self._entry(run)["replayed"], self._entry(run)["driven"]) == (1, 0)

    def test_R7_T4_the_parallel_block_is_stored(self, run) -> None:
        assert run.write("initial", _manual(run.dir, "M-2"), _manual(run.dir),
                         parallel={"max": 3, "not_repeated": ["M-4"]})["ok"] is True

        assert (self._entry(run)["max_parallel"], self._entry(run)["not_repeated"]) == (3, ["M-4"])

    def test_R7_T5_without_a_block_the_pass_is_serial(self, run) -> None:
        run.record_pass()

        assert (self._entry(run)["max_parallel"], self._entry(run)["not_repeated"]) == (1, [])

    def test_R7_T6_not_repeated_ids_are_canonical(self, run) -> None:
        assert run.write("initial", _manual(run.dir), parallel={"max": 2, "not_repeated": ["M-004"]})["ok"] is True

        assert self._entry(run)["not_repeated"] == ["M-4"]

    @pytest.mark.parametrize("most", [1, 4])
    def test_R7_T7_max_is_accepted_at_its_bounds(self, run, most) -> None:
        assert run.write("initial", _manual(run.dir), parallel={"max": most, "not_repeated": []})["ok"] is True

        assert self._entry(run)["max_parallel"] == most

    def _refused_block(self, run, field: str, parallel, *cases: dict, review: bool = False) -> list[str]:
        run.record_pass()
        if review:
            assert run.write("final", _manual(run.dir), review=True)["ok"] is True
        before = _bytes(run.dir)

        output = run.write("final", *(cases or (_manual(run.dir),)), parallel=parallel, review=review)

        assert output["ok"] is False
        assert _bytes(run.dir) == before
        messages = [entry["message"] for entry in output["errors"] if entry["field"] == field]
        assert messages, output
        return messages

    @pytest.mark.parametrize("most", [0, 5, True, "3"])
    def test_R7_T8_a_max_out_of_range_is_refused(self, run, most) -> None:
        self._refused_block(run, "parallel.max", {"max": most, "not_repeated": []})

    def test_R7_T9_a_not_repeated_case_outside_the_input_is_refused(self, run) -> None:
        messages = self._refused_block(run, "parallel.not_repeated", {"max": 3, "not_repeated": ["M-4"]},
                                       _manual(run.dir, "M-2"))

        assert "M-4" in messages[0]

    @pytest.mark.parametrize("listed", ["M-4", None, [3]])
    def test_R7_T10_a_not_repeated_that_is_no_list_of_ids_is_refused(self, run, listed) -> None:
        self._refused_block(run, "parallel.not_repeated", {"max": 3, "not_repeated": listed})

    @pytest.mark.parametrize("block", [3, []])
    def test_R7_T11_a_block_that_is_no_object_is_refused(self, run, block) -> None:
        self._refused_block(run, "parallel", block)

    def test_fr15_a_null_block_reads_as_left_out(self, run) -> None:
        assert run.write("initial", _manual(run.dir), parallel=None)["ok"] is True

        assert self._entry(run)["max_parallel"] == 1

    def test_R7_T12_a_valid_block_in_review_is_not_stored(self, run) -> None:
        run.record_pass()

        assert run.write("final", _manual(run.dir), review=True,
                         parallel={"max": 2, "not_repeated": ["M-4"]})["ok"] is True

        text = (run.dir / "review-reruns.json").read_text(encoding="utf-8")
        assert "not_repeated" not in text and "max_parallel" not in text

    def test_R7_T13_an_invalid_block_in_review_is_refused(self, run) -> None:
        self._refused_block(run, "parallel.max", {"max": 5, "not_repeated": []}, review=True)

    def test_R7_T21_a_write_as_sent_today_adds_only_the_new_fields(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir), kind="full"))
        _add_round_fix(run_dir)
        _write(bookkeeping_modules, capsys, tmp_path, "round-1",
               _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))

        document = _results_doc(run_dir)
        for case in document["cases"]:
            for entry in (case, *case["history"]):
                entry.pop("method")
            case.pop("spec")
        for entry in document["passes"]:
            for key in ("replayed", "driven", "max_parallel", "not_repeated", "started_at", "ended_at"):
                entry.pop(key)
        document.pop("written_at")
        assert document == json.loads(RESULTS_BEFORE.read_text(encoding="utf-8"))

    def test_R7_T22_merged_case_files_make_one_pass(self, run) -> None:
        run.record_pass()

        assert run.write("final", *(_manual(run.dir, f"M-{number}") for number in (1, 2, 3, 4)),
                         parallel={"max": 3, "not_repeated": []})["ok"] is True

        passes = _results_doc(run.dir)["passes"]
        assert len(passes) == 2 and passes[-1]["cases"] == ["M-1", "M-2", "M-3", "M-4"]

    def test_R7_T23_a_full_pass_that_leaves_a_case_out_is_refused(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, cases=SEVEN[:3])
        cases = [_manual(run_dir, "M-1"), _manual(run_dir, "M-2")]

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input(cases, kind="full", parallel={"max": 3, "not_repeated": []}))

        assert output["ok"] is False
        assert any(e["id"] == "M-3" and "incomplete_pass" in e["message"] for e in output["errors"])
        assert not (run_dir / "e2e-results.json").exists()


NEW_FIGURES = {"replayed": 12, "driven": 4, "max_parallel": 3, "not_repeated": []}


def _pass_entry(number: int = 1, started="2026-12-22T10:00:00+00:00", ended="2026-12-22T10:21:00+00:00",
                **fields) -> dict:
    return {"pass": number, "stage": "round-1", "kind": "targeted", "cases": [f"M-{n}" for n in range(1, 18)],
            "head": "abc", "deployed": True, "started_at": started, "ended_at": ended, **fields}


class TestPassDetails:
    def _details(self, mods, *entries: dict) -> list[dict]:
        summary = mods.testing.testing_summary({}, {"passes": list(entries)}, 0.0)
        assert summary["passes"] == len(entries)
        return summary["pass_details"]

    def test_R7_T14_one_detail_object_for_each_pass(self, bookkeeping_modules) -> None:
        details = self._details(bookkeeping_modules, _pass_entry(1), _pass_entry(2, **NEW_FIGURES))

        assert details[1] == {
            "pass": 2, "stage": "round-1", "kind": "targeted", "cases": 17, "replayed": 12, "driven": 4,
            "max_parallel": 3, "not_repeated": 0, "started_at": "2026-12-22T10:00:00+00:00",
            "ended_at": "2026-12-22T10:21:00+00:00", "seconds": 1260,
        }

    def test_R7_T15_an_older_pass_gives_nulls(self, bookkeeping_modules) -> None:
        older, newer = self._details(bookkeeping_modules, _pass_entry(1), _pass_entry(2, **NEW_FIGURES))

        assert (older["pass"], newer["pass"]) == (1, 2)
        assert [older[key] for key in NEW_FIGURES] == [None] * 4
        assert (older["cases"], older["seconds"]) == (17, 1260)

    def test_R7_T16_seconds_is_null_for_an_unusable_time(self, bookkeeping_modules) -> None:
        details = self._details(bookkeeping_modules, _pass_entry(1, started="yesterday"), _pass_entry(2, ended=None),
                                _pass_entry(3, started=""))

        assert [entry["seconds"] for entry in details] == [None] * 3
        assert [entry["cases"] for entry in details] == [17] * 3

    def test_R7_T17_seconds_compares_across_zones(self, bookkeeping_modules) -> None:
        entry = _pass_entry(started="2026-12-22T10:00:00Z", ended="2026-12-22T11:21:00+01:00")

        assert self._details(bookkeeping_modules, entry)[0]["seconds"] == 1260

    def test_R7_T18_a_time_without_a_zone_never_breaks_the_summary(self, bookkeeping_modules) -> None:
        details = self._details(bookkeeping_modules, _pass_entry(started="2026-12-22T10:00:00"))

        assert len(details) == 1 and details[0]["pass"] == 1

    def test_R7_T19_no_results_means_no_details(self, bookkeeping_modules) -> None:
        summary = bookkeeping_modules.testing.testing_summary({}, None, 0.0)

        assert (summary["pass_details"], summary["passes"]) == ([], 0)


REPLAY_LINE = "  - Replayed from `specs/M-4.spec.ts`"


class TestReport:
    def _section(self, mods, heading: str, *cases: dict) -> list[str]:
        report = mods.testing.render_test_report(_results(cases))
        return report.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0].splitlines()

    def _replayed(self, **fields) -> dict:
        return _case("M-4", "pass", method="replay", spec=_spec(ZEROS), **fields)

    def test_R5_T51_a_passed_replay_names_its_spec(self, bookkeeping_modules) -> None:
        assert REPLAY_LINE in self._section(bookkeeping_modules, "Passed cases", self._replayed())

    def test_R5_T52_a_fixed_replay_names_its_spec(self, bookkeeping_modules) -> None:
        assert REPLAY_LINE in self._section(bookkeeping_modules, "Fixed cases", self._replayed(fixed_in_round=1))

    def test_R5_T53_a_driven_or_failed_case_has_no_replay_line(self, bookkeeping_modules) -> None:
        report = bookkeeping_modules.testing.render_test_report(_results([
            _case("M-1", "pass", method="manual", spec=_spec(ZEROS, "M-1")),
            {**self._replayed(), "result": "fail"},
        ]))

        assert "**M-1**" in report and "**M-4**" in report
        assert "Replayed from" not in report
