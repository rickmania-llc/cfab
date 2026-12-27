"""The marked block in the login shell's start-up file: where it goes, putting it in and taking it out again."""

from __future__ import annotations

import os
import pwd
import re
import stat
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional

OPENING = b"# >>> cfab sessions >>>"
CLOSING = b"# <<< cfab sessions <<<"

ABSENT = "absent"
RIGHT = "right"
CHANGED = "changed"
DAMAGED = "damaged"


def login_shell(environ) -> str:
    """The name of the user's shell; the account's own entry answers where the environment is empty."""
    path = environ.get("SHELL")
    if not path:
        try:
            path = pwd.getpwuid(os.getuid()).pw_shell
        except KeyError:
            path = ""
    return os.path.basename(path)


def startup_file(home: Path, environ) -> Optional[Path]:
    """The file an interactive login shell of this user reads, or None for a shell without a line of ours."""
    shell = login_shell(environ)
    if shell == "bash":
        return home / ".bashrc"
    if shell == "zsh":
        return Path(environ.get("ZDOTDIR") or home) / ".zshrc"
    return None


def block(runtime: Path) -> bytes:
    path = re.sub(r'([\\"$`])', r"\\\1", str(runtime)) + "/shell.sh"
    return OPENING + b"\n" + f'[ -r "{path}" ] && . "{path}"'.encode("utf-8") + b"\n" + CLOSING + b"\n"


def _blocks(lines: list[bytes]) -> Optional[list[tuple[int, int]]]:
    """Each block as its first and last line, or None when a marker stands without its other half."""
    found, opened = [], None
    for number, line in enumerate(lines):
        mark = line.strip()
        if mark == OPENING and opened is None:
            opened = number
        elif mark == CLOSING and opened is not None:
            found.append((opened, number))
            opened = None
        elif mark in (OPENING, CLOSING):
            return None
    return found if opened is None else None


def _split(data: bytes) -> list[bytes]:
    return data.splitlines(keepends=True) if b"\r" not in data else re.findall(rb"[^\n]*\n|[^\n]+\Z", data)


def state(data: bytes, wanted: bytes) -> str:
    lines = _split(data)
    found = _blocks(lines)
    if found is None:
        return DAMAGED
    if not found:
        return ABSENT
    return RIGHT if [b"".join(lines[a:b + 1]) for a, b in found] == [wanted] else CHANGED


def with_block(data: bytes, wanted: bytes) -> tuple[bytes, bool]:
    """The file with the block in it once, and whether a missing last newline had to be added before it."""
    lines = _split(data)
    found = _blocks(lines) or []
    if found:
        for a, b in reversed(found[1:]):
            del lines[a:b + 1]
        a, b = found[0]
        lines[a:b + 1] = [wanted]
        return b"".join(lines), False
    bare = bool(data) and not data.endswith(b"\n")
    return data + (b"\n" if bare else b"") + wanted, bare


def without_block(data: bytes, newline_added: bool) -> bytes:
    lines = _split(data)
    found = _blocks(lines) or []
    last = bool(found) and found[-1][1] == len(lines) - 1
    for a, b in reversed(found):
        del lines[a:b + 1]
    left = b"".join(lines)
    # A line that was added below the block since then needs the newline above it.
    return left[:-1] if newline_added and last and left.endswith(b"\n") else left


def read(path: Path) -> Optional[bytes]:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def replace(path: Path, data: Optional[bytes]) -> None:
    """Swap the content in beside the file a link leads to, with its mode and owner; None takes the file away."""
    target = os.path.realpath(path)
    if data is None:
        os.unlink(target)
        return
    try:
        before = os.stat(target)
    except FileNotFoundError:
        before = None
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(target), prefix=f".{os.path.basename(target)}.")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            if before is None:
                os.fchmod(out.fileno(), 0o644)
            else:
                os.fchown(out.fileno(), before.st_uid, before.st_gid)
                os.fchmod(out.fileno(), stat.S_IMODE(before.st_mode))
            os.fsync(out.fileno())
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


