"""Tests for the Antigravity (agy) transcript usage adapter."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RUN = "run-agy-0001"
OTHER_RUN = "run-agy-0002"
T0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)

MAIN_ID = "11111111-1111-1111-1111-111111111111"
INIT_ID = "22222222-2222-2222-2222-222222222222"
QC_ID = "33333333-3333-3333-3333-333333333333"
LENS_ID = "44444444-4444-4444-4444-444444444444"
CHECKER_ID = "55555555-5555-5555-5555-555555555555"
OTHER_PHASE_ID = "66666666-6666-6666-6666-666666666666"


def at(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def planner_turn(
    step_index: int,
    when: str,
    *,
    model: str = "gemini-4-neon-high",
    input_tokens: int = 0,
    cache_read: int = 0,
    output_tokens: int = 0,
    tool_calls: list[dict] | None = None,
) -> dict:
    entry: dict = {
        "step_index": step_index,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": when,
        "model": model,
        "input_tokens": input_tokens,
        "cache_read_tokens": cache_read,
        "output_tokens": output_tokens,
    }
    if tool_calls is not None:
        entry["tool_calls"] = tool_calls
    return entry


def subagent_call(agent_type: str, role: str, prompt: str) -> dict:
    return {
        "name": "invoke_subagent",
        "args": {
            "TypeName": json.dumps(agent_type),
            "Role": json.dumps(role),
            "Prompt": json.dumps(prompt),
        },
    }


def tool_result(step_index: int, when: str, content: str) -> dict:
    return {
        "step_index": step_index,
        "source": "MODEL",
        "type": "GENERIC",
        "status": "DONE",
        "created_at": when,
        "content": content,
    }


def write_conv(root: Path, conv_id: str, lines: list) -> Path:
    path = root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines),
        encoding="utf-8",
    )
    return path


def _collect(mods, root: Path, *, started_at: str | None = None, per_agent: bool = False) -> dict:
    adapter = mods.usage_adapters.agy.AgyAdapter(transcript_root=root)
    return adapter.collect(
        run_id=RUN,
        started_at=started_at or T0.isoformat(),
        deadline=time.monotonic() + 30,
        per_agent=per_agent,
    )


def _sum(rows: list[dict], field: str, **match) -> int:
    return sum(row[field] for row in rows if all(row[key] == value for key, value in match.items()))


class TestAgyUsageAdapter:
    def test_collects_root_phases_nested_workers_and_main_session_window(self, bookkeeping_modules, tmp_path: Path) -> None:
        brain = tmp_path / "brain"
        # Main session dispatches factory-init (for RUN), factory-qc (for RUN), and an unrelated OTHER_RUN phase.
        write_conv(brain, MAIN_ID, [
            planner_turn(1, at(0), input_tokens=500, output_tokens=50),  # outside root window
            planner_turn(2, at(1), input_tokens=100, output_tokens=20, tool_calls=[
                subagent_call("factory-init", "Init phase", f"factory_dir: ~/.cfab/factory/runs/{RUN}"),
            ]),
            tool_result(3, at(1.01), f"Launched subagent conversationId: {INIT_ID}"),
            planner_turn(4, at(3), input_tokens=200, output_tokens=30, tool_calls=[
                subagent_call("factory-qc", "QC phase", f"factory_dir: ~/.cfab/factory/runs/{RUN}"),
            ]),
            tool_result(5, at(3.01), f'{{"conversationId": "{QC_ID}"}}'),
            planner_turn(6, at(4), input_tokens=150, output_tokens=25, tool_calls=[
                subagent_call("factory-execute", "Other run", f"factory_dir: ~/.cfab/factory/runs/{OTHER_RUN}"),
            ]),
            tool_result(7, at(4.01), f"conversationId={OTHER_PHASE_ID}"),
            planner_turn(8, at(20), input_tokens=999, output_tokens=99),  # outside root window
        ])
        write_conv(brain, INIT_ID, [
            "{malformed json line",
            planner_turn(1, at(1.1), model="gemini-4-carbon-medium", input_tokens=1000, cache_read=200, output_tokens=80),
            planner_turn(1, at(1.2), model="gemini-4-carbon-medium", input_tokens=1000, cache_read=200, output_tokens=120),
            planner_turn(2, at(2.0), model="gemini-4-carbon-medium", input_tokens=300, output_tokens=40),
        ])
        write_conv(brain, QC_ID, [
            planner_turn(1, at(3.1), model="gemini-4-neon-high", input_tokens=2000, output_tokens=100, tool_calls=[
                subagent_call("self", "Lens A correctness", "Inspect diff"),
                subagent_call("self", "Checker for M-1", "Verify finding M-1"),
            ]),
            tool_result(2, at(3.2), f"conversationId: {LENS_ID}"),
            tool_result(3, at(3.2), f"conversationId: {CHECKER_ID}"),
            planner_turn(4, at(8.0), model="gemini-4-neon-high", input_tokens=500, output_tokens=50),
        ])
        write_conv(brain, LENS_ID, [
            planner_turn(1, at(3.5), model="gemini-4-neon-high", input_tokens=4000, cache_read=1000, output_tokens=300),
        ])
        write_conv(brain, CHECKER_ID, [
            planner_turn(1, at(4.5), model="gemini-4-carbon-medium", input_tokens=1500, output_tokens=150),
        ])
        write_conv(brain, OTHER_PHASE_ID, [
            planner_turn(1, at(4.2), model="gemini-4-neon-high", input_tokens=99999, output_tokens=9999),
        ])

        result = _collect(bookkeeping_modules, brain, per_agent=True)
        rows = result["rows"]

        # Init phase: step 1 deduped to output=120, plus step 2 output=40 -> 160 output, 2 calls
        assert _sum(rows, "input", phase="init", role="orchestrator") == 1300
        assert _sum(rows, "cache_read", phase="init", role="orchestrator") == 200
        assert _sum(rows, "output", phase="init", role="orchestrator") == 160
        assert _sum(rows, "calls", phase="init", role="orchestrator") == 2

        # QC root + nested lens + nested checker
        assert _sum(rows, "input", phase="qc", role="orchestrator") == 2500
        assert _sum(rows, "input", phase="qc", role="lens") == 4000
        assert _sum(rows, "cache_read", phase="qc", role="lens") == 1000
        assert _sum(rows, "input", phase="qc", role="checker") == 1500

        # Unrelated OTHER_RUN execute phase is excluded
        assert _sum(rows, "input", phase="executing") == 0

        # Main session calls inside [at(1.1), at(8.0)] are captured; at(0) and at(20) are excluded
        assert _sum(rows, "input", role="main_session") == 200 + 150
        assert set(result["spans"]) == {"init", "qc"}
        assert result["agents"]

    def test_measure_run_uses_registered_agy_adapter_and_prices_tokens(self, bookkeeping_modules, tmp_path: Path, monkeypatch) -> None:
        brain = tmp_path / "brain"
        write_conv(brain, MAIN_ID, [
            planner_turn(1, at(1), input_tokens=10, output_tokens=5, tool_calls=[
                subagent_call("factory-execute", "Execute phase", f"factory_dir: ~/.cfab/factory/runs/{RUN}"),
            ]),
            tool_result(2, at(1.01), f"conversationId: {INIT_ID}"),
        ])
        write_conv(brain, INIT_ID, [
            planner_turn(1, at(1.5), model="gemini-4-neon-high", input_tokens=1_000_000, cache_read=500_000, output_tokens=100_000),
        ])
        config = tmp_path / "factory-config.json"
        config.write_text(json.dumps({
            "usage_prices": {
                "unit": "usd_per_million_tokens",
                "models": {
                    "gemini-4-neon-high": {
                        "input": 2.0,
                        "cache_write": 0.0,
                        "cache_write_long": 0.0,
                        "cache_read": 0.5,
                        "output": 10.0,
                    }
                },
            }
        }), encoding="utf-8")
        monkeypatch.setenv("AGY_BRAIN_DIR", str(brain))

        measured = bookkeeping_modules.usage.measure_run("agy", RUN, T0.isoformat(), config)

        assert measured["usage"]["adapter"] == "agy"
        assert measured["usage"]["status"] == "captured"
        assert measured["usage"]["pricing"] == "priced"
        # 1M * $2 + 0.5M * $0.5 + 0.1M * $10 = $2 + $0.25 + $1 = $3.25
        assert measured["total_cost_usd"] == pytest.approx(3.25)

    def test_deadline_exceeded_returns_empty_record(self, bookkeeping_modules, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("AGY_BRAIN_DIR", str(tmp_path / "brain"))
        record = bookkeeping_modules.usage.capture_usage("agy", RUN, T0.isoformat(), deadline_s=0)
        assert record["status"] == "empty"
        assert record["reason"] == "deadline_exceeded"

    def test_R3_T2_case_agent_descriptions_resolve_to_case_agent(self, bookkeeping_modules) -> None:
        child_role = bookkeeping_modules.usage_adapters.agy._child_role

        assert [child_role("case agent a1 M-4"), child_role("Case agent a2 M-10")] == ["case_agent"] * 2

    def test_R3_T8_a_tester_tree_gives_three_rows_in_testing(self, bookkeeping_modules, tmp_path: Path, monkeypatch) -> None:
        brain = tmp_path / "brain"
        write_conv(brain, MAIN_ID, [
            planner_turn(1, at(1), input_tokens=1, tool_calls=[
                subagent_call("factory-tester", "Testing phase", f"factory_dir: ~/.cfab/factory/runs/{RUN}"),
            ]),
            tool_result(2, at(1.01), f"conversationId: {QC_ID}"),
        ])
        write_conv(brain, QC_ID, [
            planner_turn(1, at(1.5), input_tokens=10, output_tokens=1, tool_calls=[
                subagent_call("self", "case agent a1 M-4", "Drive the case"),
                subagent_call("self", "test checker spec M-4", "Check the spec"),
            ]),
            tool_result(2, at(1.6), f"conversationId: {LENS_ID}"),
            tool_result(3, at(1.6), f"conversationId: {CHECKER_ID}"),
        ])
        write_conv(brain, LENS_ID, [planner_turn(1, at(2), input_tokens=20, output_tokens=1)])
        write_conv(brain, CHECKER_ID, [planner_turn(1, at(3), input_tokens=3, output_tokens=1)])
        monkeypatch.setenv("AGY_BRAIN_DIR", str(brain))

        record = bookkeeping_modules.usage.capture_usage("agy", RUN, T0.isoformat())

        testing = sorted((row["role"], row["input"]) for row in record["rows"] if row["phase"] == "testing")
        assert testing == [("case_agent", 20), ("test_checker", 3), ("tester", 10)]
