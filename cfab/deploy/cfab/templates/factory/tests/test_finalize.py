"""post_triage --defer-finalize, finalize, and the parity of plain post_triage."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from tests.findings_fixtures import find, well_formed
from tests.git_helpers import commit_file, git, make_repo

RUN_ID = "run-0001"
PROJECT = "inventory"
DEV = "dev-batch-import"
PLAN = "/work/plans/1-batch-import-plan.md"
STARTED = "2026-01-05T09:00:00+00:00"
BASELINE = Path(__file__).resolve().parent / "fixtures" / "post-triage-baseline.json"
PNG = b"\x89PNG\r\n\x1a\nfinalize-evidence"
MODEL = "example-model-a"
RATES = {"input": 3.0, "cache_write": 3.75, "cache_write_long": 6.0, "cache_read": 0.3, "output": 15.0}
TODAY_KEYS = [
    "ok", "command", "run_id", "qc_status", "triage_status", "manual_test_count", "completed_at",
    "triage_cap_reason", "worktree_removed", "worktree_removal_message", "total_cost_usd", "usage_status",
    "pricing", "unpriced_models", "dispute_count",
]

QC_REPORT = "# QC Report\n\n## Verdict: warnings\n"
TRIAGE_REPORT = "# Triage Report\n\n## Verdict: partial\n"
E2E = """# Manual Test Suite

### Test Case M-1: Import a batch

- **Priority:** P0
- **Requirement(s):** #1
- **Steps:**
  1. Open the import page
- **Expected Result:** The batch is listed

### Test Case M-2: Reject a bad batch

- **Priority:** P1
- **Requirement(s):** #2
- **Steps:**
  1. Upload a bad file
