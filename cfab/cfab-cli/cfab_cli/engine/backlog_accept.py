"""Settling a comparison: the user's decisions, and what an accept writes into the backlog."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import backlog_list_reader as reader
from . import backlog_proposal as bp
from . import likeness as lk
from .backlog_fill_proposal import accept_fill, decide_group
from .backlog_rows import LIVE, Row, choice_of, row_of, standing
from .backlog_verdicts import list_of
from .hooks import now_utc

DOS = ("file", "same_as", "close", "note", "dismiss", "leave_out", "nothing")


def _check_decision(project_id: str, raw: dict[str, Any], row: Row, items: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Take a choice only when its row offers it."""
    n, do = row.entry["n"], raw["do"]
    if not row.offers_it(do):
        raise ValidationError(
            f"Entry {n} does not offer '{do}', only {', '.join(dict.fromkeys(o['do'] for o in row.offers))}",
            details={"reason": "not_offered", "entry": n, "do": do},
        )
    if do == "file" and raw.get("impact") is not None:
        if raw["impact"] not in bl.IMPACTS:
            raise ValidationError(f"Entry {n}: invalid impact {raw['impact']!r}", details={"reason": "bad_impact", "entry": n})
        return {"do": do, "impact": raw["impact"]}
    if do == "same_as":
        if standing(project_id, items, raw.get("item")) is None:
            raise PreconditionError(
                f"Entry {n}: {raw.get('item')!r} is no item of {project_id}", details={"reason": "unknown_item", "entry": n}
            )
        return {"do": do, "item": raw["item"]}
    if do == "dismiss":
        if not isinstance(raw.get("reason"), str) or not raw["reason"].strip():
            raise ValidationError(f"Entry {n}: a dismissal needs a reason", details={"reason": "reason_missing", "entry": n})
        return {"do": do, "reason": raw["reason"].strip()}
    return {"do": do}


def decide(
    cfab_dir: Path, project_id: str, proposal_id: str, raw: Any, *, revision: int | None, by: str, session: str | None = None
) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    """Store what the user chose; one bad choice and none is stored. A null takes a choice back."""
    decisions = list_of(raw, "decisions")
    with bp.changing(cfab_dir, project_id, proposal_id, revision, session=session) as change:
        proposal, items = change.proposal, change.items
        if proposal["kind"] == bp.FILL:
            for each in decisions:
                decide_group(proposal, each, by=by)
            if decisions:
                change.store()
            return proposal, items
        entries = {entry["n"]: entry for entry in proposal["entries"]}
        stamp = now_utc()
        for each in decisions:
            n = each.get("entry") if isinstance(each, dict) else None
            if isinstance(n, bool) or not isinstance(n, int) or n not in entries:
                raise ValidationError(f"There is no entry {n!r}", details={"reason": "unknown_entry", "entry": n})
            if str(n) in proposal["done"]:
                raise ValidationError(f"Entry {n} is done already", details={"reason": "not_offered", "entry": n})
            if each.get("do") is None:
                proposal["decisions"].pop(str(n), None)
                continue
            chosen = _check_decision(project_id, each, row_of(proposal, entries[n], items), items)
            proposal["decisions"][str(n)] = {**chosen, "by": by, "at": stamp}
        if decisions:
            change.store()
    return proposal, items


def parse_entries(text: str | None) -> list[int] | None:
    """Read numbers such as 1,3 or 1, 3."""
    if text is None:
        return None
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts or not all(part.isdecimal() for part in parts):
        raise ValidationError(f"--entries needs numbers such as 1,3, not {text!r}", details={"reason": "bad_input"})
    return [int(part) for part in parts]


@dataclass
class Outcome:
    """What an accept does, or would do."""

    done: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    undecided: list[int] = field(default_factory=list)
    dirty: dict[int, dict[str, Any]] = field(default_factory=dict)


