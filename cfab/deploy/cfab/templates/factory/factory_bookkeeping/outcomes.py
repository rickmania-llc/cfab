"""outcomes.py — how each routed finding and test-phase item ended, and the bugs QC did not report.

Every item routed to triage, a decision or the backlog gets an outcome; minor-list and audit items have no one to
act on them, keep ``outcome: null`` and are counted ``not_routed``. ``F-n``/``B-n`` outcomes live in
``findings.json``; ``T-n`` outcomes live only in run metrics, because ``e2e-results.json`` is closed at finalize.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from . import findings, metrics, paths, state, testing

COUNT_KEYS = ("fixed-by-triage", "fixed-in-testing", "accepted", "declined", "deferred", "filed", "dismissed",
              "undecided", "not_routed")
ROUTED = ("triage", "decision", "backlog")
FACTORY_BY = "factory"
REVIEW_BY = "cfab-review"
_DECIDE = {"fix": "accepted", "accept": "declined", "defer": "deferred"}
CALL_VALUES = {
    "rd-conflict": _DECIDE,
    "unresolved": _DECIDE,
    "contract": _DECIDE,
    "scope": {"remove": "accepted", "keep": "declined"},
    "backlog": {"file": "filed", "dismiss": "dismissed"},
    "backlog-v2": {"dismiss": "dismissed"},
    "expectation-dispute": {"fix": "accepted", "amend": "declined", "defer": "deferred"},
    "failing-case": {"fix": "accepted", "waive": "declined", "defer": "deferred"},
    "rd-amendment": {"approve": "fixed-by-triage", "revert": "declined"},
}
ESCAPE_IMPACTS = findings.IMPACTS
PRIORITY_IMPACT = {"P0": "high", "P1": "medium", "P2": "low"}
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_COMMIT_ID = re.compile(r"[0-9a-fA-F]{7,64}")


def _read(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"cannot read {path.name}: {exc}"


def _refusal(errors: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    return {"ok": False, **fields, "errors": errors}


def call_category(item: dict[str, Any], *, schema_version: int = 1) -> str | None:
    """Which action set a reviewer's call on this item comes from; None when no call applies."""
    route = item.get("route")
    if route == "decision":
        return item.get("decision_type")
    if route == "backlog":
        return "backlog-v2" if schema_version >= 2 else "backlog"
    if route == "triage" and "rd-amendment" in (item.get("marks") or []) and (
        (item.get("triage") or {}).get("status") == "fixed"
        or (item.get("testing") or {}).get("status") == "fixed"
        or (item.get("outcome") or {}).get("value") in ("fixed-by-triage", "fixed-in-testing")
    ):
        return "rd-amendment"
    return None


def call_value(category: str | None, call: Any) -> str | None:
    """The outcome a call records; an already-mapped outcome value is taken as given."""
    values = CALL_VALUES.get(category or "")
    if not values or not isinstance(call, str):
        return None
    if call in values:
        return values[call]
    return call if call in values.values() else None


def item_call_value(item: dict[str, Any], call: Any, *, schema_version: int = 1) -> str | None:
    """The outcome a call on this finding records; approving an RD amendment keeps who fixed it."""
    category = call_category(item, schema_version=schema_version)
    if category == "rd-amendment" and call == "fixed-in-testing" and factory_value(item, schema_version=schema_version) == call:
        return call
    value = call_value(category, call)
    if category == "rd-amendment" and value == "fixed-by-triage":
        return factory_value(item, schema_version=schema_version) or value
    return value


def factory_value(item: dict[str, Any], *, schema_version: int = 1) -> str | None:
    """The factory's own outcome for a routed item: fixed in testing, fixed by triage, or filed in v2."""
    if item.get("route") not in ROUTED:
        return None
    if item.get("route") == "backlog":
        return "filed" if schema_version >= 2 else None
    if (item.get("testing") or {}).get("status") == "fixed":
        return "fixed-in-testing"
    if (item.get("triage") or {}).get("status") == "fixed":
        return "fixed-by-triage"
    return None


def _apply_factory_values(document: dict[str, Any], at: str) -> None:
    version = document.get("schema_version", 1)
    for item in document.get("items") or []:
        value = factory_value(item, schema_version=version)
        if item.get("outcome") is None and value:
            item["outcome"] = {"value": value, "at": at, "by": FACTORY_BY, "note": None}


