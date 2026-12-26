"""pass_plan: what a pass replays, what it batches and what it drives alone."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

RUN_ID = "run-plan-0001"
STAGES = ("initial", "round-1", "round-2", "round-3", "final")
REJECTED_TWICE = {"path": None, "reason": "rejected twice: no way to assert the sound"}
ANSWER_KEYS = {"ok", "command", "run_id", "stage", "prefix", "parallel", "replay", "look", "check_screenshots",
               "batches", "serial", "needs_spec", "human_only", "obsolete"}


class Plan:
    """A run folder seeded straight from a lock and stored results, driven through the command line."""

    def __init__(self, mods, capsys, cfab: Path) -> None:
        self.mods, self.capsys = mods, capsys
        self.dir = cfab / "factory" / "runs" / RUN_ID
        mods.state.write_run_state(
            RUN_ID, status="running", phase="testing", project_name="demo", project_root="/work/demo",
            worktree_path="/nonexistent/worktree", plan_path="/work/plan.md", base_branch="main", dev_branch="dev",
            started_at="2026-12-22T09:00:00+00:00",
        )

    def lock(self, **cases) -> Plan:
        """``M_1="shared P0"``: isolation and priority, plus ``human`` or ``obsolete``; ``old`` leaves isolation out."""
        locked = {}
        for name, text in cases.items():
            words = text.split()
            entry = {"hash": "h", "priority": next((word for word in words if word.startswith("P")), "P1"),
                     "requirements": ["1"], "human_only": "a person has to listen" if "human" in words else None,
                     "obsolete": "obsolete" in words}
            if "old" not in words:
                entry["isolation"] = "shared" if "shared" in words else "exclusive"
            locked[name.replace("_", "-")] = entry
        record = {"sha256": "a" * 64, "locked_at": "2026-12-22T09:00:00+00:00", "cases": locked}
        self.mods.state.update_run_state(RUN_ID, testing={"e2e_lock": record})
        return self

    def spec(self, case_id: str, *, look=(), verdict: str = "confirmed", content: bytes | None = None) -> dict:
        """The spec's record; the file is written too."""
        data = content if content is not None else f"spec of {case_id}\n".encode()
        path = self.dir / "specs" / f"{case_id}.spec.ts"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return {"path": f"specs/{case_id}.spec.ts", "look": list(look),
                "check": {"verdict": verdict, "by": f"test checker spec {case_id}", "why": "w",
                          "sha256": hashlib.sha256(data).hexdigest()}}

    def results(self, *cases: tuple, passes: int = 1) -> Plan:
        document = {"schema_version": 1, "run_id": RUN_ID, "cases": [self._case(*case) for case in cases],
                    "passes": [{"pass": n + 1, "stage": "initial", "cases": []} for n in range(passes)]}
        return self._store("e2e-results.json", document)

    def reruns(self, *reruns: list[tuple]) -> Plan:
        return self._store("review-reruns.json", {"schema_version": 1, "run_id": RUN_ID, "reruns": [
            {"rerun": n, "cases": [self._case(*case) for case in cases]} for n, cases in enumerate(reruns, 1)]})

    def _case(self, case_id: str, result: str, spec: dict | None = None) -> dict:
        return {"id": case_id, "result": result, **({"spec": spec} if spec else {})}

    def _store(self, name: str, document: dict) -> Plan:
        (self.dir / name).write_text(json.dumps(document), encoding="utf-8")
        return self

    def ask(self, stage: str, cases: str = "all", *extra: str) -> dict:
        argv = ["pass_plan", "--run-id", RUN_ID, "--stage", stage, "--cases", cases, *extra]
        assert self.mods.main.main(argv) == 0
        lines = self.capsys.readouterr().out.strip().splitlines()
        assert len(lines) == 1
        return json.loads(lines[0])

    def plan(self, stage: str, cases: str = "all", *extra: str) -> dict:
        answer = self.ask(stage, cases, *extra)
        assert answer["ok"] is True, answer
        return answer

    def snapshot(self) -> dict[str, bytes]:
        return {str(path.relative_to(self.dir)): path.read_bytes() for path in self.dir.rglob("*") if path.is_file()}


