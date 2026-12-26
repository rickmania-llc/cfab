"""Well-formed findings.json documents and records for the findings tests."""

from __future__ import annotations

import copy

AT = "2026-10-19T09:00:00+00:00"
ACTION_SETS = {
    "rd-conflict": ("fix", "accept", "defer"),
    "unresolved": ("fix", "accept", "defer"),
    "contract": ("fix", "accept", "defer"),
    "scope": ("keep", "remove"),
    "backlog": ("file", "dismiss"),
}


def rec(decision_type: str, action: str, by_role: str, *, by: str = "checker M-1", confidence: str = "high",
        priority: str | None = None) -> dict:
    record = {
        "action": action,
        "confidence": confidence,
        "why": "The change breaks the documented import limit.",
        "alternatives": [
            {"action": other, "means": f"choose {other}"} for other in ACTION_SETS[decision_type] if other != action
        ],
        "would_change": "A product decision that lifts the limit.",
        "evidence": [{"ref": "src/import.py:42", "note": "limit enforced here"}],
        "by": by,
        "by_role": by_role,
        "source": "factory",
    }
    if priority is not None:
        record = {"action": action, "priority": priority, **{k: v for k, v in record.items() if k != "action"}}
    return record


def check(verdict: str = "real", origin: str = "new", impact: str = "high", checker: str = "checker M-1") -> dict:
    return {
        "verdict": verdict, "origin": origin, "impact": impact, "confidence": "high",
        "evidence": [{"ref": "src/import.py:42", "note": "reproduced"}, {"probe": "python probe.py", "output": "boom"}],
        "checker": checker,
    }


def item(item_id: str, key: str, *, kind: str = "finding", stage: str = "qc", chk: dict | None = None,
         rule: str, route: str, decision_type: str | None = None, marks=(), routed_from: str | None = None,
         recommendation: dict | None = None, if_unfixed: dict | None = None, triage: dict | None = None,
         title: str | None = None, path: str | None = "src/import.py", line: int | None = 42,
         found_by=("lens-A",), extra: dict | None = None) -> dict:
    record = {
        "id": item_id,
        "key": key,
        "stage": stage,
        "kind": kind,
        "title": title or f"Finding {key}",
        "location": {"path": path, "line": line, "end_line": line},
        "description": f"Description of {key}.",
        "found_by": list(found_by) if kind == "finding" else [],
        "lens_impact_guess": "high" if kind == "finding" else None,
        "check": chk,
        "rule": rule,
        "route": route,
        "decision_type": decision_type,
        "routed_from": routed_from,
        "marks": list(marks),
    }
    record.update(extra or {})
    record.update({"recommendation": recommendation, "if_unfixed": if_unfixed, "triage": triage, "outcome": None})
    return record


def triage_state(status: str) -> dict:
    return {"status": status, "commits": ["abc1234"] if status == "fixed" else [], "note": "tried"}


def well_formed() -> dict:
    """One item per route and per decision type."""
    items = [
        item("F-1", "M-1", chk=check("real", "new", "high"), rule="R2", route="triage",
             if_unfixed=rec("unresolved", "fix", "checker"), triage=triage_state("fixed")),
        item("F-2", "M-2", chk=check("real", "new", "low", "checker M-2"), rule="R3", route="minor"),
        item("B-1", "M-3", chk=check("real", "pre-existing", "high", "checker M-3"), rule="R4", route="backlog",
             decision_type="backlog", recommendation=rec("backlog", "file", "checker", by="checker M-3", priority="P2")),
        item("F-3", "M-4", chk=check("real", "rd-required", "high", "checker M-4"), rule="R6", route="decision",
             decision_type="rd-conflict", recommendation=rec("rd-conflict", "defer", "checker", by="checker M-4")),
        item("F-4", "S-1", kind="scope", rule="scope-contested", route="decision", decision_type="scope",
             recommendation=rec("scope", "remove", "scope-checker", by="scope checker S-1"),
             extra={"qc_advice": "remove", "touched_by": []}),
        item("F-5", "C-1", kind="contract", stage="contract", rule="contract", route="decision",
             decision_type="contract", title="Dispute on R2-T3",
             recommendation=rec("contract", "accept", "contract-checker", by="contract checker C-1"),
             extra={"contract_ref": {"type": "dispute", "stub_id": "R2-T3"}}),
        item("F-6", "M-5", chk=check("real", "new", "medium", "checker M-5"), rule="R2", route="decision",
             decision_type="unresolved", routed_from="triage",
             recommendation=rec("unresolved", "defer", "checker", by="checker M-5"),
             if_unfixed=rec("unresolved", "defer", "checker", by="checker M-5"),
             triage=triage_state("attempted_unsuccessful")),
        item("F-7", "K-1", kind="check_failure", rule="check-new", route="decision", decision_type="unresolved",
             routed_from="triage", title="unit_tests: tests/test_import.py::test_limit",
             recommendation=rec("unresolved", "fix", "unresolved-checker", by="unresolved checker F-7"),
             triage=triage_state("needs_decision"), line=None),
        item("F-8", "M-6", chk=check("rejected", "new", "critical", "checker M-6"), rule="R1", route="audit"),
    ]
    return {
        "schema_version": 1,
        "run_id": "run-0001",
        "written_at": AT,
        "stages": {"qc": AT, "contract": AT, "triage": AT},
        "qc": {
            "qc_status": "blockers",
            "lens_waves": 1,
            "sweep": {"ran": False, "reason": "no cross_check model configured"},
            "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 6, "merged": 5, "real": 4, "rejected": 1}],
            "checks": [{"check": "unit_tests", "status": "fail", "command": "pytest", "new_failures": [
                "tests/test_import.py::test_limit"], "pre_existing_failures": [], "base_rerun": "differs"}],
            "traceability": [{"requirement": "1", "status": "met", "evidence": "src/import.py:42"}],
        },
        "triage": {"triage_status": "partial", "self_check": {"ran": True, "reason": None, "agents": []}},
        "items": items,
    }


