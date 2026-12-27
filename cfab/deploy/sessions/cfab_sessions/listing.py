"""The list of sessions: what is in it, how it is laid out, and the keys that move through it."""

from __future__ import annotations

import os
import re
import select
import signal
import threading
import time
import unicodedata
from typing import Mapping, NamedTuple, Optional, Sequence

from . import ESCAPE_WAIT, HOOK_LOCK_WAIT, LIST_EVERY, live as live_mod, places as places_mod, procs
from . import records as records_mod, settings
from .places import Places
from .terminal import Terminal
from .window import Stopped

SECOND_SCREEN, FIRST_SCREEN = b"\x1b[?1049h\x1b[?25l", b"\x1b[?25h\x1b[?1049l"
ENDING_EVERY = 0.1
PLAIN_TERMINALS = ("", "dumb", "vt100", "vt102", "vt220")
COLUMNS = ("name", "type", "agent", "work", "status", "memory", "window")
ENDED_COLUMNS = ("name", "agent", "work", "ended", "how")
# Columns by the width from which there is room for them, with their own width; the rest share what is left.
FIXED = {"type": (90, 9), "agent": (80, 6), "status": (0, 23), "memory": (100, 8), "window": (70, 6),
         "ended": (70, 16), "how": (0, 31)}
# From this width on, every way a session can end fits into its column.
HOW_FROM, HOW_WIDE = 130, 44
WORK_FROM = 58
HELPER_OFF = "The helper is off, so new sessions can be opened from one place only. Turn it on with: cfab sessions on"


class Found(NamedTuple):
    entries: list[dict]
    unreadable: int
    off: bool = False


# What is in the list


def running(places: Places, now: Optional[float] = None) -> Found:
    """The running sessions, those that need the user first. Stale records are settled on the way."""
    store = records_mod.Records(places)
    store.settle()
    live_mod.sweep(places)
    found, unreadable = store.scan()
    entries = [record for record in found if records_mod.is_live(record)]
    moment = time.time() if now is None else now
    memory = procs.tree_memory([(entry.get("agent") or {}).get("pid") for entry in entries])
    for entry, size in zip(entries, memory):
        entry["memory_bytes"] = size
        entry["idle_seconds"] = _age(entry, moment) if (entry.get("status") or {}).get("state") == "idle" else None
        if entry.get("connection") != "held":
            entry["reason"] = not_connected(entry)
        entry["same_conversation"] = [other["id"] for other in entries if other is not entry
                                      and _conversation(other) and _conversation(other) == _conversation(entry)]
    return Found(sorted(entries, key=_place_in_order), len(unreadable), settings.helper_off(places))


def ended(places: Places) -> Found:
    """The sessions that have ended, the latest first."""
    store = records_mod.Records(places)
    store.settle()
    found, unreadable = store.scan()
    entries = [record for record in found if record.get("ended")]
    for entry in entries:
        entry.update(same_conversation=[], idle_seconds=None, memory_bytes=None)
    entries.sort(key=lambda entry: (str(entry["ended"].get("at")), entry["id"]), reverse=True)
    return Found(entries, len(unreadable))


def how_ended(end: dict) -> str:
    """How a session ended, in words; an end nobody asked for is marked."""
    if end.get("how") == "ended":
        return "ended on request" if end.get("cause") == "end" else "ended"
    words = {"computer_stopped": "the computer stopped", "helper_gone": "its helper stopped",
             "gone": "it is gone; CFAB did not see how", "crash": f"it stopped with code {end.get('exit_code')}",
             "signal": f"it was stopped by {end.get('signal')}"}
    return f"unexpected: {words.get(str(end.get('cause')), 'it stopped')}"


def _when(stamp: object) -> str:
    seconds = records_mod.seconds_of(stamp)
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds)) if seconds is not None else "-"


def not_connected(record: dict) -> str:
    return (f"{record.get('name')} was started without the helper, so it cannot be opened from here. "
            f"Leave it with /exit, then open it again with: cfab sessions open {record['id']}")


def _conversation(entry: dict) -> Optional[tuple]:
    current = (entry.get("conversation") or {}).get("id")
    return ((entry.get("agent") or {}).get("name"), current) if current else None


def _age(entry: dict, now: float) -> int:
    since = records_mod.seconds_of((entry.get("status") or {}).get("since"))
    return max(0, int(now - since)) if since is not None else 0


def _place_in_order(entry: dict) -> tuple:
    since = records_mod.seconds_of((entry.get("status") or {}).get("since")) or 0.0
    if entry.get("connection") != "held":
        return 3, -since, entry["id"]
    state = (entry.get("status") or {}).get("state")
    if state == "waiting":
        return 0, since, entry["id"]
    return (1 if state == "working" else 2), -since, entry["id"]