def _entry(item_id: str, stage: Any, route: Any, decision_type: Any, outcome: dict[str, Any] | None) -> dict[str, Any]:
    outcome = outcome or {}
    return {"id": item_id, "stage": stage, "route": route, "decision_type": decision_type,
            "value": outcome.get("value"), "at": outcome.get("at"), "by": outcome.get("by")}


def finding_outcomes(document: dict[str, Any] | None, test_items: list[dict[str, Any]],
                     test_outcomes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``{counts, items}`` over every finding and test-phase item; ``test_outcomes`` maps ``T-n`` to its outcome."""
    counts = {key: 0 for key in COUNT_KEYS}
    entries: list[dict[str, Any]] = []
    for item in (document or {}).get("items") or []:
        if item.get("route") not in ROUTED:
            counts["not_routed"] += 1
            continue
        entries.append(_entry(item["id"], item.get("stage"), item.get("route"), item.get("decision_type"),
                              item.get("outcome")))
    for item in test_items:
        entries.append(_entry(item["id"], "testing", "decision", item.get("kind"), test_outcomes.get(item["id"])))
    for entry in entries:
        key = entry["value"] if entry["value"] is not None else "undecided"
        if key in counts:
            counts[key] += 1
    return {"counts": counts, "items": entries}


def _test_items(factory_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], str | None]:
    """The run's ``T-n`` items and its test cases by id."""
    results, problem = _read(factory_dir / "e2e-results.json")
    if problem:
        return [], {}, problem
    results = results if isinstance(results, dict) else {}
    items = [item for item in results.get("items") or [] if isinstance(item, dict) and isinstance(item.get("id"), str)]
    cases = {case["id"]: case for case in results.get("cases") or []
             if isinstance(case, dict) and isinstance(case.get("id"), str)}
    return items, cases, None


def _prior_metrics(run_id: str, cfab_dir: Path | str | None) -> dict[str, Any]:
    data, _ = _read(paths.get_run_metrics_path(run_id, cfab_dir))
    return data if isinstance(data, dict) else {}


def _prior_test_outcomes(prior: dict[str, Any]) -> dict[str, dict[str, Any]]:
    items = (prior.get("finding_outcomes") or {}).get("items") or []
    return {entry["id"]: entry for entry in items
            if isinstance(entry, dict) and str(entry.get("id", "")).startswith("T-") and entry.get("value")}


def fix_location(worktree: Any, commits: Any, test_paths: list[str]) -> dict[str, Any] | None:
    """Where a fix landed: the first file its commits changed outside the test paths, at the first changed line."""
    if not worktree or not Path(worktree).is_dir():
        return None
    for sha in commits if isinstance(commits, list) else []:
        if not isinstance(sha, str) or not _COMMIT_ID.fullmatch(sha):
            continue
        path = None
        for line in testing._git_lines(Path(worktree), "show", "--format=", "--unified=0", "--no-color",
                                       "--src-prefix=a/", "--dst-prefix=b/", "--end-of-options", sha) or []:
            if line.startswith("+++ "):
                target = line[4:]
                path = target[2:] if target.startswith("b/") else None
                if path and testing._inside(path, test_paths):
                    path = None
            elif path and (hunk := _HUNK.match(line)):
                return {"path": path, "line": int(hunk.group(1))}
    return None


def _testing_escapes(document: dict[str, Any] | None, cases: dict[str, dict[str, Any]], run_id: str,
                     worktree: Any = None, test_paths: list[str] | None = None) -> list[dict]:
    """One escape per product-bug case the fixer fixed that no QC finding had described.

    Its location is where the fix landed, and its impact follows the case's priority.
    """
    escapes: list[dict[str, Any]] = []
    seen: set[str] = set()
    rounds = ((document or {}).get("testing") or {}).get("rounds") or []
    for record in rounds:
        for entry in record.get("cases") or []:
            case_id = findings.canonical_case_id(entry.get("case"))
            if not case_id or entry.get("qc_finding") is not None or case_id in seen:
                continue
            seen.add(case_id)
            case = cases.get(case_id) or {}
            commits = [sha for later in rounds for other in later.get("cases") or []
                       if findings.canonical_case_id(other.get("case")) == case_id
                       for sha in other.get("commits") or []]
            escapes.append({"id": f"E-{len(escapes) + 1}", "found_in": "testing", "case": case_id,
                            "title": case.get("title") or "",
                            "location": fix_location(worktree, commits, test_paths or []),
                            "description": case.get("observed") or "",
                            "impact": PRIORITY_IMPACT.get(str(case.get("priority")), "medium"), "run_id": run_id})
    return escapes


def write_factory_outcomes(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Record the factory-side outcomes and the testing escapes at finalize."""
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    target = findings.findings_path(run_id, cfab_dir=cfab_dir)
    at = state.now_iso()
    document: dict[str, Any] | None = None
    if target.exists():
        holder: dict[str, Any] = {}

        def build(_errors, prior):
            built = copy.deepcopy(prior)
            _apply_factory_values(built, at)
            holder["document"] = built
            return built, {}

        result = findings._transact(target, build, needs_prior=True)
        if not result["ok"]:
            return _refusal(result["errors"])
        document = holder["document"]
    test_items, cases, problem = _test_items(factory_dir)
    if problem:
        return _refusal([{"id": None, "field": "e2e-results.json", "message": problem}])
    prior = _prior_metrics(run_id, cfab_dir)
    review = [entry for entry in prior.get("escapes") or [] if isinstance(entry, dict)
              and entry.get("found_in") == "review"]
    outcomes = finding_outcomes(document, test_items, _prior_test_outcomes(prior))
    results, _ = _read(factory_dir / "e2e-results.json")
    test_paths = (results or {}).get("test_paths") if isinstance(results, dict) else None
    worktree = (state.read_run_state(run_id, cfab_dir=cfab_dir) or {}).get("worktree_path")
    escapes = _testing_escapes(document, cases, run_id, worktree, test_paths if isinstance(test_paths, list) else [])
    metrics.merge_run_metrics(run_id, {"finding_outcomes": outcomes, "escapes": escapes + review},
                              cfab_dir=cfab_dir)
    return {"ok": True, "counts": outcomes["counts"], "escapes": [entry["id"] for entry in escapes], "errors": []}


def _input_problems(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return [{"id": None, "field": "input", "message": "the outcomes input must be an object"}]
    errors: list[dict[str, Any]] = []
    if payload.get("by") is not None and not (isinstance(payload["by"], str) and payload["by"].strip()):
        errors.append({"id": None, "field": "by", "message": "must be a non-empty string"})
    for field in ("items", "escapes"):
        if not isinstance(payload.get(field, []), list):
            errors.append({"id": None, "field": field, "message": "must be a list"})
    if errors:
        return errors
    seen: set[str] = set()
    for entry in payload.get("items") or []:
        item_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(item_id, str) or not item_id:
            errors.append({"id": None, "field": "items", "message": "each call needs {id, value, note}"})
        elif item_id in seen:
            errors.append({"id": item_id, "field": "id", "message": f"{item_id} is called more than once"})
        else:
            seen.add(item_id)
    for index, escape in enumerate(payload.get("escapes") or []):
        if not isinstance(escape, dict) or not isinstance(escape.get("title"), str) or not escape["title"].strip():
            errors.append({"id": None, "field": f"escapes[{index}]", "message": "each escape needs a title"})
        elif escape.get("impact") is not None and escape["impact"] not in ESCAPE_IMPACTS:
            errors.append({"id": None, "field": f"escapes[{index}].impact",
                           "message": f"must be one of {', '.join(ESCAPE_IMPACTS)}"})
    return errors


def _location(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {"path": value.get("path"), "line": value.get("line")}


def _review_escapes(prior: list[dict[str, Any]], new: list[dict[str, Any]], run_id: str) -> tuple[list, list[str]]:
    """Append new review escapes after the recorded ones; one already recorded is not added again."""
    escapes = list(prior)
    added: list[str] = []
    number = max((int(entry["id"][2:]) for entry in escapes
                  if isinstance(entry.get("id"), str) and entry["id"][2:].isdigit()), default=0)
    for escape in new:
        record = {"found_in": "review", "case": findings.canonical_case_id(escape.get("case")),
                  "title": escape["title"], "location": _location(escape.get("location")),
                  "description": escape.get("description") or "", "impact": escape.get("impact"), "run_id": run_id}
        same = ("found_in", "title", "location", "description")
        if any(all(entry.get(key) == record[key] for key in same) for entry in escapes):
            continue
        number += 1
        escapes.append({"id": f"E-{number}", **record})
        added.append(f"E-{number}")
    return escapes, added


def record_outcomes(run_id: str, input_path: Path | str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Record the reviewer's calls and escapes at finish; refused whole, with nothing written, on any bad call."""
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    payload, problem = _read(Path(input_path))
    if problem or payload is None:
        return _refusal([{"id": None, "field": "input", "message": problem or f"{input_path} does not exist"}])
    errors = _input_problems(payload)
    if errors:
        return _refusal(errors)
    by = payload.get("by") or REVIEW_BY
    at = state.now_iso()
    calls = {entry["id"]: entry for entry in payload.get("items") or []}
    test_items, _, problem = _test_items(factory_dir)
    if problem:
        return _refusal([{"id": None, "field": "e2e-results.json", "message": problem}])
    by_test_id = {item["id"]: item for item in test_items}
    test_calls: dict[str, dict[str, Any]] = {}
    for item_id, entry in calls.items():
        if not item_id.startswith("T-"):
            continue
        item = by_test_id.get(item_id)
        value = call_value(item.get("kind"), entry.get("value")) if item else None
        if item is None:
            errors.append({"id": item_id, "field": "id", "message": f"no item {item_id} in e2e-results.json"})
        elif value is None:
            errors.append({"id": item_id, "field": "value", "message": _bad_call(item_id, item.get("kind"), entry)})
        else:
            test_calls[item_id] = {"value": value, "at": at, "by": by}
    finding_calls = {item_id: entry for item_id, entry in calls.items() if not item_id.startswith("T-")}
    target = findings.findings_path(run_id, cfab_dir=cfab_dir)
    if finding_calls and not target.exists():
        errors += [{"id": item_id, "field": "id", "message": f"no item {item_id}: the run has no findings.json"}
                   for item_id in finding_calls]
    if errors:
        return _refusal(errors)
    document: dict[str, Any] | None = None
    if target.exists():
        holder: dict[str, Any] = {}

        def build(build_errors, prior):
            built = copy.deepcopy(prior)
            version = built.get("schema_version", 1)
            by_id = {item.get("id"): item for item in built.get("items") or []}
            for item_id, entry in finding_calls.items():
                item = by_id.get(item_id)
                if item is None:
                    build_errors.add(item_id, "id", f"no item {item_id} in findings.json")
                    continue
                value = item_call_value(item, entry.get("value"), schema_version=version)
                if value is None:
                    build_errors.add(item_id, "value", _bad_call(item_id, call_category(item, schema_version=version), entry))
                    continue
                item["outcome"] = {"value": value, "at": at, "by": by, "note": entry.get("note")}
            _apply_factory_values(built, at)
            holder["document"] = built
            return built, {}

        result = findings._transact(target, build, needs_prior=True)
        if not result["ok"]:
            return _refusal(result["errors"])
        document = holder["document"]
    prior = _prior_metrics(run_id, cfab_dir)
    test_outcomes = {**_prior_test_outcomes(prior), **test_calls}
    outcomes = finding_outcomes(document, test_items, test_outcomes)
    escapes, added = _review_escapes([entry for entry in prior.get("escapes") or [] if isinstance(entry, dict)],
                                     payload.get("escapes") or [], run_id)
    metrics.merge_run_metrics(run_id, {"finding_outcomes": outcomes, "escapes": escapes}, cfab_dir=cfab_dir)
    if paths.get_run_state_path(run_id, cfab_dir=cfab_dir).exists():
        state.update_run_state(run_id, cfab_dir=cfab_dir)
    return {"ok": True, "recorded": sorted(calls), "undecided": outcomes["counts"]["undecided"],
            "counts": outcomes["counts"], "escapes": added, "errors": []}


def _bad_call(item_id: str, category: str | None, entry: dict[str, Any]) -> str:
    allowed = ", ".join(CALL_VALUES.get(category or "", {})) or "none"
    return f"{entry.get('value')!r} is not a call on {item_id} ({category or 'no decision'}); allowed: {allowed}"
