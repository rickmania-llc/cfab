"""Proposals: what a bot or a comparison prepared for a backlog and the user has not settled yet."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from typing import Any, TypeVar

from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import backlog_list_reader as reader
from . import backlog_markdown as bmd
from . import likeness as lk
from .backlog_repo import RepoFacts
from .backlog_rows import CHANGED, LABELS, SKIPPED, Row, choice_of, row_of, standing
from .backlog_trail import read_all_backlogs
from .hooks import now_utc
from .private_context import private_context
from .private_text import PrivateTextContext
from .problem_place import registered_projects
from .transaction import Transaction, shared_advisory_lock

SCHEMA_VERSION = 1
COMPARE, FILL = "compare", "fill"
WAITING, READY, SETTLED = "waiting", "ready", "settled"
DESKTOP = "desktop"
MAX_UNSETTLED = 20
KEEP_SETTLED = 20
_ID_RE = re.compile(r"^p-[0-9a-f]{8}$")
_Found = TypeVar("_Found")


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


def _read_locked(cfab_dir: Path, project_id: str, read: Callable[[], _Found]) -> _Found:
    """Read while nobody writes: a commit takes a file away for a moment before the new one is there."""
    meta = bl.backlog_meta_path(cfab_dir, project_id)
    while True:
        with shared_advisory_lock(meta) as is_locked:
            found = read()
        # Without a lock file nobody has written yet; when one came up meanwhile, read again under it.
        if is_locked or not meta.with_name(f"{meta.name}.lock").exists():
            return found


def read_proposal(cfab_dir: Path, project_id: str, proposal_id: str) -> dict[str, Any]:
    path = proposal_path(cfab_dir, project_id, proposal_id)
    data, fault = _read_locked(cfab_dir, project_id, lambda: _read_file(path) if path.is_file() else (None, ""))
    if data is None and not fault:
        raise _unknown(project_id, proposal_id)
    if data is None:
        raise _unknown(project_id, proposal_id, f"{fault}; 'cfab backlog discard {project_id} {proposal_id}' removes it")
    return data


def read_proposals(cfab_dir: Path, project_id: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Every proposal of a project, oldest first, and the fault of each that cannot be used."""
    return _read_locked(cfab_dir, project_id, lambda: _read_folder(proposals_dir(cfab_dir, project_id)))