class _Worker:
    """Carries out rows on copies of the items; nothing is written here."""

    def __init__(self, proposal: dict[str, Any], items: dict[int, dict[str, Any]], next_number: int, contained: dict[str, bool], by: str) -> None:
        self.proposal, self.items, self.by = proposal, items, by
        self.project_id = proposal["project_id"]
        self.next_number = next_number
        self.contained = contained
        self.stamp = now_utc()
        self.out = Outcome()
        self._signatures: dict[tuple[int, int], lk.Signature] = {}
        self._own = {standing(self.project_id, items, d.get("item")) for d in proposal["done"].values() if d.get("did") == "file"}

    def _name(self, number: int) -> str:
        return bl.item_name(self.project_id, number)

    def _sighting(self, row: Row) -> dict[str, Any]:
        entry, words = row.entry, row.words
        source: dict[str, Any] = {"kind": "person", "name": self.proposal["sender"], "their_number": entry.get("their_number")}
        source.update({key: entry[key] for key in ("their_item", "their_uid") if entry.get(key)})
        if self.proposal["source"].get("name"):
            source["list"] = self.proposal["source"]["name"]
        return {
            "source": source, "title": reader.flat(words.plain(words.title)), "description": bp.own_words(words),
            "impact": words.impact or (row.verdict.get("draft") or {}).get("impact"), "place": words.place, "evidence": [],
        }

    @staticmethod
    def _more_words(row: Row) -> dict[str, Any]:
        """What else the sender said about the problem, so that a later list can be held against it."""
        return {"type": row.words.type, "consequence": row.words.plain(row.words.consequence)}

    def _keep_words(self, row: Row, number: int) -> None:
        """Add their words to an item, once for the same words of the same sender."""
        item, problem, more = self.items[number], self._sighting(row), self._more_words(row)
        problem["impact"] = problem["impact"] or item.get("impact")
        for old in item.get("sightings") or []:
            source = old.get("source") if isinstance(old, dict) else None
            if not isinstance(source, dict) or source.get("name") != problem["source"]["name"]:
                continue
            same = all(reader.flat(old.get(key)) == reader.flat(problem[key]) for key in ("title", "description"))
            same = same and row.words.impact in (None, old.get("impact")) and all(old.get(key, value) == value for key, value in more.items())
            if same and source.get("their_uid") == (problem["source"].get("their_uid") or source.get("their_uid")):
                return
        kept = bl.record_sighting_on_item(
            self.project_id, item, problem, how="known", source=problem["source"],
            by=self.by, now=self.stamp, allow_reopen=False,
        )
        kept.update(more)
        self._changed(number)

    def _changed(self, number: int) -> None:
        self.out.dirty[number] = self.items[number]

    def _like(self, row: Row, items: dict[int, dict[str, Any]], signatures: dict[tuple[int, int], lk.Signature] | None) -> lk.MatchDecision:
        problem = {**self._sighting(row), "place": row.new["place"] if row.new["place"].get("path") else row.words.place or {}}
        return lk.match_against_items(self.project_id, problem, items, signatures=signatures)

    def _filed_meanwhile(self, row: Row) -> int | None:
        """An item with the same problem that somebody filed after the comparison."""
        last = self.proposal.get("last_number") or 0
        fresh = {n: i for n, i in self.items.items() if n > last and standing(self.project_id, self.items, self._name(n)) not in self._own}
        found = self._like(row, fresh, None) if fresh else None
        return standing(self.project_id, self.items, self._name(found.target_number)) if found and found.outcome == "same" else None

    def _file(self, row: Row, impact: str | None) -> int:
        new, check = row.new, row.verdict.get("check")
        alike = self._like(row, self.items, self._signatures)
        maybe = [*([alike.target_number] if alike.target_number is not None else []), *alike.maybe_numbers]
        number = self.next_number
        problem = self._sighting(row)
        description = bp.own_words(row.words, with_note=False)
        self.items[number] = bl.make_item(
            number=number, title=new["title"], item_type=new["type"], type_sure=new["type_sure"], impact=impact or new["impact"],
            description=description, consequence=new["consequence"], place=new["place"], maybe_same_as=maybe,
            last_check=self._last_check(check, check.get("note")) if check else None,
            sightings=[{
                "at": self.stamp, "source": problem["source"], "how": "filed", "check": None, "title": problem["title"],
                "description": problem["description"], "impact": problem["impact"] or impact or new["impact"],
                "place": dict(new["place"]), "evidence": [], **self._more_words(row),
            }],
            by=self.by, now=self.stamp, note=f"list from {self.proposal['sender']}",
        )
        self.next_number += 1
        self._own.add(number)
        self._changed(number)
        return number

    def _last_check(self, record: dict[str, Any], note: str | None, result: str | None = None) -> dict[str, Any]:
        return {
            "at": self.stamp, "commit": record["commit"], "by": self.by, "result": result or record["result"], "note": note,
            "evidence": copy.deepcopy(record.get("evidence") or []),
        }

    def _note_claim(self, row: Row) -> None:
        """Leave on the item that its fix was claimed and is not here."""
        fix, item = row.verdict["fix"], self.items[row.number]
        note = f"Said to be fixed by {self.proposal['sender']}, not found here at {fix['commit'][:12]}"
        if row.words.note:
            note += f". {row.words.plain(row.words.note)}"
        result = "still_there" if fix["result"] == "not_found" else "unclear"
        old = item.get("last_check") or {}
        if (old.get("commit"), old.get("result"), old.get("note")) == (fix["commit"], result, note):
            return
        item["last_check"] = self._last_check(fix, note, result)
        bl._append_history(
            item, action="checked", by=self.by, from_state=item["state"], to_state=item["state"], note=note, now=self.stamp
        )
        self._changed(row.number)

    def _skip(self, row: Row, why: str, item: int | None = None) -> None:
        found = {"entry": row.entry["n"], "reason": why, "item": self._name(item) if item is not None else None}
        self.out.skipped.append(found)
        self.proposal["decisions"].pop(row.key, None)
        self.proposal.setdefault("skipped", {})[row.key] = {"why": why, **({"item": found["item"]} if why == "now_known" else {})}

    def _choose(self, row: Row) -> dict[str, Any] | None:
        """The decision or the default of a row, or None when it was skipped or waits."""
        choice, why = choice_of(self.proposal, row, self.items)
        fix = row.verdict.get("fix") or {}
        moved = row.number is not None and self.items[row.number].get("state") not in LIVE
        if choice is None and why is None and fix.get("result") == "there" and moved and row.key not in (self.proposal.get("skipped") or {}):
            # The user saw a row that closes this item, so its new state is shown once before the row counts as done.
            why = "state_changed"
        if why is not None:
            self._skip(row, why, row.number)
            return None
        choice = choice or row.default
        if choice is None:
            self.out.undecided.append(row.entry["n"])
        return choice

    def carry_out(self, entry: dict[str, Any]) -> None:
        """Do what one row says."""
        row = row_of(self.proposal, entry, self.items)
        choice = self._choose(row)
        if choice is None:
            return
        do, number, commit = choice["do"], row.number, None
        if do == "file":
            if (known := self._filed_meanwhile(row)) is not None:
                return self._skip(row, "now_known", known)
            number = self._file(row, choice.get("impact"))
        elif do == "close":
            fix = row.verdict["fix"]
            commit = fix.get("fixed_in") or fix["commit"]
            if not self.contained.get(commit) or not self.contained.get(fix["commit"]):
                return self._skip(row, "fix_not_here", number)
            self._keep_words(row, number)
            bl.close_item(self.items[number], commit=commit, feature=None, by=self.by, note=row.words.plain(row.words.note) or None, now=self.stamp)
            self._changed(number)
        elif do == "leave_out":
            pass
        elif do == "nothing":
            unchanged = self.proposal["source"]["form"] == reader.CFAB and (entry.get("here") or {}).get("by") == "uid"
            if number is not None and not unchanged:
                self._keep_words(row, number)
        else:
            number = standing(self.project_id, self.items, choice["item"]) if do == "same_as" else number
            self._keep_words(row, number)
            if do == "dismiss":
                bl.dismiss_item(self.items[number], reason=choice["reason"], by=self.by, now=self.stamp)
                self._changed(number)
            elif do == "note" and row.kind == "fix_not_found":
                self._note_claim(row)
        done = {"at": self.stamp, "did": do, "item": self._name(number) if number is not None else None, "commit": commit}
        self.proposal["done"][row.key] = done
        self.proposal["decisions"].pop(row.key, None)
        self.out.done.append({"entry": entry["n"], "label": row.kind, **{key: value for key, value in done.items() if key != "at"}})


