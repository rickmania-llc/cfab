"""Proposals: what a bot or a comparison prepared for a backlog and the user has not settled yet."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from pathlib import Path, PureWindowsPath
from typing import Any

from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import backlog_list_reader as reader
from . import backlog_markdown as bmd
from . import likeness as lk
from .backlog_repo import RepoFacts
from .backlog_trail import read_all_backlogs
from .hooks import now_utc
from .private_context import private_context
from .private_text import PrivateTextContext
from .problem_place import registered_projects
from .transaction import Transaction

SCHEMA_VERSION = 1
COMPARE, FILL = "compare", "fill"
WAITING, READY, SETTLED = "waiting", "ready", "settled"
MAX_UNSETTLED = 20
KEEP_SETTLED = 20
_ID_RE = re.compile(r"^p-[0-9a-f]{8}$")
_LIVE = ("open", "planned")


def proposals_dir(cfab_dir: Path, project_id: str) -> Path:
    return bl.project_backlog_dir(cfab_dir, project_id) / "proposals"


def _unknown(project_id: str, proposal_id: str, why: str = "is not there") -> PreconditionError:
    return PreconditionError(
        f"The proposal '{proposal_id}' of '{project_id}' {why}",
        details={"reason": "unknown_proposal", "project_id": project_id, "proposal": proposal_id},
    )


def proposal_path(cfab_dir: Path, project_id: str, proposal_id: str) -> Path:
    """The file of a proposal; anything but a plain ID is refused before a path is made of it."""
    if not _ID_RE.fullmatch(proposal_id):
        raise _unknown(project_id, proposal_id)
    return proposals_dir(cfab_dir, project_id) / f"{proposal_id}.json"


def _fault_of(data: Any, name: str) -> str | None:
    """Say why a file is no proposal that this CFAB can use."""
    if not isinstance(data, dict):
        return "is no JSON object"
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        return "has no schema_version"
    if version > SCHEMA_VERSION:
        return "was written by a newer CFAB"
    kinds = {COMPARE: ("source", "entries"), FILL: ("gathered",)}
    if data.get("id") != name or data.get("kind") not in kinds:
        return "is damaged"
    maps = ("verdicts", "decisions", "done")
    if any(not isinstance(data.get(key), dict) for key in maps) or any(key not in data for key in kinds[data["kind"]]):
        return "is damaged"
    return None


def _read_file(path: Path) -> tuple[dict[str, Any] | None, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "cannot be read"
    fault = _fault_of(data, path.stem)
    return (None, fault) if fault else (data, "")


def read_proposal(cfab_dir: Path, project_id: str, proposal_id: str) -> dict[str, Any]:
    path = proposal_path(cfab_dir, project_id, proposal_id)
    if not path.is_file():
        raise _unknown(project_id, proposal_id)
    data, fault = _read_file(path)
    if data is None:
        raise _unknown(project_id, proposal_id, f"{fault}; 'cfab backlog discard {project_id} {proposal_id}' removes it")
    return data


def read_proposals(cfab_dir: Path, project_id: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Every proposal of a project, oldest first, and the fault of each that cannot be used."""
    good: list[dict[str, Any]] = []
    faults: dict[str, str] = {}
    folder = proposals_dir(cfab_dir, project_id)
    for path in sorted(folder.glob("p-*.json")) if folder.is_dir() else []:
        if not _ID_RE.fullmatch(path.stem):
            continue
        data, fault = _read_file(path)
        if data is None:
            faults[path.stem] = fault
        else:
            good.append(data)
    good.sort(key=lambda p: (str(p.get("created_at")), p["id"]))
    return good, faults


def validate_proposals(cfab_dir: Path, project_id: str) -> list[str]:
    """Drift lines for the proposals that cannot be used."""
    _good, faults = read_proposals(cfab_dir, project_id)
    return [
        f"backlog/{project_id}/proposal/{pid}: {fault}; 'cfab backlog discard {project_id} {pid}' removes it"
        for pid, fault in sorted(faults.items())
    ]


def row_keys(proposal: dict[str, Any]) -> list[str]:
    if proposal["kind"] == COMPARE:
        return [str(entry["n"]) for entry in proposal["entries"]]
    return [str(group["key"]) for group in proposal["gathered"].get("groups") or []]


def is_settled(proposal: dict[str, Any]) -> bool:
    return all(key in proposal["done"] for key in row_keys(proposal))


