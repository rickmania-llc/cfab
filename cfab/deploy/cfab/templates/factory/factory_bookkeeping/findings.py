"""findings.py — the findings.json record: routing, verdicts, validation, writes and rendering.

Bookkeeping is the only writer of ``findings.json``. Agents return records;
the functions here decide every route and both verdicts in code, so no
agent can route a finding or adjust a verdict by judgment.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .locking import acquire_advisory_lock, atomic_write_json
from .paths import get_run_dir

FINDINGS_FILENAME = "findings.json"
KNOWN_OFFERED_FILENAME = "known-offered.json"

VERDICTS = ("real", "rejected")
ORIGINS = ("new", "pre-existing", "rd-required")
TYPES = ("bug", "fix", "vulnerability")
IMPACTS = ("critical", "high", "medium", "low")
CONFIDENCES = ("high", "medium", "low")
KNOWN_STATES = ("open", "planned", "dismissed")
ROUTES = ("triage", "minor", "backlog", "decision", "audit")
DECISION_TYPES = ("rd-conflict", "scope", "contract", "unresolved", "backlog")
KINDS = ("finding", "scope", "contract", "check_failure", "requirement_gap")
STAGES = ("qc", "contract", "triage", "testing")
MARKS = ("pre-existing", "matches-rd", "accepted-automatically", "rd-amendment", "unchecked", "known")
QC_ADVICE = ("keep", "remove", "track")
QC_STATUSES = ("clean", "warnings", "blockers")
TRIAGE_STATUSES = ("clean", "partial", "unresolved")

SEVERE_IMPACTS = ("critical", "high")
TRIAGE_IMPACTS = ("critical", "high", "medium")

SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = (1, 2)
RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "unchecked-low",
         "scope-contested", "scope-accepted", "contract", "check-new", "requirement-gap", "known")
FIX_RULES = ("R2", "R8")
TRIAGE_STATES = ("fixed", "attempted_unsuccessful", "needs_decision")
OUTCOME_VALUES = ("fixed-by-triage", "fixed-in-testing", "accepted", "declined", "deferred", "filed", "dismissed",
                  "auto-decided")
CONTRACT_TYPES = ("dispute", "uncovered", "hash")
AGENT_KINDS = ("lens", "cross_check")
CHECK_NAMES = ("lint", "type_check", "unit_tests")
CHECK_STATUSES = ("pass", "fail", "skipped", "crashed")
BASE_RERUNS = ("not_needed", "identical", "differs", "crashed", "not_run")
TRACE_STATUSES = ("met", "partially_met", "not_addressed")
PRIORITIES = ("P1", "P2", "P3")
SOURCES = ("factory",)
RECOMMENDER_ROLES = ("checker", "scope-checker", "contract-checker", "unresolved-checker")
TESTING_ROUNDS = (1, 2, 3)
ROUTED_FROM = ("triage", "testing")

ACTIONS = {
    "rd-conflict": ("fix", "accept", "defer"),
    "unresolved": ("fix", "accept", "defer"),
    "contract": ("fix", "accept", "defer"),
    "scope": ("keep", "remove"),
    "backlog": ("file", "dismiss"),
}
ALLOWED_RECOMMENDERS = {
    "rd-conflict": "checker",
    "backlog": "checker",
    "scope": "scope-checker",
    "contract": "contract-checker",
}

_ITEM_ID = re.compile(r"^(F|B)-[1-9]\d*$")
_CASE_ID = re.compile(r"^M-0*([1-9]\d*)$")


def _routing(rule: str, route: str, decision_type: str | None = None, marks: Iterable[str] = ()) -> dict[str, Any]:
    return {"rule": rule, "route": route, "decision_type": decision_type, "marks": list(marks)}


def _fix_advised(advice: Any) -> bool:
    return isinstance(advice, Mapping) and advice.get("action") == "fix" and advice.get("confidence") == "high"


def advice_of(item: Mapping[str, Any]) -> Any:
    """The checker's advice on a stored item: ``if_unfixed`` once it routes to triage, else its recommendation."""
    return item.get("if_unfixed") or item.get("recommendation")


def route_check(check: Mapping[str, Any], advice: Any = None, *, schema_version: int = 1) -> dict[str, Any]:
    """Route one checker record by verdict, origin, impact, and schema version (rules R1 to R8).

    Defaults to schema version 1 when omitted so direct rule callers keep v1 semantics.
    """
    if check.get("verdict") != "real":
        return _routing("R1", "audit")
    origin, impact = check.get("origin"), check.get("impact")
    if origin == "new":
        return _routing("R2", "triage") if impact in TRIAGE_IMPACTS else _routing("R3", "minor")
    if origin == "pre-existing":
        if schema_version >= 2:
            if impact in TRIAGE_IMPACTS:
                return _routing("R4", "backlog", None)
            return _routing("R5", "minor", marks=["pre-existing"])
        if impact in SEVERE_IMPACTS:
            return _routing("R4", "backlog", "backlog")
        return _routing("R5", "minor", marks=["pre-existing"])
    if impact in SEVERE_IMPACTS and _fix_advised(advice):
        return _routing("R8", "triage", marks=["rd-amendment"])
    if impact in TRIAGE_IMPACTS:
        return _routing("R6", "decision", "rd-conflict")
    return _routing("R7", "audit", marks=["matches-rd"])


def is_known(item: Mapping[str, Any]) -> bool:
    """True when a QC finding or check failure was matched against an offered backlog item."""
    return isinstance(item.get("known"), Mapping)


def is_unchecked_low(item: Mapping[str, Any]) -> bool:
    """A finding every finder guessed low, which QC sends to the minor list without a checker."""
    if is_known(item):
        return False
    return item.get("kind") == "finding" and item.get("check") is None and item.get("lens_impact_guess") == "low"


def route_scope(item: Mapping[str, Any], verdicts: Mapping[str, str | None]) -> dict[str, Any]:
    """A scope item is contested when QC advised removing it or a real finding touches it."""
    touched_by_real = any(verdicts.get(item_id) == "real" for item_id in item.get("touched_by") or [])
    if item.get("qc_advice") == "remove" or touched_by_real:
        return _routing("scope-contested", "decision", "scope")
    return _routing("scope-accepted", "audit", marks=["accepted-automatically"])


def departs_from_rd(item: Mapping[str, Any]) -> bool:
    """Triage fixed the item and flagged its fix as departing from the RD's text."""
    triage = item.get("triage") or {}
    return triage.get("status") == "fixed" and bool(triage.get("rd_departure"))


def route_item(item: Mapping[str, Any], verdicts: Mapping[str, str | None], *, schema_version: int = 1) -> dict[str, Any]:
    """Route any item kind; ``verdicts`` maps item ids to their checker verdicts, for scope touches."""
    routing = _route_kind(item, verdicts, schema_version=schema_version)
    if departs_from_rd(item) and "rd-amendment" not in routing["marks"]:
        routing["marks"].append("rd-amendment")
    return routing


def _route_kind(item: Mapping[str, Any], verdicts: Mapping[str, str | None], *, schema_version: int = 1) -> dict[str, Any]:
    if is_known(item):
        return _routing("known", "audit", marks=["known"])
    kind = item.get("kind")
    if kind == "scope":
        return route_scope(item, verdicts)
    if kind == "contract":
        return _routing("contract", "decision", "contract")
    if kind == "requirement_gap":
        return _routing("requirement-gap", "triage")
    if kind == "check_failure" and not item.get("check"):
        return _routing("check-new", "triage")
    if is_unchecked_low(item):
        return _routing("unchecked-low", "minor", marks=["unchecked"])
    return route_check(item.get("check") or {}, advice_of(item), schema_version=schema_version)


def _is_fix_real(item: Mapping[str, Any], impacts: Iterable[str], *, schema_version: int = 1) -> bool:
    """A confirmed finding at one of ``impacts`` that triage must fix (R2 or R8)."""
    if is_known(item):
        return False
    check = item.get("check") or {}
    return check.get("impact") in impacts and route_check(check, advice_of(item), schema_version=schema_version)["rule"] in FIX_RULES


def _check_blocks(check: Mapping[str, Any]) -> bool:
    if check.get("new_failures"):
        return True
    return check.get("status") == "crashed" and check.get("base_rerun") != "identical"


def derive_qc_status(
    items: Iterable[Mapping[str, Any]],
    checks: Iterable[Mapping[str, Any]],
    traceability: Iterable[Mapping[str, Any]],
    *,
    schema_version: int = 1,
) -> str:
    """QC's verdict from routed stage-qc items, the configured checks and traceability.

    Backlog, minor, audit and contract items never raise it.
    """
    items = list(items)
    if (
        any(_is_fix_real(item, ("critical",), schema_version=schema_version) for item in items)
        or any(entry.get("status") != "met" for entry in traceability)
        or any(_check_blocks(check) for check in checks)
    ):
        return "blockers"
    if any(_is_fix_real(item, ("high", "medium"), schema_version=schema_version) for item in items) or any(
        item.get("decision_type") in ("rd-conflict", "scope") for item in items
    ):
        return "warnings"
    return "clean"


def is_triage_item(item: Mapping[str, Any]) -> bool:
    """Routed to triage now, or before triage_outcomes re-routed it; testing-stage items belong to the fixer."""
    if item.get("stage") == "testing":
        return False
    return item.get("route") == "triage" or item.get("routed_from") == "triage"


def is_testing_fix_item(item: Mapping[str, Any], round_number: int) -> bool:
    """A round's self-check item the fixer must fix, now or before testing_outcomes re-routed it."""
    return (item.get("stage") == "testing" and item.get("round") == round_number
            and (item.get("route") == "triage" or item.get("routed_from") == "testing"))


def derive_triage_status(items: Iterable[Mapping[str, Any]]) -> str:
    """``clean`` when every triage item is fixed (or there are none), ``unresolved`` when none is, else ``partial``."""
    fixed = [(item.get("triage") or {}).get("status") == "fixed" for item in items if is_triage_item(item)]
    if all(fixed):
        return "clean"
    return "unresolved" if not any(fixed) else "partial"


def allowed_recommender(decision_type: str, kind: str | None) -> str:
    """The one role allowed to recommend on a decision: nobody with a stake in the outcome."""
    if decision_type == "unresolved":
        return "checker" if kind == "finding" else "unresolved-checker"
    return ALLOWED_RECOMMENDERS[decision_type]


class _Errors:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def add(self, item_id: str | None, field: str, message: str) -> None:
        self.entries.append({"id": item_id, "field": field, "message": message})

    def enum(self, item_id: str | None, field: str, value: Any, allowed: Iterable[Any], *, nullable: bool = False) -> bool:
        allowed = tuple(allowed)
        if (nullable and value is None) or value in allowed:
            return True
        self.add(item_id, field, f"{value!r} is not one of {', '.join(map(str, allowed))}")
        return False


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_recommendation(
    errors: _Errors, item_id: str | None, field: str, rec: Any, decision_type: str, kind: str | None
) -> None:
    """Check one recommendation against its decision type's actions and recommender."""
    check_recommendation(
        errors, item_id, field, rec, ACTIONS[decision_type], allowed_recommender(decision_type, kind), decision_type,
        priority_required=decision_type == "backlog",
    )


