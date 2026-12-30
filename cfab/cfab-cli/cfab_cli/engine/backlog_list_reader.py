"""Reads a list of problems that another person sent: its limits, its form, its entries and their words."""

from __future__ import annotations

import re
import textwrap
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from ..validation.errors import ValidationError
from . import backlog as bl
from .backlog_markdown import _split_inline_code
from .markdown_blocks import CodeBlocks

MAX_BYTES = 1024 * 1024
MAX_ENTRIES = 500
MAX_ENTRY_CHARS = 20_000
CFAB, ANSWER, FREE = "cfab", "answer", "free"

_HEAD_RE = re.compile(r"^\s*<!--\s*cfab-backlog(-answer)?\s+(\d+)\s*-->\s*$")
_ITEM_COMMENT_RE = re.compile(r"<!--\s*cfab-item\s+([0-9a-f]{32})\s*-->")
_HERE_COMMENT_RE = re.compile(
    r"<!--\s*cfab-here\s+([A-Za-z0-9][A-Za-z0-9._-]*-\d+)\s+([0-9a-f]{32})\s+(open|planned|fixed|dismissed)\b[^>]*-->"
)
_QUOTE_RE = re.compile(r"^(?: {0,3}>[ ]?)+")
_MARK_RE = re.compile(r"^(\s*)([-*+]|(\d{1,9})[.)])[ \t]+(?=\S)(?:\[([ xX])\](?:[ \t]+|$))?(.*)$")
_RULE_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_BLOCK_START_RE = re.compile(r"^\s*(#{1,6}\s|>|<!--|`{3}|~{3})")
_ITEM_TITLE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)-(\d+):\s*(.*)$", re.S)
_PROJECT_LINE_RE = re.compile(r"^Project `([A-Za-z0-9][A-Za-z0-9._-]*)`, \d{4}-\d{2}-\d{2}\b", re.M)
_WRITTEN_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[[ xX]\][ \t]+\**([A-Za-z0-9][A-Za-z0-9._-]*)-\d+:.*\n[ \t]*<!--[ \t]*cfab-item[ \t]", re.M)
_FIELD_RE = re.compile(r"^\s*[-*+]\s+(Type|Place|Problem|If it is not fixed|Note|Here):[ \t]*(.*)$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s")
_PATH_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.\w+)(?::(\d+))?")
_FIELDS = {"Type": "type", "Place": "place", "Problem": "problem", "If it is not fixed": "consequence", "Note": "note", "Here": "answer"}
# Characters of the class "format" that are seen when printed.
_VISIBLE_FORMATS = frozenset("\u0600\u0601\u0602\u0603\u0604\u0605\u06dd\u070f\u0890\u0891\u08e2")


@lru_cache(maxsize=8)
def named_projects(text: str) -> frozenset[str]:
    """The project that the head of a list names, else those of the items that CFAB wrote; empty when neither is left."""
    if head := _PROJECT_LINE_RE.search(text):
        return frozenset({head.group(1)})
    return frozenset(_WRITTEN_ITEM_RE.findall(text))


def _item_title(title: str, projects: frozenset[str], form: str, *, is_written: bool) -> re.Match[str] | None:
    """The item name before a title. A title such as "UTF-8: ..." only looks like one, so the project has to fit."""
    name = _ITEM_TITLE_RE.match(title)
    is_open = not projects and form != FREE
    return name if name and (is_written or is_open or name.group(1) in projects) else None


@dataclass(frozen=True)
class Entry:
    """One entry of a list; lines count from 1 and both ends belong to it."""

    n: int
    first: int
    last: int
    ticked: bool
    number: int


@dataclass
class ListText:
    text: str
    form: str
    removed: int
    entries: list[Entry] = field(default_factory=list)
    other_lines: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class Words:
    """What an entry says, taken apart; a part that is not there is None."""

    title: str
    type: str | None = None
    impact: str | None = None
    place: dict | None = None
    problem: str | None = None
    consequence: str | None = None
    note: str | None = None
    rest: str = ""
    uid: str | None = None
    item: str | None = None
    here: tuple[str, str, str] | None = None
    escaped: bool = False

    def plain(self, text: str | None) -> str:
        """A part as plain words: only what CFAB wrote is escaped, a free text is taken as it is."""
        return unescape(text or "") if self.escaped else text or ""


