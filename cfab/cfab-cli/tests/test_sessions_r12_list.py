"""The list of sessions: what is in it, how it looks, how it is moved through, and its three outputs."""

from __future__ import annotations

import json
import os
import re
import signal
import time
from pathlib import Path

import pytest

from cfab_cli.engine import store_gate
from cfab_cli.sessionlib import listing, places, procs, records
from tests.session_lab import PYTHON, SESSIONS_DIR, wait_for
from tests.test_sessions_r18_end import stored

NOW = 1_800_000_000


def stamp(ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - ago))


def entry(name="planner: stock-alerts", state="idle", ago=60, *, kind=None, title=None, connection="held", windows=1,
          memory=0, session_id=None, **changes):
    """One row of the list, without a process behind it."""
    record = records.new_record(session_id or records.new_id(), {"name": "claude", "pid": 1, "start": 1, "boot": "b"},
                                "/work", connection=connection, windows=windows)
    record.update(name=name, status={"state": state, "kind": kind, "report": None, "source": "agent",
                                     "since": stamp(ago)}, memory_bytes=memory, same_conversation=[], **changes)
    if title:
        record["link"] = {"kind": "feature", "epic": "store-ops", "feature": "stock-alerts", "title": title}
    return record


def opened(*entries, unreadable=0):
    return listing.List(listing.Found(list(entries), unreadable), NOW)


def running(lab):
    return listing.running(lab.places).entries


def put(lab, name="claude: shop", state="idle", ago=60, *, connection="held", kind=None, windows=0, **changes):
    """A stored record of a session that runs: this test's own process stands for it."""
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))
    status = {"state": state, "kind": kind, "report": None, "source": "agent", "since": since}
    return stored(lab, connection, alive=True, name=name, status=status, windows={"open": windows}, **changes)


def test_R12_T1_the_order(session_lab):
    for name, *facts in (("working", "working", 30), ("idle 1m", "idle", 60), ("idle 2h", "idle", 7200),
                         ("waiting 1m", "waiting", 60), ("waiting 10m", "waiting", 600)):
        put(session_lab, name, *facts)
    put(session_lab, "not connected", "unknown", connection="not_connected")
    assert [each["name"] for each in running(session_lab)] == [
        "waiting 10m", "waiting 1m", "working", "idle 1m", "idle 2h", "not connected"]


def test_R12_T2_every_column():
    row = opened(entry(state="waiting", kind="permission", ago=240, title="Stock Alerts", memory=160 * 2 ** 20,
                       type="planner")).lines(160, 24)[2]
    columns = re.split(r"\s{2,}", row.removeprefix("> ").strip())
    assert columns == ["planner: stock-alerts", "planner", "claude", "Stock Alerts", "waiting: permission 4m",
                       "160 MB", "open"]


@pytest.mark.parametrize("state", ["working", "idle"])
def test_R12_T3_durations(state):
    shown = [listing.cells(entry(state=state, ago=ago), NOW)["status"] for ago in (12, 59, 60, 59 * 60, 3600, 7200)]
    assert shown == [f"{state} {each}" for each in ("12s", "59s", "1m", "59m", "1h", "2h")]


def test_R12_T4_no_window():
    assert listing.cells(entry(windows=0), NOW)["window"] == "none"


def fake_proc(tmp_path, monkeypatch, *processes):
    """A process folder with (pid, parent, share in MiB, resident size in MiB); None for a file that is missing."""
    for pid, parent, share, resident in processes:
        folder = tmp_path / str(pid)
        folder.mkdir()
        (folder / "stat").write_text(f"{pid} (a b) S {parent} " + "0 " * 48)
        if share is not None:
            (folder / "smaps_rollup").write_text(f"0-1 ---p 0 00:00 0 [rollup]\nRss: 999999 kB\nPss: {share * 1024} kB\n")
        if resident is not None:
            (folder / "status").write_text(f"Name:\tx\nVmRSS:\t{resident * 1024} kB\n")
    monkeypatch.setattr(procs, "PROC", str(tmp_path))