@pytest.fixture
def run(bookkeeping_modules, capsys, fake_cfab) -> Plan:
    return Plan(bookkeeping_modules, capsys, fake_cfab)


def _all(isolation: str, count: int) -> dict[str, str]:
    return {f"M_{number}": isolation for number in range(1, count + 1)}


def _driven(answer: dict) -> list[str]:
    return [case_id for batch in answer["batches"] for case_id in batch] + answer["serial"]


class TestOrder:
    def test_R6_T1_initial_replays_nothing(self, run) -> None:
        run.lock(**_all("shared", 3)).results(("M-1", "pass", run.spec("M-1")))

        answer = run.plan("initial", "all", "--parallel", "3")

        assert (answer["replay"], answer["batches"], answer["serial"]) == ([], [["M-1", "M-2", "M-3"]], [])

    def test_R6_T2_batches_follow_priority_then_number(self, run) -> None:
        run.lock(M_1="shared P2", M_2="shared P0", M_3="shared P1", M_4="shared P0", M_5="shared P1", M_6="shared P2")

        answer = run.plan("initial", "all", "--parallel", "3")

        assert (answer["batches"], answer["serial"]) == ([["M-2", "M-4", "M-3"], ["M-5", "M-1", "M-6"]], [])

    def test_R6_T3_case_numbers_sort_as_numbers(self, run) -> None:
        run.lock(M_2="shared", M_9="shared", M_10="shared")

        assert run.plan("initial", "M-10,M-9,M-2", "--parallel", "3")["batches"] == [["M-2", "M-9", "M-10"]]

    def test_R6_T4_exclusive_cases_are_serial_in_the_same_order(self, run) -> None:
        run.lock(M_1="exclusive P1", M_2="exclusive P0", M_3="exclusive P0")

        answer = run.plan("initial", "all", "--parallel", "3")

        assert (answer["batches"], answer["serial"]) == ([], ["M-2", "M-3", "M-1"])

    def test_R6_T5_a_leftover_shared_case_joins_serial_in_order(self, run) -> None:
        run.lock(**_all("shared", 7), M_8="exclusive P0", M_9="exclusive P2")

        answer = run.plan("initial", "all", "--parallel", "3")

        assert answer["batches"] == [["M-1", "M-2", "M-3"], ["M-4", "M-5", "M-6"]]
        assert answer["serial"] == ["M-8", "M-7", "M-9"]

    def test_R6_T6_a_last_batch_of_two_stays(self, run) -> None:
        answer = run.lock(**_all("shared", 8)).plan("initial", "all", "--parallel", "3")

        assert ([len(batch) for batch in answer["batches"]], answer["serial"]) == ([3, 3, 2], [])

    def test_R6_T7_the_batch_size_follows_parallel(self, run) -> None:
        run.lock(**_all("shared", 9))

        four, two = (run.plan("initial", "all", "--parallel", size) for size in ("4", "2"))

        assert ([len(batch) for batch in four["batches"]], four["serial"]) == ([4, 4], ["M-9"])
        assert ([len(batch) for batch in two["batches"]], two["serial"]) == ([2, 2, 2, 2], ["M-9"])

    def test_R6_T8_one_shared_case_is_serial(self, run) -> None:
        answer = run.lock(M_1="shared").plan("initial", "all", "--parallel", "3")

        assert (answer["batches"], answer["serial"]) == ([], ["M-1"])

    def test_R6_T9_parallel_1_without_specs_is_todays_order(self, run) -> None:
        run.lock(M_1="shared P2", M_2="exclusive P0", M_3="shared P1", M_4="shared P0", M_5="exclusive P1")

        answer = run.plan("initial", "all", "--parallel", "1")

        assert answer["serial"] == ["M-2", "M-4", "M-3", "M-5", "M-1"]
        assert (answer["batches"], answer["replay"]) == ([], [])

    def test_R6_T10_parallel_left_out_is_1(self, run) -> None:
        answer = run.lock(**_all("shared", 2)).plan("initial")

        assert (answer["parallel"], answer["batches"], answer["serial"]) == (1, [], ["M-1", "M-2"])

    @pytest.mark.parametrize("size", ["0", "5", "x"])
    def test_R6_T11_a_parallel_out_of_range_gives_no_plan(self, run, size) -> None:
        run.lock(M_1="shared")

        with pytest.raises(SystemExit) as stopped:
            run.ask("initial", "all", "--parallel", size)

        assert stopped.value.code == 2 and run.capsys.readouterr().out == ""

    def test_R6_T12_a_lock_without_isolation_drives_everything_alone(self, run) -> None:
        answer = run.lock(**_all("old", 3)).plan("initial", "all", "--parallel", "3")

        assert (answer["batches"], answer["serial"]) == ([], ["M-1", "M-2", "M-3"])