def _standing(project_id: str, items: dict[int, dict[str, Any]], name: Any) -> int | None:
    """The item that a stored name means now, or None when there is none."""
    ref = bl.parse_item_ref(name) if isinstance(name, str) else None
    if ref is None or ref[0] != project_id or ref[1] not in items:
        return None
    return bl.standing_number(items, ref[1])


def _here(proposal: dict[str, Any], entry: dict[str, Any], items: dict[int, dict[str, Any]]) -> int | None:
    """The item that an entry is by its ID; likeness alone is only a guess."""
    here = entry.get("here")
    if not isinstance(here, dict) or here.get("by") == "like":
        return None
    return _standing(proposal["project_id"], items, here.get("item"))


def needs_of(proposal: dict[str, Any], entry: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[str]:
    """What a bot still has to find out about an entry."""
    if str(entry["n"]) in proposal["done"] or entry.get("elsewhere"):
        return []
    number = _here(proposal, entry, items)
    if number is None:
        return ["match"]
    return ["fix"] if entry.get("ticked") and items[number].get("state") in _LIVE else []


def state_of(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> str:
    """Worked out from the rows of now and never stored."""
    if is_settled(proposal):
        return SETTLED
    return WAITING if any(needs_of(proposal, entry, items) for entry in proposal["entries"]) else READY


def summary_of(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """A proposal without any text of the list, so that it can be shown to every session."""
    return {
        "id": proposal["id"],
        "kind": proposal["kind"],
        "sender": proposal.get("sender"),
        "state": state_of(proposal, items),
        "read_by": list(proposal.get("read_by") or []),
        "by": proposal.get("by"),
        "revision": proposal.get("revision"),
        "rows": len(row_keys(proposal)),
        "done": len(proposal["done"]),
        "created_at": proposal.get("created_at"),
        "updated_at": proposal.get("updated_at"),
    }


def summaries(cfab_dir: Path, project_id: str, items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    good, faults = read_proposals(cfab_dir, project_id)
    return [summary_of(p, items) for p in good] + [
        {"id": pid, "kind": None, "sender": None, "state": "damaged", "read_by": [], "problem": fault}
        for pid, fault in sorted(faults.items())
    ]


def _check_sender(sender: str) -> str:
    name = sender.strip()
    if not 1 <= len(name) <= 80 or not sender.isprintable():
        raise ValidationError(
            "The sender's name must be one line of 1 to 80 characters", details={"reason": "bad_input", "field": "from"}
        )
    return name


def _file_name(name: str | None) -> str | None:
    """Only the last part of a path, since a folder says something about a computer."""
    last = PureWindowsPath(name or "").name
    return "".join(c for c in last if c.isprintable())[:120] or None


def _differences(theirs: reader.Words, item: dict[str, Any], project_id: str, ctx: PrivateTextContext | None) -> list[str]:
    """The parts of an entry that differ from the list that CFAB would write now."""
    ours = reader.read_words("\n".join(bmd.render_item(project_id, item, ctx, [])), reader.CFAB)
    ours.impact = item.get("impact")
    parts = [
        part for part in ("title", "type", "impact", "problem", "consequence")
        if getattr(theirs, part) and reader.flat(getattr(theirs, part)) != reader.flat(getattr(ours, part))
    ]
    return parts + (["note"] if theirs.note else [])


def _known_sighting(items: dict[int, dict[str, Any]], uid: str) -> tuple[int, dict[str, Any]] | None:
    """The newest sighting that an earlier list brought for the same item of another CFAB."""
    for number, item in items.items():
        for sighting in reversed(item.get("sightings") or []):
            source = sighting.get("source") if isinstance(sighting, dict) else None
            if isinstance(source, dict) and source.get("their_uid") == uid:
                return number, sighting
    return None


class Matcher:
    """Finds the item of each entry; every signature is worked out once for the whole list."""

    def __init__(self, cfab_dir: Path, project_id: str, items: dict[int, dict[str, Any]], form: str) -> None:
        self._cfab_dir = cfab_dir
        self.project_id = project_id
        self.items = items
        self.form = form
        self._by_uid = {item.get("uid"): number for number, item in items.items()}
        self._signatures: dict[tuple[int, int], lk.Signature] = {}
        self._others: dict[str, str] | None = None
        self._ctx: PrivateTextContext | None = None

    def _elsewhere(self, uid: str) -> str | None:
        if self._others is None:
            loaded, _broken = read_all_backlogs(self._cfab_dir)
            self._others = {
                item.get("uid"): bl.item_name(pid, number)
                for pid, backlog in loaded.items() if pid != self.project_id
                for number, item in backlog.items.items()
            }
        return self._others.get(uid)

    def _named(self, number: int) -> str:
        return bl.item_name(self.project_id, bl.standing_number(self.items, number))

    def like(self, words: reader.Words) -> lk.MatchDecision:
        """The likeness rule for an entry; a free text has no title of its own, so its first sentence counts."""
        problem = {"title": words.plain(words.title)[:1000], "description": words.problem or "", "place": words.place or {}}
        return lk.match_against_items(self.project_id, problem, self.items, signatures=self._signatures)

    def match(self, words: reader.Words, text: str) -> dict[str, Any]:
        """What is known about an entry before a bot has looked at it."""
        found: dict[str, Any] = {"here": None, "maybe": [], "differs": []}
        if words.uid in self._by_uid:
            number = self._by_uid[words.uid]
            if self._ctx is None:
                self._ctx = private_context(self._cfab_dir, self.project_id)
            found["here"] = {"item": self._named(number), "by": "uid"}
            found["differs"] = _differences(words, self.items[number], self.project_id, self._ctx)
            return found
        their_uid = words.here[1] if words.here else words.uid
        if their_uid and (known := _known_sighting(self.items, their_uid)):
            number, sighting = known
            found["here"] = {"item": self._named(number), "by": "their_uid"}
            if reader.flat(sighting.get("title")) != reader.flat(words.plain(words.title)):
                found["differs"].append("title")
            if reader.flat(sighting.get("description")) != reader.flat(own_words(words)):
                found["differs"].append("problem")
            return found
        if words.uid and (elsewhere := self._elsewhere(words.uid)):
            found["elsewhere"] = elsewhere
            return found
        decision = self.like(words)
        if decision.outcome == "same" and decision.target_number is not None:
            found["here"] = {"item": self._named(decision.target_number), "by": "like"}
        named = []
        if self.form == reader.FREE:
            # Their number may only look like one of ours, so a name alone never decides.
            for ref in re.findall(rf"(?<![\w.-]){re.escape(self.project_id)}-\d+(?!\w)", text):
                number = _standing(self.project_id, self.items, ref)
                if number is not None:
                    named.append(self._named(number))
        maybe = [*named, *(self._named(n) for n in decision.maybe_numbers)]
        same = (found["here"] or {}).get("item")
        found["maybe"] = [name for name in dict.fromkeys(maybe) if name != same]
        return found


def own_words(words: reader.Words, *, with_note: bool = True) -> str:
    """The sender's description of a problem, cut out of the stored text and never taken from a bot."""
    parts = [words.problem or "", words.rest, (words.note or "") if with_note else ""]
    return "\n\n".join(words.plain(part) for part in parts if part.strip())


def _make_entries(listed: reader.ListText, matcher: Matcher) -> list[dict[str, Any]]:
    lines = listed.text.split("\n")
    entries = []
    for entry in listed.entries:
        text = reader.entry_text(lines, entry.first, entry.last)
        words = reader.read_words(text, listed.form)
        their_item, their_uid = (words.here[0], words.here[1]) if words.here else (words.item, words.uid)
        number = int(their_item.rsplit("-", 1)[1]) if words.here else entry.number
        entries.append({
            "n": entry.n, "from": entry.first, "to": entry.last, "ticked": entry.ticked,
            "their_number": number, "their_item": their_item, "their_uid": their_uid,
            **matcher.match(words, text),
        })
    return entries


def _new_id(folder: Path) -> str:
    while (folder / f"{(new := f'p-{secrets.token_hex(4)}')}.json").exists():
        pass
    return new


def store_new(cfab_dir: Path, project_id: str, content: dict[str, Any], *, by: str, session: str | None) -> dict[str, Any]:
    """Store a new comparison under the backlog's lock, within the limits of a project."""
    folder = proposals_dir(cfab_dir, project_id)
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
        present, _faults = read_proposals(cfab_dir, project_id)
        settled = [p for p in present if is_settled(p)]
        if content["kind"] == COMPARE and sum(p["kind"] == COMPARE for p in present if p not in settled) >= MAX_UNSETTLED:
            raise PreconditionError(
                f"'{project_id}' has {MAX_UNSETTLED} comparisons that wait. Settle or discard one first",
                details={"reason": "too_many_proposals", "project_id": project_id},
            )
        stamp = now_utc()
        proposal = {
            "schema_version": SCHEMA_VERSION, "id": _new_id(folder), "project_id": project_id, "kind": content["kind"],
            "revision": 1, "created_at": stamp, "updated_at": stamp, "by": by, "read_by": [session] if session else [],
            **content, "verdicts": {}, "decisions": {}, "done": {},
        }
        txn.write_json(folder / f"{proposal['id']}.json", proposal)
        settled.sort(key=lambda p: (str(p.get("updated_at")), str(p.get("created_at")), p["id"]))
        for old in settled[:-KEEP_SETTLED]:
            (folder / f"{old['id']}.json").unlink(missing_ok=True)
    return proposal


def require_project(cfab_dir: Path, project_id: str) -> None:
    if not bl.project_exists_for_read(cfab_dir, project_id):
        raise PreconditionError(
            f"Unknown project '{project_id}'", details={"reason": "unknown_project", "project_id": project_id}
        )


def head_facts(cfab_dir: Path, project_id: str) -> RepoFacts:
    root = next((p.root for p in registered_projects(cfab_dir) if p.project_id == project_id), None)
    return RepoFacts(root)


def compare(
    cfab_dir: Path, project_id: str, data: bytes, *, sender: str, name: str | None, as_free: bool, by: str,
    session: str | None = None,
) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    """Read a list, find what is known, and keep all of it as a proposal. No item changes."""
    require_project(cfab_dir, project_id)
    sender = _check_sender(sender)
    listed = reader.read_list(data, as_free=as_free)
    items = bl.load_backlog(cfab_dir, project_id).items
    content = {
        "kind": COMPARE,
        "sender": sender,
        "source": {
            "name": _file_name(name), "form": listed.form, "text": listed.text,
            "sha256": hashlib.sha256(data).hexdigest(), "removed_characters": listed.removed,
        },
        "entries": _make_entries(listed, Matcher(cfab_dir, project_id, items, listed.form)),
        "other_lines": [list(part) for part in listed.other_lines],
        "commit": head_facts(cfab_dir, project_id).tip,
    }
    return store_new(cfab_dir, project_id, content, by=by, session=session), items


def discard(cfab_dir: Path, project_id: str, proposal_id: str) -> Path | None:
    """Delete a proposal; one that is gone already is fine."""
    require_project(cfab_dir, project_id)
    path = proposal_path(cfab_dir, project_id, proposal_id)
    if not path.exists():
        return None
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]):
        path.unlink(missing_ok=True)
    return path


def _item_brief(project_id: str, items: dict[int, dict[str, Any]], number: int) -> dict[str, Any]:
    item = items[number]
    return {
        "item": bl.item_name(project_id, number), "title": item.get("title"), "state": item.get("state"),
        "impact": item.get("impact"), "place": item.get("place"),
    }


def compare_rows(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each entry as it stands against the backlog of now."""
    project_id = proposal["project_id"]
    lines = proposal["source"]["text"].split("\n")
    form = proposal["source"]["form"]
    rows = []
    for entry in proposal["entries"]:
        text = reader.entry_text(lines, entry["from"], entry["to"])
        words = reader.read_words(text, form)
        here = _standing(project_id, items, (entry.get("here") or {}).get("item"))
        maybe = [n for name in entry.get("maybe") or [] if (n := _standing(project_id, items, name)) not in (None, here)]
        rows.append({
            "entry": entry["n"], "lines": [entry["from"], entry["to"]], "text": text,
            "title": words.plain(words.title), "note": words.note, "ticked": entry["ticked"],
            "their_number": entry.get("their_number"), "their_item": entry.get("their_item"),
            "here": {**_item_brief(project_id, items, here), "by": entry["here"]["by"]} if here is not None else None,
            "maybe": [_item_brief(project_id, items, n) for n in dict.fromkeys(maybe)],
            "differs": list(entry.get("differs") or []), "elsewhere": entry.get("elsewhere"),
            "needs": needs_of(proposal, entry, items),
        })
    return rows


def other_texts(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    lines = proposal["source"]["text"].split("\n")
    return [{"lines": [a, b], "text": reader.entry_text(lines, a, b)} for a, b in proposal.get("other_lines") or []]


def for_bot(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Only what a bot has to look at. Texts stay strings, so none can end its own frame."""
    keys = ("entry", "text", "title", "note", "ticked", "here", "maybe", "differs", "needs")
    return [{key: row[key] for key in keys} for row in compare_rows(proposal, items) if row["needs"]]
