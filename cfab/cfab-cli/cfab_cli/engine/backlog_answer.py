"""The answer to a list: the sender's entries in their words, each with what became of it here."""

from __future__ import annotations

import re
from bisect import bisect_right
from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError
from . import backlog as bl
from . import backlog_list_reader as reader
from . import backlog_markdown as bmd
from . import backlog_proposal as bp
from . import private_text as pt
from .backlog_rows import row_of, standing
from .hooks import now_utc
from .markdown_blocks import CodeBlocks
from .private_context import private_context

HEAD = "<!-- cfab-backlog-answer 1 -->"
UNDECIDED, LEFT_OUT, NOT_IN_CODE, NO_PROBLEM = "not decided yet", "not taken over", "not in the code", "no problem of this project"
_COUNTED = ("fixed", "open", "planned", "dismissed", LEFT_OUT, NOT_IN_CODE, NO_PROBLEM, UNDECIDED)
_LIVE_RE = re.compile(r"(?<!\\)(\\*)(<(?=[!?])|@(?=[A-Za-z0-9]))")
_BARE_LINK_RE = re.compile(r"(?:https?://|www\.)\S*", re.I)
_TAG_RE = re.compile(r"(?<!\\)(?:\\\\)*<(?!!--)[A-Za-z/?!]")
_STARTS = r"((?:[ ]|[-*+](?= )|\d{1,9}[.)](?= ))*)"
_BLOCK_TAG_RE = re.compile(rf"^{_STARTS.replace('[ ]', '[ >]')}<(?=/?[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$))")
_BLOCK_FENCE_RE = re.compile(rf"^{_STARTS}(`{{3,}}|~{{3,}})")
_ANY_HERE_RE = re.compile(r"<!--\s*cfab-here\b.*?(?:-->|$)")
_ITEM_LINE_RE = re.compile(r"^\s*<!--\s*cfab-item\s+[0-9a-f]{32}\s*-->\s*$")
_HERE_FIELD_RE = re.compile(r"^\s*[-*+]\s+Here:")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+\S")


class _Prose:
    """Escapes what would hide text, call somebody or open a block in the sender's lines; inline code stays as it is."""

    def __init__(self) -> None:
        # A backtick or a tag that is still open can swallow the backticks of the next lines.
        self._is_loose = False

    def _parts(self, line: str) -> list[tuple[bool, str]]:
        """Split a line into code and prose, and call it all prose when Markdown may pair its backticks in another way."""
        parts = bmd._split_inline_code(line)
        prose = "".join(part for is_code, part in parts if not is_code)
        is_doubtful = "\\`" in line or _TAG_RE.search(prose) or any(is_code and "|" in part for is_code, part in parts)
        return [(False, line)] if self._is_loose or is_doubtful else parts

    def without_here(self, line: str) -> str:
        """Take out what looks like our own hidden comment."""
        return "".join(part if is_code else _ANY_HERE_RE.sub("", part) for is_code, part in self._parts(line))

    def inline(self, line: str) -> str:
        parts = self._parts(line)
        prose = "".join(part for is_code, part in parts if not is_code)
        self._is_loose = bool(line.strip()) and (self._is_loose or "`" in prose or _TAG_RE.search(prose) is not None)
        return "".join(part if is_code else _without_life(part) for is_code, part in parts)

    def line(self, line: str) -> str:
        """A line below the title, which could also open a block."""
        safe = _BLOCK_TAG_RE.sub(r"\1\\<", self.inline(line))
        start = _BLOCK_FENCE_RE.match(safe)
        if start and bmd._match_fence_open(safe[start.start(2):]):
            return start.group(1) + "".join(f"\\{char}" for char in start.group(2)) + safe[start.end():]
        return safe


def _is_address(text: str, at: int) -> bool:
    """True for the sign of an address such as lee@example, which calls nobody. The hosts look at ASCII letters only, and _@lee_ is emphasis."""
    while at > 0 and text[at - 1] == "_":
        at -= 1
    return re.match(r"[A-Za-z0-9]", text[at - 1:at]) is not None


def _without_life(text: str) -> str:
    """Escape every comment, declaration and name; an even number of backslashes leaves the sign behind them alive."""
    links = [link.span() for link in _BARE_LINK_RE.finditer(text)]
    starts = [start for start, _end in links]

    def escaped(live: re.Match[str]) -> str:
        slashes, sign = live.groups()
        if sign == "<":
            # A bare address takes the backslash into itself, and what follows would be alive again.
            at = bisect_right(starts, live.start()) - 1
            if at >= 0 and live.start() < links[at][1]:
                return f"{slashes}&lt;"
        elif not slashes and _is_address(text, live.start()):
            return sign
        return live.group(0) if len(slashes) % 2 else f"{slashes}\\{sign}"

    return _LIVE_RE.sub(escaped, text)


