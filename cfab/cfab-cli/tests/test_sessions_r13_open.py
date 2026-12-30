"""Opening a running session in another terminal: what is seen there, and what the agent is asked to do."""

from __future__ import annotations

import os
import re
import signal
from pathlib import Path
from types import SimpleNamespace

import pytest

from cfab_cli.sessionlib import procs, records
from tests.session_lab import PYTHON, SESSIONS_DIR, settled_value, wait_for
from tests.terminal_model import Screen
from tests.test_sessions_r18_end import stored


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def begin(lab, program="claude", *args, **options):
    """A registered session on a real launcher in a test terminal; that terminal and its live file."""
    before = {live["id"] for live in lab.sessions()}
    terminal = lab.start(program, *args, **options)
    live = wait_for(lambda: next((each for each in lab.sessions() if each["id"] not in before), None))
    lab.wait_agent("ready", pid=live["agent"]["pid"])
    terminal.line("/cfab-planner")
    lab.wait_agent("turn", pid=live["agent"]["pid"])
    wait_for(lambda: lab.store_of_records.exists(live["id"]))
    return terminal, live


def open_it(lab, live, **options):
    """A second terminal that opens the session."""
    return lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "open", live["id"], **options)


def detach(lab, terminal):
    terminal.close()
    wait_for(lambda: all(record["windows"]["open"] == 0 for record in lab.records()))


def drawn(lab, live):
    return [(each["cols"], each["rows"]) for each in lab.agent_log(live["agent"]["pid"], "drawn")]


def settled(lab, live, terminal, count):
    """Wait until the agent has drawn *count* pictures and the terminal shows the last."""
    wait_for(lambda: len(drawn(lab, live)) >= count, what="the redraw")
    cols, rows = terminal.screen.cols, terminal.screen.rows
    terminal.wait_text(f"[{cols}x{rows}]")
    settled_value(lambda: len(terminal.output), 0.05)


def model(terminal):
    screen = terminal.screen
    return (screen.lines(), screen.x, screen.y, screen.modes, screen.second, screen.region, screen.keyboard[screen.second],
            screen.cursor_shape, screen.title)


@pytest.mark.parametrize("alternate", [False, True])
def test_R13_T1_the_same_as_a_window_that_was_there(lab, alternate):
    lab.configure_agents(alternate=alternate)
    first, live = begin(lab)
    first.line("hello there")
    lab.wait_agent("turn", count=2)
    before = len(drawn(lab, live))
    second = open_it(lab, live)
    settled(lab, live, second, before + 2)
    first.wait(lambda each: model(each) == model(second), 3, "equal screens")
    assert second.screen.second is alternate


def test_R13_T2_an_open_question(lab):
    first, live = begin(lab)
    first.line("ask")
    lab.wait_agent("asked")
    detach(lab, first)
    second = open_it(lab, live)
    settled(lab, live, second, 3)
    second.wait_text("Do you want to allow this? (y/n)")
    second.send("y")
    assert lab.wait_agent("answer")["key"] == b"y".hex()


