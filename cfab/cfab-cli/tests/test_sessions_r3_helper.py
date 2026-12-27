"""The helper as a process: its start, its loop, its privacy and its end."""

from __future__ import annotations

import json
import os
import re
import resource
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from cfab_cli.sessionlib import helper, launch, live, places, procs, wire
from tests.session_lab import PYTHON, SESSIONS_DIR, wait_for
from tests.test_sessions_r4_wire import stored_frames


def files_of(session, lab):
    found = [session.socket, live.live_path(lab.places, session.id),
             os.path.join(lab.places.procs, f"{session.agent['pid']}-{session.agent['start']}")]
    return [path for path in found if os.path.lexists(path)]


def test_R3_T1_the_agent_starts_only_after_the_first_hello(session_lab):
    session_lab.install_agents()
    held = session_lab.begin()
    assert held.word(0.3) is None
    assert session_lab.agent_pids() == []
    window = held.window()
    assert window.message("welcome")["session"] == held.id
    assert held.word() == {"say": "started"}
    session_lab.wait_agent("ready")
    assert session_lab.agent_pids() == [held.pid]


def test_R3_T2_output_and_input_pass(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.first.type("raw " + b"out-1".hex() + "\r")
    held.first.wait_output("out-1")
    held.first.type("in-1\r")
    wait_for(lambda: any(each["text"] == "in-1" for each in session_lab.agent_log(held.pid, "line")))


def test_R3_T3_a_program_that_does_not_exist(session_lab):
    held = session_lab.begin("claude", program=str(session_lab.bin / "nothing"))
    held.window()
    word = held.word()
    assert word["say"] == "failed" and "No such file" in word["reason"]
    held.wait_gone()
    assert files_of(held, session_lab) == []


def test_R3_T4_a_helper_without_a_hello_ends_with_its_launcher(session_lab):
    session_lab.install_agents()
    held = session_lab.begin()
    held.start.channel.close()
    held.wait_gone()
    assert session_lab.agent_pids() == [] and files_of(held, session_lab) == []


def test_R3_T5_who_leads_and_who_is_in_front(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    leader, agent = procs.read_stat(held.helper["pid"]), procs.read_stat(held.pid)
    assert leader.session == held.helper["pid"] == agent.session
    assert agent.foreground == agent.group == held.pid != leader.group


def test_R3_T6_a_scope_of_its_own(session_lab):
    session_lab.install_agents()
    session_lab.stub("systemd-run", 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"')
    held = session_lab.hold()
    arguments = session_lab.stub_log("systemd-run")
    assert arguments[:12] == ["--user", "--scope", "--quiet", "--collect", f"--unit=cfab-session-{held.id}", "--",
                              PYTHON, "-I", "-S", str(SESSIONS_DIR / "run.py"), "helper", "--id"]


@pytest.mark.parametrize("systemd", ["missing", "exit 1", "exec sleep 60"])
def test_R3_T7_without_a_user_manager(session_lab, systemd):
    session_lab.install_agents()
    env = session_lab.env()
    if systemd == "missing":
        for name in ("sleep", "python3"):
            (session_lab.bin / name).symlink_to(shutil.which(name, path="/usr/bin"))
        (session_lab.bin / "systemd-run").unlink()
        env["PATH"] = str(session_lab.bin)
    else:
        session_lab.stub("systemd-run", systemd)
    begun = time.monotonic()
    held = session_lab.begin(env=env)
    assert time.monotonic() - begun < 5
    assert procs.read_stat(held.helper["pid"]).session == held.helper["pid"]


def test_R3_T8_a_late_systemd_run_makes_no_second_agent(session_lab):
    session_lab.install_agents()
    ready, done = session_lab.root / "go", session_lab.root / "done"
    session_lab.stub("systemd-run", f'while [ "$1" != -- ]; do shift; done; shift\n'
                     f'setsid sh -c \'while [ ! -e "{ready}" ]; do sleep 0.01; done; "$@"; echo $? > "{done}"\' sh "$@" &\nwait')
    held = session_lab.hold()
    ready.touch()
    wait_for(done.exists, what="the late helper's end")
    assert session_lab.agent_pids() == [held.pid]
    assert len(files_of(held, session_lab)) == 3
    held.window().message("welcome")


def test_R3_T9_nothing_of_the_launchers_is_held(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    folder = Path("/proc") / str(held.helper["pid"])
    assert wait_for(lambda: os.readlink(folder / "cwd") == "/")
    targets = [os.readlink(each) for each in (folder / "fd").iterdir()]
    assert [each for each in targets if each.startswith("/dev/pts/")] == [os.readlink(f"/proc/{held.pid}/fd/0")]
    assert not [each for each in targets if str(session_lab.root) in each]


def _used(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def _changes(*folders):
    return {str(path): path.stat().st_mtime_ns for folder in folders for path in Path(folder).rglob("*")}


def test_R3_T10_an_idle_helper_sleeps(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.first.message("windows")
    held.first.quiet(1.2)
    used, before = _used(held.helper["pid"]), _changes(session_lab.places.state, session_lab.places.runtime)
    held.first.quiet(2)
    assert _used(held.helper["pid"]) - used <= 0.02
    assert _changes(session_lab.places.state, session_lab.places.runtime) == before


def test_R3_T11_unread_input_has_a_limit(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.signal("agent", signal.SIGSTOP)
    held.window()
    frame, sent = wire.frame("K", b"x" * 4091), 0
    held.first.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    held.first.socket.settimeout(0.5)
    try:
        while sent < 2 * 1024 * 1024:
            sent += held.first.socket.send(frame)
    except TimeoutError:
        pass
    begun = time.monotonic()
    assert held.info()["t"] == "info"
    assert time.monotonic() - begun < 1
    assert sent <= 256 * 1024 + 128 * 1024
    held.signal("agent", signal.SIGCONT)


def test_R3_T12_a_flood_keeps_to_the_limit(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    before = held.first.output
    held.first.type("flood 8388608\r")
    held.first.wait_output("the flood is over", 60)
    numbers = re.findall(rb"(\d{10}) x{51}", held.first.output[len(before):])
    assert [int(each) for each in numbers] == list(range(8388608 // 64))
    late = held.window(history=True)
    late.wait_output("[100x30]")
    assert 900_000 < len(late.output) <= 1048576 + 65536


def test_R3_T13_the_runtime_files_may_go(session_lab):
    session_lab.install_agents()
    runtime = session_lab.runtime_copy()
    held = session_lab.hold(runtime=runtime)
    for path in runtime.rglob("*.py"):
        path.write_text("this is ( no Python", encoding="utf-8")
    shutil.rmtree(runtime)
    second = held.window()
    second.message("welcome")
    second.type("/exit\r")
    assert second.message("exit")["code"] == 0
    held.wait_gone()


def test_R3_T14_an_unregistered_session_ends_with_its_last_window(session_lab):
    session_lab.install_agents()
    session_lab.configure_agents(note_hangup=True)
    held = session_lab.hold()
    second = held.window()
    second.wait_output("[100x30]")
    held.first.close()
    second.wait(lambda c: [each for each in c.named("windows") if each["open"] == 1])
    assert held.alive("agent")
    second.close()
    held.wait_gone()
    assert session_lab.agent_log(held.pid, "hung up")
    assert os.listdir(session_lab.places.records) == []


def test_R3_T15_an_agent_that_ignores_the_hangup_is_forced(session_lab):
    session_lab.install_agents()
    session_lab.configure_agents(ignore=["SIGHUP"])
    held = session_lab.hold()
    held.first.type("run nohup sleep 60 >/dev/null 2>&1 & echo $!\r")
    child = procs.identity(int(session_lab.wait_agent("ran")["out"]))
    held.first.close()
    begun = time.monotonic()
    held.wait_gone("agent")
    assert 4.8 < time.monotonic() - begun < 6
    held.wait_gone()
    assert not procs.alive(child)


def test_R3_T16_the_end_comes_after_the_last_output(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    second = held.window()
    second.wait_output("[100x30]")
    second.type("crash 7\r")
    for window in (held.first, second):
        window.wait_end()
        kinds = [kind for kind, _payload in window.frames]
        assert window.output.rstrip().endswith(b"bye")
        assert kinds[-1] == "J" and window.messages[-1] == {
            "t": "exit", "code": 7, "signal": None, "how": "unexpected"}


def test_R3_T17_a_stopped_reader_does_not_delay_the_end(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    second = held.window()
    second.wait_output("[100x30]")
    second.type("flood 4194304\r")
    second.wait_output("the flood is over", 30)
    second.type("/exit\r")
    second.message("exit")
    begun = time.monotonic()
    held.wait_gone(limit=4)
    assert time.monotonic() - begun < 4


def test_R3_T18_a_child_that_keeps_the_terminal(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.first.type("run setsid sleep 6 </dev/tty >/dev/tty 2>&1 & echo $!\r")
    child = procs.identity(int(session_lab.wait_agent("ran")["out"]))
    begun = time.monotonic()
    held.first.type("/exit\r")
    assert held.first.message("exit")["code"] == 0
    held.wait_gone(limit=4)
    assert time.monotonic() - begun < 4
    if procs.alive(child):
        procs.signal_exact(child, signal.SIGKILL)


def test_R3_T19_the_helper_cleans_up(session_lab):
    session_lab.install_agents()
    held = session_lab.hold(conversation="c-1")
    claim = live.claim_path(session_lab.places, "claude", "c-1")
    assert len(files_of(held, session_lab)) == 3 and os.path.exists(claim)
    with pytest.raises(live.Taken):
        live.Claim(session_lab.places, "claude", "c-1", "0" * 16)
    held.first.type("/exit\r")
    held.wait_gone()
    assert files_of(held, session_lab) == []
    live.Claim(session_lab.places, "claude", "c-1", "0" * 16).release()


def test_R3_T20_a_starting_helper_sweeps(session_lab):
    session_lab.install_agents()
    killed = session_lab.hold()
    killed.signal("helper", signal.SIGKILL)
    killed.wait_gone()
    assert len(files_of(killed, session_lab)) == 3
    held = session_lab.begin()
    assert files_of(killed, session_lab) == []
    assert os.path.exists(held.socket)


def test_R3_T21_a_killed_helper_takes_its_agent_along(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.signal("helper", signal.SIGKILL)
    held.wait_gone("agent", limit=1)


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_R3_T22_a_request_to_terminate(session_lab, number):
    session_lab.install_agents()
    held = session_lab.hold()
    held.signal("helper", number)
    assert held.first.message("exit")["how"] == "unexpected"
    assert [each["t"] for each in held.first.messages if each["t"] in ("notice", "exit")] == ["notice", "exit"]
    assert "session ends" in held.first.message("notice")["text"]
    held.wait_gone()
    assert session_lab.agent_log(held.pid, "told to stop")
    assert os.listdir(session_lab.places.records) == []


def test_R3_T23_a_common_folder_others_may_enter(session_lab):
    session_lab.install_agents()
    for root in (".config", ".local/share"):
        folder = session_lab.home / root / "cfab"
        folder.mkdir(parents=True)
        folder.chmod(0o775)
    session_lab.begin()


@pytest.mark.parametrize("broken", ["too long", "cut off"])
def test_R3_T24_one_broken_window(session_lab, broken):
    session_lab.install_agents()
    held = session_lab.hold()
    second = held.window()
    second.wait_output("[100x30]")
    if broken == "too long":
        held.first.socket.sendall(b"K" + (1048577).to_bytes(4, "big"))
        held.first.wait_end()
    else:
        held.first.socket.sendall(b"K\0\0\0\x08half")
        held.first.close()
    second.type("raw " + b"still here".hex() + "\r")
    second.wait_output("still here")
    assert held.alive("agent")


def test_R3_T25_another_user_learns_nothing(session_lab):
    session_lab.install_agents()
    runtime = session_lab.runtime_copy(procs="def peer_uid(connection):\n    return os.getuid() + 1")
    held = session_lab.begin(runtime=runtime)
    window = held.window()
    window.wait_end()
    assert window.frames == []
    assert held.word(0.2) is None and session_lab.agent_pids() == []


def test_R3_T26_no_network_socket(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    links = [os.readlink(each) for each in Path(f"/proc/{held.helper['pid']}/fd").iterdir()]
    own = {each[8:-1] for each in links if each.startswith("socket:[")}
    assert own
    for table in ("tcp", "tcp6", "udp", "udp6"):
        rows = Path("/proc/net", table).read_text().splitlines()[1:]
        assert not own & {row.split()[9] for row in rows}
    for path in SESSIONS_DIR.rglob("*.py"):
        assert not re.search(r"AF_INET|create_connection|create_server|http\.|urllib", path.read_text("utf-8")), path


def test_R3_T27_no_core_and_the_agent_keeps_its_limit(session_lab):
    session_lab.install_agents()
    script = session_lab.root / "limited.sh"
    script.write_text(f'#!/bin/sh\nulimit -c 1024\nexec {PYTHON} "$@"\n')
    script.chmod(0o755)
    held = session_lab.hold(python=str(script))
    assert resource.prlimit(held.helper["pid"], resource.RLIMIT_CORE) == (0, 0)
    kilobyte = session_lab.agent_log(held.pid, "start")[0]["limits"]["RLIMIT_CORE"]
    assert kilobyte[0] == kilobyte[1] and kilobyte[0] in (512 * 1024, 1024 * 1024)


BREAKS = "def broken(self, window, message):\n    raise ValueError('MARKER-ERROR')\nHelper._window_focus = broken"


def _holding(lab, *markers):
    found = []
    for root in (lab.root, lab.runtime_root):
        for path in root.rglob("*"):
            if path.is_file() and "fake-" not in str(path.parent) and lab.root / "runtime" not in path.parents:
                content = path.read_bytes()
                found += [str(path) for marker in markers if marker in content]
    return found


def test_R3_T28_R3_T29_nothing_typed_or_shown_is_in_a_file(session_lab):
    session_lab.install_agents()
    held = session_lab.hold(runtime=session_lab.runtime_copy(helper=BREAKS))
    second = held.window()
    second.wait_output("[100x30]")
    second.type("MARKER-IN\r")
    second.wait_output("answer 1")
    second.type("raw " + b"MARKER-OUT".hex() + "\r")
    second.wait_output("MARKER-OUT")
    held.first.say("focus", focus=True)
    held.first.wait_end()
    markers = (b"MARKER-IN", b"MARKER-OUT", b"MARKER-ERROR")
    assert _holding(session_lab, *markers) == []
    second.type("/exit\r")
    held.wait_gone()
    assert _holding(session_lab, *markers) == []
    lines = Path(session_lab.places.log).read_text("utf-8").splitlines()
    assert len(lines) == 1
    assert re.fullmatch(rf"\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ {held.id} ValueError helper\.py:\d+", lines[0])


def test_R3_T30_the_log_keeps_to_its_size():
    spot = places.resolve()
    places.prepare(spot)
    Path(spot.log).write_bytes(b"an old line of the log\n" * (262144 // 23))
    log = helper.Log(spot, "3f9a1c0b7d2e4f68")
    for number in range(100):
        try:
            raise (KeyError if number == 99 else ValueError)("MARKER")
        except Exception as exc:  # noqa: BLE001
            log.error(exc)
        assert os.path.getsize(spot.log) <= 262144
    assert " KeyError " in Path(spot.log).read_text("utf-8").splitlines()[-1]


def test_R3_T31_the_stored_conversation(session_lab):
    session_lab.install_agents()
    session_lab.configure_agents(patience=0.2)
    held = session_lab.begin()
    kept = [each for each in stored_frames("window") if each["from"] == "helper" and each["type"] == "J"]
    expected = {name: next(json.loads(each["payload"]) for each in kept if json.loads(each["payload"])["t"] == name)
                for name in ("welcome", "status", "windows", "size", "exit")}
    from tests.session_lab import Client

    client = Client(held.socket)
    session_lab.clients.append(client)
    sent = [each for each in stored_frames("window") if each["from"] == "window"]
    for each in sent:
        if json.loads(each["payload"]).get("t") == "leave" if each["type"] == "J" else False:
            break
        client.send(each["type"], each["payload"].encode())
        if each["type"] == "J" and json.loads(each["payload"])["t"] == "facts":
            session_lab.wait_agent("ready")
    client.message("size", 2)
    client.wait_output("you: hello")
    control = Client(held.socket)
    session_lab.clients.append(control)
    answers = [json.loads(each["payload"]) for each in stored_frames("control") if each["from"] == "helper"]
    for each in stored_frames("control"):
        if each["from"] == "control" and json.loads(each["payload"])["t"] != "end":
            control.send(each["type"], each["payload"].encode())
    for wanted in answers[:-1]:
        assert set(wanted) <= set(control.message(wanted["t"]))
    client.type("/exit\r")
    client.wait_end()
    for name, wanted in expected.items():
        found = client.named(name)
        assert found, name
        assert all(set(wanted) <= set(each) for each in found), name


def test_a_second_helper_cannot_take_a_held_conversation(session_lab):
    session_lab.install_agents()
    held = session_lab.hold(conversation="c-1")
    with pytest.raises(live.Taken) as caught:
        session_lab.begin(conversation="c-1")
    assert caught.value.holder == held.id


def test_a_helper_that_breaks_at_once_is_reported(session_lab):
    session_lab.install_agents()
    with pytest.raises(places.CannotStart, match="does not answer"):
        session_lab.begin(runtime=session_lab.runtime_copy(helper="raise ImportError"))
    with pytest.raises(places.CannotStart, match="KeyError"):
        session_lab.begin(runtime=session_lab.runtime_copy("second", helper="def _broken(*_):\n    raise KeyError\n"
                                                           "Helper._open_terminal = _broken"))


def test_a_missing_interpreter_is_reported(session_lab):
    with pytest.raises(places.CannotStart, match="cannot be started"):
        session_lab.begin(python="/nothing/python3")


def test_a_program_a_shell_would_run_itself(session_lab):
    path = session_lab.bin / "claude"
    path.write_text('echo "plain $1"\n')
    path.chmod(0o755)
    held = session_lab.begin("claude", "one")
    window = held.window()
    window.wait_output("plain one")
    window.wait_end()


def test_a_number_of_thousands_of_digits_does_not_end_the_session(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    held.first.type("raw " + (b"\x1b[?" + b"1" * 5000 + b"h").hex() + "\r")
    session_lab.wait_agent("wrote", pid=held.pid)
    held.say("still here")
    assert held.alive("helper")


SLOW_START = "import time\n_run = run_program\ndef run_program(*given):\n    time.sleep(0.4)\n    _run(*given)"


def test_R3_a_window_that_closes_before_the_agent_runs(session_lab):
    session_lab.install_agents()
    held = session_lab.begin(runtime=session_lab.runtime_copy(procs=SLOW_START))
    window = held.window()
    window.message("welcome")
    window.close()
    assert held.word() == {"say": "started"}
    held.wait_gone()
    assert session_lab.records() == []


def test_R3_a_window_that_leaves_before_the_agent_runs(session_lab):
    session_lab.install_agents()
    held = session_lab.begin(runtime=session_lab.runtime_copy(procs=SLOW_START))
    window = held.window()
    window.message("welcome")
    window.say("leave")
    window.wait_end()
    assert held.word() == {"say": "started"}
    assert session_lab.wait_record()["id"] == held.id and held.alive("helper")
    held.window().message("welcome")


def test_R3_only_full_windows_make_the_agent_wait():
    def window(full_since=None, slow=False, shows=True):
        return SimpleNamespace(full_since=full_since, slow=slow, shows=shows)

    full, slow, empty, parked = window(10.0), window(10.0, slow=True), window(), window(10.0, shows=False)
    loop = helper.Helper.__new__(helper.Helper)
    for windows, waits in (([full], True), ([full, slow, parked], True), ([full, empty], False), ([slow], False),
                           ([], False)):
        loop.windows = windows
        assert loop._all_full(10.05) is waits and not loop._all_full(10.2)


def test_R3_all_of_it_is_imported_at_the_start():
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from cfab_sessions import launch;"
            "print({'cfab_sessions.ending', 'concurrent.futures.thread'} & set(sys.modules))")
    done = subprocess.run([PYTHON, "-I", "-S", "-c", code, str(SESSIONS_DIR)], capture_output=True, text=True)
    assert "cfab_sessions.ending" in done.stdout and "concurrent.futures.thread" in done.stdout


@pytest.mark.skipif(os.environ.get("CFAB_TEST_USER_MANAGER") != "1" or not shutil.which("systemd-run"),
                    reason="uses the user's own systemd; set CFAB_TEST_USER_MANAGER=1 to run it")
def test_R3_the_real_systemd_run(session_lab):
    """The scope's name holds the session's ID, which is new, so no unit of the user's can be meant."""
    session_lab.install_agents()
    (session_lab.bin / "systemd-run").unlink()
    (session_lab.bin / "systemd-run").symlink_to(shutil.which("systemd-run"))
    env = session_lab.env(DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{os.getuid()}/bus")
    held = session_lab.hold(env=env)
    assert f"cfab-session-{held.id}.scope" in Path(f"/proc/{held.helper['pid']}/cgroup").read_text()
    held.leave()
