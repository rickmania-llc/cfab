"""Session places, records, live files, the index of agents and claims."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import live, places, procs, records
from tests.conftest import make_epic, make_feature
from tests.session_lab import SESSIONS_DIR, wait_for

SID = "3f9a1c0b7d2e4f68"
CLI_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CLI_ROOT.parents[1]


@pytest.fixture
def spot():
    """Prepared places in this test's own state and runtime folders."""
    found = places.resolve()
    places.prepare(found)
    return found


@pytest.fixture
def store(spot):
    return records.Records(spot)


def an_agent(name="claude", pid=None):
    return {"name": name, **procs.identity(pid or os.getpid())}


def a_helper(pid=None):
    who = procs.identity(pid or os.getpid())
    return {"pid": who["pid"], "start": who["start"], "version": "1.0", "proto": 1, "socket": "/r/x.sock"}


def a_record(sid=SID, folder="/work/store-ops", **options):
    options.setdefault("connection", "held")
    options.setdefault("helper", a_helper())
    return records.new_record(sid, options.pop("agent", None) or an_agent(), folder, **options)


def a_link(kind="feature", **names):
    names = names or {"epic": "store-ops", "feature": "stock-alerts"}
    return {"kind": kind, **names, "title": "Stock Alerts", "store": "/s", "branch": "main", "source": "command",
            "since": records.timestamp(), "did": []}


def child(code: str, *args: str, **options) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", textwrap.dedent(code), *args], cwd=CLI_ROOT,
                            stdout=subprocess.PIPE, text=True, **options)


@pytest.fixture
def gone_pid():
    process = subprocess.Popen(["true"])
    process.wait()
    return process.pid


def test_R8_T10_defaults_without_xdg_variables():
    found = places.resolve({"HOME": "/h"})
    assert found.data == "/h/.local/share/cfab/sessions"
    assert found.records == "/h/.local/state/cfab/sessions/records"
    assert found.settings == "/h/.config/cfab/sessions.json"
    assert found.off == "/h/.config/cfab/sessions.off"


def test_R8_T11_each_xdg_variable_moves_its_own_place(tmp_path):
    runtime = tmp_path / "r"
    runtime.mkdir(mode=0o700)
    found = places.resolve({"HOME": "/h", "XDG_DATA_HOME": "/d", "XDG_STATE_HOME": "/s", "XDG_CONFIG_HOME": "/c",
                            "XDG_RUNTIME_DIR": str(runtime)})
    assert (found.data, found.state, found.settings) == ("/d/cfab/sessions", "/s/cfab/sessions", "/c/cfab/sessions.json")
    assert found.runtime == f"{runtime}/cfab/sessions"


def test_R8_T12_empty_variable_is_unset():
    assert places.resolve({"HOME": "/h", "XDG_STATE_HOME": ""}).records == "/h/.local/state/cfab/sessions/records"


def test_R8_T13_runtime_falls_back_to_the_system_one(tmp_path, monkeypatch):
    root = tmp_path / "run-user"
    own = root / str(os.getuid())
    own.mkdir(parents=True)
    own.chmod(0o700)
    monkeypatch.setattr(places, "SYSTEM_RUNTIME_ROOT", str(root))
    opened = tmp_path / "open"
    opened.mkdir()
    opened.chmod(0o755)
    for env in ({"HOME": "/h"}, {"HOME": "/h", "XDG_RUNTIME_DIR": str(opened)}):
        assert places.resolve(env).runtime == f"{own}/cfab/sessions"


def test_R8_T14_no_private_runtime_directory_uses_the_state_directory(tmp_path, monkeypatch):
    root = tmp_path / "run-user"
    root.mkdir()
    monkeypatch.setattr(places, "SYSTEM_RUNTIME_ROOT", str(root))
    expected = "/h/.local/state/cfab/sessions/live"
    assert places.resolve({"HOME": "/h"}).runtime == expected
    own = root / str(os.getuid())
    own.mkdir()
    own.chmod(0o755)
    assert places.resolve({"HOME": "/h"}).runtime == expected
    own.chmod(0o700)
    other = os.getuid() + 1
    own.rename(root / str(other))
    monkeypatch.setattr(places.os, "getuid", lambda: other)
    assert places.resolve({"HOME": "/h"}).runtime == expected