def _claimed_commits(proposal: dict[str, Any]) -> set[str]:
    fixes = [verdict["fix"] for verdict in proposal["verdicts"].values() if (verdict.get("fix") or {}).get("result") == "there"]
    return {commit for fix in fixes for commit in (fix["commit"], fix.get("fixed_in")) if commit}


def _selected(proposal: dict[str, Any], numbers: list[int] | None) -> list[dict[str, Any]]:
    known = {entry["n"] for entry in proposal["entries"]}
    if strangers := [n for n in numbers or [] if n not in known]:
        raise ValidationError(
            f"There is no entry {', '.join(map(str, strangers))}", details={"reason": "unknown_entry", "entries": strangers}
        )
    return [e for e in proposal["entries"] if str(e["n"]) not in proposal["done"] and (numbers is None or e["n"] in numbers)]


def _work(loaded: bl.LoadedBacklog, proposal: dict[str, Any], numbers: list[int] | None, contained: dict[str, bool], by: str) -> Outcome:
    worker = _Worker(proposal, loaded.items, bl.allocate_next_number(loaded.meta, loaded.items), contained, by)
    for entry in _selected(proposal, numbers):
        worker.carry_out(entry)
    if numbers is not None and worker.out.undecided:
        waiting = ", ".join(map(str, worker.out.undecided))
        raise PreconditionError(
            f"Entry {waiting} has no decision yet. Decide it first, or leave it out of --entries",
            details={"reason": "undecided", "entries": worker.out.undecided},
        )
    return worker.out


