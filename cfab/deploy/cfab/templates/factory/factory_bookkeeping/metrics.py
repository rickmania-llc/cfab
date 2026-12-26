"""metrics.py — the durable per-run measurement record, ``run-metrics.json``.

Written once per terminal write, after run-state.json, so it is on disk
before the orchestrator calls ``cfab record-factory-run`` (which mirrors
it). Two readers depend on its key names: measurement analysis, and the
``/cfab-review`` skill, which reads ``disputes[].stub_id``,
``disputes[].reason``, ``contract_gate.missing``, ``contract_gate.hash_ok``
and ``contract_gate.result``. Renaming any of those breaks the review.

Other writers add keys of their own (finding outcomes and escapes), so every
writer re-reads the file under its lock and merges rather than replacing it.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .locking import acquire_advisory_lock, atomic_write_json
from .paths import get_run_metrics_path
from .usage import RUN_STATE_USAGE_KEYS

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1


def _object_or_none(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _disputes(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    return [
        {"stub_id": item["stub_id"], "reason": item["reason"]}
        for item in value
        if isinstance(item, dict) and isinstance(item.get("stub_id"), str) and isinstance(item.get("reason"), str)
    ]


def _usage(usage_record: Any) -> dict[str, Any] | None:
    """The run-state usage object plus per-model rows, so an unpriced run can be priced later."""
    if not isinstance(usage_record, dict):
        return None
    usage = {key: usage_record.get(key) for key in RUN_STATE_USAGE_KEYS}
    rows = usage_record.get("rows")
    usage["rows"] = list(rows) if isinstance(rows, list) else []
    return usage


def build_run_metrics(
    run_id: str,
    *,
    status: str,
    run_state: Any,
    usage_record: Any,
    disputes: Any,
) -> dict[str, Any]:
    run_state = run_state if isinstance(run_state, dict) else {}
    phase_timings = run_state.get("phase_timings")
    total = run_state.get("total_cost_usd")
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "test_contract": _object_or_none(run_state.get("test_contract")),
        "contract_gate": _object_or_none(run_state.get("contract_gate")),
        "disputes": _disputes(disputes),
        "usage": _usage(usage_record),
        "phase_timings": phase_timings if isinstance(phase_timings, dict) else {},
        "total_cost_usd": total if isinstance(total, (int, float)) and not isinstance(total, bool) else 0.0,
    }


def _existing(target: Path) -> dict[str, Any]:
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _merged_write(target: Path, merge) -> None:
    """Write ``merge(existing)`` in one hold of the file's lock, so a concurrent writer's keys are never lost."""
    with acquire_advisory_lock(target) as acquired:
        if not acquired:
            raise TimeoutError(f"timed out waiting for the lock on {target}")
        atomic_write_json(target, merge(_existing(target)), trailing_newline=False)


def merge_run_metrics(run_id: str, updates: dict[str, Any], *, cfab_dir: Path | str | None = None) -> Path:
    """Add or replace ``updates``' keys in ``run-metrics.json``, creating it when absent; raises on failure."""
    target = get_run_metrics_path(run_id, cfab_dir)
    _merged_write(target, lambda existing: {**(existing or {"schema_version": SCHEMA_VERSION, "run_id": run_id}),
                                            **updates})
    return target


def write_run_metrics(
    run_id: str,
    *,
    status: str,
    run_state: Any,
    usage_record: Any,
    disputes: Any,
    cfab_dir: Path | str | None = None,
) -> Path | None:
    """Write ``{factory_dir}/run-metrics.json``; absent inputs become null / [] / {}. Never raises."""
    try:
        data = build_run_metrics(
            run_id, status=status, run_state=run_state, usage_record=usage_record, disputes=disputes
        )
        target = get_run_metrics_path(run_id, cfab_dir)
        _merged_write(target, lambda existing: {**data, **{k: v for k, v in existing.items() if k not in data}})
        return target
    except Exception as exc:  # noqa: BLE001 — measurement never gates a terminal write
        logger.warning("run-metrics.json not written for %s: %s", run_id, exc)
        return None