def find(document: dict, item_id: str) -> dict:
    return next(entry for entry in document["items"] if entry["id"] == item_id)


def copy_of(document: dict) -> dict:
    return copy.deepcopy(document)


def checker_record(key: str, verdict: str, origin: str, impact: str, *, recommendation: dict | None = None,
                   if_unfixed: dict | None = None) -> dict:
    return {
        "key": key, "verdict": verdict, "origin": origin, "impact": impact, "confidence": "high",
        "evidence": [{"ref": "src/import.py:42", "note": "read"}],
        "recommendation": recommendation, "if_unfixed": if_unfixed,
    }


def merged(key: str, verdict: str, origin: str, impact: str, *, found_by=("lens-A",), path: str = "src/import.py",
           line: int = 42, recommendation: dict | None = None, if_unfixed: dict | None = None) -> dict:
    """A merged finding whose checker record carries what its route needs unless overridden."""
    record = checker_record(key, verdict, origin, impact, recommendation=recommendation, if_unfixed=if_unfixed)
    return {
        "key": key, "title": f"Finding {key}", "location": {"path": path, "line": line, "end_line": line},
        "description": f"Description of {key}.", "found_by": list(found_by), "lens_impact_guess": impact,
        "check": record,
    }


def needs(verdict: str, origin: str, impact: str, key: str) -> dict:
    """The recommendation fields a checker writes for this verdict, origin and impact."""
    by = f"checker {key}"
    if verdict != "real":
        return {}
    if origin == "new" and impact != "low":
        return {"if_unfixed": rec("unresolved", "fix", "checker", by=by)}
    if origin == "pre-existing" and impact in ("critical", "high"):
        return {"recommendation": rec("backlog", "file", "checker", by=by, priority="P2")}
    if origin == "rd-required" and impact != "low":
        return {"recommendation": rec("rd-conflict", "accept", "checker", by=by)}
    return {}


def good_merged(key: str, verdict: str, origin: str, impact: str, **kwargs) -> dict:
    return merged(key, verdict, origin, impact, **needs(verdict, origin, impact, key), **kwargs)


def qc_input(*, merged_items=(), scope=(), checks=(), traceability=None, agents=None, lens_waves: int = 1) -> dict:
    return {
        "lens_waves": lens_waves,
        "sweep": {"ran": False, "reason": "no cross_check model configured"},
        "agents": agents if agents is not None else [
            {"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 3},
        ],
        "merged": list(merged_items),
        "scope": list(scope),
        "checks": list(checks) or [
            {"check": "lint", "status": "pass", "command": "ruff check", "new_failures": [], "base_rerun": "not_needed",
             "pre_existing": []},
        ],
        "traceability": traceability if traceability is not None else [
            {"requirement": "1", "status": "met", "evidence": "src/import.py:42"},
        ],
    }


def r10_t1_input() -> dict:
    return qc_input(merged_items=[
        good_merged("M-1", "real", "new", "high"),
        good_merged("M-2", "real", "pre-existing", "high"),
        good_merged("M-3", "rejected", "new", "medium"),
    ])