# How it looks


def clean(value: object) -> str:
    """Text that takes one line and does nothing to the terminal."""
    return "".join(char if char.isprintable() else " " if char.isspace() else "" for char in str(value or ""))


def width(text: str) -> int:
    return sum(_char_width(char) for char in text)


def _char_width(char: str) -> int:
    if unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def fit(text: str, cols: int, pad: bool = False) -> str:
    """Cut *text* to a number of columns, and fill it up to that when *pad* is set."""
    taken, used = [], 0
    for char in text:
        used += _char_width(char)
        if used > cols:
            used -= _char_width(char)
            break
        taken.append(char)
    return "".join(taken) + " " * (cols - used if pad else 0)


def duration(seconds: int) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def size_text(size: object) -> str:
    if not isinstance(size, int) or size <= 0:
        return "-"
    return f"{size / 2 ** 30:.1f} GB" if size >= 2 ** 30 else f"{size // 2 ** 20} MB"


def cells(entry: dict, now: float) -> dict[str, str]:
    """The text of every column of one session."""
    status, link = entry.get("status") or {}, entry.get("link") or {}
    state = str(status.get("state") or "unknown")
    if entry.get("connection") != "held":
        shown = "not connected"
    else:
        kind = f": {status['kind']}" if status.get("kind") else ""
        shown = f"{state}{kind} {duration(_age(entry, now))}"
    texts = {"name": entry.get("name"), "type": entry.get("type") or "-",
             "agent": (entry.get("agent") or {}).get("name"), "work": link.get("title") or records_mod.work_name(link),
             "status": shown, "memory": size_text(entry.get("memory_bytes")),
             "window": "open" if (entry.get("windows") or {}).get("open") else "none"}
    if entry.get("ended"):
        texts.update(ended=_when(entry["ended"].get("at")), how=how_ended(entry["ended"]))
        return {column: clean(texts[column]) for column in ENDED_COLUMNS}
    return {column: clean(texts[column]) for column in COLUMNS}