def refuse(reason: str, message: str, **more: int) -> ValidationError:
    return ValidationError(message, details={"reason": reason, **more})


def _is_hidden(char: str) -> bool:
    if char.isascii():
        return False
    code = ord(char)
    if unicodedata.category(char) == "Cf":
        return char not in _VISIBLE_FORMATS
    return code == 0x034F or 0x180B <= code <= 0x180F or 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def clean_text(data: bytes) -> tuple[str, int]:
    """Decode a list strictly, and count the hidden characters that were taken out."""
    if len(data) > MAX_BYTES:
        raise refuse("too_large", f"The list is larger than {MAX_BYTES} bytes")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise refuse("not_utf8", f"The list is not UTF-8 text (byte {exc.start})") from exc
    text = re.sub("\r\n|\r|\u2028|\u2029", "\n", text)
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
        raise refuse("not_text", "The list holds control characters, so it is not a text")
    kept = "".join(c for c in text if not _is_hidden(c))
    return kept, len(text) - len(kept)


def _form_of(text: str) -> str:
    first = next((line for line in text.split("\n") if line.strip()), "")
    head = _HEAD_RE.match(first)
    if head:
        if int(head.group(2)) > 1:
            raise refuse("newer_list", "This list was written by a newer CFAB. Update CFAB on this computer and try again")
        return ANSWER if head.group(1) else CFAB
    return CFAB if _ITEM_COMMENT_RE.search(text) else FREE


def _indent(line: str) -> int:
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip(" "))


def _outer_fences(lines: list[str]) -> set[int]:
    """Lines of code blocks that stand outside of any entry and are closed."""
    inside: set[int] = set()
    n = 0
    in_entry = False
    while n < len(lines):
        fence = _FENCE_RE.match(lines[n])
        if lines[n].strip() and _indent(lines[n]) < 2:
            in_entry = bool(_MARK_RE.match(lines[n]))
        if fence and not (in_entry and _indent(lines[n]) >= 2):
            mark = fence.group(1)
            closing = re.compile(rf"^\s*{re.escape(mark[0])}{{{len(mark)},}}\s*$")
            end = next((k for k in range(n + 1, len(lines)) if closing.match(lines[k])), None)
            if end is not None:
                inside.update(range(n, end + 1))
                n = end
        n += 1
    return inside


def _list_entries(lines: list[str], *, boxes_only: bool) -> list[tuple[int, int, re.Match[str]]]:
    """Split a text into its outer list entries, each with everything that belongs below it."""
    fenced = _outer_fences(lines)
    marks = {}
    for n, line in enumerate(lines):
        match = _MARK_RE.match(line)
        if match and n not in fenced and not _RULE_RE.match(line) and (match.group(4) is not None or not boxes_only):
            marks[n] = match
    if not marks:
        return []
    outer = min(_indent(lines[n]) for n in marks) + 2
    found: list[tuple[int, int, re.Match[str]]] = []
    n = 0
    while n < len(lines):
        if n not in marks or _indent(lines[n]) >= outer:
            n += 1
            continue
        last = n
        for k in range(n + 1, len(lines)):
            if not lines[k].strip():
                continue
            if k in fenced or (k in marks and _indent(lines[k]) < outer):
                break
            # A line that a mail program wrapped has no indent but belongs to the sentence before it.
            wrapped = last == k - 1 and not _BLOCK_START_RE.match(lines[k]) and not _MARK_RE.match(lines[k]) and not _RULE_RE.match(lines[k])
            if _indent(lines[k]) < outer - 1 and not wrapped:
                break
            last = k
        found.append((n, last, marks[n]))
        n = last + 1
    return found


def _paragraphs(lines: list[str]) -> list[tuple[int, int]]:
    parts: list[tuple[int, int]] = []
    for n, line in enumerate(lines):
        if not line.strip():
            continue
        if parts and parts[-1][1] == n - 1:
            parts[-1] = (parts[-1][0], n)
        else:
            parts.append((n, n))
    if len(parts) == 1:
        return [(n, n) for n in range(parts[0][0], parts[0][1] + 1)]
    return parts


