"""What a row of a comparison is and what is offered for it, worked out from the backlog of now."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import backlog as bl
from . import backlog_list_reader as reader

LIVE = ("open", "planned")
CHANGED = "Changed since you chose"
LABELS = {
    "new": "New",
    "new_gone": "New, not in the code",
    "new_unsure": "New, not sure",
    "maybe": "Maybe the same",
    "fix_here": "Fixed, they say; the fix is here",
    "fix_not_found": "Fixed, they say; no fix found",
    "fix_unchecked": "Fixed, they say; not looked at yet",
    "differs": "Known, their text differs",
    "known": "Known",
    "known_fixed": "Known and fixed",
    "known_dismissed": "Known and dismissed",
    "they_dismissed": "They dismissed it",
    "no_entry": "No entry",
}
SKIPPED = {
    "state_changed": "The item changed since the list was looked at",
    "fix_not_here": "The commit of the fix is not in this repository any more",
    "now_known": "This problem was filed since the list was looked at",
    "unknown_item": "The item that you chose is not there",
}


def standing(project_id: str, items: dict[int, dict[str, Any]], name: Any) -> int | None:
    """The item that a stored name means now, or None when there is none."""
    ref = bl.parse_item_ref(name) if isinstance(name, str) else None
    if ref is None or ref[0] != project_id or ref[1] not in items:
        return None
    return bl.standing_number(items, ref[1])


def words_of(proposal: dict[str, Any], entry: dict[str, Any]) -> tuple[str, reader.Words]:
    """The sender's own words, always cut out of the stored text."""
    text = reader.entry_text(proposal["source"]["text"].split("\n"), entry["from"], entry["to"])
    return text, reader.read_words(text, proposal["source"]["form"], reader.named_projects(proposal["source"]["text"]))


def new_item_of(entry: dict[str, Any], words: reader.Words, verdict: dict[str, Any]) -> dict[str, Any]:
    """The fields of an item to file: what the sender wrote wins over the bot's draft."""
    draft = verdict.get("draft") or {}
    check = verdict.get("check") or {}
    theirs = {
        "title": reader.flat(words.plain(words.title)), "type": words.type, "impact": words.impact,
        "consequence": words.plain(words.consequence).strip(),
    }
    first, second = (theirs, draft) if words.escaped else (draft, theirs)
    fields = {key: first.get(key) or second.get(key) for key in theirs}
    place = dict(check["place"]) if check.get("place") else dict(words.place or {})
    return {
        "title": (fields["title"] or f"Entry {entry['n']} of the list")[:300],
        "type": fields["type"] or "bug",
        "type_sure": bool(fields["type"]),
        "impact": fields["impact"] or "medium",
        "consequence": fields["consequence"] or "",
        "place": bl.normalize_place({**place, "commit": check.get("commit") if check.get("place") else None}),
    }


@dataclass
class Row:
    """One entry of a list as it stands now."""

    entry: dict[str, Any]
    kind: str
    offers: list[dict[str, Any]]
    default: dict[str, Any] | None
    text: str
    words: reader.Words
    verdict: dict[str, Any]
    number: int | None = None
    maybe: list[int] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    new: dict[str, Any] | None = None

    @property
    def key(self) -> str:
        return str(self.entry["n"])

    @property
    def offers_only_nothing(self) -> bool:
        return all(offer["do"] == "nothing" for offer in self.offers)

    def offers_it(self, do: Any) -> bool:
        return any(offer["do"] == do for offer in self.offers)


def _file_offers(impact: str) -> list[dict[str, Any]]:
    return [{"do": "file", "impact": value} for value in (impact, *(i for i in bl.IMPACTS if i != impact))]


def _known_number(proposal: dict[str, Any], entry: dict[str, Any], items: dict[int, dict[str, Any]]) -> int | None:
    """The item that an entry is for sure: by its ID, by the bot's word, or since an accept found it filed."""
    project_id, key = proposal["project_id"], str(entry["n"])
    here = entry.get("here") or {}
    if here and here.get("by") != "like" and (number := standing(project_id, items, here.get("item"))) is not None:
        return number
    match = proposal["verdicts"].get(key, {}).get("match") or {}
    if match.get("is") == "same" and (number := standing(project_id, items, match.get("item"))) is not None:
        return number
    return standing(project_id, items, (proposal.get("skipped") or {}).get(key, {}).get("item"))