def _widths(cols: int, columns: Sequence[str]) -> dict[str, int]:
    """How wide each column is on a screen of this width; one without room is left out."""
    fixed = {column: size for column, (least, size) in FIXED.items() if cols >= least and column in columns}
    if cols >= HOW_FROM and "how" in fixed:
        fixed["how"] = HOW_WIDE
    rest = max(1, cols - sum(size + 2 for size in fixed.values()))
    work = max(1, (rest - 2) // 2) if cols >= WORK_FROM else 0
    widths = {**fixed, "name": rest - (work + 2 if work else 0)}
    if work:
        widths["work"] = work
    return {column: widths[column] for column in columns if column in widths}


def row(entry: Mapping[str, str], cols: int) -> str:
    """One session's columns in one line that is never wider than *cols*."""
    return fit("  ".join(fit(entry[column], size, pad=True) for column, size in _widths(cols, tuple(entry)).items()),
               cols)


def plain(found: Found, now: float) -> list[str]:
    """The list for a pipe: one line per session, its ID first."""
    lines = []
    for entry in found.entries:
        shown = cells(entry, now)
        more = [f"same conversation as {', '.join(entry['same_conversation'])}"] if entry["same_conversation"] else []
        lines.append("  ".join([entry["id"], *(text or "-" for text in shown.values()), *more]))
    if found.unreadable:
        lines.append(_unreadable(found.unreadable))
    if found.off:
        lines.append(HELPER_OFF)
    return lines


def _unreadable(count: int) -> str:
    return f"{count} record{'s' if count != 1 else ''} could not be read"


def _wrapped(text: str, cols: int) -> list[str]:
    lines = []
    while text:
        part = fit(text, cols) or text[:1]
        cut = part.rfind(" ") if len(part) < len(text) and text[len(part)] != " " else -1
        part = part[:cut] if cut > 0 else part
        lines.append(part)
        text = text[len(part):].lstrip()
    return lines


class List:
    """The state of an open list: what is chosen, marked and filtered. It knows no terminal."""

    def __init__(self, found: Found, now: float, leave_key: str = "none", notice: str = "") -> None:
        self.found = found
        self.now = now
        self.leave_key = leave_key
        self.notice = notice
        self.opened: Optional[str] = None
        # The sessions somebody wants to end, the question about them while it is open, and the answer.
        self.to_end: list[str] = []
        self.question: list[str] = []
        self.agreed = False
        self.ended = False
        self.to_remove: Optional[str] = None
        self.filter = ""
        self.marked: set[str] = set()
        self.chosen: Optional[str] = None
        self.top = 0
        self.page = 1
        self._place = 0
        self._keep_choice()

    def update(self, found: Found, now: float) -> None:
        self.found, self.now = found, now
        self.marked &= {entry["id"] for entry in found.entries}
        self._keep_choice()

    @property
    def shown(self) -> list[dict]:
        wanted = self.filter.casefold()
        return [entry for entry in self.found.entries
                if not wanted or any(wanted in text.casefold() for text in cells(entry, self.now).values())]

    @property
    def entry(self) -> Optional[dict]:
        return next((entry for entry in self.found.entries if entry["id"] == self.chosen), None)

    def _keep_choice(self) -> None:
        """Stay on the same session wherever it moves; when it is gone, on the one now in its place."""
        shown = [entry["id"] for entry in self.shown]
        if self.chosen in shown:
            self._place = shown.index(self.chosen)
            return
        self._place = max(0, min(self._place, len(shown) - 1))
        self.chosen = shown[self._place] if shown else None

    def _move(self, place: int) -> None:
        shown = self.shown
        if shown:
            self._place = max(0, min(place, len(shown) - 1))
            self.chosen = shown[self._place]["id"]

    def press(self, key: str, text: str = "") -> bool:
        """Act on one key; False when it leaves the list."""
        self.notice = ""
        if self.question:
            self.agreed = key == "text" and text in "yY"
            self.to_end = self.to_end if self.agreed else []
            self.question = []
            return True
        moves = {"up": self._place - 1, "down": self._place + 1, "home": 0, "end": len(self.found.entries),
                 "page up": self._place - self.page, "page down": self._place + self.page}
        if key in moves:
            self._move(moves[key])
        elif key == "text":
            self._filter(self.filter + text)
        elif key == "backspace":
            self._filter(self.filter[:-1])
        elif key == "tab" and self.chosen:
            self.marked ^= {self.chosen}
        elif key == "switch":
            self.ended = not self.ended
            self.marked, self.filter = set(), ""
        elif key == "remove":
            self.to_remove = self.chosen if self.ended and self.entry else None
        elif key == "end sessions" and not self.ended:
            self.to_end = [entry["id"] for entry in self.found.entries if entry["id"] in self.marked] \
                or ([self.chosen] if self.entry else [])
        elif key == "enter":
            if self.entry is not None and not self.entry.get("reason"):
                self.opened = self.chosen
                return False
        elif key == "escape" and self.filter:
            self._filter("")
        elif key in ("escape", "interrupt"):
            return False
        return True

    def _filter(self, text: str) -> None:
        self.filter = text
        self._keep_choice()

    def keys(self) -> list[str]:
        if self.question:
            return ["y end", "any other key goes back"]
        acts = (["Enter start again", "Ctrl+R remove", "Ctrl+T running"] if self.ended
                else ["Enter open", "Tab mark", "Ctrl+X end", "Ctrl+T ended"])
        keys = [*acts, "Esc clear the filter" if self.filter else "Esc leave"]
        if self.leave_key != "none":
            keys.append(f"{settings.key_label(self.leave_key)} in a session comes back here")
        # A narrow terminal cuts the end off, so what people try anyway stands last.
        return [*keys, "type to filter", "Up/Down move"]

    def notes(self) -> list[str]:
        entry = self.entry
        notes = [clean(self.notice)] if self.notice else []
        if entry is not None:
            if entry.get("reason"):
                notes.append(clean(entry["reason"]))
            names = [clean(other.get("name")) for other in self.found.entries
                     if other["id"] in entry["same_conversation"]]
            if names:
                notes.append(f"The same conversation is open in {', '.join(names)}.")
        if self.found.unreadable:
            notes.append(_unreadable(self.found.unreadable))
        if self.found.off:
            notes.append(HELPER_OFF)
        return notes

    def lines(self, cols: int, rows: int, colours: bool = False) -> list[str]:
        """The whole screen, one string per line, for this size."""
        if self.question:
            body = [line for each in self.question for line in _wrapped(each, cols)][:max(1, rows - 1)]
            return [*body, *[""] * (rows - 1 - len(body)), fit("  ".join(self.keys()), cols)][:rows]
        shown = self.shown
        count = f"{len(shown)} of {len(self.found.entries)}" if self.filter else str(len(self.found.entries))
        columns = ENDED_COLUMNS if self.ended else COLUMNS
        head = [f"{'Ended sessions' if self.ended else 'Sessions'} ({count})" + (f"   filter: {self.filter}" if self.filter else ""),
                "  " + row({column: column for column in columns}, max(1, cols - 2))]
        foot = [line for note in [*self._cut_end(cols), *self.notes()] for line in _wrapped(note, cols)][:max(0, rows - len(head) - 2)]
        foot.append("  ".join(self.keys()))
        self.page = max(1, rows - len(head) - len(foot))
        self.top = max(0, min(self.top, self._place, len(shown) - self.page))
        self.top = max(self.top, self._place - self.page + 1)
        body = [self._row(entry, cols, colours) for entry in shown[self.top:self.top + self.page]]
        if not shown:
            body = ["  Nothing fits the filter." if self.filter else
                    "  No ended sessions." if self.ended else "  No sessions."]
        body += [""] * (self.page - len(body))
        lines = [fit(head[0], cols), fit(head[1], cols), *(line if "\x1b" in line else fit(line, cols) for line in body),
                 *(fit(line, cols) for line in foot)]
        # On a screen that is too low for everything, the chosen session is what stays.
        first = max(0, min(len(head), len(lines) - rows))
        return lines[first:first + rows]

    def _cut_end(self, cols: int) -> list[str]:
        """How the chosen session ended, where its column cuts that off."""
        if not self.ended or self.entry is None or not self.entry.get("ended"):
            return []
        text = clean(how_ended(self.entry["ended"]))
        room = _widths(max(1, cols - 2), ENDED_COLUMNS)["how"]
        return [f"{clean(self.entry.get('name'))}: {text}"] if width(text) > room else []

    def _row(self, entry: dict, cols: int, colours: bool) -> str:
        chosen = entry["id"] == self.chosen
        marks = (">" if chosen else " ") + ("*" if entry["id"] in self.marked else " ")
        line = fit(marks + row(cells(entry, self.now), max(1, cols - 2)), cols)
        if not colours:
            return line
        codes = ["7"] * chosen + ["33"] * ((entry.get("status") or {}).get("state") == "waiting")
        return f"\x1b[{';'.join(codes)}m{line}\x1b[m" if codes else line


# The keys

_KEYS = {"A": "up", "B": "down", "H": "home", "F": "end", "1~": "home", "4~": "end", "5~": "page up",
         "6~": "page down", "7~": "home", "8~": "end"}
_SEQUENCE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O[ -~])")
_SINGLE = {"\t": "tab", "\r": "enter", "\n": "enter", "\x7f": "backspace", "\x08": "backspace", "\x03": "interrupt",
           "\x18": "end sessions", "\x14": "switch", "\x12": "remove"}


