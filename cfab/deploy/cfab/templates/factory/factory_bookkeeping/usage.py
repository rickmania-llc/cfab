"""usage.py — the vendor-neutral usage record, the client-adapter seam and pricing.

An adapter holds all knowledge of one client's on-disk usage and none of
pricing; this module holds the record shape and the price arithmetic and
none of any client. Prices come only from the install-local config.
Capture is best-effort by construction: a missing client, an unknown
client, an adapter crash or a passed deadline each yield an ``empty``
record with a reason — never an exception.
"""

from __future__ import annotations

import json
import logging
import math
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

TOKEN_FIELDS = ("input", "cache_write", "cache_write_long", "cache_read", "output")
COUNT_FIELDS = TOKEN_FIELDS + ("calls",)

AGENT_PHASE_KEYS = {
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
AGENT_ROOT_ROLES = {
    "factory-contract-checker": "checker",
    "factory-tester": "tester",
    "factory-fixer": "fixer",
}
PHASE_ORDER = ("init", "stub_author", "executing", "qc", "triaging", "testing")
ROLES = (
    "orchestrator",
    "stub_author",
    "lens",
    "skeptic",
    "traceability",
    "checker",
    "cross_check",
    "tester",
    "fixer",
    "case_agent",
    "test_checker",
    "main_session",
    "other",
)
AGENT_ROW_LABELS = ("agent_id", "agent_type", "description", "phase", "role", "model")

CAPTURE_DEADLINE_S = 20

PRICE_UNIT = "usd_per_million_tokens"
TOKENS_PER_PRICE_UNIT = 1_000_000

RUN_STATE_USAGE_KEYS = (
    "adapter",
    "status",
    "reason",
    "pricing",
    "pricing_reason",
    "unpriced_models",
    "totals",
    "by_phase",
    "by_role",
)


class CaptureDeadlineExceeded(Exception):
    """Raised by an adapter that runs past the capture deadline."""


def empty_counts() -> dict[str, int]:
    return {field: 0 for field in COUNT_FIELDS}


def empty_record(adapter: str | None, reason: str | None) -> dict[str, Any]:
    """An ``empty`` usage record; ``rows`` and ``spans`` travel with it but never reach run-state.json."""
    return {
        "adapter": adapter or "none",
        "status": "empty",
        "reason": reason,
        "pricing": "unpriced",
        "pricing_reason": None,
        "unpriced_models": [],
        "totals": empty_counts(),
        "by_phase": {},
        "by_role": {},
        "rows": [],
        "spans": {},
    }


def run_state_usage(record: dict[str, Any]) -> dict[str, Any]:
    """Project a capture record onto the ``usage`` object stored in run-state.json."""
    return {key: record.get(key) for key in RUN_STATE_USAGE_KEYS}


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, float) and math.isfinite(value):
        return max(int(value), 0)
    return 0


def _normalise_rows(raw: Any) -> list[dict[str, Any]]:
    """Merge adapter rows per (phase, role, model); unknown roles fold into ``other``."""
    if not isinstance(raw, list):
        return []
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in raw:
        if not isinstance(row, dict):
            continue
        phase = row.get("phase")
        if phase not in PHASE_ORDER:
            logger.warning("usage: dropping a row with unknown phase %r", phase)
            continue
        role = row.get("role") if row.get("role") in ROLES else "other"
        model = row.get("model") if isinstance(row.get("model"), str) and row.get("model") else "unknown"
        target = merged.setdefault(
            (phase, role, model), {"phase": phase, "role": role, "model": model, **empty_counts()}
        )
        for field in COUNT_FIELDS:
            target[field] += _count(row.get(field))
    rows = [row for row in merged.values() if any(row[field] for field in COUNT_FIELDS)]
    rows.sort(key=lambda r: (PHASE_ORDER.index(r["phase"]), ROLES.index(r["role"]), r["model"]))
    return rows


def root_role(agent_type: str, phase: str) -> str:
    """The role of a root agent's own calls."""
    if agent_type in AGENT_ROOT_ROLES:
        return AGENT_ROOT_ROLES[agent_type]
    return "stub_author" if phase == "stub_author" else "orchestrator"


def _normalise_agent_rows(raw: Any) -> list[dict[str, Any]]:
    """Keep per-agent rows with a known phase and some usage; unknown roles fold into ``other``."""
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict) or row.get("phase") not in PHASE_ORDER:
            continue
        clean = {key: row.get(key) for key in AGENT_ROW_LABELS}
        clean["role"] = clean["role"] if clean["role"] in ROLES else "other"
        clean.update({field: _count(row.get(field)) for field in COUNT_FIELDS})
        if any(clean[field] for field in COUNT_FIELDS):
            rows.append(clean)
    return rows