def check_recommendation(
    errors: _Errors, item_id: str | None, field: str, rec: Any, actions: tuple[str, ...], roles: str | Iterable[str],
    label: str, *, priority_required: bool = False,
) -> None:
    """The one recommendation rule, for findings.json decisions and the testing phase's items alike."""
    if not isinstance(rec, dict):
        errors.add(item_id, field, "must be a recommendation object")
        return
    actions = tuple(actions)
    action = rec.get("action")
    errors.enum(item_id, f"{field}.action", action, actions)
    if priority_required:
        if rec.get("priority") is None:
            errors.add(item_id, f"{field}.priority", "a backlog proposal needs a priority")
        else:
            errors.enum(item_id, f"{field}.priority", rec.get("priority"), PRIORITIES)
    elif rec.get("priority") is not None:
        errors.add(item_id, f"{field}.priority", "only backlog proposals carry a priority")
    confidence = rec.get("confidence")
    errors.enum(item_id, f"{field}.confidence", confidence, CONFIDENCES)
    if not _nonempty_str(rec.get("why")):
        errors.add(item_id, f"{field}.why", "a recommendation needs a why")
    _validate_alternatives(errors, item_id, f"{field}.alternatives", rec.get("alternatives"), action, actions)
    if confidence == "low":
        if not _nonempty_str(rec.get("missing_information")):
            errors.add(item_id, f"{field}.missing_information", "a low-confidence recommendation names what is missing")
    elif not _nonempty_str(rec.get("would_change")):
        errors.add(item_id, f"{field}.would_change", "a recommendation names what would change it")
    if "missing_information" in rec and rec["missing_information"] is not None and not isinstance(rec["missing_information"], str):
        errors.add(item_id, f"{field}.missing_information", "must be a string")
    evidence = rec.get("evidence")
    if not isinstance(evidence, list) or not evidence or not all(isinstance(entry, dict) for entry in evidence):
        errors.add(item_id, f"{field}.evidence", "a recommendation needs at least one evidence entry")
    if not _nonempty_str(rec.get("by")):
        errors.add(item_id, f"{field}.by", "a recommendation names the agent that wrote it")
    allowed = (roles,) if isinstance(roles, str) else tuple(roles)
    if rec.get("by_role") not in allowed:
        errors.add(item_id, f"{field}.by_role",
                   f"only {' or '.join(allowed)} recommends on a {label} item, not {rec.get('by_role')!r}")
    errors.enum(item_id, f"{field}.source", rec.get("source"), SOURCES)


def recommendation_problems(
    rec: Any, actions: tuple[str, ...], roles: str | Iterable[str], label: str, *,
    item_id: str | None = None, field: str = "recommendation",
) -> list[dict[str, Any]]:
    """``check_recommendation`` for callers outside this module; returns ``[{id, field, message}]``."""
    errors = _Errors()
    check_recommendation(errors, item_id, field, rec, actions, roles, label)
    return errors.entries


def _validate_alternatives(
    errors: _Errors, item_id: str | None, field: str, alternatives: Any, action: Any, actions: tuple[str, ...]
) -> None:
    if not isinstance(alternatives, list) or not all(isinstance(entry, dict) for entry in alternatives):
        errors.add(item_id, field, "alternatives must be a list of {action, means}")
        return
    named = {entry.get("action") for entry in alternatives}
    unknown = sorted(str(name) for name in named - set(actions))
    if unknown:
        errors.add(item_id, field, f"alternatives name actions outside {', '.join(actions)}: {', '.join(unknown)}")
    missing = [other for other in actions if other != action and other not in named]
    if missing:
        errors.add(item_id, field, f"alternatives must cover every other action; missing {', '.join(missing)}")


def _validate_check(errors: _Errors, item_id: str | None, check: Any) -> bool:
    if not isinstance(check, dict):
        errors.add(item_id, "check", "must be a checker record")
        return False
    ok = errors.enum(item_id, "check.verdict", check.get("verdict"), VERDICTS)
    ok = errors.enum(item_id, "check.origin", check.get("origin"), ORIGINS) and ok
    ok = errors.enum(item_id, "check.impact", check.get("impact"), IMPACTS) and ok
    errors.enum(item_id, "check.confidence", check.get("confidence"), CONFIDENCES)
    if "type" in check and check["type"] is not None:
        errors.enum(item_id, "check.type", check["type"], TYPES)
    if "consequence" in check and check["consequence"] is not None and not isinstance(check["consequence"], str):
        errors.add(item_id, "check.consequence", "must be a string or null")
    if not isinstance(check.get("evidence"), list):
        errors.add(item_id, "check.evidence", "must be a list")
    if not _nonempty_str(check.get("checker")):
        errors.add(item_id, "check.checker", "names the checker that wrote the record")
    return ok


def _validate_location(errors: _Errors, item_id: str | None, location: Any) -> None:
    if not isinstance(location, dict):
        errors.add(item_id, "location", "must be {path, line, end_line}")
        return
    if location.get("path") is not None and not isinstance(location.get("path"), str):
        errors.add(item_id, "location.path", "must be a string or null")
    for key in ("line", "end_line"):
        value = location.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            errors.add(item_id, f"location.{key}", "must be an integer or null")
    if "symbol" in location and location["symbol"] is not None and not isinstance(location["symbol"], str):
        errors.add(item_id, "location.symbol", "must be a string or null")


def _validate_known(errors: _Errors, item_id: str | None, known: Any) -> bool:
    if not isinstance(known, dict):
        errors.add(item_id, "known", "must be a known-problem object")
        return False
    ok = True
    if not _nonempty_str(known.get("item")):
        errors.add(item_id, "known.item", "names the offered backlog item")
        ok = False
    ok = errors.enum(item_id, "known.state", known.get("state"), KNOWN_STATES) and ok
    ok = errors.enum(item_id, "known.impact", known.get("impact"), IMPACTS) and ok
    if not _nonempty_str(known.get("why")):
        errors.add(item_id, "known.why", "explains why the finding matches the backlog item")
        ok = False
    evidence = known.get("evidence")
    if not isinstance(evidence, list) or not all(isinstance(entry, dict) for entry in evidence):
        errors.add(item_id, "known.evidence", "must be a list of evidence objects")
        ok = False
    if not _nonempty_str(known.get("by")):
        errors.add(item_id, "known.by", "names the known checker")
        ok = False
    return ok


def _validate_compared(errors: _Errors, item_id: str | None, compared: Any) -> bool:
    if not isinstance(compared, dict):
        errors.add(item_id, "compared", "must be a compared object")
        return False
    ok = True
    offered = compared.get("offered")
    if not isinstance(offered, list) or not offered or not all(_nonempty_str(entry) for entry in offered):
        errors.add(item_id, "compared.offered", "must be a non-empty list of offered item names")
        ok = False
    same_as = compared.get("same_as")
    if same_as is not None and not _nonempty_str(same_as):
        errors.add(item_id, "compared.same_as", "must be an item name or null")
        ok = False
    if not _nonempty_str(compared.get("by")):
        errors.add(item_id, "compared.by", "names the known checker")
        ok = False
    return ok


def _validate_item_shape(errors: _Errors, item: dict[str, Any], *, schema_version: int = 1) -> bool:
    """Shape and enum checks; returns whether routing can be re-derived for the item."""
    item_id = item.get("id")
    routable = errors.enum(item_id, "stage", item.get("stage"), STAGES)
    routable = errors.enum(item_id, "kind", item.get("kind"), KINDS) and routable
    kind = item.get("kind")
    if not _nonempty_str(item.get("title")):
        errors.add(item_id, "title", "an item needs a title")
    _validate_location(errors, item_id, item.get("location"))
    if not isinstance(item.get("description"), str):
        errors.add(item_id, "description", "must be a string")
    found_by = item.get("found_by")
    if not isinstance(found_by, list) or not all(isinstance(name, str) for name in found_by):
        errors.add(item_id, "found_by", "must be a list of agent names")
    errors.enum(item_id, "lens_impact_guess", item.get("lens_impact_guess"), IMPACTS, nullable=True)
    routable = errors.enum(item_id, "route", item.get("route"), ROUTES) and routable
    routable = errors.enum(item_id, "rule", item.get("rule"), RULES) and routable
    routable = errors.enum(item_id, "decision_type", item.get("decision_type"), DECISION_TYPES, nullable=True) and routable
    _validate_testing_fields(errors, item)
    marks = item.get("marks")
    if not isinstance(marks, list) or any(mark not in MARKS for mark in marks):
        errors.add(item_id, "marks", f"must be a list drawn from {', '.join(MARKS)}")
        routable = False

    known = item.get("known")
    compared = item.get("compared")
    if known is not None:
        if schema_version < 2:
            errors.add(item_id, "known", "known is only allowed in schema_version 2")
            routable = False
        if item.get("stage") != "qc" or kind not in ("finding", "check_failure"):
            errors.add(item_id, "known", "known is only allowed on qc findings and check failures")
            routable = False
        if item.get("check") is not None:
            errors.add(item_id, "check", "a known item carries no checker record")
            routable = False
        if compared is not None:
            errors.add(item_id, "compared", "an item cannot carry both known and compared")
            routable = False
        routable = _validate_known(errors, item_id, known) and routable
    if compared is not None:
        if schema_version < 2:
            errors.add(item_id, "compared", "compared is only allowed in schema_version 2")
        if item.get("stage") != "qc" or kind not in ("finding", "check_failure"):
            errors.add(item_id, "compared", "compared is only allowed on qc findings and check failures")
        _validate_compared(errors, item_id, compared)

    check = item.get("check")
    if is_known(item):
        pass
    elif (kind == "finding" and not is_unchecked_low(item)) or (kind == "check_failure" and check is not None):
        routable = _validate_check(errors, item_id, check) and routable
    elif kind in KINDS and check is not None:
        errors.add(item_id, "check", f"a {kind} item carries no checker record")

    if kind == "scope":
        routable = errors.enum(item_id, "qc_advice", item.get("qc_advice"), QC_ADVICE) and routable
        touched = item.get("touched_by")
        if not isinstance(touched, list) or not all(isinstance(entry, str) for entry in touched):
            errors.add(item_id, "touched_by", "must be a list of item ids")
            routable = False
    else:
        for key in ("qc_advice", "touched_by"):
            if key in item:
                errors.add(item_id, key, "appears on scope items only")
    if kind == "contract":
        ref = item.get("contract_ref")
        if not isinstance(ref, dict) or ref.get("type") not in CONTRACT_TYPES or not (
            ref.get("stub_id") is None or isinstance(ref.get("stub_id"), str)
        ):
            errors.add(item_id, "contract_ref", f"must be {{type: {'|'.join(CONTRACT_TYPES)}, stub_id}}")
        if item.get("stage") != "contract":
            errors.add(item_id, "stage", "a contract item belongs to the contract stage")
    elif "contract_ref" in item:
        errors.add(item_id, "contract_ref", "appears on contract items only")

    triage = item.get("triage")
    if triage is not None and (
        not isinstance(triage, dict)
        or triage.get("status") not in TRIAGE_STATES
        or not isinstance(triage.get("commits", []), list)
        or not isinstance(triage.get("rd_departure", ""), str)
    ):
        errors.add(item_id, "triage.status",
                   f"must be {{status: {'|'.join(TRIAGE_STATES)}, commits, note}} and an optional rd_departure string")
    outcome = item.get("outcome")
    if outcome is not None:
        if not isinstance(outcome, dict):
            errors.add(item_id, "outcome", "must be null or {value, at, by, note}")
        else:
            errors.enum(item_id, "outcome.value", outcome.get("value"), OUTCOME_VALUES)
    return routable


def _valid_round(value: Any) -> bool:
    return not isinstance(value, bool) and value in TESTING_ROUNDS


