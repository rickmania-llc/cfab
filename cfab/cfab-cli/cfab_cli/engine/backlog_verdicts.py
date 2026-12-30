"""What a bot found out about the entries of a list: tested against the repository, then stored."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from ..validation.errors import ValidationError
from . import backlog as bl
from . import backlog_list_reader as reader
from . import backlog_proposal as bp
from .backlog_repo import RepoFacts
from .backlog_rows import standing, words_of
from .hooks import now_utc

MATCHES = ("same", "maybe", "none")
# A claim that is not confirmed is tested like an unclear check, so that it says why.
FIX_RESULTS = {"there": "gone", "not_found": "unclear", "unclear": "unclear"}
CHECK_RESULTS = {"still_there": "still_there", "gone": "gone", "unclear": "unclear"}


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_text_or_none(value: Any) -> bool:
    return value is None or isinstance(value, str)


def place_faults(place: Any) -> list[tuple[str, str]]:
    """What is wrong with a place, whatever the result says: a bad one would be filed and spoil the whole list."""
    if place is None:
        return []
    if not isinstance(place, dict):
        return [("place", "place must be a JSON object or null")]
    faults = []
    try:
        bl.validate_place_path(place.get("path"))
    except ValidationError as exc:
        faults.append(("place.path", str(exc)))
    line = place.get("line")
    if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
        faults.append(("place.line", f"line {line!r} is no positive number"))
    faults += [(f"place.{key}", f"{key} must be a text or null") for key in ("symbol", "commit") if not _is_text_or_none(place.get(key))]
    return faults


def evidence_faults(evidence: Any) -> list[tuple[str, str]]:
    """What is wrong with the form of the evidence; whether it proves something is tested elsewhere."""
    if evidence is None:
        return []
    if not isinstance(evidence, list) or not all(isinstance(e, dict) for e in evidence):
        return [("evidence", "evidence must be a list of JSON objects")]
    if not all(_is_text_or_none(e.get(key)) for e in evidence for key in ("ref", "note")):
        return [("evidence", "ref and note of an evidence entry must be texts")]
    return []


class _Tester:
    """Tests the verdicts of one call and collects every fault."""

    def __init__(self, proposal: dict[str, Any], items: dict[int, dict[str, Any]], repo: RepoFacts) -> None:
        self.proposal, self.items, self.repo = proposal, items, repo
        self.entries = {entry["n"]: entry for entry in proposal["entries"]}
        self.faults: list[dict[str, Any]] = []

    def fault(self, entry: Any, field: str, message: str) -> None:
        self.faults.append({"entry": entry, "field": field, "message": message})

    def _match(self, n: int, raw: Any) -> dict[str, Any] | None:
        if not isinstance(raw, dict) or raw.get("is") not in MATCHES:
            self.fault(n, "match", f"match.is must be one of {', '.join(MATCHES)}")
            return None
        if raw["is"] == "none":
            return {"is": "none"}
        if standing(self.proposal["project_id"], self.items, raw.get("item")) is None:
            self.fault(n, "match.item", f"{raw.get('item')!r} is no item of {self.proposal['project_id']}")
        if not _is_text(raw.get("why")):
            self.fault(n, "match.why", f"'{raw['is']}' needs a reason in why")
        return {"is": raw["is"], "item": raw.get("item"), "why": str(raw.get("why") or "").strip()}

    def _record(self, n: int, name: str, raw: Any, results: dict[str, str]) -> dict[str, Any] | None:
        """Test a fix or a check as record-check does, with the commit in HEAD."""
        if not isinstance(raw, dict) or not isinstance(raw.get("result"), str) or raw["result"] not in results:
            self.fault(n, name, f"{name}.result must be one of {', '.join(results)}")
            return None
        entry = self.entries[n]
        number = standing(self.proposal["project_id"], self.items, (entry.get("here") or {}).get("item"))
        found = self.repo.check_faults({**raw, "result": results[raw["result"]]}, str(n), self.items.get(number))
        for each in found:
            self.fault(n, f"{name}.{each['field']}".rstrip("."), each["message"])
        fields = {each["field"] for each in found}
        commit, fixed_in = raw.get("commit"), raw.get("fixed_in")
        if "commit" not in fields and not self.repo.contains(commit):
            self.fault(n, f"{name}.commit", f"commit {commit!r} is not contained in HEAD")
        elif fixed_in is not None and not fields & {"commit", "fixed_in"} and not self.repo.contains(fixed_in, commit):
            self.fault(n, f"{name}.fixed_in", f"fixed_in {fixed_in!r} is not contained in {commit!r}")
        if not _is_text_or_none(raw.get("note")):
            self.fault(n, f"{name}.note", "note must be a text")
        for field, message in [*(place_faults(raw.get("place")) if name == "check" else []), *evidence_faults(raw.get("evidence"))]:
            if field not in fields:
                self.fault(n, f"{name}.{field}", message)
        if self.faults:
            return None
        place = raw.get("place") if name == "check" else None
        return {
            "result": raw["result"], "commit": self.repo.full_sha(commit),
            **({"fixed_in": self.repo.full_sha(fixed_in)} if fixed_in else {}),
            **({"place": {"path": bl.validate_place_path(place.get("path")), "line": place.get("line"), "symbol": place.get("symbol")}} if place else {}),
            "evidence": copy.deepcopy(raw.get("evidence") or []),
            "note": (raw.get("note") or "").strip() or None,
        }

    def _draft(self, n: int, raw: Any) -> dict[str, Any] | None:
        """Take the four fields of a draft; any other key of it is left behind."""
        if not isinstance(raw, dict):
            self.fault(n, "draft", "draft must be a JSON object")
            return None
        words = words_of(self.proposal, self.entries[n])[1]
        for field, allowed in (("type", bl.TYPES), ("impact", bl.IMPACTS)):
            theirs = getattr(words, field) if words.escaped else None
            if raw.get(field) not in allowed and (raw.get(field) is not None or not theirs):
                self.fault(n, f"draft.{field}", f"{field} {raw.get(field)!r} is not one of {', '.join(allowed)}")
        for field in ("title", "consequence"):
            value, theirs = raw.get(field), words.escaped and getattr(words, field)
            if not isinstance(value, str) and (value is not None or not theirs) or field == "title" and not theirs and not _is_text(value):
                self.fault(n, f"draft.{field}", f"{field} must be a text")
        if self.faults:
            return None
        return {
            "title": reader.flat(raw.get("title")), "type": raw.get("type"), "impact": raw.get("impact"),
            "consequence": (raw.get("consequence") or "").strip(),
        }

    def take(self, raw: Any) -> tuple[str, dict[str, Any]] | None:
        """Test one verdict and give what is stored of it."""
        n = raw.get("entry") if isinstance(raw, dict) else None
        if isinstance(n, bool) or not isinstance(n, int) or n not in self.entries:
            self.fault(n, "entry", f"there is no entry {n!r}")
            return None
        if raw.get("no_entry"):
            return str(n), {"no_entry": True}
        if "part_of" in raw:
            other = raw["part_of"]
            if isinstance(other, bool) or not isinstance(other, int) or other not in self.entries or other >= n:
                self.fault(n, "part_of", f"entry {n} can only be a part of an earlier entry, not of {other!r}")
            return str(n), {"part_of": other}
        testers = {
            "match": lambda value: self._match(n, value),
            "fix": lambda value: self._record(n, "fix", value, FIX_RESULTS),
            "check": lambda value: self._record(n, "check", value, CHECK_RESULTS),
            "draft": lambda value: self._draft(n, value),
        }
        given = {key: raw[key] for key in testers if raw.get(key) is not None}
        if not given:
            self.fault(n, "", "a verdict needs match, fix, check, draft, no_entry or part_of")
        return str(n), {key: testers[key](value) for key, value in given.items()}


def _together(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Keep what an earlier call found out, since a bot may answer one need after the other; another match makes it void."""
    if {"no_entry", "part_of"} & (old.keys() | new.keys()):
        return new
    before, now = old.get("match"), new.get("match")
    if before and now and (before["is"], before.get("item")) != (now["is"], now.get("item")):
        return new
    return {**old, **new}