def _safe_words(title: str, lines: list[str], form: str, width: int = 0) -> list[str]:
    """The sender's title and lines without anything that would change the form of the answer."""
    prose, blocks = _Prose(), CodeBlocks(width)
    out = [prose.inline(prose.without_here(title)).rstrip()]
    item_kept = form == reader.FREE
    level = next((reader._indent(line) for line in lines if reader._FIELD_RE.match(line)), None)
    in_our_line = False
    for line in lines:
        if not blocks.holds(line):
            if form == reader.ANSWER and line.strip():
                # What an earlier answer said gives way to what is said now.
                if _HERE_FIELD_RE.match(line) and reader._indent(line) == level:
                    in_our_line = True
                elif in_our_line and reader._indent(line) <= (level or 0):
                    in_our_line = False
            if in_our_line:
                continue
            cleaned = prose.without_here(line).rstrip()
            if line.strip() and not cleaned:
                continue
            line = cleaned if cleaned != line.rstrip() else line
        if blocks.takes(line):
            out.append(line)
        elif not item_kept and _ITEM_LINE_RE.match(line):
            item_kept = True
            out.append(line)
        else:
            out.append(prose.line(line))
    while len(out) > 1 and not out[-1].strip():
        out.pop()
    return out + ([closing] if (closing := blocks.closing()) else [])


class _Answer:
    """Works out what is said about each entry, from the proposal and the items of now."""

    def __init__(self, proposal: dict[str, Any], items: dict[int, dict[str, Any]], ctx: pt.PrivateTextContext | None = None) -> None:
        self.proposal, self.items, self.ctx = proposal, items, ctx
        self.warnings: list[dict[str, Any]] = []
        self.entries = {str(entry["n"]): entry for entry in proposal["entries"]}
        self.counts = dict.fromkeys(_COUNTED, 0)

    def _of_item(self, key: str, name: str, did: str) -> tuple[str, str, str | None]:
        """Number and state of an item, and why a tick was taken off."""
        entry, verdict = self.entries[key], self.proposal["verdicts"].get(key) or {}
        number = standing(self.proposal["project_id"], self.items, name)
        if number is None:
            return UNDECIDED, UNDECIDED, None
        item = self.items[number]
        name, state = bl.item_name(self.proposal["project_id"], number), str(item.get("state"))
        commit = (item.get("resolution") or {}).get("commit") if state == "fixed" else None
        short = commit[:12] if isinstance(commit, str) and commit else None
        shown = f"fixed in `{short}`" if short else state
        text = f"new, filed as `{name}`, impact {item.get('impact')}, {shown}." if did == "file" else f"known as `{name}`, {shown}."
        if did == "leave_out":
            text = f"{text[:-1]}; {LEFT_OUT}."
        elif entry.get("ticked") and state != "fixed":
            fix = verdict.get("fix") or {}
            text += f" The fix was not found here at `{fix['commit'][:12]}`." if fix.get("result") in ("not_found", "unclear") else " It is not marked as fixed here."
        return state, text, f"<!-- cfab-here {name} {item.get('uid')} {state}{f' {short}' if short else ''} -->"

    def say(self, key: str) -> tuple[str, str, str | None]:
        """What is counted, what is said, and the hidden comment of an entry."""
        entry, verdict = self.entries[key], self.proposal["verdicts"].get(key) or {}
        done = self.proposal["done"].get(key)
        if entry.get("elsewhere"):
            return NO_PROBLEM, f"{NO_PROBLEM}.", None
        if done is None:
            return UNDECIDED, f"{UNDECIDED}.", None
        if verdict.get("part_of") and str(verdict["part_of"]) in self.entries:
            return self.say(str(verdict["part_of"]))
        name = done.get("item")
        if name is None and done.get("did") == "leave_out":
            number = row_of(self.proposal, entry, self.items).number
            name = bl.item_name(self.proposal["project_id"], number) if number is not None else None
        if name is not None:
            kind, text, comment = self._of_item(key, name, str(done.get("did")))
            return kind, text if comment else f"{UNDECIDED}.", comment
        if done.get("did") != "leave_out":
            return NO_PROBLEM, f"{NO_PROBLEM}.", None
        check = verdict.get("check") or {}
        if check.get("result") == "gone":
            return NOT_IN_CODE, f"{NOT_IN_CODE} at `{check['commit'][:12]}`.", None
        return LEFT_OUT, f"{LEFT_OUT}.", None

    def entry_lines(self, entry: dict[str, Any], lines: list[str]) -> list[str]:
        """One entry with its own mark and words, a box that tells the truth, and our line."""
        kind, said, comment = self.say(str(entry["n"]))
        self.counts[kind] += 1
        said, found = pt.scrub_text(said, self.ctx)
        if found:
            self.warnings.append({"field": "here", "entry": entry["n"], "found": found})
        match = reader._MARK_RE.match(lines[0])
        mark, title = (match.group(2), match.group(5)) if match else ("-", lines[0].strip())
        width = len(mark) + 1
        below = [line.expandtabs(4) for line in lines[1:]]
        least = min((reader._indent(line) for line in below if line.strip()), default=width)
        shift = " " * max(0, width - least)
        words = _safe_words(title, [shift + line if line.strip() else "" for line in below], self.proposal["source"]["form"], width)
        pad = " " * width
        out = [f"{mark} [{'x' if kind == 'fixed' else ' '}] {words[0]}".rstrip(), *words[1:]]
        if comment:
            at = 2 if len(out) > 1 and _ITEM_LINE_RE.match(out[1]) else len(out)
            out.insert(at, pad + comment)
        return [*out, f"{pad}- Here: {said}"]