def test_R12_T5_memory_by_share(tmp_path, monkeypatch):
    fake_proc(tmp_path, monkeypatch, (10, 1, 100, 500), (11, 10, 50, 500), (12, 11, 10, 500), (13, 1, 7, 500))
    assert procs.tree_memory([10]) == [160 * 2 ** 20]


def test_R12_T6_memory_without_the_share(tmp_path, monkeypatch):
    fake_proc(tmp_path, monkeypatch, (10, 1, None, 70), (11, 10, None, None))
    assert procs.tree_memory([10, None]) == [70 * 2 ** 20, 0]


def test_R12_T7_only_running_registered_sessions(session_lab):
    session_lab.install_agents()
    session_lab.hold()
    stored(session_lab, ended={"at": "2026-01-01T00:00:00Z", "how": "ended", "cause": "exit", "exit_code": 0,
                               "signal": None})
    last = put(session_lab)
    assert [each["id"] for each in running(session_lab)] == [last["id"]]


def test_R12_T8_plain_text(session_lab):
    idle, waiting = put(session_lab, "planner: a"), put(session_lab, "planner: b", "waiting", kind="question")
    done = session_lab.cfab("sessions")
    lines = done.stdout.splitlines()
    assert (done.returncode, done.stderr) == (0, "") and "\x1b" not in done.stdout
    assert [line.split()[0] for line in lines] == [waiting["id"], idle["id"]]
    assert "planner: b" in lines[0] and "waiting: question" in lines[0]


def test_R12_T9_json(session_lab):
    other = put(session_lab, "claude: x", "unknown", connection="not_connected")
    idle = put(session_lab)
    done = session_lab.cfab("sessions", "--json")
    answer = json.loads(done.stdout)
    assert (done.returncode, answer["ok"], answer["verb"]) == (0, True, "sessions")
    first, second = answer["data"]
    assert [first["id"], second["id"]] == [idle["id"], other["id"]]
    assert all(set(record) <= set(each) for record, each in ((idle, first), (other, second)))
    assert first["memory_bytes"] > 0 and 60 <= first["idle_seconds"] < 120 and "reason" not in first
    assert "without the helper" in second["reason"] and second["idle_seconds"] is None
    assert all(set(each) - set(record) - {"reason"} == {"idle_seconds", "memory_bytes"}
               for record, each in ((idle, first), (other, second)))


def test_R12_T10_no_sessions(session_lab):
    text, as_json = session_lab.cfab("sessions"), session_lab.cfab("sessions", "--json")
    assert (text.returncode, as_json.returncode) == (0, 0) and json.loads(as_json.stdout)["data"] == []
    assert not os.path.exists(session_lab.places.state)


def test_R12_T11_a_failure_with_json(session_lab):
    os.makedirs(session_lab.places.state)
    os.chmod(session_lab.places.state, 0o755)
    done = session_lab.cfab("sessions", "--json")
    answer = json.loads(done.stdout)
    assert (done.returncode, answer["ok"], answer["error"]["code"]) == (1, False, "PRECONDITION_ERROR")
    assert "open to other users" in answer["error"]["message"]


def test_R12_T12_no_store_and_no_gate(session_lab):
    put(session_lab)
    done = session_lab.cfab("sessions", "--json", env=session_lab.env(CFAB_DIR="/nothing"))
    assert (done.returncode, len(json.loads(done.stdout)["data"])) == (0, 1)
    gate = store_gate.acquire_exclusive(session_lab.store, timeout=2)
    try:
        begun = time.monotonic()
        assert session_lab.cfab("sessions", "--json").returncode == 0
        assert time.monotonic() - begun < 2
    finally:
        gate.release()


def listed(lab, **options):
    """The runtime's list on a test terminal."""
    terminal = lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "list", **options)
    terminal.wait_text("Esc leave")
    return terminal


def chosen(terminal):
    return next((line for line in terminal.screen.lines() if line.startswith(">")), "")