def _read_folder(folder: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    good: list[dict[str, Any]] = []
    faults: dict[str, str] = {}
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
    return [str(group["group"]) for group in proposal["gathered"].get("groups") or []]


def is_settled(proposal: dict[str, Any]) -> bool:
    return all(key in proposal["done"] for key in row_keys(proposal))


def needs_of(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[list[str]]:
    """What a bot still has to find out, for each entry that is not done."""
    if proposal["kind"] == FILL:
        return [[] if key in proposal["verdicts"] else ["verdict"] for key in row_keys(proposal) if key not in proposal["done"]]
    return [row_of(proposal, entry, items).needs for entry in proposal["entries"] if str(entry["n"]) not in proposal["done"]]


def state_of(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> str:
    """Worked out from the rows of now and never stored."""
    if is_settled(proposal):
        return SETTLED
    return WAITING if any(needs_of(proposal, items)) else READY


def to_decide(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> int:
    """How many rows are not done and leave the user a choice."""
    if proposal["kind"] == FILL:
        return len(row_keys(proposal)) - len(proposal["done"])
    waiting = (entry for entry in proposal["entries"] if str(entry["n"]) not in proposal["done"])
    return sum(not row_of(proposal, entry, items).offers_only_nothing for entry in waiting)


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
        "to_decide": to_decide(proposal, items),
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
    parts = []
    for part in ("title", "type", "impact", "problem", "consequence"):
        said, stored = reader.flat(getattr(theirs, part)), reader.flat(getattr(ours, part))
        # The list does not say the impact, and says "not described" where a text is empty; leaving either out is no change.
        is_silent = not said and (part == "impact" or stored == bmd.NOT_DESCRIBED)
        if said != stored and not is_silent:
            parts.append(part)
    return parts + (["note"] if theirs.note else [])


def _differences_from(sighting: dict[str, Any], words: reader.Words) -> list[str]:
    """The parts of an entry that differ from what the same sender wrote before; older sightings do not hold all of them."""
    title, impact = reader.flat(words.plain(words.title)), words.impact or sighting.get("impact")
    parts = ["title"] if reader.flat(sighting.get("title")) != title else []
    parts += ["type"] if "type" in sighting and sighting["type"] != words.type else []
    parts += ["impact"] if impact != sighting.get("impact") else []
    before, problem = reader.flat(sighting.get("description")), reader.flat(own_words(words, with_note=False))
    if before != reader.flat(own_words(words)):
        parts.append("note" if before == problem or problem and before.startswith(f"{problem} ") else "problem")
    if "consequence" in sighting and reader.flat(sighting["consequence"]) != reader.flat(words.plain(words.consequence)):
        parts.append("consequence")
    return parts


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
            found["differs"] = _differences_from(sighting, words)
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
                number = standing(self.project_id, self.items, ref)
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
    projects = reader.named_projects(listed.text)
    for entry in listed.entries:
        text = reader.entry_text(lines, entry.first, entry.last)
        words = reader.read_words(text, listed.form, projects)
        their_item, their_uid = (words.here[0], words.here[1]) if words.here else (words.item, words.uid)
        number = int(their_item.rsplit("-", 1)[1]) if words.here else entry.number
        entries.append({
            "n": entry.n, "from": entry.first, "to": entry.last, "ticked": entry.ticked,
            "their_number": number, "their_item": their_item, "their_uid": their_uid, "own_uid": words.uid,
            **matcher.match(words, text),
        })
    return entries


def _new_id(folder: Path) -> str:
    while (folder / f"{(new := f'p-{secrets.token_hex(4)}')}.json").exists():
        pass
    return new


def store_new(
    cfab_dir: Path, project_id: str, content: dict[str, Any], *, by: str, session: str | None, replace: bool = False
) -> dict[str, Any]:
    """Store a new proposal under the backlog's lock, within the limits of a project."""
    folder = proposals_dir(cfab_dir, project_id)
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
        present, _faults = read_proposals(cfab_dir, project_id)
        settled = [p for p in present if is_settled(p)]
        if content["kind"] == COMPARE and sum(p["kind"] == COMPARE for p in present if p not in settled) >= MAX_UNSETTLED:
            raise PreconditionError(
                f"'{project_id}' has {MAX_UNSETTLED} comparisons that wait. Settle or discard one first",
                details={"reason": "too_many_proposals", "project_id": project_id},
            )
        waiting = [p for p in present if p["kind"] == FILL and p not in settled] if content["kind"] == FILL else []
        if waiting and not replace:
            raise PreconditionError(
                f"The first fill {waiting[0]['id']} of '{project_id}' waits. Settle or discard it, or pass --replace",
                details={"reason": "fill_waiting", "project_id": project_id, "proposal": waiting[0]["id"]},
            )
        stamp = now_utc()
        proposal = {
            "schema_version": SCHEMA_VERSION, "id": _new_id(folder), "project_id": project_id, "kind": content["kind"],
            "revision": 1, "created_at": stamp, "updated_at": stamp, "by": by, "read_by": [session] if session else [],
            **content, "verdicts": {}, "decisions": {}, "done": {}, "skipped": {},
        }
        txn.write_json(folder / f"{proposal['id']}.json", proposal)
        settled.sort(key=lambda p: (str(p.get("updated_at")), str(p.get("created_at")), p["id"]))
        for old in settled[:-KEEP_SETTLED]:
            (folder / f"{old['id']}.json").unlink(missing_ok=True)
    # Only now that the new one is there; a fault before this leaves the old one.
    for old in waiting:
        discard(cfab_dir, project_id, old["id"])
    return proposal


def _require_our_answer(project_id: str, entries: list[dict[str, Any]]) -> None:
    """An answer names the items of the backlog whose list it answers; when none is here, it is not for this one."""
    named = [entry for entry in entries if entry["own_uid"]]
    if named and not any(entry["here"] and entry["here"]["by"] != "like" for entry in named):
        raise reader.refuse(
            "no_entries",
            f"This answer is meant for another backlog: '{project_id}' has none of the items of its {len(entries)} entries. "
            "With --as-free it is read as an ordinary text",
            count=len(entries),
        )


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
    entries = _make_entries(listed, Matcher(cfab_dir, project_id, items, listed.form))
    if listed.form == reader.ANSWER:
        _require_our_answer(project_id, entries)
    content = {
        "kind": COMPARE,
        "sender": sender,
        "source": {
            "name": _file_name(name), "form": listed.form, "text": listed.text,
            "sha256": hashlib.sha256(data).hexdigest(), "removed_characters": listed.removed,
        },
        "entries": entries,
        "other_lines": [list(part) for part in listed.other_lines],
        # Numbers above this one were filed after the comparison.
        "last_number": max(items, default=0),
        "commit": head_facts(cfab_dir, project_id).tip,
    }
    return store_new(cfab_dir, project_id, content, by=by, session=session), items


def _open_lists_of(cfab_dir: Path, session: str) -> list[dict[str, Any]]:
    """Every proposal, of any project, that this session has read and that waits; a damaged one binds nobody."""
    return [
        proposal
        for project_id in bl.backlog_project_ids(cfab_dir)
        for proposal in read_proposals(cfab_dir, project_id)[0]
        if session in (proposal.get("read_by") or []) and not is_settled(proposal)
    ]


def require_no_open_list(cfab_dir: Path, session: str | None, own: tuple[str, str] | None = None) -> None:
    """Refuse a session that has read a list, except for a change of that proposal: its text may have led it."""
    found = _open_lists_of(cfab_dir, session) if session else []
    if not found or own in [(p.get("project_id"), p["id"]) for p in found]:
        return
    names = ", ".join(f"{p['id']} of {p.get('project_id')}" for p in found)
    raise PreconditionError(
        f"This session has read the proposal {names}, which is not settled. Settle or discard it first, or use another session",
        details={"reason": "reading_a_list", "proposals": [p["id"] for p in found]},
    )


def require_own_decision(proposal: dict[str, Any], session: str | None) -> None:
    """What the app compares is decided by the user's clicks there, not by the bot that has read it."""
    if session and proposal.get("by") == DESKTOP and session in (proposal.get("read_by") or []):
        raise PreconditionError(
            f"The proposal {proposal['id']} was made in the app and is decided there",
            details={"reason": "decided_in_the_app", "proposal": proposal["id"]},
        )


def note_reader(cfab_dir: Path, project_id: str, proposal_id: str, session: str | None) -> None:
    """Remember a session before it is shown the text; no revision, because nothing was chosen."""
    if not session or session in (read_proposal(cfab_dir, project_id, proposal_id).get("read_by") or []):
        return
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
        proposal = read_proposal(cfab_dir, project_id, proposal_id)
        proposal["read_by"] = list(dict.fromkeys([*(proposal.get("read_by") or []), session]))
        txn.write_json(proposal_path(cfab_dir, project_id, proposal_id), proposal)


def require_revision(proposal: dict[str, Any], revision: int | None) -> None:
    """Refuse a choice that was made on an older look at the proposal."""
    if revision is not None and proposal.get("revision") != revision:
        raise PreconditionError(
            f"The proposal '{proposal['id']}' changed since revision {revision}. Read it again",
            details={"reason": "stale_proposal", "revision": proposal.get("revision")},
        )


def stage_proposal(txn: Transaction, cfab_dir: Path, proposal: dict[str, Any]) -> str:
    """Stage a changed proposal with its next revision."""
    proposal["revision"] = int(proposal.get("revision") or 0) + 1
    proposal["updated_at"] = now_utc()
    path = proposal_path(cfab_dir, proposal["project_id"], proposal["id"])
    txn.write_json(path, proposal)
    return str(path)


class Change:
    """A proposal and its backlog under the lock."""

    def __init__(self, cfab_dir: Path, txn: Transaction, loaded: bl.LoadedBacklog, proposal: dict[str, Any]) -> None:
        self._cfab_dir, self._txn, self.loaded, self.proposal = cfab_dir, txn, loaded, proposal
        self.items = loaded.items

    def store(self) -> str:
        """Stage the proposal with the next revision."""
        return stage_proposal(self._txn, self._cfab_dir, self.proposal)

    def write_items(self, dirty: dict[int, dict[str, Any]]) -> list[str]:
        project_id = self.proposal["project_id"]
        return bl.stage_backlog_writes(self._txn, self._cfab_dir, project_id, self.loaded.meta, dirty, all_numbers=set(self.items))


@contextmanager
def changing(
    cfab_dir: Path, project_id: str, proposal_id: str, revision: int | None = None, *, session: str | None = None,
    decides: bool = True,
) -> Iterator[Change]:
    """Read a proposal and its backlog under the lock, so that what is tested is what is written."""
    require_project(cfab_dir, project_id)
    read_proposal(cfab_dir, project_id, proposal_id)
    require_no_open_list(cfab_dir, session, (project_id, proposal_id))
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
        proposal = read_proposal(cfab_dir, project_id, proposal_id)
        if decides:
            require_own_decision(proposal, session)
        require_revision(proposal, revision)
        yield Change(cfab_dir, txn, bl.load_backlog(cfab_dir, project_id), proposal)


def discard(cfab_dir: Path, project_id: str, proposal_id: str, *, session: str | None = None) -> Path | None:
    """Delete a proposal; one that is gone already is fine."""
    require_project(cfab_dir, project_id)
    path = proposal_path(cfab_dir, project_id, proposal_id)
    require_no_open_list(cfab_dir, session, (project_id, proposal_id))
    if not _read_locked(cfab_dir, project_id, path.exists):
        return None
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]):
        if not path.exists():
            return None
        proposal, _fault = _read_file(path)
        require_own_decision(proposal or {}, session)
        path.unlink()
    return path


def _item_brief(project_id: str, items: dict[int, dict[str, Any]], number: int) -> dict[str, Any]:
    item = items[number]
    return {
        "item": bl.item_name(project_id, number), "title": item.get("title"), "state": item.get("state"),
        "impact": item.get("impact"), "place": item.get("place"),
    }


def _choice_view(proposal: dict[str, Any], row: Row, items: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """What the user chose, what is chosen for them, and what they should know about it."""
    done = proposal["done"].get(row.key)
    choice, gone = choice_of(proposal, row, items)
    skipped = (proposal.get("skipped") or {}).get(row.key, {}).get("why")
    elsewhere = row.entry.get("elsewhere")
    label = f"Item of {elsewhere.rsplit('-', 1)[0]}" if elsewhere else LABELS[row.kind]
    return {
        "row": row.kind, "label": label, "offers": [] if done else row.offers,
        "default": None if done else row.default, "decision": None if done else choice,
        "remark": None if done else CHANGED if gone else SKIPPED.get(skipped), "done": done,
    }


def _shown_item(proposal: dict[str, Any], row: Row, items: dict[int, dict[str, Any]]) -> tuple[int | None, str | None]:
    """The item of a row and who found it; one that is only alike is a guess until a bot has looked."""
    here, match = row.entry.get("here") or {}, row.verdict.get("match")
    if row.number is None:
        guess = here.get("by") == "like" and not match and row.kind == "maybe"
        return (standing(proposal["project_id"], items, here["item"]), "like") if guess else (None, None)
    if here.get("by") not in (None, "like"):
        return row.number, here["by"]
    return row.number, "bot" if (match or {}).get("is") == "same" else "filed"


def compare_rows(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each entry as it stands against the backlog of now."""
    project_id = proposal["project_id"]
    rows = []
    for entry in proposal["entries"]:
        row = row_of(proposal, entry, items)
        words = row.words
        number, by = _shown_item(proposal, row, items)
        rows.append({
            "entry": entry["n"], "lines": [entry["from"], entry["to"]], "text": row.text,
            "title": words.plain(words.title), "note": words.note, "ticked": entry["ticked"],
            "their_number": entry.get("their_number"), "their_item": entry.get("their_item"),
            "here": {**_item_brief(project_id, items, number), "by": by} if number is not None else None,
            "maybe": [_item_brief(project_id, items, n) for n in row.maybe if n != number],
            "differs": list(entry.get("differs") or []), "elsewhere": entry.get("elsewhere"),
            "needs": [] if row.key in proposal["done"] else row.needs,
            "verdict": row.verdict or None, "new": row.new, **_choice_view(proposal, row, items),
        })
    return rows


def other_texts(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    lines = proposal["source"]["text"].split("\n")
    return [{"lines": [a, b], "text": reader.entry_text(lines, a, b)} for a, b in proposal.get("other_lines") or []]


def for_bot(proposal: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Only what a bot has to look at. Texts stay strings, so none can end its own frame."""
    keys = ("entry", "text", "title", "note", "ticked", "here", "maybe", "differs", "needs")
    return [{key: row[key] for key in keys} for row in compare_rows(proposal, items) if row["needs"]]