class TestReplay:
    def _four(self, run) -> Plan:
        run.lock(M_1="exclusive", M_2="exclusive", M_3="exclusive", M_5="exclusive")
        return run.results(("M-1", "pass", run.spec("M-1")), ("M-2", "pass"), ("M-3", "pass", run.spec("M-3")),
                           ("M-5", "pass", run.spec("M-5")))

    def test_R6_T13_a_round_replays_every_usable_spec(self, run) -> None:
        answer = self._four(run).plan("round-1", "M-1,M-2")

        assert (answer["replay"], answer["serial"]) == (["M-1", "M-3", "M-5"], ["M-2"])

    def test_R6_T14_final_replays_only_the_named_cases(self, run) -> None:
        answer = self._four(run).plan("final", "M-1,M-2")

        assert (answer["replay"], answer["serial"]) == (["M-1"], ["M-2"])

    def test_R6_T15_final_never_replays_a_failing_case(self, run) -> None:
        run.lock(M_1="exclusive", M_3="exclusive")
        run.results(("M-1", "fail", run.spec("M-1")), ("M-3", "pass", run.spec("M-3")))

        answer = run.plan("final")

        assert (answer["replay"], answer["serial"]) == (["M-3"], ["M-1"])

    def test_R6_T16_a_round_replays_a_failing_case(self, run) -> None:
        answer = run.lock(M_1="exclusive").results(("M-1", "fail", run.spec("M-1"))).plan("round-1", "M-1")

        assert (answer["replay"], _driven(answer)) == (["M-1"], [])

    def test_R6_T17_a_reruns_fail_is_the_latest_in_review(self, run) -> None:
        run.lock(M_1="exclusive").results(("M-1", "pass", run.spec("M-1"))).reruns([("M-1", "fail")])

        answer = run.plan("final", "M-1", "--review")

        assert (answer["replay"], answer["serial"]) == ([], ["M-1"])

    def test_R6_T18_a_reruns_pass_is_the_latest_in_review(self, run) -> None:
        run.lock(M_1="exclusive").results(("M-1", "fail", run.spec("M-1"))).reruns([("M-1", "pass")])

        assert run.plan("final", "M-1", "--review")["replay"] == ["M-1"]

    @pytest.mark.parametrize("stage", ["final", "round-1", "initial"])
    def test_R6_T19_review_replays_only_the_named_cases(self, run, stage) -> None:
        answer = self._four(run).plan(stage, "M-1", "--review")

        assert (answer["replay"], _driven(answer)) == (["M-1"], [])

    @pytest.mark.parametrize("review", [False, True])
    def test_R6_T20_every_runnable_named_case_is_in_exactly_one_list(self, run, review) -> None:
        kinds = ("shared P0", "shared P1", "shared P1", "exclusive P0", "exclusive P2", "shared P2", "old P1",
                 "shared human", "exclusive obsolete", "shared P1", "shared P0 human obsolete")
        for shift in range(4):
            cases = {f"M_{number}": kinds[(number + shift) % len(kinds)] for number in range(1, 13)}
            run.lock(**cases)
            stored = []
            for number in range(1, 13):
                case_id = f"M-{number}"
                spec = (None, run.spec(case_id), {**run.spec(case_id), "look": ["the chart"]},
                        run.spec(case_id, verdict="rejected"), REJECTED_TWICE)[(number + shift) % 5]
                if spec and number % 6 == 0 and spec.get("path"):
                    (run.dir / spec["path"]).write_bytes(b"changed since")
                stored.append((case_id, "fail" if number % 4 == shift else "pass", spec))
            run.results(*stored)
            idle = {name.replace("_", "-") for name, kind in cases.items() if "human" in kind or "obsolete" in kind}
            for named in ("all", "M-1,M-2,M-5,M-8,M-9,M-12"):
                wanted = {f"M-{n}" for n in range(1, 13)} if named == "all" else set(named.split(","))
                for stage in ("final",) if review else STAGES:
                    for size in ("1", "3"):
                        answer = run.plan(stage, named, "--parallel", size, *(["--review"] if review else []))
                        placed = [*answer["replay"], *_driven(answer)]
                        assert len(placed) == len(set(placed)), answer
                        assert wanted - idle <= set(placed), answer
                        assert not idle & set(placed), answer