@pytest.mark.parametrize("cols", [100, 120, 140])
def test_R12_the_last_column_is_whole(session_lab, cols):
    put(session_lab, windows=1)
    terminal = listed(session_lab, cols=cols)
    assert terminal.screen.lines()[1].endswith("window") and terminal.screen.lines()[2].endswith("open")


def test_R12_T13_it_leaves_no_trace(session_lab):
    put(session_lab, "planner: a")
    put(session_lab, "planner: b")
    script = f'printf "one\\r\\ntwo "; "{PYTHON}" -I -S "{SESSIONS_DIR}/run.py" list; echo "[$?]"'
    terminal = session_lab.terminal("/bin/sh", "-c", f"printf 'one\\ntwo '; read x; {script.split('; ', 1)[1]}; read x")
    terminal.wait_text("two")
    before = (terminal.screen.lines(), terminal.screen.x, terminal.screen.y)
    terminal.send("\r")
    terminal.wait_text("planner: b")
    assert terminal.screen.second
    terminal.send("\x1b")
    terminal.wait(lambda each: not each.screen.second)
    terminal.wait_text("[0]")
    lines = terminal.screen.lines()
    assert lines[:2] == ["one", "two"] and lines[2:3] == ["[0]"] and before[0][:2] == lines[:2]
    assert terminal.left_on() == set() and terminal.settings_restored()


def press(shown, *keys):
    for key in keys:
        assert shown.press(key)


def test_R12_T14_the_keys_move_the_choice(session_lab):
    entries = [entry(f"planner: {number:02}") for number in range(30)]
    shown = opened(*entries)
    shown.lines(100, 12)
    places_seen = []
    for keys in (["down", "down"], ["up"], ["end"], ["home"], ["page down"], ["page up"]):
        press(shown, *keys)
        lines = shown.lines(100, 12)
        assert any(line.startswith(f"> {shown.entry['name']}") for line in lines)
        places_seen.append(entries.index(shown.entry))
    assert places_seen == [2, 1, 29, 0, shown.page, 0] and 5 < shown.page < 12


def test_the_bytes_of_the_keys():
    keys = listing.Keys()
    typed = b"\x1b[A\x1bOB\x1b[H\x1b[4~\x1b[5~\x1b[6~\t\x7f\x03\xc3\xa9x\x1b[99;5u"
    assert [name if name != "text" else text for name, text in keys.feed(typed)] == [
        "up", "down", "home", "end", "page up", "page down", "tab", "backspace", "interrupt", "\xe9", "x"]
    assert keys.feed(b"\x1b") == [] and keys.feed(b"", final=True) == [("escape", "")]
    assert keys.feed(b"\x1b[") == [] and keys.feed(b"A") == [("up", "")]
    assert keys.feed(b"\xe4\xb8") == [] and keys.feed(b"\xad") == [("text", "\u4e2d")]


def test_R12_T15_both_ends():
    entries = [entry(str(number)) for number in range(3)]
    shown = opened(*entries)
    press(shown, "up")
    assert shown.entry is entries[0]
    press(shown, "end", "down")
    assert shown.entry is entries[2]


def test_R12_T16_typing_filters():
    entries = [entry("planner: a", type="planner", title="Stock Alerts"), entry("review: b", "working", type="review"),
               entry("claude: c", "waiting", kind="permission", title="Gift cards")]
    shown = opened(*entries)
    for text, found in (("gift", [2]), ("REVIEW", [1]), ("permission", [2]), ("claude: c", [2]), ("claude", [0, 1, 2])):
        for char in text:
            shown.press("text", char)
        assert shown.shown == [entries[number] for number in found], text
        press(shown, *["backspace"] * len(text))
        assert shown.shown == entries


def test_R12_T17_escape_clears_and_then_leaves(session_lab):
    put(session_lab, "planner: stock-alerts")
    put(session_lab, "planner: gift-cards")
    terminal = listed(session_lab)
    terminal.send("stock")
    terminal.wait(lambda each: "gift-cards" not in each.screen.text())
    terminal.send("\x1b")
    terminal.wait_text("gift-cards")
    terminal.send("\x1b")
    assert terminal.wait_exit() == 0


