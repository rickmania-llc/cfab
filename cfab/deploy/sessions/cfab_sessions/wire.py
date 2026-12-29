"""The messages between a window and a helper: frames, the opening, versions and the private socket."""

from __future__ import annotations

import json
import os
import socket
from typing import Optional

from . import HELLO_WAIT, MIN_PROTO, PROTO, SOCKET_PROBE_WAIT, procs, product_version
from .places import CannotStart, check_socket_path

LARGEST = 1024 * 1024
HEADER = 5
LARGEST_SIDE = 65535
ROLES = ("drive", "watch", "control")

# Who sends each type of frame.
FRAMES = {"J": "both", "O": "helper", "K": "window", "P": "window", "A": "window"}

# Every message by its name and sender, with the fields it may have besides its name.
MESSAGES: dict[tuple[str, str], tuple[str, ...]] = {
    ("hello", "window"): ("proto", "min_proto", "client", "version", "role", "cols", "rows", "px", "history",
                          "any_size", "facts"),
    ("size", "window"): ("cols", "rows", "px"),
    ("facts", "window"): ("facts", "complete"),
    ("focus", "window"): ("focus",),
    ("pause", "window"): (),
    ("resume", "window"): (),
    ("take_control", "window"): (),
    ("leave", "window"): (),
    ("event", "control"): ("event", "conversation", "source"),
    ("record_changed", "control"): (),
    ("list_requested", "control"): (),
    ("info", "control"): (),
    ("end", "control"): ("by",),
    ("follow", "control"): (),
    ("request", "control"): ("request", "kind", "tool", "input", "of", "conversation"),
    ("work", "control"): ("event", "of", "tool", "input", "file", "background"),
    ("answer", "control"): ("request", "answer"),
    ("files", "control"): (),
    ("reply", "control"): ("reply", "text"),
    ("welcome", "helper"): ("proto", "session", "agent", "version", "features", "cols", "rows", "registered",
                            "status"),
    ("refuse", "helper"): ("reason", "message", "proto", "min_proto"),
    ("size", "helper"): ("cols", "rows"),
    ("parked", "helper"): ("cols", "rows"),
    ("unparked", "helper"): (),
    ("status", "helper"): ("status",),
    ("windows", "helper"): ("open", "last_input_at"),
    ("ask", "helper"): ("kind", "text"),
    ("open_list", "helper"): (),
    ("suspend", "helper"): (),
    ("notice", "helper"): ("text",),
    ("exit", "helper"): ("code", "signal", "how"),
    ("list_opened", "helper"): ("opened",),
    ("info", "helper"): ("status", "windows", "cols", "rows", "conversation", "registered"),
    ("ending", "helper"): (),
    ("held", "helper"): ("request",),
    ("decision", "helper"): ("request", "answer"),
    ("files", "helper"): ("files", "since"),
    ("answered", "helper"): ("id", "is_sent", "why"),
    ("live", "helper"): ("status", "requests", "agents", "at", "last_input_at"),
}
_FROM_WINDOWS = {name for name, sender in MESSAGES if sender != "helper"}
_FROM_HELPERS = {name for name, sender in MESSAGES if sender == "helper"}


def frame(kind: str, payload: bytes) -> bytes:
    return kind.encode("ascii") + len(payload).to_bytes(4, "big") + payload


def message(name: str, sender: str, **fields: object) -> bytes:
    """A message as a frame. A field the contract does not name is a mistake here, not something to send."""
    allowed = MESSAGES[name, sender]
    for field in fields:
        if field not in allowed:
            raise KeyError(field)
    return frame("J", json.dumps({"t": name, **fields}).encode("ascii"))


def size_of(fields: dict) -> Optional[tuple[int, int]]:
    """The columns and rows a message names, or None when they are no terminal's size."""
    sides = (fields.get("cols"), fields.get("rows"))
    if all(type(side) is int and 0 < side <= LARGEST_SIDE for side in sides):
        return sides  # type: ignore[return-value]
    return None


