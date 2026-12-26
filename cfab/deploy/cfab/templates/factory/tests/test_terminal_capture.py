"""Terminal writes capture and price usage, populate run-state cost fields and write run-metrics.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

RUN_ID = "run-0001"
STARTED = "2026-01-05T09:00:00+00:00"
RATES = {"input": 3.0, "cache_write": 3.75, "cache_write_long": 6.0, "cache_read": 0.3, "output": 15.0}
METRICS_KEYS = [
    "schema_version", "run_id", "status", "generated_at", "test_contract", "contract_gate",
    "disputes", "usage", "phase_timings", "total_cost_usd",
]


def _row(phase: str, role: str = "orchestrator", model: str = "example-model-a", **counts) -> dict:
    base = {"input": 0, "cache_write": 0, "cache_write_long": 0, "cache_read": 0, "output": 0, "calls": 1}
    return {"phase": phase, "role": role, "model": model, **{**base, **counts}}


ROWS = [
    _row("init", input=1_000_000),
    _row("executing", input=2_000_000, output=100_000),
    _row("qc", role="lens", model="example-model-b", input=500_000),
]
SPANS = {
    "init": {"started_at": "2026-01-05T09:00:05+00:00", "elapsed_ms": 60_000},
    "executing": {"started_at": "2026-01-05T09:02:00+00:00", "elapsed_ms": 1_800_000},
    "qc": {"started_at": "2026-01-05T09:40:00+00:00", "elapsed_ms": 600_000},
}


class RecordingAdapter:
    client_id = "example-client"

    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result = result if result is not None else {"rows": ROWS, "spans": SPANS}
        self.error = error
        self.started_at: list = []

    def collect(self, *, run_id, started_at, deadline):
        self.started_at.append(started_at)
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def run_dir(fake_cfab: Path) -> Path:
    return fake_cfab / "factory" / "runs" / RUN_ID


@pytest.fixture
def main(bookkeeping_modules, monkeypatch: pytest.MonkeyPatch):
    main = bookkeeping_modules.main
    monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
    monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: (True, "removed"))
    return main


@pytest.fixture
def adapter(bookkeeping_modules, monkeypatch: pytest.MonkeyPatch) -> RecordingAdapter:
    instance = RecordingAdapter()
    monkeypatch.setitem(bookkeeping_modules.usage_adapters.ADAPTERS, "example-client", lambda: instance)
    return instance


@pytest.fixture
def priced_config(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"usage_prices": {"unit": "usd_per_million_tokens", "models": {"example-model-a": RATES}}}),
        encoding="utf-8",
    )
    return path


def _seed(mods, **extra) -> None:
    mods.state.write_run_state(
        RUN_ID,
        status="running",
        phase="triaging",
        project_name="inventory",
        project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001",
        plan_path="/work/plans/1-batch-import-plan.md",
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at=STARTED,
        last_heartbeat_at=STARTED,
    )
    if extra:
        mods.state.update_run_state(RUN_ID, **extra)


def _args(command: str, *extra: str) -> list[str]:
    argv = [command, "--run-id", RUN_ID]
    if command == "post_triage":
        argv += [
            "--worktree-path", "/work/trees/inventory-run-0001",
            "--plan-path", "/work/plans/1-batch-import-plan.md",
            "--plan-slug", "1-batch-import",
            "--project-name", "inventory",
            "--project-root", "/work/inventory",
            "--base-branch", "main",
            "--dev-branch", "dev-batch-import",
            "--started-at", "2026-01-04T00:00:00+00:00",
        ]
    return argv + list(extra)


def _run(main, capsys, command: str, *extra: str) -> dict:
    assert main.main(_args(command, *extra)) == 0
    return json.loads(capsys.readouterr().out.strip())


def _state(run_dir: Path) -> dict:
    return json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))


def _metrics(run_dir: Path) -> dict:
    return json.loads((run_dir / "run-metrics.json").read_text(encoding="utf-8"))


class TestR13CapturedRun:
    def test_post_triage_populates_usage_timings_total_and_metrics(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path
    ) -> None:
        _seed(bookkeeping_modules)
        (run_dir / "progress.md").write_text(
            "## Requirement 1: A\n\n- **Status**: complete\n- **Dispute**: [R1-T2] contradicts the RD\n",
            encoding="utf-8",
        )

        payload = _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(priced_config))

        data = _state(run_dir)
        assert data["usage"]["status"] == "captured"
        assert data["usage"]["adapter"] == "example-client"
        assert data["usage"]["pricing"] == "partial"
        assert data["usage"]["unpriced_models"] == ["example-model-b"]
        assert data["usage"]["totals"]["input"] == 3_500_000
        assert list(data["usage"]) == [
            "adapter", "status", "reason", "pricing", "pricing_reason", "unpriced_models",
            "totals", "by_phase", "by_role",
        ]
        assert list(data["phase_timings"]) == ["init", "executing", "qc"]
        assert data["phase_timings"]["init"] == {
            "started_at": "2026-01-05T09:00:05+00:00", "elapsed_ms": 60_000, "cost_usd": 3.0,
        }
        assert data["phase_timings"]["executing"]["cost_usd"] == 7.5
        assert data["phase_timings"]["qc"]["cost_usd"] == 0.0
        assert data["total_cost_usd"] == round(sum(e["cost_usd"] for e in data["phase_timings"].values()), 6)
        assert data["total_cost_usd"] == 10.5
        assert payload["total_cost_usd"] == 10.5
        assert payload["usage_status"] == "captured"
        assert payload["dispute_count"] == 1

        metrics = _metrics(run_dir)
        assert list(metrics) == METRICS_KEYS
        assert metrics["schema_version"] == 1
        assert metrics["status"] == "completed"
        assert metrics["disputes"] == [{"stub_id": "R1-T2", "reason": "contradicts the RD"}]
        assert [row["model"] for row in metrics["usage"]["rows"]] == [
            "example-model-a", "example-model-a", "example-model-b",
        ]
        assert metrics["phase_timings"] == data["phase_timings"]
        assert metrics["total_cost_usd"] == 10.5

    def test_adapter_receives_started_at_from_prior_run_state(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(priced_config))

        assert adapter.started_at == [STARTED]

    def test_adapter_falls_back_to_the_started_at_arg(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path
    ) -> None:
        _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(priced_config))

        assert adapter.started_at == ["2026-01-04T00:00:00+00:00"]

    def test_fr12_config_naming_a_missing_file_records_tokens_at_zero_cost(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, tmp_path: Path
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(tmp_path / "absent.json"))

        data = _state(run_dir)
        assert data["usage"]["status"] == "captured"
        assert data["usage"]["pricing"] == "unpriced"
        assert data["usage"]["pricing_reason"] == "no_config"
        assert data["usage"]["totals"]["input"] == 3_500_000
        assert all(entry["cost_usd"] == 0.0 for entry in data["phase_timings"].values())
        assert data["total_cost_usd"] == 0.0

    def test_captured_cost_wins_over_the_legacy_flag(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(priced_config),
             "--total-cost-usd", "99")

        assert _state(run_dir)["total_cost_usd"] == 10.5

    @pytest.mark.parametrize("command,status", [("fail", "failed"), ("cancel", "cancelled")])
    def test_fail_and_cancel_capture_the_same_way(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path,
        command: str, status: str,
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, command, "--client", "example-client", "--config", str(priced_config))

        data = _state(run_dir)
        assert data["status"] == status
        assert data["usage"]["status"] == "captured"
        assert data["total_cost_usd"] == 10.5
        metrics = _metrics(run_dir)
        assert metrics["status"] == status
        assert metrics["total_cost_usd"] == 10.5


class TestR13EmptyCapture:
    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_no_client_records_empty_usage_and_leaves_cost_fields(
        self, run_dir: Path, capsys, bookkeeping_modules, main, command: str
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, command)

        data = _state(run_dir)
        assert data["usage"]["status"] == "empty"
        assert data["usage"]["reason"] == "no_client"
        assert data["usage"]["adapter"] == "none"
        assert data["phase_timings"] == {}
        assert data["total_cost_usd"] == 0.0
        metrics = _metrics(run_dir)
        assert list(metrics) == METRICS_KEYS
        assert metrics["usage"]["rows"] == []
        assert metrics["disputes"] == []
        assert metrics["test_contract"] is None
        assert metrics["contract_gate"] is None

    def test_unknown_client_records_no_adapter(
        self, run_dir: Path, capsys, bookkeeping_modules, main, priced_config: Path
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage", "--client", "unregistered-client", "--config", str(priced_config))

        assert _state(run_dir)["usage"]["reason"] == "no_adapter"

    def test_legacy_flag_is_kept_when_capture_is_empty(
        self, run_dir: Path, capsys, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules)

        payload = _run(main, capsys, "post_triage", "--total-cost-usd", "1.5")

        assert _state(run_dir)["total_cost_usd"] == 1.5
        assert payload["total_cost_usd"] == 1.5

    def test_empty_capture_keeps_prior_phase_timings_and_total(
        self, run_dir: Path, capsys, bookkeeping_modules, main
    ) -> None:
        prior_timings = {"qc": {"started_at": STARTED, "elapsed_ms": 5, "cost_usd": 0.25}}
        _seed(bookkeeping_modules, phase_timings=prior_timings, total_cost_usd=0.25)

        _run(main, capsys, "fail")

        data = _state(run_dir)
        assert data["phase_timings"] == prior_timings
        assert data["total_cost_usd"] == 0.25

    def test_no_prior_run_state_still_writes_both_files(self, run_dir: Path, capsys, main) -> None:
        _run(main, capsys, "fail")

        assert _state(run_dir)["usage"]["reason"] == "no_client"
        assert _metrics(run_dir)["status"] == "failed"


class TestR13OrderingAndFailures:
    def test_metrics_file_exists_before_worktree_removal(
        self, run_dir: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        seen: list[bool] = []

        def removal(*_a, **_k):
            seen.append((run_dir / "run-metrics.json").exists())
            return True, "removed"

        monkeypatch.setattr(main, "_remove_worktree", removal)
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage")
        (run_dir / "run-metrics.json").unlink()
        _run(main, capsys, "fail")

        assert seen == [True, True]

    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_capture_raising_leaves_terminal_write_and_removal_intact(
        self, run_dir: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch, command: str,
        priced_config: Path,
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        removed: list[bool] = []
        monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: removed.append(True) or (True, "removed"))

        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.usage, "measure_run", boom)
        _seed(bookkeeping_modules)

        payload = _run(main, capsys, command, "--client", "example-client", "--config", str(priced_config))

        assert payload["ok"] is True
        data = _state(run_dir)
        assert data["status"] in {"completed", "failed", "cancelled"}
        assert data["usage"]["reason"] == "adapter_error"
        assert removed == [True]
        assert _metrics(run_dir)["usage"]["reason"] == "adapter_error"

    @pytest.mark.parametrize(
        "command,status", [("post_triage", "completed"), ("fail", "failed"), ("cancel", "cancelled")]
    )
    def test_namespace_without_client_or_config_still_writes_terminal_state(
        self, run_dir: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch,
        command: str, status: str,
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        removed: list[bool] = []
        monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: removed.append(True) or (True, "removed"))
        _seed(bookkeeping_modules)
        # In-process callers (the `cfab run cancel` gateway) build a Namespace
        # by hand that predates the usage flags.
        args = main._build_parser().parse_args(_args(command))
        del args.client, args.config

        assert args.func(args) == 0

        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        data = _state(run_dir)
        assert data["status"] == status
        assert data["usage"]["reason"] == "no_client"
        assert _metrics(run_dir)["status"] == status
        assert removed == [True]

    @pytest.mark.parametrize(
        "command,status", [("post_triage", "completed"), ("fail", "failed"), ("cancel", "cancelled")]
    )
    def test_terminal_write_raising_still_writes_metrics_and_removes_the_worktree(
        self, run_dir: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch,
        adapter, priced_config: Path, command: str, status: str,
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        removed: list[bool] = []
        monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: removed.append(True) or (True, "removed"))

        def boom(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.state, "finalize_run_state", boom)
        _seed(bookkeeping_modules)

        payload = _run(main, capsys, command, "--client", "example-client", "--config", str(priced_config))

        assert payload["ok"] is True
        assert _state(run_dir)["status"] == "running"
        metrics = _metrics(run_dir)
        assert metrics["status"] == status
        assert metrics["total_cost_usd"] == 10.5
        assert list(metrics["phase_timings"]) == ["init", "executing", "qc"]
        assert removed == [True]

    def test_adapter_raising_is_recorded_as_adapter_error(
        self, run_dir: Path, capsys, bookkeeping_modules, main, monkeypatch: pytest.MonkeyPatch, priced_config: Path
    ) -> None:
        broken = RecordingAdapter(error=KeyError("layout changed"))
        monkeypatch.setitem(bookkeeping_modules.usage_adapters.ADAPTERS, "example-client", lambda: broken)
        _seed(bookkeeping_modules)

        _run(main, capsys, "cancel", "--client", "example-client", "--config", str(priced_config))

        assert _state(run_dir)["usage"]["reason"] == "adapter_error"

    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_metrics_writer_raising_leaves_terminal_write_and_removal_intact(
        self, run_dir: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch, command: str
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        removed: list[bool] = []
        monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: removed.append(True) or (True, "removed"))

        def boom(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.metrics, "write_run_metrics", boom)
        _seed(bookkeeping_modules)

        payload = _run(main, capsys, command)

        assert payload["ok"] is True
        assert _state(run_dir)["status"] in {"completed", "failed", "cancelled"}
        assert removed == [True]
        assert not (run_dir / "run-metrics.json").exists()

    def test_run_state_stays_json_native_without_trailing_newline(
        self, run_dir: Path, capsys, bookkeeping_modules, main, adapter, priced_config: Path
    ) -> None:
        _seed(bookkeeping_modules)

        _run(main, capsys, "post_triage", "--client", "example-client", "--config", str(priced_config))

        raw = (run_dir / "run-state.json").read_text(encoding="utf-8")
        assert not raw.endswith("\n")
        assert json.loads(raw) == json.loads(json.dumps(json.loads(raw)))


class TestR13MetricsWriter:
    def test_absent_inputs_become_null_empty_list_and_empty_object(self, fake_cfab: Path, bookkeeping_modules) -> None:
        metrics = bookkeeping_modules.metrics

        path = metrics.write_run_metrics(RUN_ID, status="failed", run_state=None, usage_record=None, disputes=None)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert list(data) == METRICS_KEYS
        assert data["test_contract"] is None
        assert data["contract_gate"] is None
        assert data["disputes"] == []
        assert data["usage"] is None
        assert data["phase_timings"] == {}
        assert data["total_cost_usd"] == 0.0

    def test_malformed_disputes_and_state_values_are_sanitised(self, bookkeeping_modules) -> None:
        data = bookkeeping_modules.metrics.build_run_metrics(
            RUN_ID,
            status="completed",
            run_state={"test_contract": "locked", "contract_gate": [], "phase_timings": [], "total_cost_usd": True},
            usage_record={"status": "empty", "rows": "none"},
            disputes=[{"stub_id": "R1-T1", "reason": "ok"}, {"stub_id": 3}, "junk"],
        )

        assert data["test_contract"] is None
        assert data["contract_gate"] is None
        assert data["phase_timings"] == {}
        assert data["total_cost_usd"] == 0.0
        assert data["disputes"] == [{"stub_id": "R1-T1", "reason": "ok"}]
        assert data["usage"]["rows"] == []
        assert data["usage"]["status"] == "empty"

    def test_write_failure_returns_none(
        self, fake_cfab: Path, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        metrics = bookkeeping_modules.metrics

        def refuse(*_a, **_k):
            raise OSError("read-only file system")

        monkeypatch.setattr(metrics, "atomic_write_json", refuse)

        assert metrics.write_run_metrics(RUN_ID, status="completed", run_state={}, usage_record=None, disputes=[]) is None


class TestR13MeasureRun:
    def test_empty_capture_has_no_timings_and_zero_total(self, bookkeeping_modules) -> None:
        result = bookkeeping_modules.usage.measure_run(None, RUN_ID, STARTED, None)

        assert result["phase_timings"] == {}
        assert result["total_cost_usd"] == 0.0
        assert result["usage"]["status"] == "empty"
        assert result["usage"]["pricing_reason"] == "no_config"

    def test_pricing_failure_keeps_the_capture(
        self, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        usage = bookkeeping_modules.usage

        def boom(*_a, **_k):
            raise ValueError("synthetic")

        monkeypatch.setattr(usage, "price_rows", boom)

        result = usage.measure_run(
            "example-client", RUN_ID, STARTED, None, adapters={"example-client": RecordingAdapter()}
        )

        assert result["usage"]["status"] == "captured"
        assert result["phase_timings"] == {}
        assert result["total_cost_usd"] == 0.0