def test_R13_T3_the_first_line(lab):
    first, live = begin(lab)
    detach(lab, first)
    lab.store_of_records.update(live["id"], lambda record: record.update(name="planner: stock-alerts"), 2)
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b[^\[]", "", second.output.decode().split("\x1b[H", 1)[1]).splitlines()[0]
    assert line == "planner: stock-alerts. Ctrl+\\ leaves it running and goes back to the list."


def numbered(lab, terminal, live, first, last):
    """Have the agent add numbered lines to its conversation."""
    count = len(lab.agent_log(live["agent"]["pid"], "wrote"))
    terminal.line(f"lines {first} {last}")
    lab.wait_agent("wrote", count=count + 1, pid=live["agent"]["pid"])


def numbers(terminal):
    """The numbered lines a person who scrolls up reads, garbled ones included."""
    return [line for line in terminal.screen.everything() if "line" in line and not line.startswith(">")]


def expect_once(terminal, first, last):
    wanted = [f"line {number:04}" for number in range(first, last + 1)]
    found = [line for line in numbers(terminal) if line in wanted]
    doubled = [line for line in wanted if found.count(line) > 1]
    missing = [line for line in wanted if line not in found]
    assert not doubled and not missing, f"doubled: {', '.join(doubled)}; missing: {', '.join(missing)}"
    assert found == wanted, "out of order"


@pytest.mark.parametrize("cols", [100, 140])
def test_R13_T4_the_conversation_once(lab, cols):
    first, live = begin(lab)
    numbered(lab, first, live, 1, 200)
    detach(lab, first)
    before = len(drawn(lab, live))
    second = open_it(lab, live, cols=cols)
    settled(lab, live, second, before + 1)
    expect_once(second, 1, 200)


def test_F4_T13_R4_T13_the_comparison_names_every_line():
    shown = SimpleNamespace(screen=Screen(20, 6))
    shown.screen.feed("line 0001\r\nline 0002\r\nline 0002\r\nline 0005")
    with pytest.raises(AssertionError) as told:
        expect_once(shown, 1, 5)
    assert "doubled: line 0002; missing: line 0003, line 0004" in str(told.value)


def test_F4_T14_R4_T14_every_line_once_at_every_height(lab):
    first, live = begin(lab, cols=100, rows=7)
    numbered(lab, first, live, 1, 60)
    for rows in (7, 20, 7, 50, 12):
        if first.screen.rows != rows:
            first.resize(100, rows)
            wait_for(lambda: drawn(lab, live)[-1] == (100, rows))
        settled_value(lambda: len(first.output))
        before = len(drawn(lab, live))
        second = open_it(lab, live, cols=100, rows=rows)
        settled(lab, live, second, before + 2)
        expect_once(second, 1, 60)
        second.close()
        settled_value(lambda: len(first.output))


def test_R13_T5_F1_T69_R1_T69_after_a_resize_of_the_session(lab):
    first, live = begin(lab)
    numbered(lab, first, live, 1, 50)
    first.resize(80, 30)
    wait_for(lambda: drawn(lab, live)[-1] == (80, 30))
    numbered(lab, first, live, 51, 100)
    detach(lab, first)
    before = len(drawn(lab, live))
    second = open_it(lab, live, cols=80)
    settled(lab, live, second, before + 2)
    expect_once(second, 1, 100)
    assert all(re.fullmatch(r"line \d{4}", line) for line in numbers(second))


def test_R13_T6_a_narrower_window(lab):
    first, live = begin(lab, cols=120)
    numbered(lab, first, live, 1, 200)
    detach(lab, first)
    before = len(drawn(lab, live))
    second = open_it(lab, live, cols=80)
    settled(lab, live, second, before + 1)
    expect_once(second, 1, 200)
    assert all(re.fullmatch(r"line \d{4}", line) for line in numbers(second))


def test_R13_T7_F1_T71_R1_T71_more_than_is_kept(lab):
    first, live = begin(lab)
    first.line(f"flood {3 * 1024 * 1024}")
    lab.wait_agent("flooded", limit=30)
    first.wait_text("the flood is over", 30)
    before = len(drawn(lab, live))
    second = open_it(lab, live)
    settled(lab, live, second, before + 2)
    first.wait(lambda each: model(each) == model(second), 5, "equal screens")
    history = [line for line in second.screen.everything() if "xxx" in line]
    assert len(history) > 1000 and all(re.fullmatch(r"\d{10} x{51}", line) for line in history)
    found = [int(line[:10]) for line in history]
    assert found == list(range(found[0], found[0] + len(found)))


def test_R13_T8_no_effect_of_the_past(lab):
    first, live = begin(lab)
    for each in (b"\x07", b"\x1b]52;c;aGVsbG8=\x07", b"\x1b]9;done\x07", b"\x1b]0;old title\x07", b"\x1b]0;new title\x07"):
        first.line("raw " + each.hex())
    lab.wait_agent("wrote", count=5)
    first.wait(lambda each: each.screen.title == "new title")
    assert first.screen.bells and first.screen.clipboard and first.screen.notices
    before = len(drawn(lab, live))
    second = open_it(lab, live)
    settled(lab, live, second, before + 2)
    screen = second.screen
    assert (screen.bells, screen.clipboard, screen.notices, screen.title) == (0, [], [], "new title")
    assert b"old title" not in second.output


def test_R13_T9_nothing_is_erased(lab):
    first, live = begin(lab)
    detach(lab, first)
    command = f'i=1; while [ $i -le 100 ]; do echo "mine $i"; i=$((i+1)); done; exec "{PYTHON}" -I -S ' \
              f'"{SESSIONS_DIR}/run.py" open {live["id"]}'
    second = lab.terminal("/bin/sh", "-c", command)
    second.wait_text("[100x30]")
    second.send(b"\x1c")
    second.wait_text("Esc leave")
    second.send("\x1b")
    assert second.wait_exit() == 0
    assert [line for line in second.screen.everything() if line.startswith("mine")] == [
        f"mine {number}" for number in range(1, 101)]
    assert b"\x1b[3J" not in second.output


def test_R13_T10_history_then_modes_then_the_redraw(lab):
    lab.configure_agents(alternate=False, clears_screen=True)
    first, live = begin(lab)
    numbered(lab, first, live, 1, 60)
    detach(lab, first)
    second = open_it(lab, live)
    settled(lab, live, second, 3)
    out = second.output
    history = out.index(b"line 0005")
    redraw = out.index(b"\x1b[H\x1b[2J", history)
    for mode in (b"2004", b"1000", b"1006"):
        assert history < out.rindex(b"\x1b[?" + mode + b"h", 0, redraw) < redraw
    assert {"paste", "mouse"} <= {word for name in second.screen.left_on() for word in name.split()}


def sizes_seen(lab, live, act):
    """The sizes the agent draws at from *act* on, once no more come."""
    before = len(drawn(lab, live))
    act()
    wait_for(lambda: len(drawn(lab, live)) > before)
    return settled_value(lambda: lab.agent_log(live["agent"]["pid"], "drawn")[before:], 0.3)


def test_R13_T11_another_size(lab):
    first, live = begin(lab)
    detach(lab, first)
    seen = sizes_seen(lab, live, lambda: open_it(lab, live, cols=90, rows=25))
    assert {(each["cols"], each["rows"]) for each in seen} == {(90, 25)}


def test_R13_T12_the_same_size(lab):
    first, live = begin(lab)
    detach(lab, first)
    seen = sizes_seen(lab, live, lambda: open_it(lab, live))
    assert [(each["cols"], each["rows"]) for each in seen] == [(100, 29), (100, 30)]
    assert seen[1]["at"] - seen[0]["at"] >= 0.045


def test_R13_T13_work_goes_on_meanwhile(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    other = held.window()
    # The answer comes once the size was changed; the change back follows 50 ms later.
    other.message("welcome")
    held.first.type("x")
    drawn_at = lab.wait_agent("drawn", count=3, pid=held.pid)["at"]
    wait_for(lambda: b"x" in lab.agent_bytes(held.pid, "in")[-1:])
    typed_at = os.stat(lab.home / "fake-log" / f"{held.pid}.in").st_mtime
    assert typed_at < drawn_at


def test_R13_T14_one_row(lab):
    first, live = begin(lab, cols=80, rows=1)
    detach(lab, first)
    seen = sizes_seen(lab, live, lambda: open_it(lab, live, cols=80, rows=1))
    assert seen[-1]["rows"] == 1 and all(each["rows"] > 0 for each in seen)


def test_R13_T15_opening_takes_control(lab):
    held = lab.hold()
    held.first.type("later 0.7 raw " + b"\x1b]4;1;?\x1b\\".hex() + "\r")
    lab.wait_agent("later", pid=held.pid)
    second = held.window(size=(120, 40))
    second.message("ask")
    held.first.quiet()
    assert held.first.named("ask") == []


def test_R13_T16_enter_in_the_list(lab):
    first, one = begin(lab)
    second, two = begin(lab)
    first.line("I am the first")
    lab.wait_agent("turn", count=2, pid=one["agent"]["pid"])
    second.line("I am the second")
    lab.wait_agent("turn", count=2, pid=two["agent"]["pid"])
    first.close()
    second.close()
    wait_for(lambda: all(record["windows"]["open"] == 0 for record in lab.records()))
    terminal = lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "list")
    terminal.wait_text("Enter open")
    order = [each for each in terminal.screen.lines() if "claude" in each]
    assert len(order) == 2
    from cfab_cli.sessionlib import listing

    chosen = listing.running(lab.places).entries[1]
    terminal.send("\x1b[B")
    terminal.wait(lambda each: any(line.startswith(">") for line in each.screen.lines()[3:4]))
    terminal.send("\r")
    terminal.wait_text("I am the " + ("first" if chosen["id"] == one["id"] else "second"))
    assert not terminal.screen.second
    assert terminal.output.index(b"\x1b[?1049l") < terminal.output.index(b"leaves it running")


def test_R13_T17_the_exit_code(lab):
    first, live = begin(lab)
    detach(lab, first)
    second = open_it(lab, live)
    settled(lab, live, second, 3)
    second.line("crash 7")
    assert second.wait_exit() == 7
    assert second.left_on() == set() and second.settings_restored()


def test_R13_T18_a_name_that_fits_none_or_several(session_lab):
    both = [stored(session_lab, "held", alive=True, name=f"planner: {name}") for name in ("a", "b")]
    session_lab.install_cfab()
    for name, found in (("planner", [each["id"] for each in both]), ("nothing", ["no session fits 'nothing'"])):
        terminal = session_lab.terminal(session_lab.bin / "cfab", "sessions", "open", name)
        assert terminal.wait_exit() == 1
        assert all(each in terminal.screen.text() for each in found)
        assert b"\x1b" not in terminal.output


def test_R13_T19_no_terminal(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    lab.wait_record(lambda record: record["windows"]["open"] == 1)
    done = lab.cfab("sessions", "open", held.id)
    assert done.returncode != 0 and done.stdout == "" and len(done.stderr.splitlines()) == 1
    assert held.info()["windows"]["open"] == 1


def test_R13_T20_a_helper_that_does_not_answer(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    held.first.quiet()
    held.signal("helper", signal.SIGSTOP)
    try:
        lab.install_cfab()
        terminal = lab.terminal(lab.bin / "cfab", "sessions", "open", held.id)
        assert terminal.wait_exit(6) == 1
        line, = [each for each in terminal.screen.text().splitlines() if each]
        assert "cannot be opened: its helper does not answer" in line
        assert terminal.settings_restored() and terminal.left_on() == set()
    finally:
        held.signal("helper", signal.SIGCONT)


def test_opening_what_has_ended_or_is_unknown(lab):
    record = stored(lab, "held")
    for session_id in (record["id"], records.new_id()):
        terminal = open_it(lab, {"id": session_id})
        assert terminal.wait_exit() == 1 and terminal.settings_restored()
    assert not procs.alive(record["agent"])


def test_a_session_from_a_login_with_another_runtime_folder(lab):
    _first, live = begin(lab)
    other = lab.root / "other-runtime"
    other.mkdir(mode=0o700)
    second = open_it(lab, live, env=lab.env(XDG_RUNTIME_DIR=str(other)))
    second.wait_text("you: /cfab-planner")


def join(lab, live, terminal=None, **size):
    """Open the session in a new terminal and wait until the agent and every terminal are quiet."""
    before = len(drawn(lab, live))
    # Cells of one size, as in terminals with the same font, or who types would ask for a redraw.
    made = open_it(lab, live, pixels=(size.get("cols", 100) * 10, size.get("rows", 30) * 20), **size)
    wait_for(lambda: len(drawn(lab, live)) > before, what="the redraw")
    settled_value(lambda: (len(drawn(lab, live)), len(made.output), len(terminal.output) if terminal else 0), 0.2)
    return made


def test_F1_T67_R1_T67_a_lower_window(lab):
    first, live = begin(lab)
    numbered(lab, first, live, 1, 60)
    expect_once(join(lab, live, cols=100, rows=7), 1, 60)


def test_F1_T68_R1_T68_a_higher_window(lab):
    first, live = begin(lab, cols=100, rows=12)
    numbered(lab, first, live, 1, 60)
    second = join(lab, live, cols=100, rows=40)
    assert drawn(lab, live)[-1] == (100, 12)
    expect_once(second, 1, 60)


def test_F1_T70_R1_T70_long_lines_in_a_narrower_window(lab):
    lab.configure_agents(line_text=" " + "x" * 89 + "!")
    first, live = begin(lab, cols=120)
    numbered(lab, first, live, 1, 40)
    detach(lab, first)
    shown = join(lab, live, cols=80).screen.everything()
    found = [index for index, line in enumerate(shown) if line.startswith("line ")]
    assert [shown[index][:9] for index in found] == [f"line {number:04}" for number in range(1, 41)]
    assert {shown[index][9:] + shown[index + 1] for index in found} == {" " + "x" * 89 + "!"}


def test_F1_T74_R1_T74_a_terminal_as_high_as_the_session(lab):
    first, live = begin(lab)
    numbered(lab, first, live, 1, 60)
    join(lab, live, first, cols=100, rows=12)
    expect_once(first, 1, 60)


def expect_all(terminal, first, last):
    found = numbers(terminal)
    missing = [line for line in (f"line {number:04}" for number in range(first, last + 1)) if line not in found]
    assert not missing, f"missing: {', '.join(missing)}"


def resized(lab, live, terminal, rows, *others):
    """Give a terminal another height and wait until the agent is quiet."""
    before = len(drawn(lab, live))
    terminal.pixels = (terminal.screen.cols * 10, rows * 20)
    terminal.resize(terminal.screen.cols, rows)
    wait_for(lambda: len(drawn(lab, live)) > before)
    settled_value(lambda: [len(each.output) for each in (terminal, *others)], 0.2)


def test_F1_T75_R1_T75_a_terminal_higher_than_the_session(lab):
    tall, live = begin(lab, cols=100, rows=60, pixels=(1000, 1200))
    low = join(lab, live, tall, cols=100, rows=20)
    numbered(lab, tall, live, 1, 60)
    settled_value(lambda: len(tall.output))
    resized(lab, live, low, 12, tall)
    numbered(lab, tall, live, 61, 70)
    settled_value(lambda: len(tall.output))
    expect_all(tall, 1, 70)


BLOCK = re.compile(rb"\x1b7\x1b\[r\x1b\[H\x1b\[J(.*?)\n+\x1b\[H\x1b8", re.S)


def test_F1_T76_R1_T76_no_line_twice_to_an_open_terminal(lab):
    tall, live = begin(lab, cols=100, rows=60, pixels=(1000, 1200))
    low = join(lab, live, tall, cols=100, rows=20)
    numbered(lab, tall, live, 1, 60)
    settled_value(lambda: len(tall.output))
    for rows in (12, 7):
        resized(lab, live, low, rows, tall)
    blocks = [re.findall(rb"line \d{4}", block) for block in BLOCK.findall(tall.output)]
    sent = [line for block in blocks for line in block]
    assert len([block for block in blocks if block]) == 2 and len(sent) == len(set(sent))
    expect_all(tall, 1, 60)


def test_a_redraw_without_a_new_size_costs_a_higher_terminal_no_line(lab):
    tall, live = begin(lab, cols=100, rows=60, pixels=(1000, 1200))
    low = join(lab, live, tall, cols=100, rows=20)
    numbered(lab, tall, live, 1, 60)
    settled_value(lambda: len(tall.output))
    join(lab, live, tall, cols=100, rows=20)
    expect_once(tall, 1, 60)
    numbered(lab, tall, live, 61, 70)
    settled_value(lambda: len(tall.output) + len(low.output))
    join(lab, live, tall, cols=100, rows=20)
    expect_once(tall, 1, 70)


@pytest.mark.parametrize("heights", [(50,), (70,), (64, 70, 45)])
def test_a_higher_terminal_changes_its_own_height(lab, heights):
    tall, live = begin(lab, cols=100, rows=60, pixels=(1000, 1200))
    low = join(lab, live, tall, cols=100, rows=20)
    numbered(lab, tall, live, 1, 90)
    settled_value(lambda: len(tall.output) + len(low.output))
    for rows in heights:
        resized(lab, live, tall, rows, low)
        assert drawn(lab, live)[-1] == (100, 20)
    expect_once(tall, 1, 90)


def test_F1_T84_R1_T84_one_of_several_leaves(lab):
    a, live = begin(lab)
    numbered(lab, a, live, 1, 60)
    b = join(lab, live, a, cols=100, rows=20)
    c = join(lab, live, a, cols=100, rows=12)
    before = len(drawn(lab, live))
    c.close()
    wait_for(lambda: len(drawn(lab, live)) > before)
    settled_value(lambda: len(a.output) + len(b.output))
    numbered(lab, a, live, 61, 70)
    settled_value(lambda: len(a.output) + len(b.output))
    join(lab, live, a, cols=100, rows=12)
    numbered(lab, a, live, 71, 80)
    settled_value(lambda: len(a.output) + len(b.output))
    expect_all(a, 1, 80)
    expect_all(b, 1, 80)


def test_F1_T85_R1_T85_a_change_while_lines_come(lab):
    first, live = begin(lab)
    first.send("".join(f"lines {start} {start + 9}\r" for start in range(1, 500, 10)))
    lab.wait_agent("wrote", count=15)
    first.resize(100, 12)
    lab.wait_agent("wrote", count=50)
    wait_for(lambda: drawn(lab, live)[-1] == (100, 12))
    settled_value(lambda: len(first.output))
    expect_all(join(lab, live, cols=100, rows=12), 1, 500)


def test_F1_T86_R1_T86_earlier_lines_are_in_no_file(lab):
    first, live = begin(lab)
    first.line("raw " + b"\r\x1b[2A\x1b[Jmarker-7f3a\r\n[100x30]\r\n> \r\n".hex())
    lab.wait_agent("wrote")
    numbered(lab, first, live, 1, 60)
    second = join(lab, live)
    second.wait(lambda each: any("marker-7f3a" in line for line in each.screen.everything()))
    second.line("/exit")
    second.wait_exit()
    wait_for(lambda: not lab.sessions())
    files = [path for root in (lab.places.state, lab.places.runtime, lab.runtime_root) if os.path.isdir(root)
             for path in Path(root).rglob("*") if path.is_file()]
    assert files and not any(b"marker-7f3a" in path.read_bytes() for path in files)