def pixels_of(fields: dict) -> tuple[int, int]:
    given = fields.get("px")
    if isinstance(given, list) and len(given) == 2 and all(type(side) is int and 0 <= side <= LARGEST_SIDE
                                                           for side in given):
        return given[0], given[1]
    return 0, 0


class Decoder:
    """Turns bytes into frames, however they were cut. ``broken`` is set by a length nobody may send."""

    def __init__(self) -> None:
        self.broken = False
        self._held = bytearray()
        self._skip = 0

    def feed(self, data: bytes) -> list[tuple[str, bytes]]:
        if self.broken:
            return []
        self._held += data
        found: list[tuple[str, bytes]] = []
        position = 0
        while True:
            if self._skip:
                step = min(self._skip, len(self._held) - position)
                self._skip -= step
                position += step
                if self._skip:
                    break
            if len(self._held) - position < HEADER:
                break
            kind = chr(self._held[position])
            length = int.from_bytes(self._held[position + 1:position + HEADER], "big")
            if length > LARGEST:
                self.broken = True
                break
            if kind not in FRAMES:
                position += HEADER
                self._skip = length
                continue
            if len(self._held) - position < HEADER + length:
                break
            start = position + HEADER
            position = start + length
            found.append((kind, bytes(self._held[start:position])))
        del self._held[:position]
        return found


def _parse(payload: bytes) -> Optional[dict]:
    try:
        found = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("t"), str) else None


def common_protocol(own: tuple[int, int], other: tuple[int, int]) -> Optional[int]:
    """The lower of the two numbers, when neither side has given it up."""
    lower = min(own[0], other[0])
    return lower if lower >= max(own[1], other[1]) else None


def read_hello(payload: bytes) -> Optional[dict]:
    """A valid opening message with its defaults filled in, or None."""
    found = _parse(payload)
    if found is None or found["t"] != "hello" or found.get("role") not in ROLES:
        return None
    if type(found.get("proto")) is not int or type(found.get("min_proto", found["proto"])) is not int:
        return None
    if found["role"] != "control" and size_of(found) is None:
        return None
    facts = found.get("facts")
    return {**found, "min_proto": found.get("min_proto", found["proto"]), "px": list(pixels_of(found)),
            "history": found.get("history") is True, "any_size": found.get("any_size") is True,
            "facts": facts if isinstance(facts, dict) else {}}


class HelperEnd:
    """The helper's side of one connection: the opening rules, then what the other side sends."""

    def __init__(self, now: float, own: tuple[int, int] = (PROTO, MIN_PROTO)) -> None:
        self.own = own
        self.hello: Optional[dict] = None
        self.proto = 0
        self.closed = False
        self.refusal: Optional[bytes] = None
        self.deadline = now + HELLO_WAIT
        self._decoder = Decoder()

    @property
    def role(self) -> Optional[str]:
        return self.hello["role"] if self.hello else None

    def late(self, now: float) -> bool:
        if self.hello is None and now >= self.deadline:
            self.closed = True
        return self.closed

    def feed(self, data: bytes, now: float) -> list[tuple[str, object]]:
        """What arrived: first the hello, then messages as objects and everything else as bytes."""
        found: list[tuple[str, object]] = []
        for kind, payload in self._decoder.feed(data):
            if self.closed:
                break
            if self.hello is None:
                if self._open(kind, payload):
                    found.append(("hello", self.hello))
            elif kind == "J":
                message_ = _parse(payload)
                if message_ and message_["t"] in _FROM_WINDOWS and message_["t"] != "hello":
                    found.append((kind, message_))
            elif kind != "O":
                found.append((kind, payload))
        if self._decoder.broken:
            self.closed = True
        return found

    def _open(self, kind: str, payload: bytes) -> bool:
        hello = read_hello(payload) if kind == "J" else None
        if hello is None:
            self.closed = True
            return False
        proto = common_protocol(self.own, (hello["proto"], hello["min_proto"]))
        if proto is None:
            self.closed = True
            self.refusal = message(
                "refuse", "helper", reason="proto", proto=self.own[0], min_proto=self.own[1],
                message=f"this session speaks protocol {_span(self.own)}, and the window speaks "
                        f"{_span((hello['proto'], hello['min_proto']))}")
            return False
        self.hello, self.proto = hello, proto
        return True

    def welcome(self, features: tuple[str, ...] = (), **fields: object) -> bytes:
        return message("welcome", "helper", proto=self.proto, features=list(features), **fields)