def list_of(raw: Any, key: str) -> list[Any]:
    """The list below *key* of an input file."""
    if not isinstance(raw, dict) or not isinstance(raw.get(key), list):
        raise ValidationError(f"The input must be a JSON object with a list '{key}'", details={"reason": "bad_input"})
    return raw[key]


def propose(
    cfab_dir: Path, project_id: str, proposal_id: str, raw: Any, *, by: str, session: str | None = None
) -> tuple[dict[str, Any], dict[int, dict[str, Any]], list[int]]:
    """Store the verdicts of a bot; one fault and none is stored. Rows that are done keep theirs."""
    from .backlog_fill_proposal import propose_fill

    verdicts = list_of(raw, "verdicts")
    bp.require_project(cfab_dir, project_id)
    before = bp.read_proposal(cfab_dir, project_id, proposal_id)
    if before["kind"] == bp.FILL:
        bp.require_no_open_list(cfab_dir, session, (project_id, proposal_id))
        return propose_fill(cfab_dir, project_id, before, verdicts, by=by, session=session)
    repo = bp.head_facts(cfab_dir, project_id)
    with bp.changing(cfab_dir, project_id, proposal_id, session=session, decides=False) as change:
        proposal, items = change.proposal, change.items
        tester = _Tester(proposal, items, repo)
        taken = [found for each in verdicts if (found := tester.take(each)) is not None]
        if tester.faults:
            named = ", ".join(dict.fromkeys(str(fault["entry"]) for fault in tester.faults))
            raise ValidationError(
                f"{len(tester.faults)} fault(s) in the verdicts, for entry {named}. Nothing was stored",
                details={"reason": "invalid_verdicts", "faults": tester.faults},
            )
        fresh = [(key, verdict) for key, verdict in taken if key not in proposal["done"]]
        stamp = now_utc()
        for key, verdict in fresh:
            proposal["verdicts"][key] = {**_together(proposal["verdicts"].get(key) or {}, verdict), "by": by, "at": stamp}
            proposal.setdefault("skipped", {}).pop(key, None)
        if fresh:
            change.store()
    return proposal, items, sorted({int(key) for key, _verdict in taken if key in proposal["done"]})