def _validate_testing_fields(errors: _Errors, item: dict[str, Any]) -> None:
    """``round`` and ``routed_from: testing`` belong to testing-stage items; ``testing`` is the fixer's outcome."""
    item_id, stage, routed_from = item.get("id"), item.get("stage"), item.get("routed_from")
    if stage == "testing":
        if not _valid_round(item.get("round")):
            errors.add(item_id, "round", "a testing-stage item carries round 1, 2 or 3")
    elif "round" in item:
        errors.add(item_id, "round", "appears on testing-stage items only")
    if errors.enum(item_id, "routed_from", routed_from, ROUTED_FROM, nullable=True):
        if routed_from == "testing" and stage != "testing":
            errors.add(item_id, "routed_from", "only a testing-stage item is re-routed from testing")
        elif routed_from == "triage" and stage == "testing":
            errors.add(item_id, "routed_from", "a testing-stage item is re-routed from testing, not triage")
    testing = item.get("testing")
    if testing is not None and (
        not isinstance(testing, dict)
        or testing.get("status") not in TRIAGE_STATES
        or not isinstance(testing.get("commits", []), list)
        or not _valid_round(testing.get("round"))
    ):
        errors.add(item_id, "testing", f"must be {{status: {'|'.join(TRIAGE_STATES)}, commits, note, round}}")


def _validate_routing(errors: _Errors, item: dict[str, Any], verdicts: Mapping[str, str | None], *, schema_version: int = 1) -> None:
    item_id = item.get("id")
    expected = route_item(item, verdicts, schema_version=schema_version)
    if item.get("routed_from") in ROUTED_FROM:
        if expected["route"] != "triage":
            errors.add(item_id, "routed_from", "only an item routed to triage can be re-routed from it")
        expected = {**expected, "route": "decision", "decision_type": "unresolved"}
    elif item.get("decision_type") == "unresolved":
        errors.add(item_id, "routed_from", "an unresolved item must come from triage")
    for key in ("rule", "route", "decision_type", "marks"):
        if item.get(key) != expected[key]:
            errors.add(item_id, key, f"the routing rules give {key} {expected[key]!r}, not {item.get(key)!r}")
    expected_prefix = "B" if expected["rule"] == "R4" else "F"
    if isinstance(item_id, str) and _ITEM_ID.match(item_id) and item_id[0] != expected_prefix:
        errors.add(item_id, "id", f"a {expected['rule']} item takes an id of the form {expected_prefix}-n")


def _validate_recommendations(errors: _Errors, item: dict[str, Any], *, schema_version: int = 1) -> None:
    item_id, kind = item.get("id"), item.get("kind")
    decision_type = item.get("decision_type")
    rec = item.get("recommendation")
    if decision_type in ACTIONS:
        if rec is None:
            # In a v1 file whose QC ended before upgrade, triage/testing checkers follow the v2 brief without R4 recs.
            if not (schema_version == 1 and decision_type == "backlog" and item.get("stage") in ("triage", "testing")):
                errors.add(item_id, "recommendation", f"a {decision_type} decision needs a recommendation")
        else:
            validate_recommendation(errors, item_id, "recommendation", rec, decision_type, kind)
    elif rec is not None:
        errors.add(item_id, "recommendation", "only human-routed items carry a recommendation")
    if_unfixed = item.get("if_unfixed")
    if item.get("rule") in FIX_RULES:
        if if_unfixed is None:
            errors.add(item_id, "if_unfixed", "a confirmed triage finding carries if_unfixed")
        else:
            validate_recommendation(errors, item_id, "if_unfixed", if_unfixed, "unresolved", "finding")
    elif if_unfixed is not None:
        errors.add(item_id, "if_unfixed", "only R2 and R8 items carry if_unfixed")


def _validate_items(errors: _Errors, items: Any, *, schema_version: int = 1) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        errors.add(None, "items", "must be a list")
        return []
    seen: set[str] = set()
    good: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.add(None, f"items[{index}]", "must be an object")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not _ITEM_ID.match(item_id):
            errors.add(item_id if isinstance(item_id, str) else None, "id", "must be F-n, or B-n for a backlog proposal")
        elif item_id in seen:
            errors.add(item_id, "id", f"duplicate id {item_id}")
        else:
            seen.add(item_id)
        if item.get("key") is not None and not isinstance(item.get("key"), str):
            errors.add(item_id, "key", "must be a string")
        good.append(item)
    verdicts = {item.get("id"): (item.get("check") or {}).get("verdict") for item in good
                if isinstance(item.get("check"), dict)}
    for item in good:
        if _validate_item_shape(errors, item, schema_version=schema_version):
            _validate_routing(errors, item, verdicts, schema_version=schema_version)
        _validate_recommendations(errors, item, schema_version=schema_version)
    return good


def _validate_qc(errors: _Errors, qc: Any) -> bool:
    if not isinstance(qc, dict):
        errors.add(None, "qc", "must be the QC stage record")
        return False
    errors.enum(None, "qc.qc_status", qc.get("qc_status"), QC_STATUSES)
    lens_waves = qc.get("lens_waves")
    if isinstance(lens_waves, bool) or lens_waves not in (1, 2):
        errors.add(None, "qc.lens_waves", "must be 1 or 2")
    sweep = qc.get("sweep")
    if not isinstance(sweep, dict) or not isinstance(sweep.get("ran"), bool):
        errors.add(None, "qc.sweep.ran", "sweep must be {ran: bool, reason}")
    ok = True
    for index, agent in enumerate(qc.get("agents") if isinstance(qc.get("agents"), list) else [None]):
        if not isinstance(agent, dict) or not _nonempty_str(agent.get("agent")):
            errors.add(None, f"qc.agents[{index}]", "must be {agent, kind, wave, reported, merged, real, rejected}")
            continue
        errors.enum(None, f"qc.agents[{index}].kind", agent.get("kind"), AGENT_KINDS)
    checks = qc.get("checks")
    for index, check in enumerate(checks if isinstance(checks, list) else [None]):
        field = f"qc.checks[{index}]"
        if not isinstance(check, dict):
            errors.add(None, field, "must be a configured-check record")
            ok = False
            continue
        errors.enum(None, f"{field}.check", check.get("check"), CHECK_NAMES)
        errors.enum(None, f"{field}.status", check.get("status"), CHECK_STATUSES)
        errors.enum(None, f"{field}.base_rerun", check.get("base_rerun"), BASE_RERUNS)
        for key in ("new_failures", "pre_existing_failures"):
            if not isinstance(check.get(key, []), list):
                errors.add(None, f"{field}.{key}", "must be a list")
                ok = False
        if check.get("status") == "fail" and not check.get("new_failures") and not (
            check.get("base_rerun") == "identical" and check.get("pre_existing_failures")
        ):
            errors.add(None, f"{field}.new_failures",
                       "a failing check with no new failure must match base identically and name its pre-existing failures")
    trace = qc.get("traceability")
    for index, entry in enumerate(trace if isinstance(trace, list) else [None]):
        if not isinstance(entry, dict):
            errors.add(None, f"qc.traceability[{index}]", "must be {requirement, status, evidence}")
            ok = False
            continue
        errors.enum(None, f"qc.traceability[{index}].status", entry.get("status"), TRACE_STATUSES)
        if not isinstance(entry.get("gaps", []), list):
            errors.add(None, f"qc.traceability[{index}].gaps", "must be a list")
    return ok


def validate(document: Any) -> list[dict[str, Any]]:
    """Every problem in a findings document as ``{id, field, message}``; an empty list means valid. Never raises."""
    errors = _Errors()
    if not isinstance(document, dict):
        errors.add(None, "", "a findings document must be a JSON object")
        return errors.entries
    raw_version = document.get("schema_version")
    if isinstance(raw_version, bool) or raw_version not in SUPPORTED_SCHEMA_VERSIONS:
        errors.add(None, "schema_version", f"must be one of {', '.join(map(str, SUPPORTED_SCHEMA_VERSIONS))}")
        version = 1
    else:
        version = raw_version
    if not _nonempty_str(document.get("run_id")):
        errors.add(None, "run_id", "must name the run")
    if not _nonempty_str(document.get("written_at")):
        errors.add(None, "written_at", "must be an ISO-8601 timestamp")
    stages = document.get("stages")
    if not isinstance(stages, dict) or not _nonempty_str(stages.get("qc")) or any(
        stages.get(stage) is not None and not isinstance(stages.get(stage), str) for stage in STAGES
    ):
        errors.add(None, "stages", "must be {qc: <iso>, contract: <iso>|null, triage: <iso>|null, testing: <iso>|null}")
    qc = document.get("qc")
    qc_ok = _validate_qc(errors, qc)
    items = _validate_items(errors, document.get("items"), schema_version=version)
    triage = document.get("triage")
    if triage is not None and (
        not isinstance(triage, dict)
        or triage.get("triage_status") not in (*TRIAGE_STATUSES, None)
        or not isinstance((triage.get("self_check") or {}).get("ran"), bool)
    ):
        errors.add(None, "triage.triage_status", "triage must be null or {triage_status, self_check: {ran, reason, agents}}")
        triage = None
    _validate_testing_record(errors, document.get("testing"))
    if not errors.entries and qc_ok:
        _validate_verdicts(errors, qc, triage, items, schema_version=version)
    return errors.entries


def _validate_testing_record(errors: _Errors, testing: Any) -> None:
    if testing is None:
        return
    shape = "testing must be null or {self_checks: [{round, ran, reason, agents}], rounds: [{round, cases}]}"
    if not isinstance(testing, dict) or not isinstance(testing.get("self_checks"), list) or not isinstance(
        testing.get("rounds"), list
    ):
        errors.add(None, "testing", shape)
        return
    for entry in testing["self_checks"]:
        if not isinstance(entry, dict) or not _valid_round(entry.get("round")) or not isinstance(entry.get("ran"), bool) \
                or not isinstance(entry.get("agents"), list):
            errors.add(None, "testing", shape)
            return
    for entry in testing["rounds"]:
        cases = entry.get("cases") if isinstance(entry, dict) else None
        if not isinstance(entry, dict) or not _valid_round(entry.get("round")) or not isinstance(cases, list) or not all(
            isinstance(case, dict) and _nonempty_str(case.get("case")) for case in cases
        ):
            errors.add(None, "testing", shape)
            return


def _validate_verdicts(errors: _Errors, qc: dict[str, Any], triage: dict[str, Any] | None, items: list, *, schema_version: int = 1) -> None:
    derived = derive_qc_status(
        [item for item in items if item.get("stage") == "qc"], qc.get("checks") or [], qc.get("traceability") or [],
        schema_version=schema_version,
    )
    if qc.get("qc_status") != derived:
        errors.add(None, "qc.qc_status", f"the derived verdict is {derived!r}, not {qc.get('qc_status')!r}")
    if triage is not None and triage.get("triage_status") is not None:
        derived_triage = derive_triage_status(items)
        if triage.get("triage_status") != derived_triage:
            errors.add(None, "triage.triage_status",
                       f"the derived triage verdict is {derived_triage!r}, not {triage.get('triage_status')!r}")


