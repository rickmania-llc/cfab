"""scrub.py — a runner's output without the credentials it typed.

A test runner writes every typed value in plain text into its log, its
report and its page snapshots when a step fails. The tester reads that text
only through this filter, in the Bash call that sourced the credentials
file: the names come from the file, the values from the environment, where
the shell has already resolved quotes and escapes. The file is read as the
shell reads it, and anything but plain assignments is refused, because a
value this filter does not know about would pass through unnoticed.
Everything works on bytes, so output in any encoding passes through
unchanged.
"""

from __future__ import annotations

import base64
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import BinaryIO, TextIO

MIN_LENGTH = 4
BYTE_ORDER_MARK = b"\xef\xbb\xbf"
HTML_NAMES = {"<": "lt", ">": "gt", '"': "quot", "'": "apos", "&": "amp"}
WHITESPACE = {" ": rb"\+", "\n": rb"\\+n", "\r": rb"\\+r", "\t": rb"\\+t"}
_GAP = re.compile(rb"(?:[\s;]|#[^\n]*)*")
_ASSIGNMENT = re.compile(
    rb"""(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)=
    ((?: \$'(?:\\.|[^'\\])*' | '[^']*' | "(?:\\.|[^"\\])*" | \\. | \$(?!') | [^\s;&|<>'"\\$] )*)
    (?=[\s;]|\Z)""", re.VERBOSE | re.DOTALL)
_BASE64 = re.compile(rb"[A-Za-z0-9+/]{6,}={0,2}")


def _assignments(data: bytes) -> tuple[list[tuple[int, bytes, bytes]], int | None]:
    """Each assignment as (line, name, value as written, outer quotes stripped), and the first line that is not one."""
    data = data.removeprefix(BYTE_ORDER_MARK)
    found = []
    position = _GAP.match(data).end()
    while position < len(data):
        line = data.count(b"\n", 0, position) + 1
        match = _ASSIGNMENT.match(data, position)
        if match is None:
            return found, line
        value = match.group(2)
        if len(value) >= 2 and value[:1] == value[-1:] and value[:1] in (b"'", b'"'):
            value = value[1:-1]
        found.append((line, match.group(1), value))
        position = _GAP.match(data, match.end()).end()
    return found, None


def _spelling(run: str) -> bytes:
    """Every way an encoder writes one character, or one run of backslashes, whose length grows with each escaping."""
    char = run[0]
    raw = char.encode("utf-8", errors="surrogateescape")
    units = char.encode("utf-16-be", errors="surrogatepass").hex(" ", 2).split()
    entity = f"#0*{ord(char)}|#x0*{ord(char):x}" + (f"|{HTML_NAMES[char]}" if char in HTML_NAMES else "")
    encoded = [
        "".join(f"%(?:25)*{byte:02x}" for byte in raw).encode(),
        "".join(rf"\\+u{unit}" for unit in units).encode(),
        f"&(?:amp;)*(?:{entity});".encode(),
    ]
    if char == "\\":
        return rb"(?:\\{%d,}|(?i:%s){%d})" % (len(run), b"|".join(encoded), len(run))
    if char in WHITESPACE:
        encoded.append(WHITESPACE[char])
    if char == "&":
        encoded.append(rb"&(?:amp;)*")
    escape = rb"\\*" if char.isascii() and char.isprintable() and not char.isalnum() and char != " " else b""
    return b"(?:" + escape + re.escape(raw) + b"|(?i:" + b"|".join(encoded) + b"))"


def _pattern(value: bytes) -> bytes:
    """A match never starts inside a run of backslashes, where trying every position takes quadratic time."""
    text = value.decode("utf-8", errors="surrogateescape")
    return rb"(?:(?<!\\)|(?!\\))" + b"".join(_spelling(run) for run in re.findall(r"\\+|[^\\]", text))


def _values(value: bytes) -> list[bytes]:
    """The value and each of its lines, because a runner prints a long value line by line."""
    parts = [value, value.rstrip(b"\r"), *(line.strip() for line in value.splitlines())]
    return [part for part in parts if len(part.decode("utf-8", errors="surrogateescape")) >= MIN_LENGTH]


def _held_in_base64(run: bytes, values: list[bytes]) -> bytes | None:
    """Text glued to the front of an encoded value moves its start, so all four alignments are tried."""
    for start in range(4):
        text = run.rstrip(b"=")[start:]
        decoded = base64.b64decode(text[:len(text) - (len(text) % 4 == 1)] + b"==")
        held = next((value for value in values if value in decoded), None)
        if held is not None:
            return held
    return None


def _replace(data: bytes, names: dict[bytes, bytes]) -> bytes:
    """One pass, longest first, so a value inside a longer one, or inside a placeholder, is never replaced alone."""
    if not names:
        return data
    values = sorted(names, key=len, reverse=True)
    pattern = re.compile(b"|".join(b"(" + _pattern(value) + b")" for value in values))

    def placeholder(value: bytes) -> bytes:
        return b"[" + names[value] + b"]"

    def decoded(run: re.Match[bytes]) -> bytes:
        held = _held_in_base64(run.group(0), values)
        return run.group(0) if held is None else placeholder(held)

    pieces, position = [], 0
    for match in pattern.finditer(data):
        pieces += [_BASE64.sub(decoded, data[position:match.start()]), placeholder(values[match.lastindex - 1])]
        position = match.end()
    return b"".join([*pieces, _BASE64.sub(decoded, data[position:])])


def scrub_stream(
    credentials: Path | str, source: BinaryIO, target: BinaryIO, errors: TextIO, environ: Mapping[bytes, bytes]
) -> int:
    """An error gives a line number, never a name: text read from the file may itself be a secret."""

    def refuse(reason: str) -> int:
        print(f"scrub: {reason}; nothing was passed through", file=errors)
        return 1

    try:
        assignments, unread = _assignments(Path(credentials).read_bytes())
    except OSError:
        return refuse("the credentials file cannot be read")
    if unread is not None:
        return refuse(f"line {unread} of the credentials file is not a plain NAME=value assignment")
    if not assignments:
        return refuse("the credentials file assigns no name")
    names: dict[bytes, bytes] = {}
    for line, name, written in assignments:
        if name not in environ:
            return refuse(f"the name on line {line} of the credentials file is not in the environment; "
                          "source the file first")
        for value in (*_values(environ[name]), *_values(written)):
            names.setdefault(value, name)
    target.write(_replace(source.read(), names))
    target.flush()
    return 0


def main(credentials: Path | str) -> int:
    return scrub_stream(credentials, sys.stdin.buffer, sys.stdout.buffer, sys.stderr, os.environb)