def _normalise_spans(raw: Any) -> dict[str, dict[str, Any]]:
    spans: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return spans
    for phase in PHASE_ORDER:
        span = raw.get(phase)
        if isinstance(span, dict):
            started_at = span.get("started_at")
            spans[phase] = {
                "started_at": started_at if isinstance(started_at, str) else None,
                "elapsed_ms": _count(span.get("elapsed_ms")),
            }
    return spans


def _aggregate(rows: list[dict[str, Any]]) -> tuple[dict, dict, dict]:
    totals = empty_counts()
    by_phase: dict[str, dict[str, int]] = {}
    by_role: dict[str, dict[str, int]] = {}
    for row in rows:
        for bucket in (totals, by_phase.setdefault(row["phase"], empty_counts()),
                       by_role.setdefault(row["role"], empty_counts())):
            for field in COUNT_FIELDS:
                bucket[field] += row[field]
    by_phase = {phase: by_phase[phase] for phase in PHASE_ORDER if phase in by_phase}
    by_role = {role: by_role[role] for role in ROLES if role in by_role}
    return totals, by_phase, by_role


def get_adapter(client_id: str) -> Any | None:
    """Return a fresh adapter for ``client_id``, or None when no adapter is registered."""
    from .usage_adapters import ADAPTERS  # deferred: adapter modules import this one

    factory = ADAPTERS.get(client_id)
    return factory() if factory is not None else None


def capture_usage(
    client_id: str | None,
    run_id: str,
    started_at: str | None,
    *,
    deadline_s: float = CAPTURE_DEADLINE_S,
    adapters: dict[str, Any] | None = None,
    needle: str | None = None,
    per_agent: bool = False,
) -> dict[str, Any]:
    """Collect this run's usage through the client's adapter; never raises.

    ``adapters`` maps client ids to adapter objects and, when given,
    replaces the registry entirely. ``needle`` replaces the run-dir match
    and ``per_agent`` adds an ``agents`` list; both reach the adapter only
    when set, so adapters that predate them keep working.
    """
    record = _capture(client_id, run_id, started_at, deadline_s, adapters, needle, per_agent)
    if not per_agent:
        record.pop("agents", None)
    else:
        record.setdefault("agents", [])
    return record