def validate_file(path: Path | str) -> dict[str, Any]:
    """``{ok, errors}`` for the findings file at ``path``; a missing or unparseable file is invalid, never raised."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        return {"ok": False, "errors": [{"id": None, "field": "", "message": f"cannot read {path}: {exc}"}]}
    except ValueError as exc:
        return {"ok": False, "errors": [{"id": None, "field": "", "message": f"{path} is not valid JSON: {exc}"}]}
    errors = validate(document)
    return {"ok": not errors, "errors": errors}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_FAILURE_LOCATION = re.compile(r"^([\w./-]+\.\w+)(?::(\d+))?")
_EVIDENCE_LOCATION = re.compile(r"^(.+?)(?::(\d+))?$")


def _location(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out = {"path": raw.get("path"), "line": raw.get("line"), "end_line": raw.get("end_line", raw.get("line"))}
    if "symbol" in raw and raw["symbol"] is not None:
        out["symbol"] = raw["symbol"]
    return out


def _location_from(text: Any, pattern: re.Pattern[str]) -> dict[str, Any]:
    match = pattern.match(text) if isinstance(text, str) and text else None
    if not match:
        return {"path": None, "line": None, "end_line": None}
    line = int(match.group(2)) if match.group(2) else None
    return {"path": match.group(1), "line": line, "end_line": line}


def _new_item(key: str, stage: str, kind: str, **fields: Any) -> dict[str, Any]:
    """An item in the schema's field order; ``id`` and routing are filled in once every key is known."""
    item: dict[str, Any] = {
        "id": None,
        "key": key,
        "stage": stage,
        "kind": kind,
        "title": fields.get("title", ""),
        "location": fields.get("location") or {"path": None, "line": None, "end_line": None},
        "description": fields.get("description", ""),
        "found_by": list(fields.get("found_by") or []),
        "lens_impact_guess": fields.get("lens_impact_guess"),
        "check": fields.get("check"),
        "rule": None,
        "route": None,
        "decision_type": None,
        "routed_from": None,
        "marks": [],
    }
    for extra in ("qc_advice", "touched_by", "contract_ref", "known", "compared"):
        if extra in fields and fields[extra] is not None:
            item[extra] = fields[extra]
    item.update(recommendation=fields.get("recommendation"), if_unfixed=fields.get("if_unfixed"), triage=None, outcome=None)
    return item


def _load_known_offered(run_dir: Path | None) -> dict[str, set[str]] | None:
    if run_dir is None:
        return None
    path = run_dir / KNOWN_OFFERED_FILENAME
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("offered"), dict):
        return None
    out: dict[str, set[str]] = {}
    for key, entries in raw["offered"].items():
        if isinstance(entries, list):
            out[str(key)] = {
                str(e["item"])
                for e in entries
                if isinstance(e, dict) and isinstance(e.get("item"), str) and e["item"].strip()
            }
    return out