def test_R12_T18_ctrl_c(session_lab):
    put(session_lab)
    terminal = listed(session_lab)
    terminal.send("\x03")
    assert terminal.wait_exit() == 0
    assert terminal.left_on() == set() and terminal.settings_restored() and terminal.screen.text() == ""


def test_R12_T19_marks():
    entries = [entry(str(number)) for number in range(3)]
    shown = opened(*entries)
    press(shown, "tab", "end", "tab", "home", "tab")
    assert shown.marked == {entries[2]["id"]}
    assert [line[1] for line in shown.lines(80, 24)[2:5]] == [" ", " ", "*"]


def test_R12_T20_it_follows_what_happens(session_lab):
    first = put(session_lab, "planner: a", "working")
    terminal = listed(session_lab)
    put(session_lab, "planner: new")
    session_lab.store_of_records.update(first["id"], lambda record: record.update(
        status={**record["status"], "state": "waiting", "kind": "permission"}))
    terminal.wait(lambda each: "planner: new" in each.screen.text() and "waiting: permission" in each.screen.text(), 2)


def test_R12_T21_the_choice_stays_with_its_session():
    entries = [entry(str(number)) for number in range(3)]
    shown = opened(*entries)
    press(shown, "down")
    shown.update(listing.Found([entries[2], entries[0], entries[1]], 0), NOW)
    assert shown.entry is entries[1]
    press(shown, "up")
    assert shown.entry is entries[0]
    shown.update(listing.Found([entries[2], entries[1]], 0), NOW)
    assert shown.entry is entries[1]


def test_R12_T22_another_size(session_lab):
    for number in range(20):
        put(session_lab, f"planner: {number:02}")
    terminal = listed(session_lab, cols=120, rows=30)
    first = chosen(terminal)
    terminal.send("\x1b[F")
    last = terminal.wait(lambda each: chosen(each) not in ("", first) and chosen(each))
    terminal.resize(40, 10)
    terminal.wait(lambda each: "Esc leave" not in each.screen.text() and chosen(each)[:12] == last[:12])
    assert len(terminal.screen.lines()) == 10


def test_every_size_fits():
    entries = [entry(f"planner: {number}", title="Stock Alerts", connection="not_connected", reason="why " * 60)
               for number in range(9)]
    for cols in (1, 2, 10, 40, 63, 80, 99, 200):
        for rows in (1, 2, 3, 5, 10, 24):
            lines = opened(*entries).lines(cols, rows)
            assert len(lines) == rows and all(listing.width(line) <= cols for line in lines)
            assert any(line.startswith(">") for line in lines)


def test_R12_T23_two_hundred():
    entries = [entry(f"planner: {number:03}") for number in range(200)]
    shown = opened(*entries)
    assert len(shown.lines(100, 24)) == 24
    press(shown, "end")
    assert any("planner: 199" in line for line in shown.lines(100, 24))


def test_R12_T24_wide_characters():
    for cols in (60, 61, 62, 63):
        row = opened(entry(title="\u4e2d" * 40)).lines(cols, 24)[2]
        assert "\u4e2d" in row and listing.width(row) <= cols
    assert listing.fit("\u4e2d\u4e2d", 3) == "\u4e2d" and listing.fit("\u4e2d\u4e2d", 3, pad=True) == "\u4e2d "


def test_R12_T25_control_characters(session_lab):
    bad = "a\x1b[2Jb\nc\x9bd"
    row = opened(entry(bad, title=bad)).lines(160, 24)[2]
    record = put(session_lab, bad)
    session_lab.store_of_records.update(record["id"], lambda each: each.update(
        link={"kind": "epic", "epic": "store-ops", "title": bad}))
    done = session_lab.cfab("sessions")
    reason = opened(entry(bad, reason=bad)).notes()[0]
    for text in (row, done.stdout.removesuffix("\n"), reason):
        assert not re.search("[\x00-\x1f\x7f-\x9f]", text) and "a[2Jb cd" in text


