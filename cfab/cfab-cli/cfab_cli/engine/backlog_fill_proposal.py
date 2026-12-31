"""A first fill that waits: the gathered problems of past runs, a bot's verdict for each group, the user's choices."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import backlog_proposal as bp
from . import problem_filing as pf
from .backlog_verdicts import evidence_faults, place_faults
from .hooks import now_utc
from .transaction import Transaction

DECISIONS = ("open", "fixed", "dismissed", "leave_out")
LABELS = {
    "waiting": "Not looked at yet", "open": "Still there", "unsure": "Not sure", "fixed": "Already fixed",
    "dismissed": "Not a problem", "leave_out": "Left out",
}
_VERDICT_KEYS = ("decision", "check", "type", "same_as", "reason", "title", "impact", "description", "consequence", "place")
_TEXT_KEYS = tuple(key for key in _VERDICT_KEYS if key not in ("check", "place"))
_CHECK_TEXTS = ("commit", "fixed_in", "note")
# What a fill takes for granted when a check does not say its result.
_USUAL_RESULT = {"open": "still_there", "fixed": "gone"}


def _groups(proposal: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(group["group"]): group for group in proposal["gathered"].get("groups") or []}


def count_past_runs(
    cfab_dir: Path, project_id: str, *, also: list[str] | None = None, renames: list[tuple[str, str]] | None = None
) -> dict[str, int]:
    """How much past runs left behind, without a lock and without a trace."""
    groups = pf.gather_project_runs(cfab_dir, project_id, also=also, renames=renames, unlocked=True)["groups"]
    members = [member for group in groups for member in group["members"]]
    return {"runs": len({member["run_id"] for member in members}), "problems": len(members), "groups": len(groups)}


def store_fill(cfab_dir: Path, project_id: str, gathered: dict[str, Any], *, replace: bool, by: str) -> dict[str, Any]:
    """Keep what was gathered as a proposal; one waits at a time."""
    if not gathered["groups"]:
        raise PreconditionError(
            f"The past runs of '{project_id}' left no problem that is not in the backlog",
            details={"reason": "no_entries", "project_id": project_id},
        )
    return bp.store_new(cfab_dir, project_id, {"kind": bp.FILL, "gathered": gathered}, by=by, session=None, replace=replace)


def _kind_of(verdict: dict[str, Any]) -> str:
    if verdict.get("decision") == "open" and (verdict.get("check") or {}).get("result") == "unclear":
        return "unsure"
    return str(verdict.get("decision") or "waiting")


def _chosen(proposal: dict[str, Any], key: str) -> str | None:
    """The user's choice for a group, or the bot's word; what nobody is sure of is left out."""
    verdict = proposal["verdicts"].get(key)
    if verdict is None:
        return None
    default = "leave_out" if _kind_of(verdict) == "unsure" else verdict["decision"]
    return (proposal["decisions"].get(key) or {}).get("do") or default


def _choices(proposal: dict[str, Any]) -> tuple[dict[str, str | None], set[str]]:
    """The choice for each group, and the groups whose same_as leads to one that is left out: they go with it, unless the user chose for them."""
    groups = _groups(proposal)
    same_as = {key: (proposal["verdicts"].get(key) or {}).get("same_as") for key in groups}
    chosen = {key: _chosen(proposal, key) for key in groups}
    alone = set()
    for key in groups:
        root, seen = same_as[key], {key}
        while root in groups and root not in seen and chosen[root] != "leave_out" and same_as[root] in groups:
            seen.add(root)
            root = same_as[root]
        if root in groups and chosen[root] == "leave_out":
            alone.add(key)
            if key not in proposal["decisions"] and chosen[key] is not None:
                chosen[key] = "leave_out"
    return chosen, alone


def _final_decisions(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """One decision for each group, as the first fill takes it."""
    chosen, alone = _choices(proposal)
    return [
        {**{k: v for k, v in proposal["verdicts"][key].items() if k in _VERDICT_KEYS and not (k == "same_as" and key in alone)},
         "group": key, "decision": choice}
        for key, choice in chosen.items()
    ]


def _row_kind(proposal: dict[str, Any], key: str) -> str:
    return _kind_of(proposal["verdicts"].get(key) or {})


def fill_rows(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """Each group with what was found out and what is offered; the first offer is the default, unless the group goes with one that is left out."""
    rows = []
    chosen, alone = _choices(proposal)
    for key, group in _groups(proposal).items():
        verdict, done = proposal["verdicts"].get(key) or {}, proposal["done"].get(key)
        kind, proposed = _row_kind(proposal, key), group.get("proposed") or {}
        offers = {"waiting": [], "unsure": ["leave_out", "open"], "leave_out": ["leave_out"]}.get(kind, [kind, "leave_out"])
        members = group.get("members") or []
        rows.append({
            "group": key, "row": kind, "label": LABELS[kind],
            "title": verdict.get("title") or proposed.get("title"), "type": verdict.get("type") or proposed.get("type"),
            "impact": verdict.get("impact") or proposed.get("impact"), "place": verdict.get("place") or proposed.get("place"),
            "description": verdict.get("description") or proposed.get("description"),
            "consequence": verdict.get("consequence") or proposed.get("consequence"),
            "runs": len({member.get("run_id") for member in members}), "problems": len(members),
            "check": verdict.get("check"), "reason": verdict.get("reason"), "same_as": verdict.get("same_as"),
            "needs": [] if verdict or done else ["verdict"], "offers": [] if done else [{"do": do} for do in offers],
            "default": {"do": "leave_out" if key in alone and chosen[key] == "leave_out" else offers[0]} if offers and not done else None,
            "decision": None if done else proposal["decisions"].get(key), "done": done,
        })
    return rows


def runs_of(proposal: dict[str, Any]) -> int:
    """How many past runs the groups come from; a run can stand in several of them."""
    return len({member.get("run_id") for group in _groups(proposal).values() for member in group.get("members") or []})


def fill_for_bot(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """The gathered groups that have no verdict yet, as a gathered file holds them."""
    return [group for key, group in _groups(proposal).items() if key not in proposal["verdicts"] and key not in proposal["done"]]


def _form_faults(raw: dict[str, Any]) -> list[tuple[str, str]]:
    """What the test of a fill lets pass, but no reader of the proposal could use."""
    faults = [(key, f"{key} must be a text") for key in _TEXT_KEYS if raw.get(key) is not None and not isinstance(raw[key], str)]
    faults += place_faults(raw.get("place"))
    check = raw.get("check")
    if check is None:
        return faults
    if not isinstance(check, dict):
        return [*faults, ("check", "check must be a JSON object")]
    texts = [key for key in ("result", *_CHECK_TEXTS) if check.get(key) is not None and not isinstance(check[key], str)]
    faults += [(f"check.{key}", f"{key} must be a text") for key in texts]
    if not check.get("result") and str(raw.get("decision")) not in _USUAL_RESULT:
        faults.append(("check.result", "a check needs a result"))
    return faults + [(f"check.{field}", message) for field, message in [*place_faults(check.get("place")), *evidence_faults(check.get("evidence"))]]


def _stored(raw: dict[str, Any]) -> dict[str, Any]:
    """The verdict with every part that a reader expects of a place and a check."""
    verdict = {key: copy.deepcopy(raw[key]) for key in _VERDICT_KEYS if raw.get(key) is not None}
    if place := verdict.get("place"):
        verdict["place"] = {**dict.fromkeys(("path", "line", "symbol", "commit")), **place}
    if check := verdict.get("check"):
        result = check.get("result") or _USUAL_RESULT.get(verdict["decision"])
        verdict["check"] = {**dict.fromkeys(_CHECK_TEXTS), **check, "result": result, "evidence": check.get("evidence") or []}
    return verdict


def _faults(cfab_dir: Path, project_id: str, proposal: dict[str, Any], given: list[Any]) -> list[dict[str, Any]]:
    """Test each verdict as fill does, alone first, so that all faults come back together."""
    groups, faults = _groups(proposal), []
    repo = bp.head_facts(cfab_dir, project_id)
    # A stand-in for the groups that this test is not about.
    others = {key: {"group": key, "decision": "dismissed", "reason": "-"} for key in groups}

    def test(decisions: dict[str, dict[str, Any]], key: str) -> None:
        try:
            pf.execute_fill(cfab_dir, project_id, gathered=proposal["gathered"], raw_decisions=list(decisions.values()), preview=True)
        except ValidationError as exc:
            details = exc.details or {}
            faults.append({"entry": details.get("group") or key, "field": details.get("reason") or "", "message": str(exc)})

    fresh = {}
    for raw in given:
        key = raw.get("group") if isinstance(raw, dict) else None
        if not isinstance(key, str) or key not in groups:
            faults.append({"entry": key, "field": "group", "message": f"there is no group {key!r}"})
            continue
        fresh[key] = raw
        before = len(faults)
        faults += [{"entry": key, "field": field, "message": message} for field, message in _form_faults(raw)]
        if len(faults) > before:
            continue
        test({**others, key: raw}, key)
        check = raw.get("check") if isinstance(raw.get("check"), dict) else {}
        for name in ("commit", "fixed_in"):
            if len(faults) == before and check.get(name) and not repo.contains(check[name]):
                faults.append({"entry": key, "field": f"check.{name}", "message": f"{name} {check[name]!r} is not contained in HEAD"})
    if not faults and fresh:
        test({**others, **{key: {**verdict, "group": key} for key, verdict in proposal["verdicts"].items()}, **fresh}, next(iter(fresh)))
    return faults


def propose_fill(
    cfab_dir: Path, project_id: str, proposal: dict[str, Any], given: list[Any], *, by: str, session: str | None
) -> tuple[dict[str, Any], dict[int, dict[str, Any]], list[Any]]:
    """Store a verdict for each named group; one fault and none is stored."""
    if faults := _faults(cfab_dir, project_id, proposal, given):
        named = ", ".join(dict.fromkeys(str(fault["entry"]) for fault in faults))
        raise ValidationError(
            f"{len(faults)} fault(s) in the verdicts, for {named}. Nothing was stored",
            details={"reason": "invalid_verdicts", "faults": faults},
        )
    with bp.changing(cfab_dir, project_id, proposal["id"], session=session, decides=False) as change:
        fresh = {raw["group"]: raw for raw in given if raw["group"] not in change.proposal["done"]}
        stamp = now_utc()
        for key, raw in fresh.items():
            change.proposal["verdicts"][key] = {**_stored(raw), "by": by, "at": stamp}
        if fresh:
            change.store()
    return change.proposal, change.items, [raw["group"] for raw in given if raw["group"] not in fresh]


def decide_group(proposal: dict[str, Any], raw: Any, *, by: str) -> None:
    """Take a choice for one group when its row offers it; a null takes a choice back."""
    rows = {row["group"]: row for row in fill_rows(proposal)}
    key = raw.get("group") if isinstance(raw, dict) else None
    if key not in rows:
        raise ValidationError(f"There is no group {key!r}", details={"reason": "unknown_entry", "group": key})
    if raw.get("do") is None:
        proposal["decisions"].pop(key, None)
    elif {"do": raw["do"]} not in rows[key]["offers"]:
        raise ValidationError(f"{key} does not offer '{raw['do']}'", details={"reason": "not_offered", "group": key, "do": raw["do"]})
    else:
        proposal["decisions"][key] = {"do": raw["do"], "by": by, "at": now_utc()}


def _done_rows(proposal: dict[str, Any], decisions: list[dict[str, Any]], items: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """What became of each group, with the item that now has its problems."""
    holder = {
        (s["source"].get("run_id"), s["source"].get("finding")): number
        for number, item in items.items() for s in item.get("sightings") or [] if isinstance(s, dict) and isinstance(s.get("source"), dict)
    }
    groups, stamp, done = _groups(proposal), now_utc(), {}
    for decision in decisions:
        members = groups[decision["group"]].get("members") or []
        numbers = [holder[pair] for m in members if (pair := (m.get("run_id"), m.get("finding"))) in holder]
        kept = numbers and decision["decision"] != "leave_out"
        item = bl.item_name(proposal["project_id"], bl.standing_number(items, numbers[0])) if kept else None
        done[decision["group"]] = {"at": stamp, "did": decision["decision"], "item": item, "commit": None}
    return done


def accept_fill(
    cfab_dir: Path, project_id: str, proposal: dict[str, Any], *, revision: int | None, preview: bool, by: str, session: str | None
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], dict[str, Any]]:
    """Give the decisions to the first fill, which writes the items and this proposal in one transaction."""
    bp.require_no_open_list(cfab_dir, session, (project_id, proposal["id"]))
    bp.require_own_decision(proposal, session)
    bp.require_revision(proposal, revision)
    if bp.is_settled(proposal):
        return proposal, [], [], {}
    if missing := [key for key in _groups(proposal) if key not in proposal["verdicts"]]:
        raise PreconditionError(
            f"No bot has looked at {', '.join(missing)} yet", details={"reason": "not_ready", "groups": missing}
        )
    decisions = _final_decisions(proposal)
    written: dict[str, Any] = {}

    def stage(txn: Transaction, items: dict[int, dict[str, Any]]) -> list[str]:
        now = bp.read_proposal(cfab_dir, project_id, proposal["id"])
        # The decisions were worked out from this revision; another one is another set of choices.
        bp.require_revision(now, proposal["revision"])
        now["done"] = _done_rows(now, decisions, items)
        written.update(now)
        return [bp.stage_proposal(txn, cfab_dir, written)]

    result, touched = pf.execute_fill(
        cfab_dir, project_id, gathered=proposal["gathered"], raw_decisions=decisions, preview=preview, by=by, stage=stage
    )
    if preview:
        done = [{"group": d["group"], "did": d["decision"], "item": None, "commit": None} for d in decisions]
        return proposal, done, [], result
    return written, [{"group": key, **{k: v for k, v in row.items() if k != "at"}} for key, row in written["done"].items()], touched, result
