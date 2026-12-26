"""e2e.py — the e2e plan's case parse, its lock and the lock's status.

The plan is ``{factory_dir}/e2e.md``, written by QC and revised by triage.
At the start of the testing phase its cases are hashed into run-state
``testing.e2e_lock`` and the file is made read-only, so a case whose steps,
expected result or Human-only line changed afterwards can be detected and
kept from closing. ``reports.count_manual_tests`` stays the only counter.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import findings, paths, state

logger = logging.getLogger(__name__)

CASE_HEADING_RE = r"^###\s+Test Case M-(\d+)([^\n]*)$"
READ_ONLY_MODE = 0o444
HASH_SEPARATOR = "\n--\n"
SHARED = "shared"
EXCLUSIVE = "exclusive"

_CASE_HEADING = re.compile(CASE_HEADING_RE, re.MULTILINE)
_SECTION_BOUNDARY = re.compile(r"^#{2,3}\s", re.MULTILINE)
_FIELD_BULLET = re.compile(r"^-\s+\*\*([^*\n]+?)\*\*\s*:?\s*(.*)$")
_HUMAN_ONLY = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*)?human-only(?:\s*:\s*\*\*|\s*\*\*\s*:|\s*:)\s*(.*?)\s*$", re.IGNORECASE
)
_HUMAN_ONLY_YES = re.compile(r"^yes\b\s*(?:\((.*)\))?\s*(.*)$", re.IGNORECASE)
_PRIORITY = re.compile(r"\bP\d+\b", re.IGNORECASE)
_SHARED_MARK = re.compile(r"^shared(?:$| ?[—–:(.,;]| -)")
_REQUIREMENT_NUMBER = re.compile(r"#?(\d+)")


def norm(text: str) -> str:
    """Collapse every run of whitespace to one space, so re-wrapping a case never counts as an edit."""
    return " ".join(text.split())


def _human_only_reason(value: str) -> str | None:
    match = _HUMAN_ONLY_YES.match(value.strip())
    if match is None:
        return None
    reason = (match.group(1) or match.group(2) or "").strip(" -—:")
    return reason or "yes"


def _field(fields: dict[str, list[str]], prefix: str) -> str:
    for name, lines in fields.items():
        if name.startswith(prefix):
            return "\n".join(lines).strip()
    return ""


def _isolation(fields: dict[str, list[str]]) -> str:
    """Anything but a clear ``shared`` is exclusive, because running a case alone is always safe."""
    first_line = (fields.get("isolation") or [""])[0]
    return SHARED if _SHARED_MARK.match(norm(first_line).lower()) else EXCLUSIVE


def _human_only_from(line: str | None) -> str | None:
    match = _HUMAN_ONLY.match(line) if line else None
    return _human_only_reason(match.group(1)) if match else None


def _parse_body(body: str) -> tuple[dict[str, list[str]], str | None]:
    fields: dict[str, list[str]] = {}
    human_only_line: str | None = None
    current: str | None = None
    for line in body.splitlines():
        if _HUMAN_ONLY.match(line):
            human_only_line = line.strip()
            current = None
            continue
        bullet = _FIELD_BULLET.match(line)
        if bullet:
            current = bullet.group(1).rstrip(":").strip().lower()
            fields.setdefault(current, []).append(bullet.group(2))
        elif current is not None:
            fields[current].append(line)
    return fields, human_only_line


def _priority(value: str) -> str | None:
    match = _PRIORITY.search(value)
    if match:
        return match.group(0).upper()
    return value or None


def parse_cases(text: str) -> list[dict[str, Any]]:
    """Every ``### Test Case M-n`` case in file order, by canonical id; a repeated id keeps its first case."""
    headings = list(_CASE_HEADING.finditer(text))
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for heading in headings:
        case_id = findings.canonical_case_id(f"M-{heading.group(1)}")
        if case_id is None or case_id in seen:
            continue
        seen.add(case_id)
        boundary = _SECTION_BOUNDARY.search(text, heading.end())
        body = text[heading.end(): boundary.start() if boundary else len(text)]
        fields, human_only_line = _parse_body(body)
        title = heading.group(2).strip().lstrip(":—-").strip()
        status = _field(fields, "status")
        cases.append({
            "id": case_id,
            "title": title,
            "priority": _priority(_field(fields, "priority")),
            "requirements": _REQUIREMENT_NUMBER.findall(_field(fields, "requirement")),
            "status": status or None,
            "obsolete": "obsolete" in status.lower(),
            "steps": _field(fields, "step"),
            "expected": _field(fields, "expected"),
            "human_only": _human_only_from(human_only_line),
            "human_only_line": human_only_line,
            "isolation": _isolation(fields),
        })
    return cases