class Change(NamedTuple):
    """What happens to one start-up file, and what the setup record says about the line afterwards."""

    status: str
    entry: Optional[dict] = None
    path: Optional[Path] = None
    writes: bool = False
    data: Optional[bytes] = None
    warnings: tuple = ()
    notes: tuple = ()
    before: Optional["Change"] = None


def _removal(entry: dict, status: str, answer: Optional[dict]) -> Change:
    path = Path(entry["file"])
    data = read(path)
    found = ABSENT if data is None else state(data, b"")
    if found == ABSENT:
        return Change(status, answer, path)
    if found == DAMAGED:
        return Change("damaged", answer, path, warnings=(_damaged(path),))
    left: Optional[bytes] = without_block(data or b"", bool(entry.get("newline_added")))
    if not left and entry.get("created"):
        left = None
    return Change(status, answer, path, True, left)


def _damaged(path: Path) -> str:
    return (f"{path} holds only one of the two markers of the cfab sessions block; it was left alone. "
            "Take the block's lines out by hand, then run cfab sessions on")


def _no_line_for(environ) -> str:
    return (f"the helper has no start-up line for the shell '{login_shell(environ)}', only for bash and zsh; "
            "no start-up file was changed")


def removal(entry: Optional[dict]) -> Change:
    """Take the block out of the file the record names."""
    return _removal(entry, "removed", None) if entry and entry.get("file") else Change("absent")


def planned(home: Path, environ, runtime: Path, entry: Optional[dict], choice: Optional[str]) -> Change:
    """What a setup does with the line: *choice* is "add", "skip" or None, and *entry* is what the record says."""
    entry = entry or {}
    recorded = Path(entry["file"]) if entry.get("file") else None
    current = startup_file(home, environ)
    if choice == "skip" or (choice is None and entry.get("answer") == "no"):
        if choice is None:
            return Change("skipped", entry)
        there = entry if recorded else {"file": str(current)} if current else None
        change = _removal(there, "skipped", {"answer": "no"}) if there else Change("skipped", {"answer": "no"})
        return change._replace(status="removed") if change.writes else change
    if choice is None and entry.get("answer") != "yes" and not recorded:
        return Change("not_asked", notes=(
            "new terminals do not hold their agent sessions yet; turn that on with: cfab sessions on" if current else
            _no_line_for(environ),))
    path = current if choice == "add" else recorded
    if path is None:
        return Change("no_line_for_shell", entry or None, notes=(_no_line_for(environ),))
    data, wanted = read(path), block(runtime)
    found = ABSENT if data is None else state(data, wanted)
    same_file = recorded == path
    # A user who changed shells gets the line in the new shell's file, and none is left behind in the old one.
    before = _removal(entry, "removed", None) if recorded and not same_file else None
    kept = {"answer": "yes", "file": str(path), "created": bool(same_file and entry.get("created")),
            "newline_added": bool(same_file and entry.get("newline_added"))}
    if found == DAMAGED:
        return Change("damaged", entry or None, path, warnings=(_damaged(path),))
    if found == RIGHT:
        return Change("present", kept, path, before=before)
    if choice is None:
        # The user's own change counts as an answer taken back: nothing is written, and the next terminal asks again.
        if found == ABSENT:
            return Change("missing", None, path, notes=(
                f"the line of cfab sessions is no longer in {path}; put it back with: cfab sessions on",))
        return Change("changed", {key: value for key, value in entry.items() if key != "answer"}, path, notes=(
            f"the line of cfab sessions in {path} is not as it was added; put it right with: cfab sessions on",))
    content, newline = with_block(data or b"", wanted)
    if found == ABSENT:
        kept.update(created=data is None, newline_added=newline)
    return Change("added" if found == ABSENT else "repaired", kept, path, True, content, before=before)


def difference(runtime: Path, entry: Optional[dict]) -> Optional[str]:
    """How the line differs from what the user said yes to, in the words of the check."""
    if not entry or entry.get("answer") != "yes" or not entry.get("file"):
        return None
    try:
        data = read(Path(entry["file"]))
    except OSError:
        return "unchecked"
    found = ABSENT if data is None else state(data, block(runtime))
    return {ABSENT: "missing", RIGHT: None}.get(found, "modified")