class TestReplayFailed:
    def _three(self, run) -> Plan:
        run.lock(**_all("exclusive", 3))
        return run.results(("M-1", "pass", run.spec("M-1")), ("M-2", "pass"),
                           ("M-3", "pass", run.spec("M-3", look=["the row"])))

    def test_R6_T21_it_ends_the_replay_and_drives_the_named_case(self, run) -> None:
        answer = self._three(run).plan("round-1", "M-2", "--replay-failed", "M-3")

        assert (answer["replay"], answer["look"], answer["check_screenshots"]) == ([], {}, [])
        assert _driven(answer) == ["M-2", "M-3"]
        assert answer["needs_spec"] == ["M-2"]

    def test_R6_T22_an_empty_value_also_ends_the_replay(self, run) -> None:
        answer = self._three(run).plan("round-1", "M-2", "--replay-failed", "")

        assert (answer["replay"], _driven(answer)) == ([], ["M-2"])

    def test_R6_T23_final_does_not_drive_the_settled_cases_again(self, run) -> None:
        answer = self._three(run).plan("final", "M-1,M-3", "--replay-failed", "M-3")

        assert (answer["replay"], _driven(answer)) == ([], ["M-3"])


class TestPrefix:
    def test_R6_T24_it_counts_the_passes(self, run) -> None:
        run.lock(M_1="shared")
        first = run.plan("initial")["prefix"]

        third = run.results(("M-1", "pass"), passes=2).plan("final")["prefix"]

        assert (first, third) == ("p1", "p3")

    def test_R6_T25_it_counts_the_reruns_in_review(self, run) -> None:
        run.lock(M_1="shared").results(("M-1", "pass"), passes=2)
        first = run.plan("final", "all", "--review")["prefix"]

        second = run.reruns([("M-1", "pass")]).plan("final", "all", "--review")["prefix"]

        assert (first, second) == ("r1", "r2")


class TestSpecs:
    def _one(self, run, spec: dict | None) -> dict:
        run.lock(M_1="exclusive").results(("M-1", "pass", spec))
        return run.plan("round-1", "M-1")

    def _needs_a_new_one(self, answer: dict) -> None:
        assert (answer["replay"], answer["serial"], answer["needs_spec"]) == ([], ["M-1"], ["M-1"])

    def test_R6_T26_a_rejected_spec(self, run) -> None:
        self._needs_a_new_one(self._one(run, run.spec("M-1", verdict="rejected")))

    def test_R6_T27_a_missing_file(self, run) -> None:
        spec = run.spec("M-1")
        (run.dir / "specs" / "M-1.spec.ts").unlink()

        self._needs_a_new_one(self._one(run, spec))

    def test_R6_T28_an_edited_spec_until_it_is_checked_again(self, run) -> None:
        spec = run.spec("M-1", content=b"one\n")
        edited = run.spec("M-1", content=b"one\nx")
        self._needs_a_new_one(self._one(run, spec))

        after = self._one(run, edited)

        assert (after["replay"], after["needs_spec"]) == (["M-1"], [])

    def test_R6_T29_a_symlinked_spec(self, run, tmp_path) -> None:
        spec = run.spec("M-1")
        path = run.dir / "specs" / "M-1.spec.ts"
        path.rename(tmp_path / "real.spec.ts")
        path.symlink_to(tmp_path / "real.spec.ts")

        self._needs_a_new_one(self._one(run, spec))

    def test_fr12_a_record_with_an_unusable_path_never_breaks_the_plan(self, run) -> None:
        for path in (3, "specs/\0.ts", "../M-1.spec.ts"):
            self._needs_a_new_one(self._one(run, {**run.spec("M-1"), "path": path}))

    def test_R6_T30_a_recorded_reason_asks_for_no_spec(self, run) -> None:
        answer = self._one(run, {"path": None, "reason": "a person has to listen"})

        assert (answer["replay"], answer["serial"], answer["needs_spec"]) == ([], ["M-1"], [])

    def test_R6_T31_needs_spec_lists_only_driven_cases_without_a_record(self, run) -> None:
        run.lock(**_all("exclusive", 3)).results(("M-2", "pass", run.spec("M-2")))

        answer = run.plan("initial", "M-1,M-2")

        assert (answer["serial"], answer["needs_spec"]) == (["M-1", "M-2"], ["M-1"])

    def test_R6_T32_a_check_from_an_earlier_rerun_is_used(self, run) -> None:
        run.lock(M_1="exclusive").results(("M-1", "pass")).reruns([("M-1", "pass", run.spec("M-1"))])

        assert run.plan("final", "M-1", "--review")["replay"] == ["M-1"]
        assert run.plan("final", "M-1")["replay"] == []

    def test_R6_T33_a_later_record_without_a_spec_wins(self, run) -> None:
        run.lock(M_1="exclusive").results(("M-1", "pass", run.spec("M-1"))).reruns([("M-1", "pass", REJECTED_TWICE)])

        answer = run.plan("final", "M-1", "--review")

        assert (answer["replay"], answer["serial"], answer["needs_spec"]) == ([], ["M-1"], [])