class Keys:
    """Typed bytes to keys. An Escape is one only when nothing follows it."""

    def __init__(self) -> None:
        self.rest = b""

    def feed(self, data: bytes, final: bool = False) -> list[tuple[str, str]]:
        self.rest += data
        text = self.rest.decode("utf-8", "surrogateescape")
        # What may still become a character or a sequence waits for more.
        keep = re.search(r"(?:\x1b(?:\[[0-?]*[ -/]*|O)?|[\udcc2-\udcf4][\udc80-\udcbf]{0,2})\Z", text)
        if keep and not final:
            text = text[:keep.start()]
        self.rest = b"" if final or not keep else keep[0].encode("utf-8", "surrogateescape")
        found = []
        while text:
            match = _SEQUENCE.match(text)
            if match:
                name = _KEYS.get(match[0][2:])
                found += [(name, "")] if name else []
                text = text[match.end():]
                continue
            char, text = text[0], text[1:]
            if char == "\x1b":
                found.append(("escape", ""))
            elif char in _SINGLE:
                found.append((_SINGLE[char], ""))
            elif char.isprintable():
                found.append(("text", char))
        return found


# On a terminal


def _colours(environ: Mapping[str, str]) -> bool:
    return environ.get("TERM", "") not in PLAIN_TERMINALS and not environ.get("NO_COLOR")


