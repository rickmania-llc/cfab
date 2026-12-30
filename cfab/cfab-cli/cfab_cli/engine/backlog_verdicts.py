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
        if not isinstance(raw, dict) or raw.get("result") not in results:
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
        if raw.get("note") is not None and not isinstance(raw["note"], str):
            self.fault(n, f"{name}.note", "note must be a text")
        if self.faults:
            return None
        place = raw.get("place") if name == "check" and isinstance(raw.get("place"), dict) else None
        return {
            "result": raw["result"], "commit": self.repo.full_sha(commit),
            **({"fixed_in": self.repo.full_sha(fixed_in)} if fixed_in else {}),
            **({"place": {key: place.get(key) for key in ("path", "line", "symbol")}} if place else {}),
            "evidence": [copy.deepcopy(e) for e in raw.get("evidence") or [] if isinstance(e, dict)],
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
            needed = field == "title" and not words.escaped
            if (raw.get(field) is not None or needed) and not isinstance(raw.get(field), str) or needed and not _is_text(raw.get(field)):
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
        fresh = {key: verdict for key, verdict in taken if key not in proposal["done"]}
        stamp = now_utc()
        for key, verdict in fresh.items():
            proposal["verdicts"][key] = {**verdict, "by": by, "at": stamp}
            proposal.setdefault("skipped", {}).pop(key, None)
        if fresh:
            change.store()
    return proposal, items, sorted(int(key) for key, _verdict in taken if key not in fresh)
