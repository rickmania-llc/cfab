"""Pricing recorded usage from the install-local price table: exact-match models, all five rates or nothing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

RATES = {"input": 3.0, "cache_write": 3.75, "cache_write_long": 6.0, "cache_read": 0.3, "output": 15.0}
ZERO = {"input": 0, "cache_write": 0, "cache_write_long": 0, "cache_read": 0, "output": 0, "calls": 0}
EXAMPLE_CONFIG = Path(__file__).resolve().parent.parent / "config.example.json"


def _row(phase: str, model: str, **counts) -> dict:
    return {"phase": phase, "role": "orchestrator", "model": model, **{**ZERO, **counts}}


def _config(tmp_path: Path, payload) -> Path:
    path = tmp_path / "config.json"
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return path


def _prices(models: dict) -> dict:
    return {"usage_prices": {"unit": "usd_per_million_tokens", "models": models}}


class TestR12LoadPrices:
    def test_missing_file_is_no_config(self, bookkeeping_modules, tmp_path: Path) -> None:
        usage = bookkeeping_modules.usage
        assert usage.load_prices(tmp_path / "absent.json") == ({}, "no_config")
        assert usage.load_prices(None) == ({}, "no_config")
        assert usage.load_prices(tmp_path) == ({}, "no_config")

    @pytest.mark.parametrize(
        "payload",
        [
            "{not json",
            {"model_tiers": {"primary": "default"}},
            {"usage_prices": "none"},
            {"usage_prices": {"unit": "usd_per_million_tokens"}},
            {"usage_prices": {"unit": "usd_per_million_tokens", "models": ["example-model-a"]}},
            {"usage_prices": {"unit": "usd_per_thousand_tokens", "models": {"example-model-a": RATES}}},
            ["not", "an", "object"],
        ],
    )
    def test_unusable_table_is_no_price_table(self, bookkeeping_modules, tmp_path: Path, payload) -> None:
        assert bookkeeping_modules.usage.load_prices(_config(tmp_path, payload)) == ({}, "no_price_table")

    def test_valid_table(self, bookkeeping_modules, tmp_path: Path) -> None:
        models, reason = bookkeeping_modules.usage.load_prices(_config(tmp_path, _prices({"example-model-a": RATES})))

        assert reason is None
        assert models == {"example-model-a": RATES}

    def test_unit_may_be_omitted(self, bookkeeping_modules, tmp_path: Path) -> None:
        payload = {"usage_prices": {"models": {"example-model-a": RATES}}}

        assert bookkeeping_modules.usage.load_prices(_config(tmp_path, payload))[1] is None

    def test_shipped_example_config_is_a_valid_price_table(self, bookkeeping_modules) -> None:
        models, reason = bookkeeping_modules.usage.load_prices(EXAMPLE_CONFIG)

        assert reason is None
        assert set(models["example-model-id"]) == set(RATES)


class TestR12PriceRows:
    def test_fully_priced_row_matches_hand_computation(self, bookkeeping_modules) -> None:
        row = _row(
            "executing", "example-model-a",
            input=1_000_000, cache_write=200_000, cache_write_long=100_000,
            cache_read=2_000_000, output=50_000, calls=4,
        )

        priced = bookkeeping_modules.usage.price_rows([row], {"example-model-a": RATES})

        assert priced["row_costs"] == [pytest.approx(3.0 + 0.75 + 0.6 + 0.6 + 0.75)]
        assert priced["pricing"] == "priced"
        assert priced["pricing_reason"] is None
        assert priced["unpriced_models"] == []

    def test_one_priced_and_one_unpriced_model_is_partial(self, bookkeeping_modules) -> None:
        rows = [_row("qc", "example-model-a", input=1_000_000), _row("qc", "example-model-b", input=500)]

        priced = bookkeeping_modules.usage.price_rows(rows, {"example-model-a": RATES})

        assert priced["pricing"] == "partial"
        assert priced["pricing_reason"] == "unpriced_models"
        assert priced["unpriced_models"] == ["example-model-b"]
        assert priced["row_costs"] == [pytest.approx(3.0), 0.0]

    def test_table_without_any_matching_model_is_unpriced(self, bookkeeping_modules) -> None:
        priced = bookkeeping_modules.usage.price_rows(
            [_row("qc", "example-model-b", output=10)], {"example-model-a": RATES}
        )

        assert priced["pricing"] == "unpriced"
        assert priced["pricing_reason"] == "unpriced_models"
        assert priced["row_costs"] == [0.0]

    @pytest.mark.parametrize(
        "entry",
        [
            {key: value for key, value in RATES.items() if key != "cache_write_long"},
            {**RATES, "output": "15"},
            {**RATES, "input": True},
            {**RATES, "cache_read": -0.1},
            {**RATES, "output": float("nan")},
            {**RATES, "output": None},
            "15.0",
        ],
    )
    def test_incomplete_or_non_numeric_entry_leaves_the_model_unpriced(self, bookkeeping_modules, entry) -> None:
        priced = bookkeeping_modules.usage.price_rows(
            [_row("qc", "example-model-a", input=1000)], {"example-model-a": entry}
        )

        assert priced["unpriced_models"] == ["example-model-a"]
        assert priced["row_costs"] == [0.0]

    @pytest.mark.parametrize("reported", ["Example-Model-A", "example-model-a-20260101", "example-model"])
    def test_model_ids_match_exactly(self, bookkeeping_modules, reported: str) -> None:
        priced = bookkeeping_modules.usage.price_rows(
            [_row("qc", reported, input=1000)], {"example-model-a": RATES}
        )

        assert priced["unpriced_models"] == [reported]
        assert priced["row_costs"] == [0.0]

    @pytest.mark.parametrize("reason", ["no_config", "no_price_table"])
    def test_missing_table_keeps_tokens_and_records_the_reason(self, bookkeeping_modules, reason: str) -> None:
        row = _row("qc", "example-model-a", input=1000, output=5)

        priced = bookkeeping_modules.usage.price_rows([row], {}, prices_reason=reason)

        assert priced["pricing"] == "unpriced"
        assert priced["pricing_reason"] == reason
        assert priced["row_costs"] == [0.0]
        assert row["input"] == 1000

    def test_calls_without_tokens_do_not_make_a_model_unpriced(self, bookkeeping_modules) -> None:
        priced = bookkeeping_modules.usage.price_rows([_row("qc", "example-model-b", calls=2)], {})

        assert priced["unpriced_models"] == []
        assert priced["pricing"] == "unpriced"
        assert priced["pricing_reason"] is None


class TestR12PhaseTimings:
    def test_entries_only_for_phases_with_rows_and_total_is_the_rounded_sum(self, bookkeeping_modules) -> None:
        usage = bookkeeping_modules.usage
        record = {
            "rows": [
                _row("init", "example-model-a", input=1),
                _row("executing", "example-model-a", input=2),
                _row("executing", "example-model-b", input=3),
            ],
            "by_phase": {"init": {}, "executing": {}},
        }
        spans = {
            "init": {"started_at": "2026-01-05T09:00:00+00:00", "elapsed_ms": 1500},
            "executing": {"started_at": "2026-01-05T09:05:00+00:00", "elapsed_ms": 60000},
            "qc": {"started_at": "2026-01-05T10:00:00+00:00", "elapsed_ms": 10},
        }

        timings, total = usage.build_phase_timings(record, spans, [0.1234564, 0.3333333, 1.0000004])

        assert list(timings) == ["init", "executing"]
        assert timings["init"] == {
            "started_at": "2026-01-05T09:00:00+00:00", "elapsed_ms": 1500, "cost_usd": 0.123456,
        }
        assert timings["executing"]["cost_usd"] == round(0.3333333 + 1.0000004, 6)
        assert total == round(sum(entry["cost_usd"] for entry in timings.values()), 6)

    def test_missing_span_gives_null_start_and_zero_elapsed(self, bookkeeping_modules) -> None:
        record = {"rows": [_row("qc", "example-model-a", input=1)]}

        timings, total = bookkeeping_modules.usage.build_phase_timings(record, {}, [0.0])

        assert timings == {"qc": {"started_at": None, "elapsed_ms": 0, "cost_usd": 0.0}}
        assert total == 0.0

    def test_no_rows_gives_empty_timings(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.build_phase_timings({"rows": []}, {}, []) == ({}, 0.0)