class Shown:
    """The list on a terminal's second screen."""

    def __init__(self, terminal: Terminal, places: Places, environ: Mapping[str, str], notice: str = "",
                 ended: bool = False) -> None:
        self.terminal = terminal
        self.places = places
        self.colours = _colours(environ)
        self.environ = environ
        self.keys = Keys()
        self.ending: Optional[threading.Thread] = None
        self.results: list = []
        self.list = List(self._found(ended), time.time(), settings.leave_key(places), notice)
        self.list.ended = ended

    def run(self) -> Optional[str]:
        """Show the list until a session is chosen or it is left; the terminal is as before afterwards."""
        wake, wake_write = os.pipe()
        for handle in (wake, wake_write):
            os.set_blocking(handle, False)
        old_wake = signal.set_wakeup_fd(wake_write, warn_on_full_buffer=False)
        numbers = (signal.SIGWINCH, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP)
        old = {number: signal.signal(number, lambda *_: None) for number in numbers}
        try:
            self.terminal.raw()
            self.terminal.write(SECOND_SCREEN)
            return self._loop(wake)
        finally:
            self.terminal.pending = b""
            self.terminal.write(FIRST_SCREEN)
            self.terminal.drain()
            for number, handler in old.items():
                signal.signal(number, handler)
            signal.set_wakeup_fd(old_wake)
            os.close(wake)
            os.close(wake_write)

    def _loop(self, wake: int) -> Optional[str]:
        self._draw()
        again = time.monotonic() + LIST_EVERY
        showed_ended = self.list.ended
        while True:
            wait = ESCAPE_WAIT if self.keys.rest else max(0.0, again - time.monotonic())
            if self.ending is not None:
                wait = min(wait, ENDING_EVERY)
            writes = [self.terminal.output] if self.terminal.pending else []
            readable, writable, _ = select.select([self.terminal.input, wake], writes, [], wait)
            if writable:
                self.terminal.flush()
            if wake in readable:
                for number in os.read(wake, 100):
                    if number in (signal.SIGTERM, signal.SIGHUP):
                        raise Stopped(number)
            data = self.terminal.read() if self.terminal.input in readable else b""
            if self.terminal.gone:
                raise Stopped(signal.SIGHUP)
            for key, text in self.keys.feed(data, final=not data and bool(self.keys.rest)):
                if not self.list.press(key, text):
                    return self.list.opened
                if self.list.to_end:
                    self._end()
                if self.list.to_remove:
                    self._remove(self.list.to_remove)
                if self.list.ended != showed_ended:
                    showed_ended = self.list.ended
                    self._look_again()
            if self.ending is not None and not self.ending.is_alive():
                self._ended()
                again = 0.0
            if time.monotonic() >= again:
                self._look_again()
                again = time.monotonic() + LIST_EVERY
            self._draw()

    def _found(self, wants_ended: bool) -> Found:
        return ended(self.places) if wants_ended else running(self.places)

    def _look_again(self) -> None:
        self.list.update(self._found(self.list.ended), time.time())

    def _remove(self, session_id: str) -> None:
        self.list.to_remove = None
        try:
            records_mod.Records(self.places).remove(session_id, HOOK_LOCK_WAIT,
                                                    lambda record: not records_mod.is_live(record))
        except (records_mod.RecordError, OSError) as exc:
            self.list.notice = str(exc)
        self._look_again()

    def _end(self) -> None:
        """Ask about the sessions to end, or end them once that is agreed. The list stays alive meanwhile."""
        from . import ending

        entries = [entry for entry in self.list.found.entries if entry["id"] in self.list.to_end]
        held = [entry for entry in entries if not entry.get("reason")]
        if self.list.agreed:
            self.list.to_end, self.list.agreed = [], False
            self.list.notice = f"Ending {', '.join(str(entry.get('name')) for entry in held)} ..."
            self.ending = threading.Thread(target=lambda: self.results.extend(ending.end(self.places, held)),
                                           daemon=True)
            self.ending.start()
        elif self.ending is not None or not held:
            self.list.to_end = []
            self.list.notice = "" if self.ending is not None else entries[0]["reason"] if entries else ""
        else:
            self.list.question = ending.question(held, places_mod.store_path(self.environ))

    def _ended(self) -> None:
        done = [result.name for result in self.results if result.how != "failed"]
        self.list.notice = " ".join([f"Ended {', '.join(done)}."] * bool(done)
                                    + [f"{result.reason}." for result in self.results if result.how == "failed"])
        self.ending, self.results = None, []

    def _draw(self) -> None:
        # A terminal that does not keep up gets the next picture instead of a queue of old ones.
        if self.terminal.pending:
            return
        cols, rows, _, _ = self.terminal.size()
        *lines, last = [line.encode("utf-8", "replace") for line in self.list.lines(cols, rows, self.colours)]
        # Each line is cleared before its text: after a full one the cursor still stands on the last cell.
        self.terminal.write(b"\x1b[H" + b"".join(b"\x1b[K" + line + b"\r\n" for line in lines) + b"\x1b[J" + last)


def refusal(places: Places) -> Optional[str]:
    """Why the folders of the sessions may not be read, or None. A missing one only means no sessions."""
    for path in (places.state, places.runtime):
        fault = places_mod.privacy_fault(path)
        if fault:
            return f"{path} {fault}"
    return None