def _validate_known_and_compared_input(
    errors: _Errors,
    key: str,
    entry: Mapping[str, Any],
    *,
    stage: str,
    schema_version: int,
    offered: Mapping[str, set[str]] | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    known = entry.get("known")
    compared = entry.get("compared")
    if known is None and compared is None:
        return None, None
    if schema_version < 2:
        if known is not None:
            errors.add(key, "known", "known is only allowed in schema_version 2")
        if compared is not None:
            errors.add(key, "compared", "compared is only allowed in schema_version 2")
        return None, None
    if stage != "qc":
        if known is not None:
            errors.add(key, "known", "known is only allowed in stage qc")
        if compared is not None:
            errors.add(key, "compared", "compared is only allowed in stage qc")
        return None, None

    if known is not None and compared is not None:
        errors.add(key, "compared", "an item cannot carry both known and compared")
    if known is not None:
        if entry.get("check") is not None:
            errors.add(key, "check", "a known item carries no checker record")
        if _validate_known(errors, key, known):
            allowed = offered.get(key, set()) if offered is not None else set()
            if offered is None:
                errors.add(key, "known.item", f"{KNOWN_OFFERED_FILENAME} is missing")
            elif known["item"] not in allowed:
                errors.add(key, "known.item", f"{known['item']!r} was not offered for {key} in {KNOWN_OFFERED_FILENAME}")
    if compared is not None:
        if _validate_compared(errors, key, compared):
            allowed = offered.get(key, set()) if offered is not None else set()
            if offered is None:
                errors.add(key, "compared.offered", f"{KNOWN_OFFERED_FILENAME} is missing")
            else:
                for cand in compared["offered"]:
                    if cand not in allowed:
                        errors.add(key, "compared.offered", f"{cand!r} was not offered for {key} in {KNOWN_OFFERED_FILENAME}")
                if compared.get("same_as") is not None and compared["same_as"] not in allowed:
                    errors.add(key, "compared.same_as", f"{compared['same_as']!r} was not offered for {key} in {KNOWN_OFFERED_FILENAME}")
    return (dict(known) if isinstance(known, dict) else None), (dict(compared) if isinstance(compared, dict) else None)


def _checker_record(
    errors: _Errors,
    key: str,
    record: Any,
    default_checker: str,
    *,
    schema_version: int = 1,
    stage: str = "qc",
) -> tuple[dict | None, dict | None, dict | None]:
    """Validate a checker record; return the stored check plus the recommendation and if_unfixed its route needs."""
    if not isinstance(record, dict):
        errors.add(key, "check", "a merged finding needs exactly one checker record")
        return None, None, None
    ok = errors.enum(key, "check.verdict", record.get("verdict"), VERDICTS)
    ok = errors.enum(key, "check.origin", record.get("origin"), ORIGINS) and ok
    ok = errors.enum(key, "check.impact", record.get("impact"), IMPACTS) and ok
    errors.enum(key, "check.confidence", record.get("confidence"), CONFIDENCES)
    if "type" in record and record["type"] is not None:
        errors.enum(key, "check.type", record["type"], TYPES)
    if "consequence" in record and record["consequence"] is not None and not isinstance(record["consequence"], str):
        errors.add(key, "check.consequence", "must be a string or null")
    if not isinstance(record.get("evidence"), list):
        errors.add(key, "check.evidence", "must be a list")
    check: dict[str, Any] = {
        "verdict": record.get("verdict"),
        "origin": record.get("origin"),
        "impact": record.get("impact"),
        "confidence": record.get("confidence"),
        "evidence": record.get("evidence") if isinstance(record.get("evidence"), list) else [],
        "checker": record.get("checker") if _nonempty_str(record.get("checker")) else default_checker,
    }
    if "type" in record and record["type"] is not None:
        check["type"] = record["type"]
    if "consequence" in record and record["consequence"] is not None:
        check["consequence"] = record["consequence"]
    if not ok:
        return check, None, None
    rule = route_check(check, record.get("recommendation"), schema_version=schema_version)["rule"]
    recommendation = if_unfixed = None
    if rule == "R2":
        if_unfixed = record.get("if_unfixed")
        if if_unfixed is None:
            errors.add(key, "if_unfixed", "a record that routes to triage carries if_unfixed")
        else:
            validate_recommendation(errors, key, "if_unfixed", if_unfixed, "unresolved", "finding")
    elif rule == "R4":
        if schema_version >= 2:
            # Drop any recommendation before validation so an agent reading an older brief never blocks v2.
            recommendation = None
        else:
            recommendation = record.get("recommendation")
            if recommendation is None:
                if stage not in ("triage", "testing"):
                    errors.add(key, "recommendation", "a record that routes R4 carries a recommendation")
            else:
                validate_recommendation(errors, key, "recommendation", recommendation, "backlog", "finding")
    elif rule in ("R6", "R8"):
        recommendation = record.get("recommendation")
        if recommendation is None:
            errors.add(key, "recommendation", f"a record that routes {rule} carries a recommendation")
        else:
            validate_recommendation(errors, key, "recommendation", recommendation, "rd-conflict", "finding")
        if rule == "R8":
            # Triage acts on the advice to fix; it reaches the user only if triage leaves the item open.
            recommendation, if_unfixed = None, recommendation
    return check, recommendation, if_unfixed


def _claimed_routing(errors: _Errors, key: str, entry: Mapping[str, Any], check: Mapping[str, Any] | None,
                     advice: Any, *, schema_version: int = 1) -> None:
    if check is None or any(check.get(name) not in allowed for name, allowed in
                            (("verdict", VERDICTS), ("origin", ORIGINS), ("impact", IMPACTS))):
        return
    derived = route_check(check, advice, schema_version=schema_version)
    for name in ("rule", "route", "decision_type", "marks"):
        if name in entry and entry[name] != derived[name]:
            errors.add(key, name, f"the routing rules give {name} {derived[name]!r}; bookkeeping routes, not the input")


def _keyed(errors: _Errors, entry: Any, field: str, seen: set[str]) -> str | None:
    if not isinstance(entry, dict):
        errors.add(None, field, "must be an object")
        return None
    key = entry.get("key")
    if not _nonempty_str(key):
        errors.add(None, f"{field}.key", "every entry needs a key")
        return None
    if key in seen:
        errors.add(key, "key", f"merge key {key} is used twice")
        return None
    seen.add(key)
    return key


def _list(errors: _Errors, payload: Mapping[str, Any], field: str) -> list:
    value = payload.get(field, [])
    if not isinstance(value, list):
        errors.add(None, field, "must be a list")
        return []
    return value


def _merged_items(
    errors: _Errors,
    payload: Mapping[str, Any],
    stage: str,
    seen: set[str],
    *,
    schema_version: int = 1,
    offered: Mapping[str, set[str]] | None = None,
) -> list[dict[str, Any]]:
    items = []
    prefix = {"triage": "self-check checker", "testing": "fix self-check checker"}.get(stage, "checker")
    for index, entry in enumerate(_list(errors, payload, "merged")):
        key = _keyed(errors, entry, f"merged[{index}]", seen)
        if key is None:
            continue
        if not _nonempty_str(entry.get("title")):
            errors.add(key, "title", "a merged finding needs a title")
        found_by = entry.get("found_by", [])
        if not isinstance(found_by, list) or not all(isinstance(name, str) for name in found_by):
            errors.add(key, "found_by", "must be a list of finder names")
            found_by = []
        errors.enum(key, "lens_impact_guess", entry.get("lens_impact_guess"), IMPACTS, nullable=True)
        loc = _location(entry.get("location"))
        _validate_location(errors, key, loc)
        known, compared = _validate_known_and_compared_input(
            errors, key, entry, stage=stage, schema_version=schema_version, offered=offered
        )
        if entry.get("known") is not None:
            check = recommendation = if_unfixed = None
        elif entry.get("check") is None and entry.get("lens_impact_guess") == "low":
            check = recommendation = if_unfixed = None
        else:
            check, recommendation, if_unfixed = _checker_record(
                errors, key, entry.get("check"), f"{prefix} {key}", schema_version=schema_version, stage=stage
            )
            raw = entry.get("check") if isinstance(entry.get("check"), dict) else {}
            _claimed_routing(errors, key, entry, check, raw.get("recommendation"), schema_version=schema_version)
        items.append(_new_item(
            key, stage, "finding",
            title=entry.get("title"), location=loc,
            description=entry.get("description") or "", found_by=found_by,
            lens_impact_guess=entry.get("lens_impact_guess"), check=check,
            recommendation=recommendation, if_unfixed=if_unfixed,
            known=known, compared=compared,
        ))
    return items


def _scope_items(errors: _Errors, payload: Mapping[str, Any], merged_keys: set[str], seen: set[str]) -> list[dict[str, Any]]:
    items = []
    for index, entry in enumerate(_list(errors, payload, "scope")):
        key = _keyed(errors, entry, f"scope[{index}]", seen)
        if key is None:
            continue
        if entry.get("known") is not None:
            errors.add(key, "known", "known is not allowed on scope items")
        if entry.get("compared") is not None:
            errors.add(key, "compared", "compared is not allowed on scope items")
        errors.enum(key, "qc_advice", entry.get("qc_advice"), QC_ADVICE)
        touched = entry.get("touched_by", [])
        if not isinstance(touched, list):
            errors.add(key, "touched_by", "must be a list of merge keys")
            touched = []
        for touched_key in touched:
            if touched_key not in merged_keys:
                errors.add(key, "touched_by", f"{touched_key} names no merged finding")
        items.append(_new_item(
            key, "qc", "scope",
            title=entry.get("title") or key, location=_location(entry.get("location")),
            description=entry.get("description") or "", qc_advice=entry.get("qc_advice"),
            touched_by=list(touched), recommendation=entry.get("recommendation"),
        ))
    return items


def _check_entries(errors: _Errors, payload: Mapping[str, Any], stage: str, seen: set[str], numbering: dict[str, int],
                   *, schema_version: int = 1, offered: Mapping[str, set[str]] | None = None
                   ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The stored ``checks`` records, a K-n item per new failure and a P-n item per pre-existing one.

    A crash that blocks the verdict but names no failure still gets one K-n item, or nothing would reach triage.
    """
    records, items = [], []
    for index, entry in enumerate(_list(errors, payload, "checks")):
        field = f"checks[{index}]"
        if not isinstance(entry, dict):
            errors.add(None, field, "must be a configured-check record")
            continue
        name = entry.get("check")
        errors.enum(None, f"{field}.check", name, CHECK_NAMES)
        errors.enum(None, f"{field}.status", entry.get("status"), CHECK_STATUSES)
        errors.enum(None, f"{field}.base_rerun", entry.get("base_rerun"), BASE_RERUNS)
        new_failures = entry.get("new_failures", [])
        if not isinstance(new_failures, list) or not all(isinstance(f, str) for f in new_failures):
            errors.add(None, f"{field}.new_failures", "must be a list of failure identities")
            new_failures = []
        pre_existing = entry.get("pre_existing", [])
        if not isinstance(pre_existing, list):
            errors.add(None, f"{field}.pre_existing", "must be a list")
            pre_existing = []
        on_base = "the base rerun could not confirm it" if entry.get("base_rerun") in ("crashed", "not_run") else "not on base"
        for failure in new_failures:
            numbering["K"] += 1
            key = f"K-{numbering['K']}"
            seen.add(key)
            items.append(_new_item(
                key, stage, "check_failure", title=f"{name}: {failure}",
                location=_location_from(failure, _FAILURE_LOCATION),
                description=f"{name} fails on the dev branch and the failure is {on_base}: {failure}",
            ))
        if not new_failures and _check_blocks({"status": entry.get("status"), "base_rerun": entry.get("base_rerun")}):
            numbering["K"] += 1
            key = f"K-{numbering['K']}"
            seen.add(key)
            items.append(_new_item(
                key, stage, "check_failure", title=f"{name}: crashed",
                description=f"{name} crashes on the dev branch without naming a failure ({on_base}): "
                            f"{entry.get('command') or 'no command recorded'}",
            ))
        failures = []
        for p_index, pre in enumerate(pre_existing):
            key = _keyed(errors, pre, f"{field}.pre_existing[{p_index}]", seen)
            if key is None:
                continue
            failure = pre.get("failure") if isinstance(pre.get("failure"), str) else ""
            failures.append(failure)
            known, compared = _validate_known_and_compared_input(
                errors, key, pre, stage=stage, schema_version=schema_version, offered=offered
            )
            if pre.get("known") is not None:
                check = recommendation = if_unfixed = None
            else:
                check, recommendation, if_unfixed = _checker_record(
                    errors, key, pre.get("check"), f"checker {key}", schema_version=schema_version, stage=stage
                )
            items.append(_new_item(
                key, stage, "check_failure", title=f"{name}: {failure}",
                location=_location_from(failure, _FAILURE_LOCATION),
                description=f"{name} fails identically on base: {failure}",
                check=check, recommendation=recommendation, if_unfixed=if_unfixed,
                known=known, compared=compared,
            ))
        records.append({
            "check": name, "status": entry.get("status"), "command": entry.get("command") or "",
            "new_failures": list(new_failures), "pre_existing_failures": failures, "base_rerun": entry.get("base_rerun"),
        })
    return records, items


def _traceability(errors: _Errors, payload: Mapping[str, Any], numbering: dict[str, int]
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records, items = [], []
    for index, entry in enumerate(_list(errors, payload, "traceability")):
        field = f"traceability[{index}]"
        if not isinstance(entry, dict):
            errors.add(None, field, "must be {requirement, status, evidence}")
            continue
        requirement = str(entry.get("requirement"))
        status = entry.get("status")
        if not errors.enum(None, f"{field}.status", status, TRACE_STATUSES):
            continue
        evidence = entry.get("evidence") if isinstance(entry.get("evidence"), str) else None
        gaps = entry.get("gaps", [])
        if not isinstance(gaps, list) or not all(_nonempty_str(gap) for gap in gaps):
            errors.add(None, f"{field}.gaps", "must be a list naming what is wrong")
            gaps = []
        if status == "met" and gaps:
            errors.add(None, f"{field}.status", f"requirement {requirement} names a gap, so it is partially_met, not met")
        elif status != "met" and not gaps:
            errors.add(None, f"{field}.gaps", f"requirement {requirement} is {status}; gaps names what is wrong")
        records.append({"requirement": requirement, "status": status, "evidence": evidence, "gaps": list(gaps)})
        if status != "met":
            numbering["G"] += 1
            wording = status.replace("_", " ")
            items.append(_new_item(
                f"G-{numbering['G']}", "qc", "requirement_gap", title=f"Requirement {requirement} is {wording}",
                location=_location_from(evidence, _EVIDENCE_LOCATION),
                description=f"Traceability found requirement {requirement} {wording}: {'; '.join(gaps)}",
            ))
    return records, items


def _agents(errors: _Errors, payload: Mapping[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tallies = []
    for index, entry in enumerate(_list(errors, payload, "agents")):
        field = f"agents[{index}]"
        if not isinstance(entry, dict) or not _nonempty_str(entry.get("agent")):
            errors.add(None, field, "must be {agent, kind, wave, reported}")
            continue
        errors.enum(None, f"{field}.kind", entry.get("kind"), AGENT_KINDS)
        name = entry["agent"]
        found = [item for item in items if item["kind"] == "finding" and name in item["found_by"]]
        tallies.append({
            "agent": name,
            "kind": entry.get("kind"),
            "wave": entry.get("wave", 1),
            "reported": entry.get("reported", 0),
            "merged": len(found),
            "real": sum(1 for item in found if (item["check"] or {}).get("verdict") == "real"),
            "rejected": sum(1 for item in found if (item["check"] or {}).get("verdict") == "rejected"),
        })
    return tallies


def _assign(items: list[dict[str, Any]], numbering: dict[str, int], reuse: Mapping[str, str] | None = None,
            *, schema_version: int = 1) -> None:
    """Give each item an id in write order: B-n for backlog proposals, F-n otherwise."""
    reuse = reuse or {}
    for item in items:
        prefix = "B" if item["check"] and route_check(item["check"], schema_version=schema_version)["rule"] == "R4" else "F"
        prior = reuse.get(item["key"])
        if prior and prior[0] == prefix:
            item["id"] = prior
            continue
        numbering[prefix] += 1
        item["id"] = f"{prefix}-{numbering[prefix]}"


def _route(items: list[dict[str, Any]], verdicts: Mapping[str, str | None], *, schema_version: int = 1) -> None:
    for item in items:
        item.update(route_item(item, verdicts, schema_version=schema_version))
        if item["kind"] == "scope" and item["decision_type"] is None:
            item["recommendation"] = None


def _require_scope_recommendations(errors: _Errors, items: list[dict[str, Any]]) -> None:
    for item in items:
        if item["kind"] != "scope" or item["decision_type"] != "scope":
            continue
        if item["recommendation"] is None:
            errors.add(item["key"], "recommendation", "a contested scope item needs its scope checker's recommendation")
        else:
            validate_recommendation(errors, item["key"], "recommendation", item["recommendation"], "scope", "scope")


def _load_input(errors: _Errors, path: Path | str) -> dict[str, Any] | None:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        errors.add(None, "input", f"cannot read {path}: {exc}")
        return None
    except ValueError as exc:
        errors.add(None, "input", f"{path} is not valid JSON: {exc}")
        return None
    if not isinstance(payload, dict):
        errors.add(None, "input", "the stage input must be a JSON object")
        return None
    return payload


def findings_path(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    return get_run_dir(run_id, cfab_dir=cfab_dir) / FINDINGS_FILENAME


def _result(ok: bool, errors: list, **fields: Any) -> dict[str, Any]:
    return {"ok": ok, **fields, "errors": errors}


def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
    return {route: sum(1 for item in items if item["route"] == route) for route in ROUTES}


def _read_document(errors: _Errors, target: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.add(None, "findings", f"cannot read {target}: {exc}")
        return None
    if not isinstance(document, dict) or not isinstance(document.get("items"), list):
        errors.add(None, "findings", f"{target} is not a findings document")
        return None
    return document


def _transact(target: Path, build, *, needs_prior: bool) -> dict[str, Any]:
    """Read, build, validate and write in one hold of the findings lock; nothing is written unless ``ok``.

    ``build(errors, prior)`` returns ``(document, result_fields)``.
    """
    with acquire_advisory_lock(target) as acquired:
        if not acquired:
            return _result(False, [{"id": None, "field": "", "message": f"timed out waiting for the lock on {target}"}])
        errors = _Errors()
        prior = _read_document(errors, target) if needs_prior else None
        if errors.entries:
            return _result(False, errors.entries)
        try:
            document, fields = build(errors, prior)
        except Exception as exc:  # noqa: BLE001 — a malformed input must come back as ok: false
            errors.add(None, "input", f"unusable stage input: {exc}")
            return _result(False, errors.entries)
        if errors.entries:
            return _result(False, errors.entries)
        problems = validate(document)
        if problems:
            return _result(False, problems)
        atomic_write_json(target, document, trailing_newline=True, indent=2)
    return _result(True, [], **fields)


def _missing(target: Path, what: str) -> dict[str, Any]:
    return _result(False, [{"id": None, "field": "", "message": f"{what} not found at {target}"}])


def _qc_document(
    errors: _Errors,
    run_id: str,
    payload: Mapping[str, Any],
    *,
    run_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    lens_waves = payload.get("lens_waves", 1)
    if isinstance(lens_waves, bool) or lens_waves not in (1, 2):
        errors.add(None, "lens_waves", "must be 1 or 2")
    sweep = payload.get("sweep")
    if not isinstance(sweep, dict) or not isinstance(sweep.get("ran"), bool):
        errors.add(None, "sweep", "must be {ran: bool, reason}")
        sweep = {"ran": False, "reason": None}
    version = SCHEMA_VERSION
    offered = _load_known_offered(run_dir)
    seen: set[str] = set()
    numbering = {"K": 0, "G": 0}
    merged = _merged_items(errors, payload, "qc", seen, schema_version=version, offered=offered)
    merged_keys = {item["key"] for item in merged}
    scope = _scope_items(errors, payload, merged_keys, seen)
    checks, check_items = _check_entries(errors, payload, "qc", seen, numbering, schema_version=version, offered=offered)
    traceability, gap_items = _traceability(errors, payload, numbering)
    items = merged + scope + check_items + gap_items
    agents = _agents(errors, payload, items)

    _assign(items, {"F": 0, "B": 0}, schema_version=version)
    ids = {item["key"]: item["id"] for item in items}
    for item in scope:
        item["touched_by"] = [ids[key] for key in item["touched_by"] if key in ids]
    verdicts = {item["id"]: (item["check"] or {}).get("verdict") for item in items if item["check"]}
    _route(items, verdicts, schema_version=version)
    _require_scope_recommendations(errors, scope)

    now = _now()
    document = {
        "schema_version": version,
        "run_id": run_id,
        "written_at": now,
        "stages": {"qc": now, "contract": None, "triage": None},
        "qc": {
            "qc_status": derive_qc_status(items, checks, traceability, schema_version=version),
            "lens_waves": lens_waves,
            "sweep": {"ran": sweep["ran"], "reason": sweep.get("reason")},
            "agents": agents,
            "checks": checks,
            "traceability": traceability,
        },
        "triage": None,
        "items": items,
    }
    return document, ids


def _input_or_failure(input_path: Path | str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    errors = _Errors()
    payload = _load_input(errors, input_path)
    return payload, (_result(False, errors.entries) if payload is None else None)


def write_qc(run_id: str, input_path: Path | str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Build, route, verdict, validate and write the QC stage, replacing the whole file. Never raises."""
    target = findings_path(run_id, cfab_dir)
    if not target.parent.is_dir():
        return _missing(target.parent, "run dir")
    payload, failure = _input_or_failure(input_path)
    if failure:
        return failure

    def build(errors: _Errors, _prior: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        document, ids = _qc_document(errors, run_id, payload, run_dir=target.parent)
        known_count = sum(1 for item in document["items"] if is_known(item))
        fields = {
            "qc_status": document["qc"]["qc_status"],
            "counts_by_route": _counts(document["items"]),
            "known": known_count,
            "ids": ids,
        }
        return document, fields

    return _transact(target, build, needs_prior=False)


def _high_water(items: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    numbering = {"F": 0, "B": 0}
    for item in items:
        item_id = item.get("id")
        if isinstance(item_id, str) and _ITEM_ID.match(item_id):
            prefix, number = item_id.split("-")
            numbering[prefix] = max(numbering[prefix], int(number))
    return numbering


def _triage_document(errors: _Errors, prior: dict[str, Any], payload: Mapping[str, Any]
                     ) -> tuple[dict[str, Any], dict[str, Any]]:
    version = prior.get("schema_version", 1)
    seen: set[str] = set()
    merged = _merged_items(errors, payload, "triage", seen, schema_version=version)
    _, check_items = _check_entries(errors, payload, "triage", seen, {"K": 0, "G": 0}, schema_version=version)
    items = merged + check_items
    agents = _agents(errors, payload, items)
    kept = [item for item in prior["items"] if item.get("stage") != "triage"]
    previous = {item.get("key"): item.get("id") for item in prior["items"] if item.get("stage") == "triage"}
    _assign(items, _high_water(prior["items"]), reuse=previous, schema_version=version)
    _route(items, {}, schema_version=version)
    now = _now()
    document = dict(prior)
    document.update(
        written_at=now,
        stages={**(prior.get("stages") or {}), "triage": now},
        triage={"triage_status": None, "self_check": {"ran": True, "reason": None, "agents": agents}},
        items=kept + items,
    )
    return document, {"counts_by_route": _counts(items), "ids": {item["key"]: item["id"] for item in items}}


def write_triage(run_id: str, input_path: Path | str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Replace every triage-stage item with the self-check's findings and final-check failures. Never raises."""
    target = findings_path(run_id, cfab_dir)
    if not target.is_file():
        return _missing(target, "findings.json")
    payload, failure = _input_or_failure(input_path)
    if failure:
        return failure
    return _transact(target, lambda errors, prior: _triage_document(errors, prior, payload), needs_prior=True)


def _outcome_statuses(errors: _Errors, payload: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]]
                      ) -> dict[str, dict[str, Any]]:
    statuses: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(_list(errors, payload, "items")):
        if not isinstance(entry, dict):
            errors.add(None, f"items[{index}]", "must be {id, status, commits, note}")
            continue
        item_id = entry.get("id")
        if item_id not in by_id:
            errors.add(item_id, "id", f"no item {item_id} in findings.json")
            continue
        if not is_triage_item(by_id[item_id]):
            errors.add(item_id, "id", f"{item_id} was not routed to triage")
            continue
        if item_id in statuses:
            errors.add(item_id, "id", f"{item_id} is reported twice")
            continue
        errors.enum(item_id, "status", entry.get("status"), TRIAGE_STATES)
        commits = entry.get("commits", [])
        if not isinstance(commits, list) or not all(isinstance(sha, str) for sha in commits):
            errors.add(item_id, "commits", "must be a list of commit shas")
        if not isinstance(entry.get("note", ""), str):
            errors.add(item_id, "note", "must be a string")
        statuses[item_id] = {"status": entry.get("status"), "commits": commits, "note": entry.get("note", "")}
        departure = entry.get("rd_departure")
        if departure is not None and not isinstance(departure, str):
            errors.add(item_id, "rd_departure", "must be a string")
        elif departure and departure.strip():
            if entry.get("status") != "fixed":
                errors.add(item_id, "rd_departure", "only a fixed item can depart from the RD")
            statuses[item_id]["rd_departure"] = departure.strip()
    return statuses


def _supplied_recommendations(errors: _Errors, payload: Mapping[str, Any]) -> dict[str, Any]:
    supplied: dict[str, Any] = {}
    for index, entry in enumerate(_list(errors, payload, "unresolved_recommendations")):
        if not isinstance(entry, dict) or not _nonempty_str(entry.get("id")) or not isinstance(entry.get("recommendation"), dict):
            errors.add(None, f"unresolved_recommendations[{index}]", "must be {id, recommendation}")
            continue
        supplied[entry["id"]] = entry["recommendation"]
    return supplied


NO_OUTCOME = {"status": "needs_decision", "commits": [], "note": "triage reported no outcome for this item"}


def _outcomes_document(errors: _Errors, prior: dict[str, Any], payload: Mapping[str, Any]
                       ) -> tuple[dict[str, Any], dict[str, Any]]:
    document = json.loads(json.dumps(prior))
    version = document.get("schema_version", 1)
    by_id = {item.get("id"): item for item in document["items"]}
    statuses = _outcome_statuses(errors, payload, by_id)
    supplied = _supplied_recommendations(errors, payload)
    unresolved: list[str] = []
    for item in document["items"]:
        if not is_triage_item(item):
            continue
        outcome = statuses.get(item["id"]) or dict(NO_OUTCOME)
        item["triage"] = outcome
        item.update(route_item(item, {}, schema_version=version), routed_from=None)
        if outcome["status"] == "fixed":
            item["recommendation"] = None
            continue
        item.update(route="decision", decision_type="unresolved", routed_from="triage")
        unresolved.append(item["id"])
        # A finding's recommendation was written by its confirming checker before triage touched it.
        if item.get("kind") == "finding":
            item["recommendation"] = item.get("if_unfixed")
            continue
        recommendation = supplied.get(item["id"])
        if recommendation is None:
            errors.add(item["id"], "recommendation", "an open check failure or requirement gap needs an unresolved checker's recommendation")
        else:
            validate_recommendation(errors, item["id"], "recommendation", recommendation, "unresolved", item.get("kind"))
        item["recommendation"] = recommendation
    triage_status = derive_triage_status(document["items"])
    self_check = (prior.get("triage") or {}).get("self_check") or {
        "ran": False, "reason": "no self-check findings were written", "agents": [],
    }
    now = _now()
    document.update(
        written_at=now,
        stages={**(prior.get("stages") or {}), "triage": now},
        triage={"triage_status": triage_status, "self_check": self_check},
    )
    return document, {"triage_status": triage_status, "unresolved": unresolved}


def triage_outcomes(run_id: str, input_path: Path | str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Record triage's statuses, re-route open triage items to unresolved decisions and derive triage_status."""
    target = findings_path(run_id, cfab_dir)
    if not target.is_file():
        return _missing(target, "findings.json")
    payload, failure = _input_or_failure(input_path)
    if failure:
        return failure
    return _transact(target, lambda errors, prior: _outcomes_document(errors, prior, payload), needs_prior=True)


def canonical_case_id(value: Any) -> str | None:
    """``M-{int}`` for any spelling of a case id (``M-001`` and ``M-1`` alike), or None when it is not one."""
    match = _CASE_ID.match(value.strip()) if isinstance(value, str) else None
    return f"M-{match.group(1)}" if match else None


def _round_refusal(round_number: Any) -> dict[str, Any]:
    return _result(False, [{"id": None, "field": "round",
                            "message": f"a testing-stage write needs --round 1, 2 or 3, not {round_number!r}"}])


def _in_round(item: dict[str, Any], round_number: int) -> dict[str, Any]:
    """The item with ``round`` after ``stage`` and an empty ``testing`` outcome after ``triage``."""
    placed: dict[str, Any] = {}
    for key, value in item.items():
        placed[key] = value
        if key == "stage":
            placed["round"] = round_number
        elif key == "triage":
            placed["testing"] = None
    return placed


def _testing_record(prior: Mapping[str, Any]) -> dict[str, Any]:
    found = prior.get("testing")
    testing: Mapping[str, Any] = found if isinstance(found, dict) else {}
    return {"self_checks": list(testing.get("self_checks") or []), "rounds": list(testing.get("rounds") or [])}


def _upsert_round(entries: list[dict[str, Any]], entry: dict[str, Any]) -> list[dict[str, Any]]:
    kept = [existing for existing in entries if existing.get("round") != entry["round"]]
    return sorted([*kept, entry], key=lambda existing: existing.get("round") or 0)


def _with_testing(prior: Mapping[str, Any], testing: dict[str, Any], **fields: Any) -> dict[str, Any]:
    """A copy of ``prior`` with ``fields`` applied and ``testing`` placed just before ``items``."""
    document = {key: value for key, value in prior.items() if key not in ("testing", "items")}
    document.update(fields)
    items = document.pop("items", prior.get("items"))
    document["testing"] = testing
    document["items"] = items
    return document


def _testing_document(errors: _Errors, prior: dict[str, Any], payload: Mapping[str, Any], round_number: int
                      ) -> tuple[dict[str, Any], dict[str, Any]]:
    version = prior.get("schema_version", 1)
    seen: set[str] = set()
    merged = _merged_items(errors, payload, "testing", seen, schema_version=version)
    _, check_items = _check_entries(errors, payload, "testing", seen, {"K": 0, "G": 0}, schema_version=version)
    items = [_in_round(item, round_number) for item in merged + check_items]
    agents = _agents(errors, payload, items)

    def in_round(item: Mapping[str, Any]) -> bool:
        return item.get("stage") == "testing" and item.get("round") == round_number

    kept = [item for item in prior["items"] if not in_round(item)]
    previous = {item.get("key"): item.get("id") for item in prior["items"] if in_round(item)}
    _assign(items, _high_water(prior["items"]), reuse=previous, schema_version=version)
    _route(items, {}, schema_version=version)
    testing = _testing_record(prior)
    testing["self_checks"] = _upsert_round(
        testing["self_checks"], {"round": round_number, "ran": True, "reason": None, "agents": agents}
    )
    now = _now()
    document = _with_testing(prior, testing, written_at=now, stages={**(prior.get("stages") or {}), "testing": now},
                             items=kept + items)
    fields = {"round": round_number, "counts_by_route": _counts(items), "ids": {item["key"]: item["id"] for item in items}}
    return document, fields


def write_testing(run_id: str, input_path: Path | str, round_number: Any, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Replace one round's testing-stage items with that round's fix self-check findings and check failures."""
    if not _valid_round(round_number):
        return _round_refusal(round_number)
    target = findings_path(run_id, cfab_dir)
    if not target.is_file():
        return _missing(target, "findings.json")
    payload, failure = _input_or_failure(input_path)
    if failure:
        return failure
    body = payload or {}
    return _transact(target, lambda errors, prior: _testing_document(errors, prior, body, round_number),
                     needs_prior=True)


def _commits_and_note(errors: _Errors, item_id: Any, entry: Mapping[str, Any]) -> tuple[Any, Any]:
    commits = entry.get("commits", [])
    if not isinstance(commits, list) or not all(isinstance(sha, str) for sha in commits):
        errors.add(item_id, "commits", "must be a list of commit shas")
    note = entry.get("note", "")
    if not isinstance(note, str):
        errors.add(item_id, "note", "must be a string")
    return commits, note


def _round_statuses(errors: _Errors, payload: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]],
                    round_number: int) -> dict[str, dict[str, Any]]:
    statuses: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(_list(errors, payload, "items")):
        if not isinstance(entry, dict):
            errors.add(None, f"items[{index}]", "must be {id, status, commits, note}")
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or item_id not in by_id:
            errors.add(item_id, "id", f"no item {item_id} in findings.json")
            continue
        if not is_testing_fix_item(by_id[item_id], round_number):
            errors.add(item_id, "id", f"{item_id} is not a round-{round_number} self-check item routed to the fixer")
            continue
        if item_id in statuses:
            errors.add(item_id, "id", f"{item_id} is reported twice")
            continue
        errors.enum(item_id, "status", entry.get("status"), TRIAGE_STATES)
        commits, note = _commits_and_note(errors, item_id, entry)
        statuses[item_id] = {"status": entry.get("status"), "commits": commits, "note": note}
    return statuses


def _also_fixed(errors: _Errors, payload: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]]
                ) -> dict[str, dict[str, Any]]:
    fixed: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(_list(errors, payload, "also_fixed")):
        if not isinstance(entry, dict):
            errors.add(None, f"also_fixed[{index}]", "must be {id, commits, note}")
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or item_id not in by_id:
            errors.add(item_id, "id", f"no item {item_id} in findings.json")
            continue
        if by_id[item_id].get("stage") == "testing":
            errors.add(item_id, "id", f"{item_id} is a testing-stage item; report it under items")
            continue
        commits, note = _commits_and_note(errors, item_id, entry)
        fixed[item_id] = {"commits": commits, "note": note}
    return fixed


def _round_cases(errors: _Errors, payload: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]]
                 ) -> list[dict[str, Any]]:
    cases = []
    for index, entry in enumerate(_list(errors, payload, "cases")):
        field = f"cases[{index}]"
        if not isinstance(entry, dict):
            errors.add(None, field, "must be {case, qc_finding, commits}")
            continue
        case = canonical_case_id(entry.get("case"))
        if case is None:
            errors.add(None, f"{field}.case", f"{entry.get('case')!r} is not a case id of the form M-n")
        qc_finding = entry.get("qc_finding")
        if qc_finding is not None and qc_finding not in by_id:
            errors.add(qc_finding if isinstance(qc_finding, str) else None, f"{field}.qc_finding",
                       f"no item {qc_finding} in findings.json")
        commits = entry.get("commits", [])
        if not isinstance(commits, list) or not all(isinstance(sha, str) for sha in commits):
            errors.add(None, f"{field}.commits", "must be a list of commit shas")
        cases.append({"case": case, "qc_finding": qc_finding, "commits": commits})
    return cases


NO_TESTING_OUTCOME = {"status": "needs_decision", "commits": [], "note": "the fixer reported no outcome for this item"}


def _testing_outcomes_document(errors: _Errors, prior: dict[str, Any], payload: Mapping[str, Any], round_number: int
                               ) -> tuple[dict[str, Any], dict[str, Any]]:
    document = json.loads(json.dumps(prior))
    version = document.get("schema_version", 1)
    by_id = {item.get("id"): item for item in document["items"]}
    statuses = _round_statuses(errors, payload, by_id, round_number)
    also = _also_fixed(errors, payload, by_id)
    cases = _round_cases(errors, payload, by_id)
    supplied = _supplied_recommendations(errors, payload)
    unresolved: list[str] = []
    for item in document["items"]:
        if not is_testing_fix_item(item, round_number):
            continue
        outcome = statuses.get(item["id"]) or dict(NO_TESTING_OUTCOME)
        item["testing"] = {**outcome, "round": round_number}
        item.update(route_item(item, {}, schema_version=version), routed_from=None)
        if outcome["status"] == "fixed":
            item["recommendation"] = None
            continue
        item.update(route="decision", decision_type="unresolved", routed_from="testing")
        unresolved.append(item["id"])
        if item.get("kind") == "finding":
            item["recommendation"] = item.get("if_unfixed")
            continue
        recommendation = supplied.get(item["id"])
        if recommendation is None:
            errors.add(item["id"], "recommendation", "an open check failure or requirement gap needs an unresolved checker's recommendation")
        else:
            validate_recommendation(errors, item["id"], "recommendation", recommendation, "unresolved", item.get("kind"))
        item["recommendation"] = recommendation
    for item_id, entry in also.items():
        by_id[item_id]["testing"] = {"status": "fixed", **entry, "round": round_number}
    testing = _testing_record(prior)
    if not any(entry.get("round") == round_number for entry in testing["self_checks"]):
        testing["self_checks"] = _upsert_round(testing["self_checks"], {
            "round": round_number, "ran": False, "reason": "no self-check findings were written", "agents": [],
        })
    testing["rounds"] = _upsert_round(testing["rounds"], {"round": round_number, "cases": cases})
    now = _now()
    document = _with_testing(document, testing, written_at=now, stages={**(prior.get("stages") or {}), "testing": now})
    return document, {"round": round_number, "unresolved": unresolved, "also_fixed": list(also)}


def testing_outcomes(run_id: str, input_path: Path | str, round_number: Any, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Record the fixer's statuses for one round and re-route its open items to unresolved decisions."""
    if not _valid_round(round_number):
        return _round_refusal(round_number)
    target = findings_path(run_id, cfab_dir)
    if not target.is_file():
        return _missing(target, "findings.json")
    payload, failure = _input_or_failure(input_path)
    if failure:
        return failure
    body = payload or {}
    return _transact(target, lambda errors, prior: _testing_outcomes_document(errors, prior, body, round_number),
                     needs_prior=True)


def read_qc_status(path: Path | str) -> str | None:
    """``qc.qc_status`` from a findings file, or None when it is missing or unusable."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    qc = document.get("qc") if isinstance(document, dict) else None
    status = qc.get("qc_status") if isinstance(qc, dict) else None
    return status if status in QC_STATUSES else None


CONTRACT_TITLES = {
    "dispute": "Dispute on {stub_id}",
    "uncovered": "Uncovered stub {stub_id}",
    "hash": "Contract changed after lock",
}


def contract_title(contract_type: str, stub_id: str | None) -> str:
    """The review's title for a contract item, so review and triage name it identically."""
    return CONTRACT_TITLES[contract_type].format(stub_id=stub_id)


def _contract_document(errors: _Errors, prior: dict[str, Any], record: Mapping[str, Any]
                       ) -> tuple[dict[str, Any], dict[str, Any]]:
    key = record.get("key")
    if not _nonempty_str(key):
        errors.add(None, "key", "a contract record needs its key")
    contract_type = record.get("type")
    errors.enum(key, "type", contract_type, CONTRACT_TYPES)
    stub_id = record.get("stub_id")
    if stub_id is not None and not isinstance(stub_id, str):
        errors.add(key, "stub_id", "must be a stub id or null")
    if record.get("location") is not None and not isinstance(record.get("location"), dict):
        errors.add(key, "location", "must be {path, line, end_line}")
    if not isinstance(record.get("description", ""), str):
        errors.add(key, "description", "must be a string")
    recommendation = record.get("recommendation")
    if recommendation is None:
        errors.add(key, "recommendation", "a contract decision needs the contract checker's recommendation")
    else:
        validate_recommendation(errors, key, "recommendation", recommendation, "contract", "contract")
    if errors.entries:
        return prior, {}
    item = _new_item(
        key, "contract", "contract",
        title=contract_title(contract_type, stub_id), location=_location(record.get("location")),
        description=record.get("description") or "", contract_ref={"type": contract_type, "stub_id": stub_id},
        recommendation=recommendation,
    )
    version = prior.get("schema_version", 1)
    item.update(route_item(item, {}, schema_version=version))
    items = list(prior["items"])
    existing = next((index for index, entry in enumerate(items)
                     if entry.get("stage") == "contract" and entry.get("key") == key), None)
    if existing is None:
        _assign([item], _high_water(items), schema_version=version)
        items.append(item)
    else:
        item["id"] = items[existing].get("id")
        items[existing] = item
    now = _now()
    document = dict(prior)
    document.update(written_at=now, stages={**(prior.get("stages") or {}), "contract": now}, items=items)
    return document, {"id": item["id"], "key": key}


def add_contract_decision(run_id: str, input_path: Path | str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Validate one contract checker record and upsert it by key as a contract decision. Never raises."""
    target = findings_path(run_id, cfab_dir)
    if not target.is_file():
        return _missing(target, "findings.json")
    record, failure = _input_or_failure(input_path)
    if failure:
        return failure
    return _transact(target, lambda errors, prior: _contract_document(errors, prior, record), needs_prior=True)


IMPACT_RANK = {impact: rank for rank, impact in enumerate(IMPACTS)}
QC_ROUTE_HEADINGS = (
    ("triage", "### Triage fixes these (R2, R8)"),
    ("decision", "### Decisions for the user"),
    ("backlog", "### Backlog proposals"),
    ("minor", "### Minor list"),
    ("audit", "### Audit list"),
)
DECISION_ORDER = ("rd-conflict", "scope", "contract", "backlog")
NONE_LINE = "- None"


def _where(item: Mapping[str, Any]) -> str | None:
    location = item.get("location") or {}
    path = location.get("path")
    if not path:
        return None
    line = location.get("line")
    return f"`{path}:{line}`" if line is not None else f"`{path}`"


def _impact(item: Mapping[str, Any]) -> str | None:
    return (item.get("check") or {}).get("impact")


def _rank(item: Mapping[str, Any]) -> tuple[int, int]:
    return (-len(item.get("found_by") or []), IMPACT_RANK.get(_impact(item), len(IMPACTS)))


def _qc_recommendation(item: Mapping[str, Any]) -> str:
    rec = item.get("recommendation")
    if item.get("rule") == "R8" and isinstance(item.get("if_unfixed"), dict):
        advice = item["if_unfixed"]
        return (f" — Fixing it departs from the RD's text, so the user approves an RD amendment after triage. "
                f"Checker: **{advice.get('action')}** ({advice.get('confidence')}) — {advice.get('why')}")
    if not item.get("decision_type") or not isinstance(rec, dict):
        return ""
    return f" — Recommendation: **{rec.get('action')}** ({rec.get('confidence')}) — {rec.get('why')}"


def _qc_line(item: Mapping[str, Any]) -> str:
    check = item.get("check") or {}
    if item.get("kind") == "scope":
        labels = [f"**{item['id']}**", "scope", f"advice {item.get('qc_advice')}"]
        if item.get("rule") == "scope-accepted":
            note = "accepted automatically"
            labels.append(f"{note}, tracked separately" if item.get("qc_advice") == "track" else note)
    elif is_unchecked_low(item):
        labels = [f"**{item['id']}**", "unchecked", "lens guess low",
                  f"found by {', '.join(item.get('found_by') or []) or '—'}"]
    else:
        labels = [f"**{item['id']}**", f"impact {check.get('impact')}", f"origin {check.get('origin')}",
                  f"confidence {check.get('confidence')}", f"found by {', '.join(item.get('found_by') or []) or '—'}"]
    parts = [" · ".join(labels), item.get("title") or ""]
    where = _where(item)
    if where:
        parts.append(where)
    if item.get("description"):
        parts.append(item["description"])
    return "- " + " — ".join(parts) + _qc_recommendation(item)


def _lines_or_none(lines: list[str]) -> list[str]:
    return lines or [NONE_LINE]


def _check_item_line(item: Mapping[str, Any]) -> str:
    kinds = {"requirement_gap": "requirement gap"}
    if item.get("kind") == "check_failure":
        label = "pre-existing check failure" if item.get("check") else "new check failure"
    else:
        label = kinds.get(item.get("kind"), item.get("kind"))
    labels = [f"**{item['id']}**", label]
    if _impact(item):
        labels.append(f"impact {_impact(item)}")
    labels.append(f"route {item.get('decision_type') or item.get('route')}")
    parts = [" · ".join(labels), item.get("title") or ""]
    if _where(item):
        parts.append(_where(item))
    return "- " + " — ".join(parts) + _qc_recommendation(item)


def _known_line(item: Mapping[str, Any]) -> str:
    known = item.get("known") or {}
    return f"- known: {known.get('item')} ({known.get('state')}) — {item.get('title') or ''} — {known.get('why') or ''}"


def _render_qc(document: Mapping[str, Any]) -> str:
    qc = document.get("qc") or {}
    sweep = qc.get("sweep") or {}
    sweep_text = "ran" if sweep.get("ran") else (f"skipped — {sweep['reason']}" if sweep.get("reason") else "skipped")
    items = [item for item in document.get("items") or [] if item.get("stage") == "qc"]
    unchecked = sum(1 for item in items if is_unchecked_low(item))
    known_items = [item for item in items if is_known(item)]
    known_findings = sum(1 for item in known_items if item.get("kind") == "finding")
    if not unchecked and not known_findings:
        checked_text = "Every merged finding was checked by its own checker."
    elif known_findings and unchecked:
        checked_text = (
            f"Every merged finding was checked by its own checker except {known_findings} matched as known problems "
            f"and {unchecked} that every finder guessed low, listed as minor and unchecked."
        )
    elif known_findings:
        checked_text = (
            f"Every merged finding was checked by its own checker except {known_findings} matched as known problems."
        )
    else:
        checked_text = (
            f"Every merged finding was checked by its own checker except {unchecked} that every finder "
            "guessed low, listed as minor and unchecked."
        )
    if known_items:
        checked_text += f" Known problems matched: {len(known_items)}."
    out = [
        f"Finding wave: lenses A–D on the lens tier, {qc.get('lens_waves', 1)} set(s); sweep: {sweep_text}. "
        + checked_text,
        "",
        "### Agent tallies",
        "",
        "| Agent | Wave | Reported | Merged into | Real | Rejected |",
        "|---|---|---|---|---|---|",
    ]
    for agent in qc.get("agents") or []:
        found = [item for item in items if item.get("kind") == "finding" and agent.get("agent") in (item.get("found_by") or [])]
        real = sum(1 for item in found if (item.get("check") or {}).get("verdict") == "real")
        rejected = sum(1 for item in found if (item.get("check") or {}).get("verdict") == "rejected")
        out.append(f"| {agent.get('agent')} | {agent.get('wave')} | {agent.get('reported')} | {len(found)} | {real} | {rejected} |")
    listed = [item for item in items if item.get("kind") in ("finding", "scope") and not is_known(item)]
    for route, heading in QC_ROUTE_HEADINGS:
        on_route = sorted((item for item in listed if item.get("route") == route), key=_rank)
        out += ["", heading, "", *_lines_or_none([_qc_line(item) for item in on_route])]
    if known_items:
        out += ["", "### Known problems", "", *[_known_line(item) for item in known_items]]
    check_lines = [
        f"- `{check.get('check')}` — {check.get('status')} · base rerun {check.get('base_rerun')}"
        + (f" · command `{check['command']}`" if check.get("command") else "")
        for check in qc.get("checks") or []
    ]
    check_lines += [
        _check_item_line(item)
        for item in items
        if item.get("kind") in ("check_failure", "requirement_gap") and not is_known(item)
    ]
    out += ["", "### Configured checks and requirements", "", *_lines_or_none(check_lines)]
    return "\n".join(out)


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ") if text not in (None, "") else "—"


def _source(item: Mapping[str, Any]) -> str:
    stage = "QC" if item.get("stage") == "qc" else "Triage"
    if item.get("kind") == "finding":
        finders = ", ".join(item.get("found_by") or [])
        return f"{stage} ({finders})" if finders else stage
    if item.get("kind") == "requirement_gap":
        return f"{stage} traceability"
    return f"{stage} configured check"


def _render_disposition(document: Mapping[str, Any]) -> str:
    items = document.get("items") or []
    out = ["| ID | Source | Impact | Route | Outcome | Resolution Notes |", "|----|--------|--------|-------|---------|------------------|"]
    for item in items:
        if not is_triage_item(item):
            continue
        triage = item.get("triage") or {}
        commits = " ".join(sha[:7] for sha in triage.get("commits") or [])
        departure = f"Departs from the RD: {triage['rd_departure']}" if departs_from_rd(item) else ""
        notes = " ".join(part for part in (triage.get("note") or "", departure, f"({commits})" if commits else "") if part)
        out.append(
            f"| {item['id']} | {_cell(_source(item))} | {_cell(_impact(item))} | {_cell(item.get('decision_type') or item.get('route'))} "
            f"| {_cell(triage.get('status'))} | {_cell(notes)} |"
        )
    not_routed = sum(1 for item in items if item.get("stage") == "qc" and not is_triage_item(item))
    out += ["", f"{not_routed} QC items not routed to triage — see QC report §4"]
    return "\n".join(out)


def _self_check_markdown(self_check: Mapping[str, Any], items: list[Mapping[str, Any]],
                         confirmed: list[Mapping[str, Any]], outcome_field: str, *, agents: bool = False) -> str:
    refuted = [item for item in items if item.get("rule") == "R1"]
    others = [item for item in items if item not in confirmed and item not in refuted]
    if self_check.get("ran"):
        run_line = "- **Run:** yes"
    else:
        run_line = f"- **Run:** skipped ({self_check.get('reason') or 'no self-check findings were written'})"
    findings_count = sum(1 for item in items if item.get("kind") == "finding")

    def outcome(item: Mapping[str, Any]) -> str:
        record = item.get(outcome_field) or {}
        status = record.get("status") or "open"
        return f"{_qc_line(item)} — {status}" + (f": {record['note']}" if record.get("note") else "")

    out = [run_line]
    if agents:
        names = [agent.get("agent") for agent in self_check.get("agents") or [] if isinstance(agent, dict)]
        out.append(f"- **Agents:** {', '.join(str(name) for name in names) or '—'}")
    out += [
        f"- **Findings:** {findings_count} raised, {sum(1 for i in items if (i.get('check') or {}).get('verdict') == 'real')} "
        f"confirmed, {len(refuted)} refuted",
        "",
        "### Confirmed findings & resolution",
        "",
        *_lines_or_none([outcome(item) for item in confirmed]),
        "",
        "### Refuted (Verified False Positives)",
        "",
        *_lines_or_none([_qc_line(item) for item in refuted]),
        "",
        "### Not routed to triage",
        "",
        *_lines_or_none([_qc_line(item) for item in others]),
    ]
    return "\n".join(out)


def _render_self_check(document: Mapping[str, Any]) -> str:
    self_check = (document.get("triage") or {}).get("self_check") or {}
    items = [item for item in document.get("items") or [] if item.get("stage") == "triage"]
    return _self_check_markdown(self_check, items, [item for item in items if is_triage_item(item)], "triage")


def _render_round_self_check(document: Mapping[str, Any], round_number: int) -> str:
    self_checks = (document.get("testing") or {}).get("self_checks") or []
    self_check = next((entry for entry in self_checks if entry.get("round") == round_number), None) or {}
    items = [item for item in document.get("items") or []
             if item.get("stage") == "testing" and item.get("round") == round_number]
    confirmed = [item for item in items if is_testing_fix_item(item, round_number)]
    return _self_check_markdown(self_check, items, confirmed, "testing", agents=True)


def _render_testing_self_check(document: Mapping[str, Any], round_number: int | None = None) -> str:
    """One round's fix self-check, or every recorded round under its own heading."""
    if round_number is not None:
        return _render_round_self_check(document, round_number)
    rounds = sorted({entry.get("round") for entry in (document.get("testing") or {}).get("self_checks") or []
                     if _valid_round(entry.get("round"))})
    if not rounds:
        return "- No fix self-check was recorded"
    return "\n\n".join(f"#### Round {number}\n\n{_render_round_self_check(document, number)}" for number in rounds)


def _decision_line(item: Mapping[str, Any]) -> str:
    labels = [item.get("decision_type") or "", item["id"]]
    if _where(item):
        labels.append(_where(item))
    if _impact(item):
        labels.append(f"impact {_impact(item)}")
    rec = item.get("recommendation")
    if not isinstance(rec, dict):
        return f"- **{item.get('title')}** — {' · '.join(labels)} — No recommendation"
    priority = f" ({rec['priority']})" if rec.get("priority") else ""
    return (f"- **{item.get('title')}** — {' · '.join(labels)} — Recommendation: **{rec.get('action')}**{priority} "
            f"({rec.get('confidence')}): {rec.get('why')}")


def _decisions(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    items = document.get("items") or []
    return [item for decision_type in DECISION_ORDER for item in items if item.get("decision_type") == decision_type]


def _amendments(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Fixed items marked rd-amendment: R8 findings and fixes triage flagged as departing from the RD."""
    return [item for item in document.get("items") or [] if "rd-amendment" in (item.get("marks") or []) and (
        (item.get("triage") or {}).get("status") == "fixed" or (item.get("testing") or {}).get("status") == "fixed")]


def _amendment_line(item: Mapping[str, Any]) -> str:
    labels = ["rd-amendment", item["id"]]
    if _where(item):
        labels.append(_where(item))
    if _impact(item):
        labels.append(f"impact {_impact(item)}")
    advice = item.get("if_unfixed") or {}
    triage = item.get("triage") or {}
    commits = " ".join(sha[:7] for sha in triage.get("commits") or [])
    fixed = f"Triage fixed it ({commits})" if commits else "Triage fixed it"
    departure = f" Departs from: {triage['rd_departure']}" if triage.get("rd_departure") else ""
    note = f" Triage's note: {triage['note']}" if triage.get("note") else ""
    if item.get("rule") != "R8":
        # No checker advised this departure, so no recommendation is offered for it.
        return (f"- **{item.get('title')}** — {' · '.join(labels)} — {fixed}, departing from the RD's text. "
                f"No recommendation: approving amends the RD, reverting undoes the fix.{departure}{note}")
    return (f"- **{item.get('title')}** — {' · '.join(labels)} — {fixed} against the RD's text. Recommendation: "
            f"**accept** the fix and amend the RD ({advice.get('confidence')}): {advice.get('why')}{departure}{note}")


def _unresolved(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [item for item in document.get("items") or [] if item.get("decision_type") == "unresolved"]


RENDERERS = {
    "qc": _render_qc,
    "triage-disposition": _render_disposition,
    "triage-self-check": _render_self_check,
    "triage-decisions": lambda document: "\n".join(_lines_or_none(
        [_amendment_line(i) for i in _amendments(document)] + [_decision_line(i) for i in _decisions(document)]
    )),
    "triage-unresolved": lambda document: "\n".join(_lines_or_none([_decision_line(i) for i in _unresolved(document)])),
    "testing-self-check": _render_testing_self_check,
    "triage-actions": lambda document: "\n".join(
        [f"- [ ] Approve the RD amendment for {item['id']}: {item.get('title')}" for item in _amendments(document)]
        + [f"- [ ] Decide {item['id']}: {item.get('title')}" for item in _decisions(document) + _unresolved(document)]
        or ["- [ ] None"]
    ),
}


def render(document: Mapping[str, Any], section: str, round_number: int | None = None) -> str:
    """The markdown for one report section, from a findings document; ``round_number`` picks a fix round."""
    if section == "testing-self-check":
        return _render_testing_self_check(document, round_number)
    return RENDERERS[section](document)
