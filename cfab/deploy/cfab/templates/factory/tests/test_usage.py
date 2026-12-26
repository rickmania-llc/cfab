"""The vendor-neutral usage record and the adapter seam: every failure is an empty record with a reason."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

ZERO = {"input": 0, "cache_write": 0, "cache_write_long": 0, "cache_read": 0, "output": 0, "calls": 0}


def _row(phase: str, role: str, model: str = "example-model-a", **counts) -> dict:
    return {"phase": phase, "role": role, "model": model, **{**ZERO, **counts}}


class FakeAdapter:
    client_id = "example-client"

    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict] = []

    def collect(self, *, run_id, started_at, deadline):
        self.calls.append({"run_id": run_id, "started_at": started_at, "deadline": deadline})
        if self.error is not None:
            raise self.error
        return self.result


def _assert_empty(record: dict, reason: str, adapter: str) -> None:
    assert record["status"] == "empty"
    assert record["reason"] == reason
    assert record["adapter"] == adapter
    assert record["totals"] == ZERO
    assert record["by_phase"] == {}
    assert record["by_role"] == {}
    assert record["rows"] == []


class TestR10CaptureOutcomes:
    @pytest.mark.parametrize("client", [None, ""])
    def test_no_client_id(self, bookkeeping_modules, client) -> None:
        record = bookkeeping_modules.usage.capture_usage(client, "run-0001", None)

        _assert_empty(record, "no_client", "none")

    def test_unknown_client_id_in_the_registry(self, bookkeeping_modules) -> None:
        record = bookkeeping_modules.usage.capture_usage("no-such-client", "run-0001", None)

        _assert_empty(record, "no_adapter", "no-such-client")

    def test_unknown_client_id_with_injected_adapters(self, bookkeeping_modules) -> None:
        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={}
        )

        _assert_empty(record, "no_adapter", "example-client")

    @pytest.mark.parametrize("result", [{"rows": [], "spans": {}}, {}, None, ["not", "a", "dict"], {"rows": "x"}])
    def test_adapter_without_rows(self, bookkeeping_modules, result) -> None:
        adapter = FakeAdapter(result=result)

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={"example-client": adapter}
        )

        _assert_empty(record, "no_transcripts", "example-client")

    def test_adapter_raising(self, bookkeeping_modules) -> None:
        adapter = FakeAdapter(error=KeyError("unexpected layout"))

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={"example-client": adapter}
        )

        _assert_empty(record, "adapter_error", "example-client")

    def test_adapter_reporting_the_deadline(self, bookkeeping_modules) -> None:
        usage = bookkeeping_modules.usage
        adapter = FakeAdapter(error=usage.CaptureDeadlineExceeded())

        record = usage.capture_usage("example-client", "run-0001", None, adapters={"example-client": adapter})

        _assert_empty(record, "deadline_exceeded", "example-client")

    def test_adapter_that_runs_past_a_short_deadline(self, bookkeeping_modules) -> None:
        usage = bookkeeping_modules.usage

        class SlowAdapter:
            client_id = "example-client"

            def collect(self, *, run_id, started_at, deadline):
                time.sleep(0.02)
                if time.monotonic() > deadline:
                    raise usage.CaptureDeadlineExceeded()
                return {"rows": [_row("qc", "orchestrator", calls=1)]}

        record = usage.capture_usage(
            "example-client", "run-0001", None, deadline_s=0.001, adapters={"example-client": SlowAdapter()}
        )

        _assert_empty(record, "deadline_exceeded", "example-client")

    def test_deadline_already_passed_never_calls_the_adapter(self, bookkeeping_modules) -> None:
        adapter = FakeAdapter(result={"rows": [_row("qc", "orchestrator", calls=1)]})

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, deadline_s=0, adapters={"example-client": adapter}
        )

        _assert_empty(record, "deadline_exceeded", "example-client")
        assert adapter.calls == []

    def test_adapter_returning_an_unusable_result(self, bookkeeping_modules) -> None:
        class UnreadableSpans(dict):
            def get(self, *_a, **_k):
                raise RuntimeError("layout changed")

        adapter = FakeAdapter(result={"rows": [_row("qc", "lens", input=5)], "spans": UnreadableSpans()})

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={"example-client": adapter}
        )

        _assert_empty(record, "adapter_error", "example-client")

    def test_adapter_factory_raising(self, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch) -> None:
        def broken_factory():
            raise RuntimeError("cannot build")

        monkeypatch.setitem(bookkeeping_modules.usage_adapters.ADAPTERS, "example-client", broken_factory)

        record = bookkeeping_modules.usage.capture_usage("example-client", "run-0001", None)

        _assert_empty(record, "adapter_error", "example-client")

    def test_registry_adapter_is_used_when_nothing_is_injected(
        self, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = FakeAdapter(result={"rows": [_row("qc", "orchestrator", input=5, calls=1)]})
        monkeypatch.setitem(bookkeeping_modules.usage_adapters.ADAPTERS, "example-client", lambda: adapter)

        record = bookkeeping_modules.usage.capture_usage("example-client", "run-0001", "2026-01-05T09:00:00+00:00")

        assert record["status"] == "captured"
        assert adapter.calls[0]["run_id"] == "run-0001"
        assert adapter.calls[0]["started_at"] == "2026-01-05T09:00:00+00:00"
        assert adapter.calls[0]["deadline"] > time.monotonic()

    def test_injected_adapter_replaces_the_registry(
        self, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        registry_adapter = FakeAdapter(error=AssertionError("registry must not be used"))
        injected = FakeAdapter(result={"rows": [_row("init", "orchestrator", calls=1)]})
        monkeypatch.setitem(bookkeeping_modules.usage_adapters.ADAPTERS, "example-client", lambda: registry_adapter)

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={"example-client": injected}
        )

        assert record["status"] == "captured"
        assert len(injected.calls) == 1
        assert registry_adapter.calls == []


class TestR10Aggregation:
    def test_rows_aggregate_into_totals_phases_and_roles(self, bookkeeping_modules) -> None:
        rows = [
            _row("executing", "orchestrator", input=10, cache_write=20, cache_read=300, output=4, calls=2),
            _row("qc", "orchestrator", input=1, output=1, calls=1),
            _row("qc", "lens", model="example-model-b", input=5, cache_write_long=7, output=2, calls=3),
            _row("qc", "not-a-role", input=2, calls=1),
        ]
        adapter = FakeAdapter(result={"rows": rows, "spans": {"qc": {"started_at": "t0", "elapsed_ms": 50}}})

        record = bookkeeping_modules.usage.capture_usage(
            "example-client", "run-0001", None, adapters={"example-client": adapter}
        )

        assert record["status"] == "captured"
        assert record["reason"] is None
        assert record["adapter"] == "example-client"
        assert record["totals"] == {
            "input": 18, "cache_write": 20, "cache_write_long": 7, "cache_read": 300, "output": 7, "calls": 7,
        }
        assert list(record["by_phase"]) == ["executing", "qc"]
        assert record["by_phase"]["qc"]["calls"] == 5
        assert record["by_role"]["other"] == {**ZERO, "input": 2, "calls": 1}
        assert record["by_role"]["lens"]["cache_write_long"] == 7
        for field in ZERO:
            assert record["totals"][field] == sum(row[field] for row in record["rows"])
            assert record["totals"][field] == sum(bucket[field] for bucket in record["by_phase"].values())
            assert record["totals"][field] == sum(bucket[field] for bucket in record["by_role"].values())
        assert record["spans"] == {"qc": {"started_at": "t0", "elapsed_ms": 50}}

    def test_rows_merge_per_phase_role_and_model(self, bookkeeping_modules) -> None:
        rows = [
            _row("qc", "lens", input=1, calls=1),
            _row("qc", "lens", input=2, calls=1),
            _row("qc", "lens", model="example-model-b", input=4, calls=1),
        ]

        record = bookkeeping_modules.usage.capture_usage(
            "c", "run-0001", None, adapters={"c": FakeAdapter(result={"rows": rows})}
        )

        assert [(r["model"], r["input"], r["calls"]) for r in record["rows"]] == [
            ("example-model-a", 3, 2),
            ("example-model-b", 4, 1),
        ]

    def test_malformed_rows_and_counts_are_sanitised(self, bookkeeping_modules) -> None:
        rows = [
            "not a row",
            _row("unknown-phase", "orchestrator", input=100, calls=1),
            {"phase": "init", "role": "orchestrator", "model": None, "input": -5, "output": True,
             "cache_read": "12", "cache_write": 3.7, "calls": 1},
            _row("triaging", "orchestrator"),
        ]

        record = bookkeeping_modules.usage.capture_usage(
            "c", "run-0001", None, adapters={"c": FakeAdapter(result={"rows": rows})}
        )

        assert record["rows"] == [
            {"phase": "init", "role": "orchestrator", "model": "unknown", **ZERO, "cache_write": 3, "calls": 1}
        ]

    def test_spans_keep_only_known_phases(self, bookkeeping_modules) -> None:
        result = {
            "rows": [_row("init", "orchestrator", calls=1)],
            "spans": {"init": {"started_at": "t", "elapsed_ms": -3}, "bogus": {"elapsed_ms": 9}, "qc": "x"},
        }

        record = bookkeeping_modules.usage.capture_usage(
            "c", "run-0001", None, adapters={"c": FakeAdapter(result=result)}
        )

        assert record["spans"] == {"init": {"started_at": "t", "elapsed_ms": 0}}

    def test_run_state_projection_drops_rows_and_spans(self, bookkeeping_modules) -> None:
        usage = bookkeeping_modules.usage
        record = usage.empty_record("example-client", "no_transcripts")

        projected = usage.run_state_usage(record)

        assert list(projected) == [
            "adapter", "status", "reason", "pricing", "pricing_reason", "unpriced_models",
            "totals", "by_phase", "by_role",
        ]


class TestR10Vocabulary:
    def test_phase_keys_match_the_agent_map(self, bookkeeping_modules) -> None:
        usage = bookkeeping_modules.usage

        assert usage.AGENT_PHASE_KEYS == {
            "factory-init": "init",
            "factory-execute": "executing",
            "factory-qc": "qc",
            "factory-triage": "triaging",
            "factory-stub-author": "stub_author",
            "factory-init-v1": "init",
            "factory-stub-author-v1": "stub_author",
            "factory-execute-v1": "executing",
            "factory-qc-v1": "qc",
            "factory-triage-v1": "triaging",
            "factory-contract-checker": "qc",
            "factory-tester": "testing",
            "factory-fixer": "testing",
        }
        assert set(usage.PHASE_ORDER) == set(usage.AGENT_PHASE_KEYS.values())

    def test_module_names_no_vendor_or_model(self, bookkeeping_modules) -> None:
        source = Path(bookkeeping_modules.usage.__file__).read_text(encoding="utf-8")

        assert not re.search(
            r"\b(claude|anthropic|openai|codex|gpt|gemini|opus|sonnet|haiku)\b", source, re.IGNORECASE
        )