class TestScreenshots:
    def _looked(self, run) -> Plan:
        run.lock(M_1="exclusive", M_3="exclusive", M_5="exclusive")
        return run.results(("M-1", "pass", run.spec("M-1")),
                           ("M-3", "pass", run.spec("M-3", look=["the list shows the new row"])),
                           ("M-5", "fail", run.spec("M-5")))

    def test_R6_T34_look_holds_the_recorded_lists(self, run) -> None:
        assert self._looked(run).plan("round-1", "M-1")["look"] == {"M-3": ["the list shows the new row"]}

    def test_R6_T35_final_checks_every_replayed_case(self, run) -> None:
        assert self._looked(run).plan("final")["check_screenshots"] == ["M-1", "M-3"]

    def test_R6_T36_a_round_checks_look_cases_and_cases_not_passing(self, run) -> None:
        answer = self._looked(run).plan("round-1", "M-5")

        assert answer["replay"] == ["M-1", "M-3", "M-5"]
        assert answer["check_screenshots"] == ["M-3", "M-5"]


class TestIdleCases:
    @pytest.mark.parametrize("extra", [(), ("--replay-failed", "M-5,M-6")])
    def test_R6_T37_they_are_never_replayed_or_driven(self, run, extra) -> None:
        run.lock(M_1="exclusive", M_5="shared human", M_6="shared obsolete")
        run.results(("M-5", "human-only", run.spec("M-5")), ("M-6", "obsolete", run.spec("M-6")))

        answer = run.plan("round-1", "M-1,M-5,M-6", *extra)

        assert (answer["human_only"], answer["obsolete"]) == (["M-5"], ["M-6"])
        assert not {"M-5", "M-6"} & {*answer["replay"], *_driven(answer), *answer["needs_spec"]}