def _span(versions: tuple[int, int]) -> str:
    highest, lowest = versions
    return str(highest) if highest == lowest else f"{lowest} to {highest}"


class WindowEnd:
    """The other side of a connection: the welcome or the refusal, then what the helper sends."""

    def __init__(self) -> None:
        self.welcome: Optional[dict] = None
        self.refused: Optional[dict] = None
        self.closed = False
        self._decoder = Decoder()

    def feed(self, data: bytes) -> list[tuple[str, object]]:
        found: list[tuple[str, object]] = []
        for kind, payload in self._decoder.feed(data):
            message_ = _parse(payload) if kind == "J" else None
            if self.welcome is None:
                if message_ and message_["t"] == "welcome":
                    features = message_.get("features")
                    self.welcome = {**message_, "features": features if isinstance(features, list) else []}
                elif message_ and message_["t"] == "refuse":
                    self.refused = message_
                    self.closed = True
                    break
            elif kind == "J":
                if message_ and message_["t"] in _FROM_HELPERS:
                    found.append((kind, message_))
            elif kind == "O":
                found.append((kind, payload))
        if self._decoder.broken:
            self.closed = True
        return found


def hello(role: str, client: str, version: str, **fields: object) -> bytes:
    return message("hello", "window", proto=PROTO, min_proto=MIN_PROTO, client=client, version=version, role=role,
                   **fields)


def command(path: str, timeout: float, *messages: bytes) -> Optional[socket.socket]:
    """Open a control connection and send *messages*. None when nobody is there to take them."""
    try:
        connection = connect(path, timeout)
    except OSError:
        return None
    try:
        connection.sendall(hello("control", "hook", product_version()) + b"".join(messages))
    except OSError:
        connection.close()
        return None
    return connection


def listen(path: str) -> socket.socket:
    """Open a session's private socket. A file a dead helper left there is replaced, a live one is not."""
    check_socket_path(path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        if os.path.lexists(path):
            _remove_dead(path)
        old = os.umask(0o177)
        try:
            server.bind(path)
        finally:
            os.umask(old)
        server.listen(16)
        server.setblocking(False)
    except OSError as exc:
        server.close()
        raise CannotStart(f"the socket cannot be made ({exc.strerror or exc})") from None
    return server


def _remove_dead(path: str) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(SOCKET_PROBE_WAIT)
        try:
            probe.connect(path)
        except (ConnectionRefusedError, FileNotFoundError):
            os.unlink(path)


def accept(server: socket.socket) -> Optional[socket.socket]:
    """The next connection, after its user was checked and before anything is read from it."""
    try:
        connection, _ = server.accept()
    except (BlockingIOError, ConnectionAbortedError, InterruptedError):
        return None
    try:
        allowed = procs.peer_uid(connection) == os.getuid()
    except OSError:
        allowed = False
    if not allowed:
        connection.close()
        return None
    connection.setblocking(False)
    return connection


def connect(path: str, timeout: float) -> socket.socket:
    """A connection to a helper of the same user; a socket somebody else serves is refused."""
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(timeout)
        connection.connect(path)
        if procs.peer_uid(connection) != os.getuid():
            raise PermissionError("the socket belongs to another user")
    except OSError:
        connection.close()
        raise
    return connection