@pytest.mark.parametrize("umask", [0, 0o077])
def test_R8_T15_private_modes_under_any_umask(umask):
    old = os.umask(umask)
    try:
        spot = places.resolve()
        places.prepare(spot)
        places.make_private(spot.data)
        store = records.Records(spot)
        store.create(a_record())
        store.update(SID, lambda record: record.update(status={}))
        live.write_live(spot, live.make_live(SID, an_agent(), a_helper(), "/", state_dir="/", store="/",
                                             start_options=None, started_at=""))
        live.write_index(spot, an_agent(), SID)
        claim = live.Claim(spot, "claude", "c-1", SID)
    finally:
        os.umask(old)
    seen = 0
    for top in (spot.state, spot.data, spot.runtime):
        for path in (Path(top), *Path(top).rglob("*")):
            seen += 1
            wanted = 0o700 if path.is_dir() else 0o600
            assert stat.S_IMODE(path.lstat().st_mode) == wanted, path
    assert seen >= 12
    claim.release()


@pytest.mark.parametrize("fault", ["link", "open", "foreign"])
@pytest.mark.parametrize("which", ["state", "runtime"])
def test_R8_T16_unsafe_folder_is_refused_and_left_alone(which, fault, tmp_path, monkeypatch):
    spot = places.resolve()
    folder = Path(getattr(spot, which))
    folder.parent.mkdir(parents=True)
    if fault == "link":
        real = tmp_path / "real"
        real.mkdir(mode=0o700)
        folder.symlink_to(real)
    else:
        folder.mkdir()
        folder.chmod(0o755 if fault == "open" else 0o700)
    before = folder.lstat().st_mode
    if fault == "foreign":
        monkeypatch.setattr(places.os, "getuid", lambda: os.geteuid() + 1)
    with pytest.raises(places.NotPrivate) as refused:
        places.prepare(spot)
    words = {"link": "symbolic link", "open": "open to other", "foreign": "another user"}[fault]
    assert str(folder) in str(refused.value) and words in str(refused.value)
    assert words in places.unusable(spot)
    assert folder.lstat().st_mode == before
    assert list(folder.iterdir()) == []