def accept(
    cfab_dir: Path, project_id: str, proposal_id: str, *, numbers: list[int] | None, revision: int | None, preview: bool, by: str,
    session: str | None = None,
) -> tuple[dict[str, Any], dict[int, dict[str, Any]], Outcome, list[str]]:
    """Carry out the decided rows in one transaction; a row that no longer fits is skipped and waits."""
    bp.require_project(cfab_dir, project_id)
    contained: dict[str, bool] = {}
    repo = bp.head_facts(cfab_dir, project_id)
    proposal = bp.read_proposal(cfab_dir, project_id, proposal_id)
    if proposal["kind"] == bp.FILL:
        if numbers is not None:
            raise ValidationError("A first fill is accepted as a whole, without --entries", details={"reason": "bad_input"})
        proposal, done, touched, _counts = accept_fill(
            cfab_dir, project_id, proposal, revision=revision, preview=preview, by=by, session=session
        )
        items = bl.load_backlog(cfab_dir, project_id).items
        kept = {n: items[n] for each in done if (n := standing(project_id, items, each["item"])) is not None}
        return proposal, items, Outcome(done=done, dirty=kept), touched
    while True:
        contained.update({commit: repo.contains(commit) for commit in _claimed_commits(proposal) - set(contained)})
        if preview:
            bp.require_no_open_list(cfab_dir, session, (project_id, proposal_id))
            bp.require_own_decision(proposal, session)
            bp.require_revision(proposal, revision)
            loaded = bl.load_backlog(cfab_dir, project_id)
            return proposal, loaded.items, _work(loaded, proposal, numbers, contained, by), []
        with bp.changing(cfab_dir, project_id, proposal_id, revision, session=session) as change:
            proposal = change.proposal
            # A verdict that came in between brings commits that Git was not asked about; ask without the lock.
            if _claimed_commits(proposal) - set(contained):
                continue
            outcome = _work(change.loaded, proposal, numbers, contained, by)
            touched = change.write_items(outcome.dirty)
            if outcome.done or outcome.skipped:
                touched.append(change.store())
            return proposal, change.items, outcome, touched