def _capture(
    client_id: str | None,
    run_id: str,
    started_at: str | None,
    deadline_s: float,
    adapters: dict[str, Any] | None,
    needle: str | None,
    per_agent: bool,
) -> dict[str, Any]:
    if not client_id:
        return empty_record(None, "no_client")
    try:
        adapter = adapters.get(client_id) if adapters is not None else get_adapter(client_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("usage: adapter for %s could not be created: %s", client_id, exc)
        return empty_record(client_id, "adapter_error")
    if adapter is None:
        return empty_record(client_id, "no_adapter")

    extra: dict[str, Any] = {}
    if needle:
        extra["needle"] = needle
    if per_agent:
        extra["per_agent"] = True
    try:
        if deadline_s <= 0:
            raise CaptureDeadlineExceeded()
        result = adapter.collect(
            run_id=run_id, started_at=started_at, deadline=time.monotonic() + deadline_s, **extra
        )
    except CaptureDeadlineExceeded:
        logger.warning("usage: capture for %s passed its %ss deadline", run_id, deadline_s)
        return empty_record(client_id, "deadline_exceeded")
    except Exception as exc:  # noqa: BLE001 — a client layout change must never fail a run
        logger.warning("usage: adapter %s failed: %s", client_id, exc)
        return empty_record(client_id, "adapter_error")

    try:
        rows = _normalise_rows(result.get("rows") if isinstance(result, dict) else None)
        if not rows:
            return empty_record(client_id, "no_transcripts")
        totals, by_phase, by_role = _aggregate(rows)
        record = empty_record(client_id, None)
        record.update(
            status="captured",
            totals=totals,
            by_phase=by_phase,
            by_role=by_role,
            rows=rows,
            spans=_normalise_spans(result.get("spans")),
            agents=_normalise_agent_rows(result.get("agents")),
        )
        return record
    except Exception as exc:  # noqa: BLE001
        logger.warning("usage: adapter %s returned an unusable result: %s", client_id, exc)
        return empty_record(client_id, "adapter_error")


def load_prices(config_path: Path | str | None) -> tuple[dict[str, Any], str | None]:
    """Read ``usage_prices.models`` from the install-local config; never raises."""
    if not config_path:
        return {}, "no_config"
    try:
        text = Path(config_path).expanduser().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return {}, "no_config"
    try:
        data = json.loads(text)
    except ValueError:
        return {}, "no_price_table"
    table = data.get("usage_prices") if isinstance(data, dict) else None
    if not isinstance(table, dict) or table.get("unit", PRICE_UNIT) != PRICE_UNIT:
        return {}, "no_price_table"
    models = table.get("models")
    if not isinstance(models, dict):
        return {}, "no_price_table"
    return models, None


def _complete_rates(entry: Any) -> dict[str, float] | None:
    """All five rates as finite, non-negative numbers, or None: a partial entry prices nothing."""
    if not isinstance(entry, dict):
        return None
    rates: dict[str, float] = {}
    for field in TOKEN_FIELDS:
        rate = entry.get(field)
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            return None
        if not math.isfinite(rate) or rate < 0:
            return None
        rates[field] = float(rate)
    return rates


def price_rows(
    rows: list[dict[str, Any]],
    prices: dict[str, Any],
    *,
    prices_reason: str | None = None,
) -> dict[str, Any]:
    """Cost each row from an exact-match model entry; unpriced rows cost 0 and are named."""
    row_costs: list[float] = []
    unpriced_models: list[str] = []
    priced_any = False
    used_any = False
    for row in rows:
        has_usage = any(_count(row.get(field)) for field in TOKEN_FIELDS)
        used_any = used_any or has_usage
        rates = _complete_rates(prices.get(row.get("model"))) if isinstance(prices, dict) else None
        if rates is None:
            row_costs.append(0.0)
            if has_usage and row.get("model") not in unpriced_models:
                unpriced_models.append(row.get("model"))
            continue
        row_costs.append(
            sum(_count(row.get(field)) * rates[field] for field in TOKEN_FIELDS) / TOKENS_PER_PRICE_UNIT
        )
        priced_any = priced_any or has_usage

    if prices_reason is not None:
        pricing, pricing_reason = "unpriced", prices_reason
    elif not used_any:
        pricing, pricing_reason = "unpriced", None
    elif not unpriced_models:
        pricing, pricing_reason = "priced", None
    elif priced_any:
        pricing, pricing_reason = "partial", "unpriced_models"
    else:
        pricing, pricing_reason = "unpriced", "unpriced_models"
    return {
        "row_costs": row_costs,
        "pricing": pricing,
        "pricing_reason": pricing_reason,
        "unpriced_models": unpriced_models,
    }


def build_phase_timings(
    record: dict[str, Any],
    spans: dict[str, Any],
    row_costs: list[float],
) -> tuple[dict[str, dict[str, Any]], float]:
    """One ``phase_timings`` entry per phase with rows, and the total as the rounded sum of the entries."""
    costs: dict[str, float] = {}
    for row, cost in zip(record.get("rows") or [], row_costs):
        costs[row["phase"]] = costs.get(row["phase"], 0.0) + cost
    spans = spans if isinstance(spans, dict) else {}
    timings: dict[str, dict[str, Any]] = {}
    for phase in PHASE_ORDER:
        if phase not in costs:
            continue
        span = spans.get(phase) if isinstance(spans.get(phase), dict) else {}
        timings[phase] = {
            "started_at": span.get("started_at"),
            "elapsed_ms": _count(span.get("elapsed_ms")),
            "cost_usd": round(costs[phase], 6),
        }
    total = round(sum(entry["cost_usd"] for entry in timings.values()), 6)
    return timings, total


def measure_run(
    client_id: str | None,
    run_id: str,
    started_at: str | None,
    config_path: Path | str | None,
    *,
    deadline_s: float = CAPTURE_DEADLINE_S,
    adapters: dict[str, Any] | None = None,
    needle: str | None = None,
    per_agent: bool = False,
) -> dict[str, Any]:
    """Capture and price one run: ``{"usage": record, "phase_timings": ..., "total_cost_usd": ...}``; never raises.

    ``phase_timings`` stays ``{}`` and the total ``0.0`` unless usage was
    captured, so an empty capture leaves both UIs rendering as before.
    """
    record = capture_usage(
        client_id, run_id, started_at, deadline_s=deadline_s, adapters=adapters, needle=needle, per_agent=per_agent
    )
    timings: dict[str, dict[str, Any]] = {}
    total = 0.0
    try:
        prices, prices_reason = load_prices(config_path)
        priced = price_rows(record["rows"], prices, prices_reason=prices_reason)
        record.update(
            pricing=priced["pricing"],
            pricing_reason=priced["pricing_reason"],
            unpriced_models=priced["unpriced_models"],
        )
        if record["status"] == "captured":
            timings, total = build_phase_timings(record, record["spans"], priced["row_costs"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("usage: pricing failed for %s: %s", run_id, exc)
    return {"usage": record, "phase_timings": timings, "total_cost_usd": total}