- **Expected Result:** An error is shown
"""


@pytest.fixture
def project(tmp_path: Path) -> tuple[Path, Path]:
    root = make_repo(tmp_path / PROJECT, files={"src/app.py": "value = 1\n"})
    worktree = tmp_path / "trees" / f"{PROJECT}-{RUN_ID}"
    git(root, "worktree", "add", "-q", "-b", DEV, str(worktree), "main")
    commit_file(worktree, "src/app.py", "value = 2\n", "feat: import a batch")
    return root, worktree


@pytest.fixture
def run_dir(fake_cfab: Path) -> Path:
    return fake_cfab / "factory" / "runs" / RUN_ID


def _seed(mods, run_dir: Path, root: Path | str, worktree: Path | str, *, phase: str = "triaging", **extra) -> None:
    mods.phases.write_project_json(
        RUN_ID, worktree_path=str(worktree), project_name=PROJECT, project_root=str(root), plan_path=PLAN,
        base_branch="main", dev_branch=DEV, phase=phase, requirement_count=2,
    )
    mods.state.write_run_state(
        RUN_ID, status="running", phase=phase, project_name=PROJECT, project_root=str(root),
        worktree_path=str(worktree), plan_path=PLAN, base_branch="main", dev_branch=DEV, started_at=STARTED,
        last_heartbeat_at=STARTED,
    )
    if extra:
        mods.state.update_run_state(RUN_ID, **extra)
    (run_dir / "qc-report.md").write_text(QC_REPORT, encoding="utf-8")
    (run_dir / "triage-report.md").write_text(TRIAGE_REPORT, encoding="utf-8")
    (run_dir / "e2e.md").write_text(E2E, encoding="utf-8")


def _args(command: str, root: Path | str, worktree: Path | str, *extra: str) -> list[str]:
    return [
        command, "--run-id", RUN_ID, "--worktree-path", str(worktree), "--plan-path", PLAN,
        "--plan-slug", "1-batch-import", "--project-name", PROJECT, "--project-root", str(root),
        "--base-branch", "main", "--dev-branch", DEV, "--started-at", STARTED, *extra,
    ]


def _run(mods, capsys, argv: list[str]) -> dict:
    assert mods.main.main(argv) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _state(run_dir: Path) -> dict:
    return json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))


def _project(run_dir: Path) -> dict:
    return json.loads((run_dir / "project.json").read_text(encoding="utf-8"))


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _case(case_id: str, result: str, *, fixed_in_round: int | None = None, failure_class: str | None = None,
          requirements=("1",), priority: str = "P0", title: str | None = None) -> dict:
    return {
        "id": case_id, "title": title or f"Case {case_id}", "requirements": list(requirements), "priority": priority,
        "human_only": None, "obsolete": False, "result": result, "failure_class": failure_class,
        "fixed_in_round": fixed_in_round, "observed": f"observed {case_id}",
        "evidence": [f"evidence/{case_id}/p1-01-expected.png"], "deferred": None, "test_repair": None, "item": None,
        "history": [],
    }


def _pass(number: int, stage: str, cases: list[str]) -> dict:
    return {"pass": number, "stage": stage, "kind": "full", "cases": cases, "head": "abc1234", "deployed": True,
            "started_at": STARTED, "ended_at": STARTED}


def _write_results(run_dir: Path, cases: list[dict], *, rounds=None, passes=None, status=None) -> None:
    for case in cases:
        folder = run_dir / "evidence" / case["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "p1-01-expected.png").write_bytes(PNG)
    ids = [case["id"] for case in cases]
    document = {
        "schema_version": 1, "run_id": RUN_ID, "written_at": STARTED,
        "track": {"id": "2", "label": "Track 2", "values": {"host": "192.0.2.2"}},
        "status": status, "status_reason": None,
        "lock": {"sha256": None, "intact": None, "violations": []},
        "test_paths": [],
        "passes": passes if passes is not None else [_pass(1, "initial", ids)],
        "rounds": rounds if rounds is not None else [],
        "cases": cases, "items": [],
        "counts": {"pass": 0, "fixed": 0, "fail": 0, "flaky": 0, "deferred": 0, "human_only": 0, "obsolete": 0},
        "commit_violations": [],
    }
    (run_dir / "e2e-results.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _round(number: int = 1, commits=("f1",)) -> dict:
    return {"round": number, "fix_commits": list(commits), "targeted": ["M-2"], "progress": True,
            "case_findings": {}, "commit_violations": []}


def _fixed_run(mods, run_dir: Path, root, worktree) -> None:
    _seed(mods, run_dir, root, worktree, phase="testing")
    _write_results(
        run_dir,
        [_case("M-1", "pass"), _case("M-2", "pass", fixed_in_round=1, requirements=("2",), priority="P1")],
        rounds=[_round()],
        passes=[_pass(1, "initial", ["M-1", "M-2"]), _pass(2, "round-1", ["M-2"]), _pass(3, "final", ["M-1", "M-2"])],
    )


def _parity_seed(mods, run_dir: Path) -> None:
    _seed(
        mods, run_dir, "/work/inventory", "/work/trees/inventory-run-0001",
        qc_status="warnings", model=MODEL, pid=4242,
        requirements=[{"id": 1, "title": "Import a batch", "status": "complete"}],
        unknown_extension={"kept": True},
    )
    (run_dir / "progress.md").write_text(
        "## Requirement 1: Import a batch\n\n- **Status**: complete\n- **Dispute**: [R1-T2] contradicts the RD\n",
        encoding="utf-8",
    )


def _parity_snapshot(output: dict, run_dir: Path) -> dict:
    masked = {key: "<masked>" if key == "completed_at" else value for key, value in output.items()}
    files = sorted(str(path.relative_to(run_dir)) for path in run_dir.rglob("*") if path.is_file())
    return {"stdout": masked, "files": files, "run_state_keys": list(_state(run_dir))}


@pytest.fixture
def stubbed(bookkeeping_modules, monkeypatch: pytest.MonkeyPatch):
    main = bookkeeping_modules.main
    monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
    monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: (True, "removed"))
    return bookkeeping_modules


class TestDeferFinalize:
    def test_R20_T1_fr10_defer_records_the_verdicts_and_moves_to_testing(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)

        output = _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        assert output == {"ok": True, "command": "post_triage", "deferred": True, "qc_status": "warnings",
                          "triage_status": "partial", "manual_test_count": 2}
        data = _state(run_dir)
        assert (data["qc_status"], data["triage_status"], data["phase"]) == ("warnings", "partial", "testing")
        assert (_project(run_dir)["phase"], _project(run_dir)["triageStatus"]) == ("testing", "partial")
        assert data["testing"]["status"] == "pending"

    def test_R20_T2_fr10_defer_writes_no_diff(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        assert not (run_dir / "DIFF.md").exists()
        assert not (run_dir / "diff.html").exists()

    def test_R20_T3_fr10_defer_captures_no_usage_and_writes_nothing_terminal(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        data = _state(run_dir)
        assert data["status"] == "running"
        assert data["completed_at"] is None
        assert "usage" not in data
        assert not (run_dir / "run-metrics.json").exists()

    def test_R20_T4_fr10_defer_keeps_the_worktree(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        assert worktree.is_dir()
        assert str(worktree) in git(root, "worktree", "list", "--porcelain")

    def test_R20_T5_fr10_defer_keeps_the_config_required_check(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)

        rc = bookkeeping_modules.main.main(
            _args("post_triage", root, worktree, "--defer-finalize", "--client", "claude-code")
        )

        assert rc == 2
        assert json.loads(capsys.readouterr().out.strip()) == {
            "ok": False, "command": "post_triage", "error": "config_required",
        }
        assert _state(run_dir)["phase"] == "triaging"
        assert _project(run_dir)["phase"] == "triaging"

    def test_fr10_defer_keeps_existing_testing_keys(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree, testing={"placed_files": ["a.env"]})

        _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        assert _state(run_dir)["testing"] == {"placed_files": ["a.env"], "status": "pending"}

    def test_fr10_defer_without_run_state_still_answers_ok(self, bookkeeping_modules, capsys, run_dir) -> None:
        output = _run(bookkeeping_modules, capsys, _args("post_triage", "/work/x", "/work/y", "--defer-finalize"))

        assert output["deferred"] is True
        assert (output["qc_status"], output["triage_status"], output["manual_test_count"]) == (None, None, 0)


class TestFinalize:
    def test_R20_T6_fr10_finalize_prints_today_fields_plus_the_test_verdict(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert set(TODAY_KEYS) <= set(output)
        assert output["command"] == "finalize"
        assert output["test_status"] == "fixed"
        assert output["test_status_reason"] is None
        assert isinstance(output["testing_cost_usd"], float)

    def test_R20_T7_fr23_finalize_writes_the_verdict_report_and_index(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert _json(run_dir / "e2e-results.json")["status"] == "fixed"
        assert "**Test verdict:** fixed" in (run_dir / "test-report.md").read_text(encoding="utf-8")
        assert (run_dir / "evidence" / "index.json").is_file()

    def test_R20_T8_fr10_finalize_records_the_final_lock_status(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        assert bookkeeping_modules.e2e.lock_e2e(RUN_ID)["locked"] is True
        e2e_path = run_dir / "e2e.md"
        os.chmod(e2e_path, stat.S_IRUSR | stat.S_IWUSR)
        e2e_path.write_text(E2E.replace("Open the import page", "Open the export page"), encoding="utf-8")

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        lock = _json(run_dir / "e2e-results.json")["lock"]
        assert lock["intact"] is False
        assert {"case": "M-1", "change": "changed"} in lock["violations"]

    def test_fr13_a_case_changed_after_its_last_pass_is_closed_as_failing(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        bookkeeping_modules.e2e.lock_e2e(RUN_ID)
        e2e_path = run_dir / "e2e.md"
        os.chmod(e2e_path, stat.S_IRUSR | stat.S_IWUSR)
        e2e_path.write_text(E2E.replace("Open the import page", "Open the export page"), encoding="utf-8")

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        case = next(entry for entry in _json(run_dir / "e2e-results.json")["cases"] if entry["id"] == "M-1")
        assert case["result"] == "fail"
        assert "lock violation" in case["observed"]
        assert output["test_status"] == "failing"

    def test_R20_T9_fr66_finalize_removes_listed_files_still_placed(
        self, bookkeeping_modules, capsys, run_dir, project, monkeypatch
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        bookkeeping_modules.state.update_run_state(RUN_ID, testing={"status": "running",
                                                                    "placed_files": ["secrets.json"]})
        (worktree / "secrets.json").write_text("sentinel", encoding="utf-8")
        monkeypatch.setattr(bookkeeping_modules.main, "_remove_worktree", lambda *a, **k: (False, "kept"))

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert not (worktree / "secrets.json").exists()
        assert _state(run_dir)["testing"]["placed_files"] == []

    def test_R20_T10_fr35_finalize_writes_factory_outcomes_and_testing_escapes(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        document = well_formed()
        document["run_id"] = RUN_ID
        fixed, minor = find(document, "F-1"), find(document, "F-2")
        fixed["id"], minor["id"] = "F-2", "F-1"
        document["testing"] = {"self_checks": [], "rounds": [
            {"round": 1, "cases": [{"case": "M-4", "qc_finding": None, "commits": ["f1"]}]},
        ]}
        assert bookkeeping_modules.findings.validate(document) == []
        (run_dir / "findings.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert find(_json(run_dir / "findings.json"), "F-2")["outcome"]["value"] == "fixed-by-triage"
        escapes = _json(run_dir / "run-metrics.json")["escapes"]
        assert [(entry["id"], entry["case"], entry["found_in"]) for entry in escapes] == [("E-1", "M-4", "testing")]

    def test_R20_T11_ac12_the_diff_includes_a_fix_commit(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        commit_file(worktree, "src/guard.py", "def handle_null():\n    return None\n", "fix(e2e): M-4 handle null")

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        diff_text = (run_dir / "DIFF.md").read_text(encoding="utf-8")
        assert "src/guard.py" in diff_text
        assert "def handle_null():" in diff_text

    def test_R20_T12_fr10_finalize_ends_the_run_completed_with_the_verdict(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        data = _state(run_dir)
        assert _project(run_dir)["phase"] == "complete"
        assert (data["status"], data["phase"], data["test_status"]) == ("completed", "complete", "fixed")

    def test_R20_T13_ac15_a_failing_verdict_still_finishes_completed(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree, phase="testing")
        _write_results(run_dir, [_case("M-1", "pass"), _case("M-2", "fail", failure_class="product-bug")])

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        data = _state(run_dir)
        assert (data["status"], data["test_status"]) == ("completed", "failing")

    def test_R20_T14_ac12_usage_over_tester_and_fixer_transcripts_is_priced_testing_rows(
        self, bookkeeping_modules, capsys, run_dir, project, tmp_path, isolated_client_transcripts
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        _transcripts(isolated_client_transcripts / "projects")
        config = tmp_path / "cfg.json"
        config.write_text(json.dumps({"usage_prices": {"unit": "usd_per_million_tokens", "models": {MODEL: RATES}}}),
                          encoding="utf-8")

        output = _run(bookkeeping_modules, capsys,
                      _args("finalize", root, worktree, "--client", "claude-code", "--config", str(config)))

        data = _state(run_dir)
        assert data["usage"]["status"] == "captured"
        assert data["usage"]["pricing"] == "priced"
        assert data["usage"]["by_phase"]["testing"]["input"] > 0
        rows = _json(run_dir / "run-metrics.json")["usage"]["rows"]
        testing_rows = [row for row in rows if row["phase"] == "testing"]
        assert {row["role"] for row in testing_rows} == {"tester", "fixer", "test_checker", "lens", "checker"}
        assert {row["model"] for row in testing_rows} == {MODEL}
        expected = sum(
            sum(row[field] * RATES[field] for field in RATES) / 1_000_000 for row in testing_rows
        )
        assert output["testing_cost_usd"] == pytest.approx(expected)
        assert output["testing_cost_usd"] == data["phase_timings"]["testing"]["cost_usd"]
        assert output["testing_cost_usd"] > 0

    def test_R20_T15_fr38_run_metrics_carry_the_test_verdict_and_testing_summary(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        metrics = _json(run_dir / "run-metrics.json")
        assert metrics["test_status"] == "fixed"
        assert metrics["test_status_reason"] is None
        details = metrics["testing"].pop("pass_details")
        assert metrics["testing"] == {"rounds_used": 1, "passes": 3, "pauses": 0,
                                      "cost_usd": output["testing_cost_usd"]}
        assert [entry["pass"] for entry in details] == [1, 2, 3]

    def test_R7_T20_the_summarys_existing_keys_keep_their_meaning(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        testing = _json(run_dir / "run-metrics.json")["testing"]
        assert (testing["rounds_used"], testing["passes"], testing["pauses"]) == (1, 3, 0)
        assert testing["cost_usd"] == output["testing_cost_usd"]
        assert len(testing["pass_details"]) == 3

    def test_R20_T16_fr10_finalize_removes_the_worktree_and_keeps_the_branch(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert output["worktree_removed"] is True
        assert not worktree.exists()
        assert git(root, "branch", "--list", DEV).strip().lstrip("* ") == DEV

    def test_R20_T17_fr20_a_recorded_not_run_is_carried_through_finalize(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        reason = "test agent failed at initial: crashed"
        _seed(bookkeeping_modules, run_dir, root, worktree, phase="testing", test_status="not_run",
              test_status_reason=reason)
        _write_results(run_dir, [_case("M-1", "pass")])

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        data = _state(run_dir)
        assert (data["test_status"], data["test_status_reason"]) == ("not_run", reason)
        results = _json(run_dir / "e2e-results.json")
        assert (results["status"], results["status_reason"]) == ("not_run", reason)

    def test_R20_T18_fr10_finalize_without_results_still_completes(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree, phase="testing", test_status="not_run",
              test_status_reason="e2e.md missing")

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        data = _state(run_dir)
        assert (data["status"], data["test_status"], data["test_status_reason"]) == (
            "completed", "not_run", "e2e.md missing")
        assert output["ok"] is True
        assert not (run_dir / "e2e-results.json").exists()
        assert not (run_dir / "test-report.md").exists()

    def test_R20_T22_fr23_after_finalize_artifacts_list_the_testing_artifacts(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        artifacts = _state(run_dir)["artifacts"]
        assert artifacts["e2e-results.json"]["kind"] == "e2e_results"
        assert artifacts["test-report.md"]["kind"] == "test_report"
        assert artifacts["evidence/"]["kind"] == "evidence_dir"
        assert artifacts["evidence/index.json"]["kind"] == "evidence_index"

    def test_fr10_finalize_marks_the_testing_phase_done(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        bookkeeping_modules.state.update_run_state(RUN_ID, testing={"status": "running", "stage": "end",
                                                                    "step": "finalize", "pauses": [{"action": "resume"}]})

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        testing = _state(run_dir)["testing"]
        assert (testing["status"], testing["step"], testing["rounds_used"]) == ("done", "done", 1)
        assert testing["ended_at"]
        assert _json(run_dir / "run-metrics.json")["testing"]["pauses"] == 1

    def test_fr10_finalize_keeps_the_config_required_check(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)

        rc = bookkeeping_modules.main.main(_args("finalize", root, worktree, "--client", "claude-code"))

        assert rc == 2
        assert json.loads(capsys.readouterr().out.strip())["error"] == "config_required"
        assert _state(run_dir)["phase"] == "testing"

    def test_fr20_an_invalid_results_file_is_left_alone_and_the_verdict_still_lands(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        (run_dir / "evidence" / "M-1" / "p1-01-expected.png").unlink()
        before = (run_dir / "e2e-results.json").read_bytes()

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert (run_dir / "e2e-results.json").read_bytes() == before
        assert output["test_status"] == "fixed"
        assert _state(run_dir)["test_status"] == "fixed"

    def test_fr20_an_unreadable_results_file_finalizes_on_the_recorded_state(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree, phase="testing")
        (run_dir / "e2e-results.json").write_text("{broken", encoding="utf-8")

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert (output["test_status"], output["test_status_reason"]) == ("not_run", "no runnable case")
        assert _state(run_dir)["status"] == "completed"


    @pytest.mark.parametrize("seam", ["testing.finalize_results", "testing.remove_files",
                                      "outcomes.write_factory_outcomes", "metrics.merge_run_metrics"])
    def test_fr10_a_failing_testing_step_never_stops_finalize(
        self, bookkeeping_modules, capsys, run_dir, project, monkeypatch, seam
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        bookkeeping_modules.state.update_run_state(RUN_ID, testing={"placed_files": ["secrets.json"]})
        module, name = seam.split(".")

        def boom(*args, **kwargs):
            raise TimeoutError("lock")

        monkeypatch.setattr(getattr(bookkeeping_modules, module), name, boom)

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert output["ok"] is True
        assert _state(run_dir)["status"] == "completed"
        assert output["test_status"] in ("fixed", "not_run")

    def test_fr35_an_outcomes_refusal_is_logged_and_finalize_completes(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _fixed_run(bookkeeping_modules, run_dir, root, worktree)
        (run_dir / "findings.json").write_text(json.dumps({"schema_version": 1}), encoding="utf-8")

        output = _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        assert (output["ok"], output["test_status"]) == (True, "fixed")

    def test_fr23_evidence_without_results_still_gets_its_index(
        self, bookkeeping_modules, capsys, run_dir, project
    ) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree, phase="testing", test_status="not_run",
              test_status_reason="test agent failed at initial: crashed")
        (run_dir / "evidence" / "M-1").mkdir(parents=True)
        (run_dir / "evidence" / "M-1" / "p1-01-start.png").write_bytes(PNG)

        _run(bookkeeping_modules, capsys, _args("finalize", root, worktree))

        index = _json(run_dir / "evidence" / "index.json")
        assert [entry["path"] for entry in index["entries"]] == ["evidence/M-1/p1-01-start.png"]

    def test_fr10_defer_survives_a_missing_project_json(self, bookkeeping_modules, capsys, run_dir, project) -> None:
        root, worktree = project
        _seed(bookkeeping_modules, run_dir, root, worktree)
        (run_dir / "project.json").unlink()

        output = _run(bookkeeping_modules, capsys, _args("post_triage", root, worktree, "--defer-finalize"))

        assert (output["ok"], output["triage_status"]) == (True, "partial")
        assert _state(run_dir)["phase"] == "testing"


class TestPlainPostTriage:
    def test_R20_T19_ac12_plain_post_triage_matches_its_recorded_baseline(
        self, stubbed, capsys, run_dir
    ) -> None:
        _parity_seed(stubbed, run_dir)

        output = _run(stubbed, capsys, _args("post_triage", "/work/inventory", "/work/trees/inventory-run-0001"))

        assert _parity_snapshot(output, run_dir) == json.loads(BASELINE.read_text(encoding="utf-8"))

    def test_R20_T20_ac12_plain_post_triage_carries_a_bootstrap_verdict(self, stubbed, capsys, run_dir) -> None:
        _seed(stubbed, run_dir, "/work/inventory", "/work/trees/inventory-run-0001", test_status="n/a",
              test_status_reason="not configured")

        _run(stubbed, capsys, _args("post_triage", "/work/inventory", "/work/trees/inventory-run-0001"))

        data = _state(run_dir)
        assert (data["status"], data["test_status"], data["test_status_reason"]) == (
            "completed", "n/a", "not configured")

    def test_R20_T21_fr10_plain_post_triage_without_a_bootstrap_verdict_adds_no_test_field(
        self, stubbed, capsys, run_dir
    ) -> None:
        _seed(stubbed, run_dir, "/work/inventory", "/work/trees/inventory-run-0001")

        _run(stubbed, capsys, _args("post_triage", "/work/inventory", "/work/trees/inventory-run-0001"))

        data = _state(run_dir)
        assert "test_status" not in data
        assert "test_status_reason" not in data


def _transcripts(root: Path) -> None:
    session = root / "-work-inventory" / "session-aaaa1111"
    subagents = session / "subagents"
    subagents.mkdir(parents=True)
    mention = {"type": "user", "message": {"role": "user",
                                           "content": f"- factory_dir: ~/.cfab/factory/runs/{RUN_ID}"}}

    def assistant(message_id: str, minute: int, tokens: int) -> dict:
        return {"type": "assistant", "timestamp": f"2026-01-05T10:{minute:02d}:00Z", "isSidechain": False,
                "uuid": f"uuid-{message_id}", "message": {"id": message_id, "model": MODEL,
                                                          "usage": {"input_tokens": tokens, "output_tokens": 10}}}

    agents = [
        ("t1", "factory-tester", None, "", [mention, assistant("t", 1, 1000)]),
        ("f1", "factory-fixer", None, "", [mention, assistant("f", 2, 2000)]),
        ("c1", None, "t1", "test checker repair M-1", [assistant("c", 3, 300)]),
        ("l1", None, "f1", "fix self-check lens A", [assistant("l", 4, 400)]),
        ("k1", None, "f1", "fix self-check checker M-1", [assistant("k", 5, 500)]),
    ]
    for agent_id, agent_type, parent, description, lines in agents:
        meta: dict = {"agentType": agent_type, "description": description}
        if parent is not None:
            meta["parentAgentId"] = parent
        (subagents / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (subagents / f"agent-{agent_id}.jsonl").write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
        )
