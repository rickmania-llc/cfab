"""Terminal commands take the config path only explicitly, and report pricing after the run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

STARTED = "2026-01-05T09:00:00+00:00"
RATES = {"input": 3.0, "cache_write": 0.0, "cache_write_long": 0.0, "cache_read": 0.0, "output": 0.0}
TWO_MODEL_ROWS = [
    {"phase": "qc", "role": "orchestrator", "model": "example-model-a", "input": 1_000_000, "calls": 1},
    {"phase": "qc", "role": "lens", "model": "example-model-b", "input": 1_000_000, "calls": 1},
]


class FakeAdapter:
    client_id = "example-client"

    def __init__(self, rows) -> None:
        self.rows = rows

    def collect(self, *, run_id, started_at, deadline):
        return {"rows": self.rows, "spans": {}}


@pytest.fixture
def main(bookkeeping_modules, monkeypatch):
    main = bookkeeping_modules.main
    monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
    monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: (True, "removed"))
    return main


def _use_rows(mods, monkeypatch, rows) -> None:
    adapter = FakeAdapter(rows)
    monkeypatch.setitem(mods.usage_adapters.ADAPTERS, "example-client", lambda: adapter)


def _config(tmp_path: Path, models: dict, name: str = "config.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"usage_prices": {"unit": "usd_per_million_tokens", "models": models}}), encoding="utf-8")
    return path


def _run_dir(cfab: Path, run_id: str) -> Path:
    return cfab / "factory" / "runs" / run_id


def _seed(mods, tmp_path: Path, run_id: str = "run-0001") -> Path:
    worktree = tmp_path / "trees" / f"inventory-{run_id}"
    worktree.mkdir(parents=True)
    mods.phases.write_project_json(
        run_id,
        worktree_path=str(worktree),
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        phase="triaging",
        requirement_count=1,
    )
    mods.state.write_run_state(
        run_id,
        status="running",
        phase="triaging",
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        worktree_path=str(worktree),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at=STARTED,
        last_heartbeat_at=STARTED,
    )
    run_dir = _run_dir(Path(mods.paths.get_cfab_dir()), run_id)
    (run_dir / "qc-report.md").write_text("# QC\n\n## Verdict: clean\n", encoding="utf-8")
    (run_dir / "triage-report.md").write_text("# Triage\n\n## Verdict: clean\n", encoding="utf-8")
    return worktree


def _argv(command: str, run_id: str, tmp_path: Path, *extra: str) -> list[str]:
    argv = [command, "--run-id", run_id]
    if command == "post_triage":
        argv += [
            "--worktree-path", str(tmp_path / "trees" / f"inventory-{run_id}"),
            "--plan-path", str(tmp_path / "plan.md"),
            "--plan-slug", "1-batch-import",
            "--project-name", "inventory",
            "--project-root", str(tmp_path / "repo"),
            "--base-branch", "main",
            "--dev-branch", "dev-batch-import",
            "--started-at", STARTED,
        ]
    return argv + list(extra)


def _call(main, capsys, argv) -> tuple[int, dict]:
    rc = main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _state(cfab: Path, run_id: str = "run-0001") -> dict:
    return json.loads((_run_dir(cfab, run_id) / "run-state.json").read_text(encoding="utf-8"))


def _snapshot(run_dir: Path) -> tuple:
    return (sorted(p.name for p in run_dir.iterdir()), (run_dir / "run-state.json").read_bytes())


class TestConfigRequired:
    def test_R5_T1_fr12_post_triage_with_client_and_no_config_exits_2(self, bookkeeping_modules, main, tmp_path, capsys) -> None:
        _seed(bookkeeping_modules, tmp_path)

        rc, payload = _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "claude-code"))

        assert rc == 2
        assert payload == {"ok": False, "command": "post_triage", "error": "config_required"}

    def test_R5_T2_fr12_config_required_post_triage_changes_nothing(self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys) -> None:
        worktree = _seed(bookkeeping_modules, tmp_path)
        run_dir = _run_dir(fake_cfab, "run-0001")
        before = _snapshot(run_dir)
        phase_before = json.loads((run_dir / "project.json").read_text(encoding="utf-8"))["phase"]

        _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "claude-code"))

        assert _snapshot(run_dir) == before
        for name in ("run-metrics.json", "DIFF.md", "diff.html"):
            assert not (run_dir / name).exists()
        assert json.loads((run_dir / "project.json").read_text(encoding="utf-8"))["phase"] == phase_before
        assert worktree.is_dir()

    @pytest.mark.parametrize("command", ["fail", "cancel"])
    def test_R5_T3_R5_T4_fr12_fail_and_cancel_with_client_and_no_config_exit_2(
        self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys, command
    ) -> None:
        worktree = _seed(bookkeeping_modules, tmp_path)
        state_bytes = (_run_dir(fake_cfab, "run-0001") / "run-state.json").read_bytes()

        rc, payload = _call(main, capsys, [command, "--run-id", "run-0001", "--client", "claude-code"])

        assert rc == 2
        assert payload == {"ok": False, "command": command, "error": "config_required"}
        assert (_run_dir(fake_cfab, "run-0001") / "run-state.json").read_bytes() == state_bytes
        assert worktree.is_dir()

    def test_R5_T5_fr12_terminal_commands_succeed_without_client(self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys) -> None:
        expected = {"post_triage": "completed", "fail": "failed", "cancel": "cancelled"}
        for index, (command, status) in enumerate(expected.items()):
            run_id = f"run-000{index + 1}"
            _seed(bookkeeping_modules, tmp_path, run_id)

            rc, payload = _call(main, capsys, _argv(command, run_id, tmp_path))

            assert rc == 0 and payload["ok"] is True
            assert _state(fake_cfab, run_id)["status"] == status

    def test_R5_T6_fr12_config_without_client_is_accepted(self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys) -> None:
        _seed(bookkeeping_modules, tmp_path)

        rc, payload = _call(main, capsys, ["fail", "--run-id", "run-0001", "--config", str(_config(tmp_path, {}))])

        assert rc == 0 and payload["ok"] is True
        assert _state(fake_cfab)["status"] == "failed"

    def test_R5_T7_fr12_cancel_works_with_the_cli_cancel_namespace(self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys) -> None:
        _seed(bookkeeping_modules, tmp_path)
        args = argparse.Namespace(
            run_id="run-0001", worktree_path=None, plan_path=None, project_name=None, project_root=None,
            base_branch=None, dev_branch=None, started_at=None, phase=None, model=None, pid=None,
            keep_worktree=False,
        )

        assert main.cmd_cancel(args) == 0

        data = _state(fake_cfab)
        assert data["status"] == "cancelled"
        assert data["usage"]["status"] == "empty" and data["usage"]["reason"] == "no_client"

    def test_R5_T8_fr12_paths_has_no_implicit_config_path(self, bookkeeping_modules) -> None:
        assert not hasattr(bookkeeping_modules.paths, "get_factory_config_path")

    def test_R5_T9_fr12_missing_config_never_falls_back_to_the_default_location(
        self, bookkeeping_modules, main, fake_cfab, tmp_path, capsys, monkeypatch
    ) -> None:
        default = fake_cfab / "factory" / "config.json"
        default.parent.mkdir(parents=True, exist_ok=True)
        default.write_text(json.dumps({"usage_prices": {"unit": "usd_per_million_tokens",
                                                        "models": {"example-model-a": RATES}}}), encoding="utf-8")
        _use_rows(bookkeeping_modules, monkeypatch, [
            {"phase": "executing", "role": "orchestrator", "model": "example-model-a", "input": 3_500_000, "calls": 1},
        ])
        _seed(bookkeeping_modules, tmp_path)

        _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "example-client",
                                  "--config", str(tmp_path / "absent.json")))

        data = _state(fake_cfab)
        assert data["usage"]["pricing"] == "unpriced"
        assert data["usage"]["pricing_reason"] == "no_config"
        assert data["total_cost_usd"] == 0.0
        assert data["usage"]["totals"]["input"] == 3_500_000


class TestPricingInOutput:
    def test_R5_T10_fr13_post_triage_reports_partial_pricing(self, bookkeeping_modules, main, tmp_path, capsys, monkeypatch) -> None:
        _use_rows(bookkeeping_modules, monkeypatch, TWO_MODEL_ROWS)
        _seed(bookkeeping_modules, tmp_path)
        config = _config(tmp_path, {"example-model-a": RATES})

        _, payload = _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "example-client", "--config", str(config)))

        assert payload["pricing"] == "partial"
        assert payload["unpriced_models"] == ["example-model-b"]

    def test_R5_T11_fr13_post_triage_reports_unpriced(self, bookkeeping_modules, main, tmp_path, capsys, monkeypatch) -> None:
        _use_rows(bookkeeping_modules, monkeypatch, TWO_MODEL_ROWS)
        _seed(bookkeeping_modules, tmp_path)
        config = _config(tmp_path, {})

        _, payload = _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "example-client", "--config", str(config)))

        assert payload["pricing"] == "unpriced"
        assert payload["unpriced_models"] == ["example-model-a", "example-model-b"]

    def test_R5_T12_fr13_post_triage_reports_priced(self, bookkeeping_modules, main, tmp_path, capsys, monkeypatch) -> None:
        _use_rows(bookkeeping_modules, monkeypatch, TWO_MODEL_ROWS)
        _seed(bookkeeping_modules, tmp_path)
        config = _config(tmp_path, {"example-model-a": RATES, "example-model-b": RATES})

        _, payload = _call(main, capsys, _argv("post_triage", "run-0001", tmp_path, "--client", "example-client", "--config", str(config)))

        assert payload["pricing"] == "priced"
        assert payload["unpriced_models"] == []

    def test_R5_T13_fr13_fail_and_cancel_report_pricing(self, bookkeeping_modules, main, tmp_path, capsys, monkeypatch) -> None:
        _use_rows(bookkeeping_modules, monkeypatch, TWO_MODEL_ROWS)
        config = _config(tmp_path, {"example-model-a": RATES})
        for run_id, command in (("run-0001", "fail"), ("run-0002", "cancel")):
            _seed(bookkeeping_modules, tmp_path, run_id)

            _, payload = _call(main, capsys, [command, "--run-id", run_id, "--client", "example-client", "--config", str(config)])

            assert payload["pricing"] == "partial"
            assert payload["unpriced_models"] == ["example-model-b"]

    def test_R5_T14_fr13_output_carries_pricing_keys_without_client(self, bookkeeping_modules, main, tmp_path, capsys) -> None:
        _seed(bookkeeping_modules, tmp_path)

        _, payload = _call(main, capsys, _argv("post_triage", "run-0001", tmp_path))

        assert payload["pricing"] == "unpriced"
        assert payload["unpriced_models"] == []