class TestRefusals:
    def test_R6_T38_no_lock(self, run) -> None:
        answer = run.ask("initial")

        assert (answer["ok"], answer["error"]) == (False, "not_locked")

    PLAN = """### Test Case M-1: Reads

- **Priority:** P1
- **Isolation:** shared
- **Steps:** Go.
- **Expected Result:** Shown.

### Test Case M-002: Older plan without a mark

- **Priority:** P0
- **Steps:** Go.
- **Expected Result:** Shown.

### Test Case M-3: Listens

- **Steps:** Go.
- **Expected Result:** Heard.
- **Human-only:** yes (audio)
"""

    def test_fr5_a_review_rerun_without_a_lock_reads_the_plan(self, run) -> None:
        (run.dir / "e2e.md").write_text(self.PLAN, encoding="utf-8")
        before = run.snapshot()

        answer = run.plan("final", "all", "--review", "--parallel", "3")

        assert (answer["prefix"], answer["replay"], answer["batches"]) == ("r1", [], [])
        assert (answer["serial"], answer["human_only"]) == (["M-2", "M-1"], ["M-3"])
        assert run.ask("final", "M-9", "--review")["error"] == "unknown_case"
        assert run.snapshot() == before

    def test_fr5_a_phase_pass_without_a_lock_is_still_refused(self, run) -> None:
        (run.dir / "e2e.md").write_text(self.PLAN, encoding="utf-8")

        assert run.ask("final")["error"] == "not_locked"

    @pytest.mark.parametrize("plan", [None, "# Manual Test Suite\n"])
    def test_fr5_a_review_rerun_without_any_case_is_refused(self, run, plan) -> None:
        if plan is not None:
            (run.dir / "e2e.md").write_text(plan, encoding="utf-8")

        assert run.ask("final", "all", "--review")["error"] == "not_locked"

    def test_R6_T39_an_unknown_case(self, run) -> None:
        answer = run.lock(**_all("shared", 2)).ask("round-1", "M-1,M-99")

        assert (answer["ok"], answer["error"], answer["cases"]) == (False, "unknown_case", ["M-99"])

    def test_R6_T40_an_unknown_replay_failed_case(self, run) -> None:
        answer = run.lock(**_all("shared", 2)).ask("round-1", "M-1", "--replay-failed", "M-99")

        assert (answer["ok"], answer["error"], answer["cases"]) == (False, "unknown_case", ["M-99"])

    @pytest.mark.parametrize("text", ["{", "[]"])
    def test_R6_T41_an_unreadable_results_file(self, run, text) -> None:
        run.lock(M_1="shared")
        (run.dir / "e2e-results.json").write_text(text, encoding="utf-8")

        answer = run.ask("final")

        assert (answer["ok"], answer["error"]) == (False, "results_unreadable")

    def test_R6_T42_an_unreadable_reruns_file_in_review(self, run) -> None:
        run.lock(M_1="shared").results(("M-1", "pass"))
        (run.dir / "review-reruns.json").write_text("{", encoding="utf-8")

        answer = run.ask("final", "all", "--review")

        assert (answer["ok"], answer["error"]) == (False, "results_unreadable")
        assert run.plan("final")["ok"] is True

    def test_R6_T43_stage_end_is_rejected_by_the_parser(self, run) -> None:
        run.lock(M_1="shared")

        with pytest.raises(SystemExit) as stopped:
            run.ask("end")

        assert stopped.value.code == 2 and run.capsys.readouterr().out == ""


class TestCommand:
    def test_R6_T44_padded_and_repeated_ids_name_one_case(self, run) -> None:
        answer = run.lock(M_4="shared", M_7="shared").plan("initial", "M-004,M-4,M-7", "--parallel", "3")

        assert (answer["batches"], answer["serial"]) == ([["M-4", "M-7"]], [])

    def test_R6_T45_it_prints_every_key(self, run) -> None:
        answer = run.lock(M_1="shared").plan("round-1")

        assert set(answer) == ANSWER_KEYS
        assert (answer["command"], answer["run_id"], answer["stage"]) == ("pass_plan", RUN_ID, "round-1")

    def _full_folder(self, run) -> Plan:
        run.lock(**_all("shared", 3)).results(("M-1", "pass", run.spec("M-1")), ("M-2", "fail", run.spec("M-2")))
        run.reruns([("M-1", "pass")])
        shot = run.dir / "evidence" / "M-1" / "p1-01-ok.png"
        shot.parent.mkdir(parents=True)
        shot.write_bytes(b"png")
        return run

    def test_R6_T46_a_call_writes_nothing(self, run) -> None:
        before = self._full_folder(run).snapshot()

        for argv in (("initial",), ("round-1",), ("round-1", "all", "--replay-failed", "M-1"),
                     ("final", "all", "--review")):
            run.plan(*argv)
            assert run.snapshot() == before

    def test_R6_T47_a_refused_call_writes_nothing(self, run) -> None:
        before = self._full_folder(run).snapshot()

        assert run.ask("final", "M-99")["ok"] is False
        assert run.snapshot() == before

    def test_fr5_the_command_survives_an_unexpected_error(self, run, monkeypatch) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(run.mods.passes, "pass_plan", boom)

        answer = run.ask("initial")

        assert (answer["ok"], answer["error"]) == (False, "RuntimeError")