def _other_lines(lines: list[str], entries: list[Entry]) -> list[tuple[int, int]]:
    taken = {n for entry in entries for n in range(entry.first, entry.last + 1)}
    rest: list[tuple[int, int]] = []
    for n, line in enumerate(lines, 1):
        if n in taken or not line.strip():
            continue
        if rest and all(k not in taken for k in range(rest[-1][1], n)):
            rest[-1] = (rest[-1][0], n)
        else:
            rest.append((n, n))
    return rest


def read_list(data: bytes, *, as_free: bool = False) -> ListText:
    """Read a whole list, or refuse it with the reason."""
    text, removed = clean_text(data)
    form = FREE if as_free else _form_of(text)
    result = ListText(text, form, removed)
    lines = text.split("\n")
    plain = [_QUOTE_RE.sub("", line) for line in lines] if form == FREE else lines
    projects = named_projects(text)
    for first, last, match in _list_entries(plain, boxes_only=form != FREE):
        position = len(result.entries) + 1
        number = int(match.group(3)) if match.group(3) else position
        is_written = bool(_ITEM_COMMENT_RE.search("\n".join(plain[first:last + 1])))
        title = _item_title(match.group(5).replace("*", "").lstrip(), projects, form, is_written=is_written) if form != FREE else None
        result.entries.append(
            Entry(position, first + 1, last + 1, (match.group(4) or " ") in "xX", int(title.group(2)) if title else number)
        )
    if not result.entries and form == FREE:
        result.entries = [Entry(n, a + 1, b + 1, False, n) for n, (a, b) in enumerate(_paragraphs(plain), 1)]
    if not result.entries:
        raise refuse("no_entries", "The list has no entries")
    if len(result.entries) > MAX_ENTRIES:
        raise refuse("too_many_entries", f"The list has {len(result.entries)} entries, at most {MAX_ENTRIES} can be read")
    for entry in result.entries:
        if len(entry_text(lines, entry.first, entry.last)) > MAX_ENTRY_CHARS:
            raise refuse("too_large", f"Entry {entry.n} is longer than {MAX_ENTRY_CHARS} characters")
    result.other_lines = _other_lines(lines, result.entries)
    return result


def entry_text(lines: list[str], first: int, last: int) -> str:
    return "\n".join(lines[first - 1:last])


def flat(text: str | None) -> str:
    """A text without regard to spaces, line ends and the kind of list marks."""
    lines = [re.sub(r"^\s*[*+]\s", "- ", line) for line in (text or "").split("\n")]
    return " ".join(" ".join(lines).split())