def test_R12_T26_without_colours(session_lab):
    put(session_lab, "planner: a", "waiting")
    terminal = listed(session_lab, env=session_lab.env(TERM="vt100"))
    assert chosen(terminal).startswith("> planner: a")
    assert not re.search(rb"\x1b\[[\d;]*m", terminal.output)
    coloured = listed(session_lab)
    assert re.search(rb"\x1b\[7[\d;]*m", coloured.output)


def test_R12_T27_it_settles_and_sweeps(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    held = session_lab.hold()
    held.say("/cfab-planner")
    held.first.quiet()
    held.signal("helper", signal.SIGKILL)
    held.wait_gone()
    live = Path(session_lab.places.live, held.id + ".json")
    assert live.exists() and os.path.exists(held.socket)
    assert json.loads(session_lab.cfab("sessions", "--json").stdout)["data"] == []
    assert session_lab.records()[0]["ended"]["cause"] == "helper_gone"
    assert not live.exists() and not os.path.exists(held.socket)


def test_R12_T28_a_newer_record(session_lab):
    record = put(session_lab, record_version=2)
    path = Path(session_lab.places.records, record["id"] + ".json")
    before = path.read_bytes()
    answer = json.loads(session_lab.cfab("sessions", "--json").stdout)
    assert [each["id"] for each in answer["data"]] == [record["id"]] and path.read_bytes() == before


def test_R12_T29_unreadable_records(session_lab):
    record = put(session_lab)
    for name in ("0" * 16, "1" * 16):
        Path(session_lab.places.records, name + ".json").write_text("{broken")
    lines = session_lab.cfab("sessions").stdout.splitlines()
    assert lines[0].startswith(record["id"]) and lines[1:] == ["2 records could not be read"]


def test_R12_T30_one_conversation_twice(session_lab):
    both = [put(session_lab, name, conversation={"id": "c-1", "earlier": []}) for name in ("planner: a", "planner: b")]
    put(session_lab, "planner: c", conversation={"id": "c-2", "earlier": []})
    found = {each["name"]: each["same_conversation"] for each in running(session_lab)}
    assert found == {"planner: a": [both[1]["id"]], "planner: b": [both[0]["id"]], "planner: c": []}
    shown = listing.List(listing.Found(listing.running(session_lab.places).entries, 0), time.time())
    names = {}
    for key in ("home", "down", "down"):
        shown.press(key)
        names[shown.entry["name"]] = " ".join(shown.notes())
    assert "planner: b" in names["planner: a"] and "planner: a" in names["planner: b"] and not names["planner: c"]


def cfab_in_terminal(lab):
    lab.install_cfab()
    terminal = lab.terminal(lab.bin / "cfab", "sessions")
    terminal.wait_text("Esc leave")
    return terminal


def test_R12_T31_the_runtime_takes_over(session_lab):
    put(session_lab, "planner: a")
    runtime = session_lab.deploy()
    terminal = cfab_in_terminal(session_lab)
    assert procs.argv(terminal.process.pid) == [PYTHON, "-I", "-S", str(runtime / "run.py"), "list"]
    assert chosen(terminal).startswith("> planner: a")


def test_R12_T32_without_the_runtime(session_lab):
    put(session_lab, "planner: a")
    put(session_lab, "planner: b", ago=90)
    terminal = cfab_in_terminal(session_lab)
    terminal.send("\x1b[B")
    terminal.wait(lambda each: chosen(each).startswith("> planner: b"))
    terminal.send("\x1b")
    assert terminal.wait_exit() == 0 and terminal.left_on() == set()


def test_a_list_told_to_stop(session_lab):
    put(session_lab)
    terminal = listed(session_lab)
    assert procs.signal_exact(procs.identity(terminal.process.pid), signal.SIGTERM)
    assert terminal.wait_exit() == 143
    assert terminal.left_on() == set() and terminal.settings_restored()
    wait_for(lambda: not places.privacy_fault(session_lab.places.state))