def test_R8_T17_shared_parent_is_accepted_as_it_is():
    spot = places.resolve()
    for folder in (Path(spot.config), Path(spot.data).parent):
        folder.mkdir(parents=True)
        folder.chmod(0o775)
    places.make_private(spot.data)
    assert places.unusable(spot) is None
    for folder in (Path(spot.config), Path(spot.data).parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o775


def test_R8_T18_socket_path_limit():
    fitting = "/r/" + "x" * 104
    assert places.check_socket_path(fitting) == fitting
    with pytest.raises(places.CannotStart, match="109"):
        places.check_socket_path("/r/" + "x" * 106)


def test_R8_T19_session_ids():
    made = [records.new_id() for _ in range(1000)]
    assert all(re.fullmatch(r"[0-9a-f]{16}", each) for each in made)
    assert len(set(made)) == 1000


def test_R8_T20_create_never_overwrites(store, spot):
    store.create(a_record())
    before = Path(store.path(SID)).read_bytes()
    with pytest.raises(records.Exists):
        store.create(a_record(folder="/elsewhere"))
    assert Path(store.path(SID)).read_bytes() == before
    assert os.listdir(spot.records) == [SID + ".json"]


def _shape(value):
    if isinstance(value, dict):
        return {key: _shape(each) for key, each in value.items() if key not in ("env",)}
    if isinstance(value, list):
        return [_shape(value[0])] if value and isinstance(value[0], dict) else "list"
    return "value"


def _readme_blocks() -> list[dict]:
    text = (SESSIONS_DIR / "README.md").read_text(encoding="utf-8")
    return [json.loads(block) for block in re.findall(r"```json\n(\{.*?\n\})\n```", text, re.S)]


def test_R8_T21_a_new_record_has_the_documented_keys(store):
    example = next(block for block in _readme_blocks() if "record_version" in block)
    record = a_record(conversation="c-1", windows=1)
    record["conversation"]["earlier"].append("c-0")
    records.set_type(record, "knowledge")
    records.set_type(record, "planner")
    records.set_link(record, a_link())
    store.create(record)
    written = store.read(SID)
    assert _shape(written) == _shape(example)
    assert written["record_version"] == 1


def test_R8_T22_times_are_utc_to_the_second(monkeypatch):
    monkeypatch.setenv("TZ", "UTC-05:30")
    time.tzset()
    try:
        monkeypatch.setattr(records.time, "time", lambda: 1766743200.987)
        record = a_record()
    finally:
        monkeypatch.undo()
        time.tzset()
    for key in ("started_at", "registered_at", "updated_at"):
        assert record[key] == "2025-12-26T10:00:00Z"
        assert records.seconds_of(record[key]) == 1766743200


WRITER = """
    import sys
    from cfab_cli.sessionlib import places, records
    store = records.Records(places.resolve())
    for n in range(1, 201):
        store.update(sys.argv[1], lambda r: r.update({sys.argv[2]: {"n": n}}), wait=30)
"""


def test_R8_T23_R8_T24_two_writers_and_a_reader(store):
    store.create(a_record())
    revision = store.read(SID)["revision"]
    writers = [child(WRITER, SID, field) for field in ("status", "link")]
    reads = 0
    while any(writer.poll() is None for writer in writers):
        assert store.read(SID)["id"] == SID
        reads += 1
    assert [writer.wait() for writer in writers] == [0, 0]
    assert reads > 50
    written = store.read(SID)
    assert written["status"] == {"n": 200} and written["link"] == {"n": 200}
    assert written["revision"] == revision + 400


def test_R8_T24_a_reader_never_sees_half_a_record(store):
    store.create(a_record())
    writer = child(WRITER, SID, "status")
    reader = child("""
        import json, sys, os
        reads = 0
        while os.path.exists(f"/proc/{sys.argv[2]}") and open(f"/proc/{sys.argv[2]}/stat").read().split(") ")[1][0] != "Z":
            assert json.load(open(sys.argv[1]))["id"] == sys.argv[3]
            reads += 1
        print(reads)
    """, store.path(SID), str(writer.pid), SID)
    out = reader.communicate(timeout=60)[0]
    writer.wait()
    assert reader.returncode == 0 and int(out) > 0


def test_R8_T25_a_writer_changes_its_own_fields_on_the_newest_content(store):
    store.create({**a_record(), "revision": 5})
    old = store.read(SID)
    store.update(SID, lambda record: record.update(link=a_link()))
    status = {**old["status"], "state": "working"}
    written = store.update(SID, lambda record: record.update(status=status))
    assert written["revision"] == 7
    assert store.read(SID)["status"]["state"] == "working"
    assert store.read(SID)["link"]["feature"] == "stock-alerts"


def test_R8_T26_unknown_keys_survive(store):
    record = {**a_record(), "future": {"a": 1}}
    record["conversation"]["x"] = 2
    store.create(record)
    store.update(SID, lambda found: found.update(status={"state": "working"}))
    written = store.read(SID)
    assert written["future"] == {"a": 1} and written["conversation"]["x"] == 2


def test_R8_T27_missing_keys_are_absent(store):
    record = a_record()
    for key in ("earlier_links", "windows", "start_options"):
        del record[key]
    store.create(record)
    assert "windows" not in store.read(SID)
    written = store.update(SID, lambda found: records.set_link(found, a_link()))
    written = store.update(SID, lambda found: records.set_link(found, None))
    assert len(written["earlier_links"]) == 1


def test_R8_T28_a_newer_record_is_read_and_never_written(store):
    store.create({**a_record(), "record_version": 2, "new": True})
    before = Path(store.path(SID)).read_bytes()
    found = store.read(SID)
    assert (found["id"], found["name"], found["status"]["state"]) == (SID, "claude: store-ops", "idle")
    for change in (lambda r: r.update(status={}), lambda r: records.set_link(r, a_link()),
                   lambda r: r.update(ended={}), lambda r: records.set_type(r, "planner")):
        with pytest.raises(records.Newer):
            store.update(SID, change)
    assert Path(store.path(SID)).read_bytes() == before


def test_R8_T29_unreadable_records_are_counted(store, spot):
    store.create(a_record())
    others = ["%016x" % n for n in (1, 2, 3)]
    Path(store.path(others[0])).write_text('{"id": "00')
    Path(store.path(others[1])).write_text("[1, 2]")
    Path(store.path(others[2])).mkdir()
    found, unreadable = store.scan()
    assert [record["id"] for record in found] == [SID]
    assert sorted(unreadable) == others


@pytest.fixture
def lock_held(store):
    store.create(a_record())
    store.update(SID, lambda record: None)
    holder = child("""
        import fcntl, sys, time
        handle = open(sys.argv[1], "r+")
        fcntl.flock(handle, fcntl.LOCK_EX)
        print("held", flush=True)
        time.sleep(60)
    """, store.path(SID)[:-5] + ".lock")
    assert holder.stdout.readline() == "held\n"
    yield
    holder.kill()
    holder.wait()


def test_R8_T30_a_held_lock_ends_the_wait_in_time(store, lock_held):
    before = Path(store.path(SID)).read_bytes()
    started = time.monotonic()
    with pytest.raises(records.Busy):
        store.update(SID, lambda record: record.update(status={}), wait=0.2)
    assert 0.2 <= time.monotonic() - started < 0.5
    started = time.monotonic()
    with pytest.raises(records.Busy):
        store.update(SID, lambda record: record.update(status={}))
    assert time.monotonic() - started < 0.1
    assert Path(store.path(SID)).read_bytes() == before


def test_R8_T31_a_failed_write_leaves_the_old_record(store, spot, monkeypatch):
    store.create(a_record())
    before = Path(store.path(SID)).read_bytes()

    def no_space(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(places.os, "rename", no_space)
    with pytest.raises(OSError):
        store.update(SID, lambda record: record.update(status={}))
    monkeypatch.undo()
    assert Path(store.path(SID)).read_bytes() == before
    assert sorted(os.listdir(spot.records)) == [SID + ".json", SID + ".lock"]


def test_R8_T32_removing_takes_the_lock_file_too(store, spot):
    store.create(a_record())
    for _ in range(5):
        store.update(SID, lambda record: None)
    assert sorted(os.listdir(spot.records)) == [SID + ".json", SID + ".lock"]
    assert store.remove(SID, allowed=lambda record: False) is False
    assert store.remove(SID, allowed=lambda record: True) is True
    assert os.listdir(spot.records) == []
    with pytest.raises(records.Missing):
        store.update(SID, lambda record: None)
    assert os.listdir(spot.records) == []


@pytest.mark.parametrize("agent, kind, link, expected", [
    ("claude", "planner", a_link(), "planner: stock-alerts"),
    ("claude", "planner", a_link("roadmap", epic="store-ops", roadmap="v2-port"), "planner: v2-port"),
    ("claude", "planner", a_link("epic", epic="store-ops"), "planner: store-ops"),
    ("claude", "knowledge", a_link("project", project="cart"), "knowledge: cart"),
    ("claude", "factory", a_link("run", run_id="r", epic="store-ops", feature="stock-alerts"), "factory: stock-alerts"),
    ("claude", "planner", None, "planner: store-ops"),
    ("claude", None, a_link(), "claude: stock-alerts"),
    ("agy", None, None, "agy: store-ops"),
])
def test_R8_T33_the_name(agent, kind, link, expected):
    record = a_record(agent=an_agent(agent))
    record.update(type=kind, link=link)
    assert records.build_name(record) == expected


def test_R8_T33_the_name_of_a_run_without_a_feature_and_of_the_root_folder():
    record = a_record(folder="/")
    assert record["name"] == "claude: /"
    record["link"] = a_link("run", run_id="5f5e971d-0388")
    assert records.build_name(record) == "claude: 5f5e971d"


def test_R8_T34_the_name_follows():
    record = a_record()
    records.set_type(record, "planner")
    records.set_link(record, a_link())
    assert record["name"] == "planner: stock-alerts"
    records.set_type(record, "factory")
    assert record["name"] == "factory: stock-alerts"
    records.set_link(record, a_link(epic="store-ops", feature="price-rules"))
    assert record["name"] == "factory: price-rules"


def test_R8_T35_a_new_type_remembers_the_old_one():
    record = {**a_record(), "type": "knowledge"}
    records.set_type(record, "planner", "2026-12-26T10:00:00Z")
    assert record["type"] == "planner"
    assert record["earlier_types"] == [{"type": "knowledge", "until": "2026-12-26T10:00:00Z"}]


def test_R8_T36_the_same_type_changes_nothing():
    record = {**a_record(), "type": "planner"}
    assert records.set_type(record, "planner") is False
    assert record["type"] == "planner" and record["earlier_types"] == []


def test_R8_T37_a_first_type_leaves_nothing_behind():
    record = a_record()
    records.set_type(record, "planner")
    assert record["earlier_types"] == []


def test_R8_T38_alive_needs_pid_start_and_boot(gone_pid):
    who = procs.identity(os.getpid())
    assert procs.alive(who)
    assert not procs.alive({**who, "start": who["start"] + 1})
    assert not procs.alive({**who, "boot": "another"})
    assert not procs.alive({**who, "pid": gone_pid})
    assert not procs.alive(None)


def test_R8_T38_an_ended_process_nobody_collected_is_gone():
    process = subprocess.Popen(["sleep", "60"])
    who = procs.identity(process.pid)
    assert procs.alive(who)
    process.kill()
    wait_for(lambda: procs.read_stat(process.pid).state == "Z")
    assert not procs.alive(who)
    process.wait()


def test_R8_T39_a_program_name_with_brackets(tmp_path):
    program = tmp_path / "a) 1 (b"
    program.symlink_to("/usr/bin/sleep")
    process = subprocess.Popen([str(program), "60"])
    try:
        wait_for(lambda: b"a) 1 (b" in Path(f"/proc/{process.pid}/comm").read_bytes())
        first = procs.start_time(process.pid)
        assert first is not None and procs.start_time(process.pid) == first
        assert procs.parent(process.pid) == os.getpid()
    finally:
        process.kill()
        process.wait()


def test_R8_T40_what_a_session_lives_by(gone_pid):
    dead = {**procs.identity(os.getpid()), "pid": gone_pid}
    held = a_record(agent={"name": "claude", **dead})
    assert records.is_live(held)
    assert not records.is_live({**a_record(), "helper": {**a_helper(), "pid": gone_pid}})
    assert records.is_live(a_record(connection="not_connected", helper=None))
    assert not records.is_live({**held, "ended": {"how": "ended"}})


LIVE_KEYS = {"live_version", "id", "agent", "helper", "conversation", "folder", "start_options", "state_dir", "store",
             "started_at"}


def test_R8_T41_live_file_and_index(spot):
    agent = an_agent()
    made = live.make_live(SID, agent, a_helper(), "/work", state_dir=spot.state, store="/s", start_options=None,
                          started_at=records.timestamp())
    live.write_live(spot, made)
    live.write_index(spot, agent, SID)
    written = json.loads(Path(spot.live, SID + ".json").read_text())
    assert set(written) == LIVE_KEYS and written["conversation"] is None
    example = next(block for block in _readme_blocks() if "live_version" in block)
    assert set(example) == LIVE_KEYS
    assert Path(spot.procs, f"{agent['pid']}-{agent['start']}").read_text() == SID
    assert live.lookup(spot, agent["pid"], agent["start"]) == SID
    assert live.lookup(spot, agent["pid"], agent["start"] + 1) is None


def test_R8_T42_a_store_is_never_resolved(tmp_path, monkeypatch):
    for branch in ("main", "other"):
        (tmp_path / branch).mkdir()
    link = tmp_path / "store"
    link.symlink_to(tmp_path / "main")
    configured = places.store_path({"CFAB_DIR": str(link)})
    assert configured == str(link)
    link.unlink()
    link.symlink_to(tmp_path / "other")
    monkeypatch.chdir(tmp_path)
    assert live.same_store(configured, str(link)) and live.same_store(configured, "store")
    assert live.same_store(configured, places.store_path({"CFAB_DIR": "store"}))
    assert not live.same_store(configured, str(tmp_path / "other"))


def test_R8_T42_the_default_store():
    assert places.store_path({"HOME": "/h"}) == "/h/.cfab" == places.store_path({"HOME": "/h", "CFAB_DIR": "~/.cfab"})


def test_R8_T43_a_claim_file(spot):
    claim = live.Claim(spot, "claude", "c-1", SID)
    path = Path(spot.claims, "claude-" + hashlib.sha256(b"c-1").hexdigest()[:32])
    assert path.read_text() == SID
    claim.release()
    assert not path.exists()


CLAIMER = """
    import sys, time
    from cfab_cli.sessionlib import live, places
    claim = live.Claim(places.resolve(), "claude", "c-1", sys.argv[1])
    print("held", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def claimer(spot):
    process = child(CLAIMER, SID)
    assert process.stdout.readline() == "held\n"
    yield process
    process.kill()
    process.wait()


def test_R8_T44_a_claimed_conversation(spot, claimer):
    with pytest.raises(live.Taken) as taken:
        live.Claim(spot, "claude", "c-1", "0" * 16)
    assert taken.value.holder == SID and SID in str(taken.value)
    live.Claim(spot, "agy", "c-1", "0" * 16).release()


def test_R8_T45_a_claim_ends_with_its_holder(spot, claimer):
    claimer.kill()
    claimer.wait()
    path = live.claim_path(spot, "claude", "c-1")
    assert os.path.exists(path)
    claim = live.Claim(spot, "claude", "c-1", "0" * 16)
    assert Path(path).read_text() == "0" * 16
    claim.release()


def _files_of(spot, sid, helper, agent):
    made = live.make_live(sid, agent, helper, "/", state_dir="/", store="/", start_options=None, started_at="")
    live.write_live(spot, made)
    live.write_index(spot, agent, sid)
    with socket.socket(socket.AF_UNIX) as bound:
        bound.bind(spot.socket(sid))
    return [Path(spot.live, sid + ".json"), Path(spot.procs, f"{agent['pid']}-{agent['start']}"),
            Path(spot.socket(sid))]


def test_R8_T46_leftovers_are_swept(spot, gone_pid, claimer):
    claimer.kill()
    claimer.wait()
    gone = {**a_helper(), "pid": gone_pid}
    files = _files_of(spot, SID, gone, {**an_agent(), "pid": gone_pid})
    assert sorted(map(str, files)) == sorted(live.leftovers(spot))
    assert live.sweep(spot) == 3
    assert not any(path.exists() for path in files)
    assert os.listdir(spot.claims) == []


def test_R8_T47_the_sweep_leaves_a_live_session_alone(spot, claimer):
    files = _files_of(spot, SID, a_helper(), an_agent())
    other = {"name": "claude", **procs.identity(os.getppid())}
    live.write_index(spot, other, "0" * 16)
    files.append(Path(spot.procs, f"{other['pid']}-{other['start']}"))
    files.append(Path(live.claim_path(spot, "claude", "c-1")))
    assert live.sweep(spot) == 0
    assert all(path.exists() for path in files)


def test_R8_T48_a_record_survives_a_branch_switch(session_lab):
    make_epic(session_lab.store, "store-ops")
    make_feature(session_lab.store, "store-ops", "stock-alerts")
    session_lab.make_branches("main", "other")
    places.prepare(session_lab.places)
    store = records.Records(session_lab.places)
    store.create({**a_record(), "link": a_link()})
    before = Path(store.path(SID)).read_bytes()
    done = session_lab.cfab("branch", "switch", "other")
    assert done.returncode == 0, done.stdout + done.stderr
    assert session_lab.store.resolve().name == "other"
    assert not (session_lab.store / "planning").exists()
    assert Path(store.path(SID)).read_bytes() == before
    assert store.read(SID)["link"]["title"] == "Stock Alerts"


def test_R8_T49_the_package_link_is_stored_as_a_link():
    import cfab_cli.sessionlib

    assert cfab_cli.sessionlib.RECORD_VERSION == 1
    path = "cfab/cfab-cli/cfab_cli/sessionlib"
    entry = subprocess.run(["git", "ls-files", "-s", path], cwd=REPO_ROOT, capture_output=True, text=True).stdout
    assert entry.startswith("120000 ")
    target = subprocess.run(["git", "show", f":{path}"], cwd=REPO_ROOT, capture_output=True, text=True).stdout
    assert target == "../../deploy/sessions/cfab_sessions"


def test_R8_T50_the_runtime_needs_only_the_standard_library():
    files = sorted(SESSIONS_DIR.rglob("*.py"))
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 10))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [each.name for each in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or top == "cfab_sessions", f"{path}: {name}"
                assert top != "tomllib"


UNDECODABLE = os.fsdecode(b"/work/caf\xe9")


def test_a_folder_name_that_is_no_text(spot, store):
    store.create(a_record(folder=UNDECODABLE))
    assert store.read(SID)["folder"] == UNDECODABLE
    live.write_live(spot, live.make_live(SID, an_agent(), a_helper(), UNDECODABLE, state_dir="/", store="/",
                                         start_options=None, started_at=""))
    assert live.read_live(spot, SID)["folder"] == UNDECODABLE


def test_an_unreadable_live_file_is_no_proof_that_its_helper_is_gone(spot):
    path = Path(live.live_path(spot, SID))
    path.write_text("{broken")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(spot.socket(SID))
        server.listen(1)
        live.sweep(spot)
        assert path.exists() and os.path.exists(spot.socket(SID))
    live.sweep(spot)
    assert not path.exists() and not os.path.exists(spot.socket(SID))


WRONG = [{"agent": "claude"}, {"helper": "x"}, {"status": "idle"}, {"windows": 3}, {"conversation": "c-1"},
         {"ended": "yes"}, {"link": "store-ops"}, {"earlier_runs": {}}, {"start_options": {"args": 5}},
         {"status": {"state": []}}]


@pytest.mark.parametrize("wrong", WRONG)
def test_a_field_of_the_wrong_kind_makes_a_record_unreadable(store, wrong):
    store.create(a_record())
    path = Path(store.path(SID))
    path.write_text(json.dumps({**json.loads(path.read_text()), **wrong}))
    assert store.scan() == ([], [SID]) and store.settle() == []
    with pytest.raises(records.Unreadable):
        store.read(SID)


def test_a_newer_record_is_shown_without_the_fields_that_are_not_understood(store):
    store.create({**a_record(), "record_version": 2, "windows": 3, "status": {"state": [], "since": "x"}})
    found, unreadable = store.scan()
    assert unreadable == [] and "windows" not in found[0] and found[0]["status"] == {"since": "x"}