def unescape(text: str) -> str:
    """Take the backslashes of Markdown out of a text that is kept as plain words; code keeps its own."""
    lines: list[str] = []
    fence: str | None = None
    for line in text.split("\n"):
        mark = _FENCE_RE.match(line)
        if fence is not None or mark:
            lines.append(line)
            if fence is None:
                fence = mark.group(1)
            elif mark and mark.group(1).startswith(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        lines.append("".join(
            part if is_code else re.sub(r"\\([\\`*_\[\]<>&@#!~%+\-=|.()])", r"\1", part)
            for is_code, part in _split_inline_code(line)
        ))
    return "\n".join(lines)


def _bare_title(title: str) -> str:
    title = title.strip()
    for mark in ("**", "__"):
        if title.startswith(mark) and title.endswith(mark) and len(title) > 2 * len(mark):
            return title[len(mark):-len(mark)].strip()
    return title


def _place_of(value: str) -> dict | None:
    """Read `path`, line 2, `symbol`; a path that leaves the project is no place."""
    parts = [part.strip().strip("`").strip() for part in value.split(",")]
    try:
        path = bl.validate_place_path(unescape(parts[0]))
    except ValidationError:
        return None
    if not path or not re.search(r"[/.]", path) or " " in path:
        return None
    line = next((int(m.group(1)) for p in parts[1:] if (m := re.fullmatch(r"line (\d{1,9})", p))), None)
    symbol = next((p for p in parts[1:] if p and not re.match(r"(line \d+$|seen at )", p)), None)
    return {"path": path, "line": line, "symbol": symbol}


def _dedent(lines: list[str]) -> str:
    """Take away the indent that a text only has because it stands below its label."""
    return "\n".join([*lines[:1], textwrap.dedent("\n".join(lines[1:]))]) if len(lines) > 1 else "".join(lines)


def _free_words(text: str, projects: frozenset[str]) -> Words:
    lines = [_QUOTE_RE.sub("", line) for line in text.split("\n")]
    match = _MARK_RE.match(lines[0])
    lines[0] = match.group(5) if match else lines[0]
    if _bare_title(lines[0]) != lines[0].strip() and any(map(_FIELD_RE.match, lines[1:])):
        # Somebody used the form of CFAB without its first line. An ID in it says nothing in a free text.
        words = _field_words("\n".join([f"- {lines[0]}", *lines[1:]]), FREE, projects)
        words.uid, words.item, words.here, words.escaped = None, None, None, False
        return words
    first = next((n for n, line in enumerate(lines) if n and (not line.strip() or _BULLET_RE.match(line))), len(lines))
    title = _bare_title(flat("\n".join(lines[:first])))
    named = _PATH_RE.search(text)
    place = _place_of(f"{named.group(1)}, line {named.group(2)}" if named and named.group(2) else named.group(1)) if named else None
    problem = _dedent(lines).strip()
    return Words(title=title, problem=problem, place=place)


def read_words(text: str, form: str, projects: frozenset[str] = frozenset()) -> Words:
    """Take one entry apart; *projects* are those that its list names."""
    return _free_words(text, projects) if form == FREE else _field_words(text, form, projects)


def _here_of(lines: list[str]) -> tuple[str, str, str] | None:
    """What the other side says about its item. Only a comment on a line of its own outside of code can be from CFAB."""
    mark = _MARK_RE.match(lines[0])
    blocks = CodeBlocks(_indent(lines[0]) + (len(mark.group(2)) + 1 if mark else 0))
    for line in lines[1:]:
        if not blocks.takes(line.expandtabs(4)) and (here := _HERE_COMMENT_RE.fullmatch(line.strip())):
            return here.group(1), here.group(2), here.group(3)
    return None


def _field_words(text: str, form: str, projects: frozenset[str]) -> Words:
    """Take an entry in the form of CFAB apart. The comments decide which item it is, never the look or the number."""
    lines = text.split("\n")
    match = _MARK_RE.match(lines[0])
    title = _bare_title(match.group(5) if match else lines[0])
    words = Words(title=title, escaped=True)
    # The comment stands below the title; one inside the title can only be quoted text.
    if uid := _ITEM_COMMENT_RE.search("\n".join(lines[1:])) or _ITEM_COMMENT_RE.search(lines[0]):
        words.uid = uid.group(1)
    if name := _item_title(title, projects, form, is_written=words.uid is not None):
        words.item, words.title = f"{name.group(1)}-{name.group(2)}", name.group(3).strip()
    if form == ANSWER:
        words.here = _here_of(lines)

    level = next((_indent(line) for line in lines[1:] if _FIELD_RE.match(line)), None)
    parts: dict[str, list[str]] = {}
    rest: list[str] = []
    current = rest
    for line in lines[1:]:
        named = _FIELD_RE.match(line)
        if named and _indent(line) == level:
            current = parts.setdefault(_FIELDS[named.group(1)], [])
            current.append(named.group(2))
        elif level is not None and _indent(line) == level and _BULLET_RE.match(line):
            current = rest
            current.append(line)
        elif not _ITEM_COMMENT_RE.fullmatch(line.strip()) and not _HERE_COMMENT_RE.fullmatch(line.strip()):
            current.append(line)
    held = {key: _dedent(value).strip() for key, value in parts.items()}
    kind = re.match(r"(bug|fix|vulnerability)\b(?!\s*,)", held.get("type", ""), re.I)
    impact = re.search(r"\bImpact:\s*(critical|high|medium|low)\b(?!\s*,)", held.get("type", ""), re.I)
    words.type = kind.group(1).lower() if kind else None
    words.impact = impact.group(1).lower() if impact else None
    words.place = _place_of(held["place"]) if held.get("place") else None
    words.problem, words.consequence = held.get("problem"), held.get("consequence")
    words.note = held.get("note") or None
    words.rest = "\n".join(line.strip() for line in rest).strip()
    return words