def _headings(proposal: dict[str, Any], lines: list[str]) -> dict[int, str]:
    """The sender's own headings by line; the ones that CFAB wrote into its list for new entries are left out."""
    form = proposal["source"]["form"]
    fenced = reader._outer_fences(lines)
    found = {
        n: line.strip() for first, last in proposal.get("other_lines") or [] for n in range(first, last + 1)
        if (match := _HEADING_RE.match(line := lines[n - 1])) and n - 1 not in fenced and (form == reader.FREE or len(match.group(1)) > 1)
    }
    if form == reader.FREE:
        return found
    starts = [entry["from"] for entry in proposal["entries"]]
    ends = [*sorted(found)[1:], len(lines) + 1]
    return {n: text for (n, text), end in zip(sorted(found.items()), ends) if any(n < start < end for start in starts)}


def write_answer(
    proposal: dict[str, Any], items: dict[int, dict[str, Any]], *, commit: str | None, today: str, ctx: pt.PrivateTextContext | None
) -> tuple[str, dict[str, int], list[dict[str, Any]]]:
    """The whole answer, how many entries became what, and the private texts that were taken out of our words."""
    answer = _Answer(proposal, items, ctx)
    form = proposal["source"]["form"]
    lines = proposal["source"]["text"].split("\n")
    if form == reader.FREE:
        lines = [reader._QUOTE_RE.sub("", line) for line in lines]
    parts: dict[int, tuple[int, list[str]]] = {
        n: (n, _safe_words(text, [], reader.FREE)) for n, text in _headings(proposal, lines).items()
    }
    for entry in proposal["entries"]:
        parts[entry["from"]] = (entry["to"], answer.entry_lines(entry, lines[entry["from"] - 1:entry["to"]]))

    body: list[str] = []
    last, was_heading = None, False
    for first, (end, text) in sorted(parts.items()):
        heading = text[0].startswith("#")
        if last is not None and (first > last + 1 or heading or was_heading):
            body.append("")
        body.extend(text)
        last, was_heading = end, heading

    found: list[dict[str, str]] = []
    sender = bmd._render_title(str(proposal.get("sender") or ""), ctx, found)
    total = len(proposal["entries"])
    counts = {key: value for key, value in answer.counts.items() if value}
    place = f"Project `{proposal['project_id']}`, {today}" + (f", commit `{commit[:12]}`" if commit else "")
    head = [
        HEAD, f"# Answer to the list from {sender}", "",
        f"{place}. {total} {'entry' if total == 1 else 'entries'}: {', '.join(f'{value} {key}' for key, value in counts.items())}.",
        "", 'A ticked box means: fixed here. The line "Here:" says what became of an entry.', "",
    ]
    warnings = [{"field": "head", "found": found}] if found else []
    return "\n".join([*head, *body]) + "\n", counts, warnings + answer.warnings


def answer(cfab_dir: Path, project_id: str, proposal_id: str) -> tuple[str, dict[str, int], list[dict[str, Any]]]:
    """Work out the answer to a comparison from the store of now; nothing is written."""
    bp.require_project(cfab_dir, project_id)
    proposal = bp.read_proposal(cfab_dir, project_id, proposal_id)
    if proposal["kind"] != bp.COMPARE:
        raise PreconditionError(
            f"The proposal '{proposal_id}' is a first fill, which nobody sent, so there is no answer to it",
            details={"reason": "no_answer", "proposal": proposal_id},
        )
    items = bl.load_backlog(cfab_dir, project_id).items
    return write_answer(
        proposal, items, commit=bp.head_facts(cfab_dir, project_id).tip, today=now_utc()[:10], ctx=private_context(cfab_dir, project_id)
    )
