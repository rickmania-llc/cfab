"""Frames, the opening of a connection, versions and the private socket."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
from pathlib import Path

import pytest

from cfab_cli.sessionlib import places, procs, wire
from tests.session_lab import SESSIONS_DIR, wait_for

FIXTURE = Path(__file__).parent / "fixtures" / "sessions_protocol_1.json"
HELLO = {"t": "hello", "proto": 1, "min_proto": 1, "client": "terminal", "version": "1.0", "role": "drive",
         "cols": 120, "rows": 40, "px": [1200, 800], "history": True, "any_size": False, "facts": {}}
STATUS = {"state": "idle", "kind": None, "report": None, "source": "none", "since": "2026-12-26T10:00:00Z"}


def framed(value) -> bytes:
    payload = value if isinstance(value, bytes) else json.dumps(value).encode()
    return b"J" + len(payload).to_bytes(4, "big") + payload


def opened(role="drive", now=0.0):
    end = wire.HelperEnd(now)
    assert end.feed(framed({**HELLO, "role": role}), now)[0][0] == "hello"
    return end


def test_R4_T1_the_form_of_a_frame():
    assert wire.frame("K", b"hi") == bytes.fromhex("4B 00 00 00 02 68 69")


def test_R4_T2_frames_cut_anywhere():
    frames = [("J", b'{"t": "x"}'), ("O", b"out"), ("K", b"key"), ("P", b"\x1b[I"), ("A", b"\x1b[0n")]
    whole = b"".join(wire.frame(*each) for each in frames)
    for cut in range(len(whole) + 1):
        decoder = wire.Decoder()
        assert decoder.feed(whole[:cut]) + decoder.feed(whole[cut:]) == frames
    decoder = wire.Decoder()
    assert [each for byte in whole for each in decoder.feed(bytes([byte]))] == frames


def test_R4_T3_two_frames_in_one_read():
    assert wire.Decoder().feed(wire.frame("K", b"a") + wire.frame("K", b"b")) == [("K", b"a"), ("K", b"b")]


def test_R4_T4_an_empty_payload():
    assert wire.Decoder().feed(wire.frame("O", b"") + wire.frame("O", b"x")) == [("O", b""), ("O", b"x")]


def test_R4_T5_the_largest_payload():
    payload = b"k" * 1048576
    assert wire.Decoder().feed(wire.frame("K", payload)) == [("K", payload)]


def test_R4_T6_one_byte_too_many_ends_only_that_connection():
    a, b = opened(), opened()
    assert a.feed(b"K" + (1048577).to_bytes(4, "big"), 0) == []
    assert a.closed and not b.closed
    assert b.feed(wire.frame("K", b"y"), 0) == [("K", b"y")]


def test_R4_T7_an_unknown_type_is_skipped():
    end = opened()
    assert end.feed(b"Z\0\0\0\x0a0123456789" + wire.frame("K", b"a"), 0) == [("K", b"a")]
    assert not end.closed


def test_R4_T8_the_welcome():
    end = opened()
    sent = end.welcome(session="3f9a1c0b7d2e4f68", agent="claude", version="1.0", cols=120, rows=40, registered=True,
                       status=STATUS)
    (kind, payload), = wire.Decoder().feed(sent)
    assert kind == "J"
    assert json.loads(payload) == {"t": "welcome", "proto": 1, "session": "3f9a1c0b7d2e4f68", "agent": "claude",
                                   "version": "1.0", "features": [], "cols": 120, "rows": 40, "registered": True,
                                   "status": STATUS}


def test_R4_T9_a_silent_connection():
    end = wire.HelperEnd(100.0)
    assert not end.late(101.9)
    assert end.late(102.0) and end.closed
    assert not opened(now=100.0).late(200.0)


@pytest.mark.parametrize("first", [wire.frame("K", b"y"), framed(b"{broken"), framed([1]),
                                   framed({key: value for key, value in HELLO.items() if key != "proto"}),
                                   framed({**HELLO, "role": "admin"}), framed({**HELLO, "cols": "wide"})])
def test_R4_T10_an_invalid_first_frame(first):
    end = wire.HelperEnd(0)
    assert end.feed(first + wire.frame("K", b"y"), 0) == []
    assert end.closed and end.refusal is None


def test_R4_T11_a_second_hello_changes_nothing():
    end = opened("watch")
    assert end.feed(framed(HELLO), 0) == []
    assert end.role == "watch" and not end.closed


@pytest.mark.parametrize("own, other", [((1, 1), (2, 1)), ((2, 1), (1, 1))])
def test_R4_T12_the_lower_protocol_is_used(own, other):
    end = wire.HelperEnd(0, own=own)
    assert end.feed(framed({**HELLO, "proto": other[0], "min_proto": other[1]}), 0)
    assert end.proto == 1 and end.refusal is None


def test_R4_T13_no_common_protocol():
    end = wire.HelperEnd(0)
    assert end.feed(framed({**HELLO, "proto": 3, "min_proto": 2}), 0) == []
    assert end.closed
    (_kind, payload), = wire.Decoder().feed(end.refusal)
    message = json.loads(payload)
    assert (message["t"], message["reason"], message["proto"], message["min_proto"]) == ("refuse", "proto", 1, 1)
    assert "1" in message["message"] and "3" in message["message"]


def test_R4_T13_a_window_reads_the_refusal():
    window = wire.WindowEnd()
    assert window.feed(framed({"t": "refuse", "reason": "proto", "message": "no", "proto": 1, "min_proto": 1})) == []
    assert window.closed and window.refused["message"] == "no"


def _open_window():
    window = wire.WindowEnd()
    window.feed(framed({"t": "welcome", "proto": 1, "session": "s"}))
    return window


@pytest.mark.parametrize("make", [opened, _open_window])
def test_R4_T14_unknown_messages_and_fields(make):
    end = make()
    feed = (lambda data: end.feed(data, 0)) if make is opened else end.feed
    items = feed(framed({"t": "sparkle"}) + framed({"t": "size", "cols": 90, "rows": 20, "zoom": 2}))
    (kind, message), = items
    assert kind == "J" and wire.size_of(message) == (90, 20)
    assert not end.closed


def test_R4_T15_features_are_optional():
    assert _open_window().welcome["features"] == []
    window = wire.WindowEnd()
    window.feed(framed({"t": "welcome", "proto": 1, "session": "s", "features": ["teleport"]}))
    assert window.welcome["features"] == ["teleport"] and not window.closed


@pytest.fixture
def listening(monkeypatch):
    spot = places.resolve()
    places.prepare(spot)
    path = spot.socket("3f9a1c0b7d2e4f68")
    server = wire.listen(path)
    yield server, path
    server.close()


def _foreign(monkeypatch, uid_of, listening):
    server, path = listening
    monkeypatch.setattr(procs, "peer_uid", uid_of)
    client = socket.socket(socket.AF_UNIX)
    client.connect(path)
    client.sendall(framed(HELLO))
    reads = []
    real = socket.socket.recv
    monkeypatch.setattr(socket.socket, "recv", lambda self, *args: reads.append(1) or real(self, *args))
    assert wire.accept(server) is None
    assert reads == []
    monkeypatch.undo()
    client.settimeout(5)
    try:
        assert client.recv(100) == b""
    except ConnectionResetError:
        pass
    client.close()


def test_R4_T16_another_user_gets_no_byte(monkeypatch, listening):
    _foreign(monkeypatch, lambda _connection: os.getuid() + 1, listening)


def test_R4_T17_an_unknown_user_is_refused(monkeypatch, listening):
    def fails(_connection):
        raise OSError("no answer")
    _foreign(monkeypatch, fails, listening)


def test_R4_T18_the_socket_is_private():
    spot = places.resolve()
    old = os.umask(0)
    try:
        places.prepare(spot)
        server = wire.listen(spot.socket("3f9a1c0b7d2e4f68"))
        assert os.umask(0) == 0
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(server.getsockname()).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(os.path.dirname(server.getsockname())).st_mode) == 0o700
    server.close()


def test_R4_T19_a_dead_helpers_socket_is_replaced():
    spot = places.resolve()
    places.prepare(spot)
    path = spot.socket("3f9a1c0b7d2e4f68")
    wire.listen(path).close()
    assert os.path.exists(path)
    server = wire.listen(path)
    client = socket.socket(socket.AF_UNIX)
    client.connect(path)
    accepted = wire.accept(server)
    assert accepted is not None
    with pytest.raises(places.CannotStart):
        wire.listen(path)
    for each in (client, accepted, server):
        each.close()


def test_R4_T20_a_socket_that_cannot_be_made(tmp_path):
    with pytest.raises(places.CannotStart, match="109"):
        wire.listen("/tmp/" + "x" * 104)
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o500)
    with pytest.raises(places.CannotStart, match="socket"):
        wire.listen(str(closed / "x.sock"))


def stored_frames(name):
    return json.loads(FIXTURE.read_text(encoding="utf-8"))[name]


def test_R4_T21_the_stored_conversation_decodes():
    for name in ("window", "control", "refused"):
        for each in stored_frames(name):
            payload = each["payload"].encode()
            raw = each["type"].encode() + each["length"].to_bytes(4, "big") + payload
            assert wire.Decoder().feed(raw) == [(each["type"], payload)]
            sender = "helper" if each["from"] == "helper" else "window"
            assert wire.FRAMES[each["type"]] in (sender, "both")
            if each["type"] == "J":
                message = json.loads(payload)
                names = {(message["t"], each["from"]), (message["t"], sender)}
                assert names & set(wire.MESSAGES), message


def _table(heading):
    text = (SESSIONS_DIR / "README.md").read_text(encoding="utf-8")
    section = text.split(heading, 1)[1].split("\n#", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| `") and not line.startswith("| `t` ")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


def test_R4_T22_document_and_code_agree():
    documented = {(re.findall(r"`(\w)`", row[0])[0], row[1]) for row in _table("### Frames")}
    assert documented == {(kind, {"both": "both", "helper": "helper → window", "window": "window → helper"}[sender])
                          for kind, sender in wire.FRAMES.items()}
    named = {(name, row[1]) for row in _table("### Messages") for name in re.findall(r"`(\w+)`", row[0])}
    assert named == set(wire.MESSAGES)


def test_R4_T23_no_message_ties_a_window_to_the_computer():
    for (name, sender), fields in wire.MESSAGES.items():
        # News of the agent's work names the files it touched. The other side only shows them.
        for field in set(fields) - ({"file", "files"} if name in ("work", "files") else set()):
            assert not re.search(r"pid|fd|path|folder|socket|file", field), (name, sender, field)
    with pytest.raises(KeyError):
        wire.message("size", "window", pid=1)


def test_messages_that_are_not_text_or_sizes_are_refused():
    assert wire.size_of({"cols": 0, "rows": 3}) is None
    assert wire.size_of({"cols": True, "rows": 3}) is None
    assert wire.size_of({"cols": 70000, "rows": 3}) is None
    assert wire.pixels_of({"px": [100, 200]}) == (100, 200)
    assert wire.pixels_of({"px": ["a", 2]}) == (0, 0) == wire.pixels_of({})


def test_R4_focus_in_a_frame_of_answers(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    before = len(session_lab.agent_bytes(held.pid, "in"))
    held.first.send("P", b"\x1b[O")
    wait_for(lambda: session_lab.agent_bytes(held.pid, "in")[before:] == b"\x1b[O")
    held.first.send("P", b"\x1b[I")
    wait_for(lambda: session_lab.agent_bytes(held.pid, "in")[before:] == b"\x1b[O\x1b[I")