def _maybe_numbers(proposal: dict[str, Any], entry: dict[str, Any], items: dict[int, dict[str, Any]]) -> list[int]:
    """Items that the entry may be; the bot's word replaces the guess of the likeness rule."""
    match = proposal["verdicts"].get(str(entry["n"]), {}).get("match")
    if match:
        names = [match["item"]] if match["is"] != "none" else []
    else:
        names = [(entry.get("here") or {}).get("item"), *(entry.get("maybe") or [])]
    numbers = [standing(proposal["project_id"], items, name) for name in names]
    return list(dict.fromkeys(n for n in numbers if n is not None))


def _needs(entry: dict[str, Any], words: reader.Words, verdict: dict[str, Any], state: str | None) -> list[str]:
    """What a bot still has to find out about an entry."""
    if state is not None:
        return ["fix"] if entry.get("ticked") and state in LIVE and "fix" not in verdict else []
    match = verdict.get("match")
    if match is None:
        return ["match"]
    if match["is"] != "none":
        return []
    written = words.escaped and words.type and words.impact
    return [part for part in ("check", "draft") if part not in verdict and not (part == "draft" and written)]


def _known_row(proposal: dict[str, Any], entry: dict[str, Any], words: reader.Words, verdict: dict[str, Any], state: str) -> tuple[str, list[str], str | None]:
    """Kind, offers and default of an entry whose item is known."""
    if entry.get("ticked") and state in LIVE:
        result = (verdict.get("fix") or {}).get("result")
        if result == "there":
            return "fix_here", ["close", "note", "leave_out"], "close"
        return ("fix_not_found", ["note", "leave_out"], "note") if result else ("fix_unchecked", ["note", "leave_out"], None)
    if words.here and words.here[2] == "dismissed" and state in LIVE:
        return "they_dismissed", ["dismiss", "nothing"], None
    if entry.get("differs"):
        return "differs", ["note", "leave_out"], "note"
    return {"fixed": "known_fixed", "dismissed": "known_dismissed"}.get(state, "known"), ["nothing"], "nothing"


def row_of(proposal: dict[str, Any], entry: dict[str, Any], items: dict[int, dict[str, Any]]) -> Row:
    """Work out one row. The first offer is the default when there is one."""
    text, words = words_of(proposal, entry)
    verdict = proposal["verdicts"].get(str(entry["n"])) or {}
    row = Row(entry, "no_entry", [{"do": "nothing"}], {"do": "nothing"}, text, words, verdict)
    if entry.get("elsewhere") or verdict.get("no_entry") or verdict.get("part_of"):
        return row

    row.number = _known_number(proposal, entry, items)
    state = items[row.number].get("state") if row.number is not None else None
    row.needs = _needs(entry, words, verdict, state)
    if row.number is not None:
        row.kind, offers, default = _known_row(proposal, entry, words, verdict, state)
        row.offers = [{"do": do} for do in offers]
        row.default = {"do": default} if default else None
        return row

    row.maybe = _maybe_numbers(proposal, entry, items)
    row.new = new_item_of(entry, words, verdict)
    file, same, leave = _file_offers(row.new["impact"]), {"do": "same_as"}, {"do": "leave_out"}
    if row.maybe:
        row.kind, row.default = "maybe", None
        names = [bl.item_name(proposal["project_id"], number) for number in row.maybe]
        row.offers = [*({"do": "same_as", "item": name} for name in names), *file, leave]
        return row
    result = (verdict.get("check") or {}).get("result")
    row.kind = {"still_there": "new", "gone": "new_gone"}.get(result, "new_unsure")
    row.offers = [leave, *file, same] if row.kind == "new_gone" else [*file, same, leave]
    row.default = row.offers[0] if row.kind != "new_unsure" else None
    return row


def choice_of(proposal: dict[str, Any], row: Row, items: dict[int, dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    """The stored decision when it still fits, and else why it does not."""
    stored = proposal["decisions"].get(row.key)
    if stored is None:
        return None, None
    if not row.offers_it(stored.get("do")):
        return None, "state_changed"
    if stored["do"] == "same_as" and standing(proposal["project_id"], items, stored.get("item")) is None:
        return None, "unknown_item"
    return stored, None