def case_hash(case: dict[str, Any]) -> str:
    """sha256 over the normalised steps, expected result and Human-only line, the parts a tester may not change."""
    payload = HASH_SEPARATOR.join(
        (norm(case["steps"]), norm(case["expected"]), norm(case["human_only_line"] or ""))
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _case_record(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "hash": case_hash(case),
        "priority": case["priority"],
        "requirements": case["requirements"],
        "human_only": case["human_only"],
        "obsolete": case["obsolete"],
        "isolation": case["isolation"],
    }


def case_summaries(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": case_id,
            "priority": entry.get("priority"),
            "requirements": entry.get("requirements") or [],
            "human_only": entry.get("human_only"),
            "obsolete": bool(entry.get("obsolete")),
            "isolation": SHARED if entry.get("isolation") == SHARED else EXCLUSIVE,
        }
        for case_id, entry in (record.get("cases") or {}).items()
    ]


def recorded_lock(run_state: dict[str, Any] | None) -> dict[str, Any] | None:
    """The run's recorded lock, or None before ``lock_e2e`` succeeded."""
    testing = (run_state or {}).get("testing")
    lock = testing.get("e2e_lock") if isinstance(testing, dict) else None
    return lock if isinstance(lock, dict) and lock.get("sha256") else None


def unlocked_record(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any] | None:
    """Today's cases in the lock's shape, for a run that ended without a lock; None when the plan holds no case."""
    try:
        text = paths.get_e2e_path(run_id, cfab_dir).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    cases = {case["id"]: _case_record(case) for case in parse_cases(text)}
    return {"cases": cases} if cases else None


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unlocked(reason: str) -> dict[str, Any]:
    return {"locked": False, "reason": reason, "cases": []}


def lock_e2e(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Hash every case into run-state, then make ``e2e.md`` read-only; a recorded lock is returned, never replaced."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        return _unlocked("run_state_missing")
    prior = recorded_lock(run_state)
    if prior is not None:
        return {"locked": True, "reason": None, "cases": case_summaries(prior)}

    e2e_path = paths.get_e2e_path(run_id, cfab_dir)
    try:
        data = e2e_path.read_bytes()
    except OSError:
        return _unlocked("e2e_missing")
    cases = parse_cases(data.decode("utf-8", errors="replace"))
    if not cases:
        return _unlocked("no_cases")
    record = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "locked_at": _now_utc(),
        "cases": {case["id"]: _case_record(case) for case in cases},
    }

    kept: list[dict[str, Any]] = []

    def record_once(data_: dict[str, Any]) -> None:
        existing = recorded_lock(data_)
        if existing is None:
            testing = data_.get("testing")
            data_["testing"] = {**(testing if isinstance(testing, dict) else {}), "e2e_lock": record}
        kept.append(existing if existing is not None else record)

    try:
        state.update_run_state(run_id, mutate=record_once, cfab_dir=cfab_dir)
    except Exception as exc:  # noqa: BLE001 — bookkeeping never gates the run
        logger.warning("lock_e2e: recording the lock failed for %s: %s", run_id, exc)
        return _unlocked(type(exc).__name__)
    if kept and kept[0] is record:
        # Recorded first, read-only second: a frozen file always has its hashes on record.
        try:
            os.chmod(e2e_path, READ_ONLY_MODE)
        except OSError as exc:
            logger.warning("lock_e2e: chmod failed for %s: %s", e2e_path, exc)
    return {"locked": True, "reason": None, "cases": case_summaries(kept[0])}


def compare(record: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Which locked cases changed, appeared or vanished in ``cases``."""
    locked = record.get("cases") or {}
    current = {case["id"]: case for case in cases}
    changed = [
        case_id for case_id, entry in locked.items()
        if case_id in current and case_hash(current[case_id]) != (entry or {}).get("hash")
    ]
    added = [case_id for case_id in current if case_id not in locked]
    removed = [case_id for case_id in locked if case_id not in current]
    return {
        "intact": not (changed or added or removed),
        "changed": changed,
        "added": added,
        "removed": removed,
    }


def e2e_lock_status(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Compare today's ``e2e.md`` with the recorded lock; ``intact`` is None when nothing was locked."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    record = recorded_lock(run_state)
    if record is None:
        reason = "run_state_missing" if run_state is None else "not_locked"
        return {"intact": None, "changed": [], "added": [], "removed": [], "reason": reason}
    try:
        text = paths.get_e2e_path(run_id, cfab_dir).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {**compare(record, parse_cases(text)), "reason": None}
