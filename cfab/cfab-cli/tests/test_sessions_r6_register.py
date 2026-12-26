"""A session gets its record by itself: from a typed command, or from a call of the CLI."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import click
import pytest

from cfab_cli.cli import UNCOUNTED_VERBS, cli
from cfab_cli.sessionlib import join, procs, records, work
from cfab_cli.sessionlib import live as live_mod
from cfab_cli.setup import sessions as setup_sessions
from tests.session_lab import CLI_ROOT, PYTHON, SESSIONS_DIR, wait_for
from tests.test_sessions_r2_aside import outside


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


@pytest.fixture
def cli_lab(lab):
    lab.install_cfab()
    lab.make_store()
    return lab


def known(lab, name="c-1", program="claude"):
    """The arguments that start a fake agent in a conversation with this name."""
    folder = lab.home / "fake-conversations" / program
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text("[]")
    return ("--resume" if program == "claude" else "--conversation", name)


def direct(lab, program="claude", *args, **options):
    """An agent on a terminal, with no helper above it."""
    terminal = lab.terminal(lab.bin / program, *args, **options)
    lab.wait_agent("ready", pid=terminal.process.pid)
    return terminal


def hook(lab, pid, send, given, *arguments):
    """Run the hook below an agent, the way a plugin would, with input of the test's own."""
    path = lab.root / "given.json"
    path.write_text(json.dumps(given))
    ran = lab.did(pid, shlex.join([PYTHON, "-I", "-S", str(SESSIONS_DIR / "hook.py"), *arguments]) + f" < {path}", send)
    assert (ran["code"], ran["err"]) == (0, "")
    return ran["out"]


def event(name, conversation, **more):
    return {"hook_event_name": name, "session_id": conversation, "cwd": "/", **more}


def raw(lab, session_id):
    return Path(lab.places.records, f"{session_id}.json").read_bytes()


def record_of(lab, held):
    try:
        return lab.store_of_records.read(held.id)
    except records.Missing:
        return None


def test_R6_T1_a_typed_command(lab):
    held = lab.hold("claude", *known(lab))
    held.say("/cfab-planner")
    record, = lab.records()
    assert (record["agent"]["name"], record["agent"]["pid"]) == ("claude", held.pid)
    assert (record["type"], record["folder"], record["conversation"]["id"]) == ("planner", str(lab.work), "c-1")
    assert (record["connection"], record["helper"]["socket"]) == ("held", held.socket)


def test_R6_T2_the_helper_adds_what_it_knows(lab):
    held = lab.hold()
    count = len(lab.agent_log(held.pid, "asked"))
    held.first.type("ask\r")
    lab.wait_agent("asked", count=count + 1, pid=held.pid)
    held.first.type("x")
    held.first.type("/cfab-planner\r")
    lab.wait_agent("turn", pid=held.pid)
    record = lab.wait_record(lambda each: each["status"]["source"] == "agent")
    assert record["windows"]["open"] == 1
    held.first.type("raw " + b"\x1b]7501;state=working\x1b\\".hex() + "\r")
    lab.wait_record(lambda each: each["status"]["state"] == "working" and each["windows"]["open"] == 1)


def test_R6_T3_a_lost_message(lab):
    held = lab.hold()
    held.first.type("raw " + b"\x1b]7501;state=working\x1b\\".hex() + "\r")
    held.first.message("status", 2)
    lab.store_of_records.create({**records.from_live(live_mod.read_live(lab.places, held.id)),
                                 "windows": {"open": 0}})
    held.first.type("raw " + b"\x1b]7501;state=idle\x1b\\".hex() + "\r")
    lab.wait_record(lambda each: each["status"]["state"] == "idle" and each["status"]["source"] == "agent"
                    and each["windows"]["open"] == 1)


STARTS = {"/cfab-planner": "planner", "/cfab-planner stock": "planner", "/cfab-knowledge": "knowledge",
          "/cfab-knowledge systems add x": "knowledge", "/cfab-index": "index", "/cfab-index status": "index",
          "/cfab-factory run a/b/c": "factory", "/cfab-factory resume 1": "factory", "/cfab-factory fix it": "factory",
          "/cfab-review": "review", "/cfab-review abc": "review"}


def types_of(lab, texts):
    """The type each text gives a session of its own; False for no record."""
    found = {}
    for text in texts:
        held = lab.hold()
        if "\n" in text or "\t" in text:
            hook(lab, held.pid, held.first.type, event("UserPromptSubmit", "c-9", prompt=text), "claude")
        else:
            held.say(text)
        record = record_of(lab, held)
        found[text] = record["type"] if record else False
        held.leave()
    return found


def test_R6_T4_commands_that_start_work(lab):
    assert types_of(lab, STARTS) == STARTS


LOOKS = [f"/cfab-planner {word}" for word in ("status", "show", "list", "validate")]
LOOKS += [f"/cfab-knowledge {word}" for word in ("status", "show", "list", "validate", "diff", "systems status",
                                                 "systems diff", "systems list")]
LOOKS += [f"/cfab-factory {word}" for word in ("status", "cleanup", "list", "show")]
LOOKS += [f"/cfab-review {word}" for word in ("status", "list", "show")]
LOOKS += ["/cfab search x"]
LINK = {"kind": "feature", "epic": "store-ops", "feature": "stock-alerts", "roadmap": None, "project": None,
        "run_id": None, "title": "Stock Alerts", "source": "call", "since": "2026-01-01T00:00:00Z", "did": []}


def test_R6_T5_commands_that_only_look(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    lab.store_of_records.update(held.id, lambda record: records.set_link(record, dict(LINK)), 2)
    for text in LOOKS:
        held.say(text)
        record = record_of(lab, held)
        assert (record["type"], record["earlier_types"], record["link"]) == ("planner", [], LINK), text
    hook(lab, held.pid, held.first.type, event("UserPromptSubmit", "c-9", prompt="/cfab-sessions"), "claude")
    assert (record_of(lab, held)["type"], record_of(lab, held)["link"]) == ("planner", LINK)


def test_R6_T6_a_look_registers_without_a_type(lab):
    assert types_of(lab, ["/cfab-factory status", "/cfab"]) == {"/cfab-factory status": None, "/cfab": None}
    held = lab.hold()
    hook(lab, held.pid, held.first.type, event("UserPromptSubmit", "c-9", prompt="/cfab-sessions"), "claude")
    assert record_of(lab, held)["type"] is None


def test_R6_T7_the_factory_command_alone(lab):
    planner, fresh = lab.hold(), lab.hold()
    planner.say("/cfab-planner")
    planner.say("/cfab-factory")
    fresh.say("/cfab-factory")
    assert (record_of(lab, planner)["type"], record_of(lab, fresh)["type"]) == ("planner", "factory")


def test_R6_T8_spelling_variants(lab):
    texts = ["/cfab:cfab-planner", "/cfab-planner ", "/cfab-planner\tx", "/cfab-planner\nsecond line",
             "/cfab:cfab-planner STATUS"]
    assert list(types_of(lab, texts).values()) == ["planner"] * 4 + [None]


def test_R6_T9_near_misses(lab):
    texts = ["/cfabx", "/cfab-plannerx", " /cfab-planner", "run /cfab-planner", "/other:cfab-planner", "cfab-planner",
             "/CFAB-planner"]
    held = {}
    for text in texts:
        held[text] = lab.hold()
        hook(lab, held[text].pid, held[text].first.type, event("UserPromptSubmit", "c-9", prompt=text), "claude")
        assert record_of(lab, held[text]) is None, text


def verbs(group, before=""):
    for name, command in group.commands.items():
        path = f"{before} {name}".strip()
        if isinstance(command, click.Group):
            yield from verbs(command, path)
        else:
            yield path


def test_R6_T10_the_table_and_the_cli_agree():
    counted = {verb for verb in verbs(cli) if verb.split()[0] not in UNCOUNTED_VERBS}
    named = set(work.VERBS) | work.UNLINKED
    assert (counted - named, named - counted, set(work.VERBS) & work.UNLINKED) == (set(), set(), set())


def test_R6_T11_a_call_registers(cli_lab):
    held = cli_lab.hold()
    assert cli_lab.ran(held, "cfab list epics")["code"] == 0
    record, = cli_lab.records()
    assert (record["id"], record["type"], record["link"]) == (held.id, None, None)


def test_R6_T12_calls_that_do_not_count(cli_lab):
    held = cli_lab.hold()
    for call in ("setup --check", "config show", "model status", "doctor", "validate", "--version", "--help",
                 "create-epic --help", "index next --help"):
        cli_lab.ran(held, f"cfab {call}")
        assert cli_lab.records() == [], call


def test_R6_T13_a_read_moves_nothing(cli_lab):
    held = cli_lab.hold()
    held.say("/cfab-planner")
    cli_lab.store_of_records.update(held.id, lambda record: records.set_link(record, dict(LINK)), 2)
    for call in ("show feature store-ops price-rules", "index next cart"):
        assert cli_lab.ran(held, f"cfab {call}")["out"].startswith("{")
        record = record_of(cli_lab, held)
        assert (record["type"], record["link"]) == ("planner", LINK)


def test_R6_T14_the_answer_is_always_the_same(cli_lab):
    lab = cli_lab
    broken = lab.root / "broken"
    shutil.copytree(CLI_ROOT / "cfab_cli", broken / "cfab_cli", ignore=shutil.ignore_patterns("__pycache__"))
    with open(broken / "cfab_cli/sessionlib/join.py", "a", encoding="utf-8") as handle:
        handle.write("\nraise RuntimeError('broken')\n")
    script = (lab.bin / "cfab").read_text()
    (lab.bin / "cfab-broken").write_text(script.replace(f'PYTHONPATH="{CLI_ROOT}"', f'PYTHONPATH="{broken}"'))
    (lab.bin / "cfab-broken").chmod(0o755)
    clean = lab.root / "clean"
    shutil.copytree(lab.store, clean, symlinks=True)
    calls = ["list epics", 'create-epic price-rules "Price Rules"', 'create-epic store-ops "Store Ops"']

    def plain(text):
        text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(\+00:00|Z)?", "TIME", text)
        return text.replace(str(broken), str(CLI_ROOT))

    def by_itself(call):
        done = lab.cfab(*shlex.split(call))
        return done.returncode, done.stdout, done.stderr

    def inside(held, program):
        def run(call):
            ran = lab.ran(held, f"{program} {call}")
            return ran["code"], ran["out"], ran["err"]
        return run

    def results(run):
        shutil.rmtree(lab.store)
        shutil.copytree(clean, lab.store, symlinks=True)
        return [(code, plain(out), plain(err)) for code, out, err in map(run, calls)]

    expected = results(by_itself)
    assert [code == 0 for code, _out, _err in expected] == [True, True, False]
    held = lab.hold()
    assert results(inside(held, "CFAB_SESSIONS_RECORD=off cfab")) == expected
    assert results(inside(held, "cfab-broken")) == expected
    assert lab.records() == []
    os.chmod(lab.places.records, 0o500)
    assert results(inside(held, "cfab")) == expected
    os.chmod(lab.places.records, 0o700)
    assert lab.records() == []
    assert results(inside(held, "cfab")) == expected
    assert len(lab.records()) == 1


@pytest.mark.parametrize("way", ["call", "hook"])
def test_R6_T15_without_the_helper(cli_lab, way):
    lab = cli_lab
    terminal = direct(lab, "claude", *known(lab))
    pid = terminal.process.pid
    if way == "call":
        lab.did(pid, "cfab list epics", terminal.send)
    else:
        terminal.line("/cfab-planner")
        lab.wait_agent("turn", pid=pid)
    record, = lab.records()
    assert (record["connection"], record["helper"], record["status"]["state"]) == ("not_connected", None, "unknown")
    assert record["conversation"]["id"] == "c-1" and record["folder"] == str(lab.work)
    who = procs.identity(pid)
    assert {key: record["agent"][key] for key in who} == who
    assert abs(records.seconds_of(record["started_at"]) - time.time()) < 60
    assert live_mod.lookup(lab.places, who["pid"], who["start"]) == record["id"]


def test_R6_T16_two_at_the_same_moment(cli_lab):
    lab = cli_lab
    terminal = direct(lab)
    given = lab.root / "given.json"
    given.write_text(json.dumps(event("UserPromptSubmit", "c-1", prompt="/cfab-planner")))
    hook_line = shlex.join([PYTHON, "-I", "-S", str(SESSIONS_DIR / "hook.py"), "claude"])
    lab.did(terminal.process.pid, f"(cfab list epics & cfab list epics & {hook_line} < {given} & wait)", terminal.send)
    record, = lab.records()
    assert record["agent"]["pid"] == terminal.process.pid


def test_R6_T17_an_agent_inside_a_session(cli_lab):
    lab = cli_lab
    held = lab.hold()
    held.say("/cfab-planner")
    lab.wait_record(lambda each: each["status"]["state"] == "idle" and each["status"]["source"] == "agent")
    held.first.quiet()
    before = raw(lab, held.id)
    given = lab.root / "inner.json"
    given.write_text(json.dumps(event("UserPromptSubmit", "c-2", prompt="/cfab-knowledge")))
    inner = f'run {PYTHON} -I -S {SESSIONS_DIR}/hook.py claude < {given}; cfab create-epic price-rules Rules'
    ran = lab.ran(held, f"claude -p {shlex.quote(inner)}")
    assert ran["code"] == 0 and '"ok": true' in ran["out"]
    assert raw(lab, held.id) == before and len(lab.records()) == 1


def test_R6_T18_a_detached_process(cli_lab):
    lab = cli_lab
    held = lab.hold("claude", *known(lab))
    outside(lab, "cfab list epics | tr -d '\\n'", CLAUDE_CODE_SESSION_ID="c-1")
    record, = lab.records()
    assert (record["id"], record["connection"]) == (held.id, "held")


def test_R6_T19_another_store_or_state(cli_lab):
    lab = cli_lab
    held = lab.hold()
    held.say("/cfab-planner")
    held.first.quiet()
    before = raw(lab, held.id)
    other = lab.root / "other-store"
    shutil.copytree(lab.store, other)
    for change in (f"CFAB_DIR={other}", f"XDG_STATE_HOME={lab.root}/state"):
        ran = lab.ran(held, f"{change} cfab create-epic price-rules Rules")
        assert ran["code"] == 0, ran
        assert raw(lab, held.id) == before
    assert len(lab.records()) == 1


def test_R6_T20_a_branch_switch(cli_lab):
    lab = cli_lab
    lab.make_branches("main", "other")
    shutil.copytree(lab.store.resolve(), lab.store.resolve().parent / "other", dirs_exist_ok=True)
    held = lab.hold()
    for call in ("branch switch other", "list epics"):
        ran = lab.ran(held, f"cfab {call}")
        assert ran["code"] == 0, ran
        assert [each["id"] for each in lab.records()] == [held.id]
    assert os.readlink(lab.store).endswith("other")


def test_R6_T21_clear_keeps_one_record(lab):
    held = lab.hold("claude", *known(lab))
    held.say("/cfab-planner")
    held.first.type("/clear\r")
    new = lab.wait_agent("cleared", pid=held.pid)["conversation"]
    assert lab.wait_record(lambda each: each["conversation"]["id"] == new)["conversation"]["earlier"] == ["c-1"]


def test_R6_T22_clear_is_learned_from_the_next_message(lab):
    held = lab.hold("agy", *known(lab, program="agy"))
    held.say("/cfab-planner")
    held.first.type("/clear\r")
    new = lab.wait_agent("cleared", pid=held.pid)["conversation"]
    held.say("hello")
    assert lab.wait_record(lambda each: each["conversation"]["id"] == new)["conversation"]["earlier"] == ["c-1"]


@pytest.mark.parametrize("held", [True, False])
def test_R6_T23_other_changes_of_the_conversation(lab, held):
    if held:
        session = lab.hold("claude", *known(lab))
        pid, send = session.pid, session.first.type
    else:
        terminal = direct(lab, "claude", *known(lab))
        pid, send = terminal.process.pid, terminal.send
    send("/cfab-planner\r")
    lab.wait_agent("turn", pid=pid)
    for source, conversation in (("resume", "c-2"), ("fork", "c-3"), ("compact", "c-3")):
        hook(lab, pid, send, event("SessionStart", conversation, source=source), "claude")
    lab.wait_record(lambda each: each["conversation"] == {"id": "c-3", "earlier": ["c-1", "c-2"]})


def test_R6_T24_the_claim_moves(lab):
    held = lab.hold("claude", *known(lab))
    hook(lab, held.pid, held.first.type, event("SessionStart", "c-2", source="resume"), "claude")
    wait_for(lambda: held.info()["conversation"] == "c-2")
    live_mod.Claim(lab.places, "claude", "c-1", records.new_id()).release()
    with pytest.raises(live_mod.Taken):
        live_mod.Claim(lab.places, "claude", "c-2", records.new_id())
    assert live_mod.read_live(lab.places, held.id)["conversation"] == "c-2"


def test_R6_T25_a_taken_conversation(lab):
    other = lab.hold("claude", *known(lab, "c-2"))
    held = lab.hold("claude", *known(lab))
    held.say("/cfab-planner")
    hook(lab, held.pid, held.first.type, event("SessionStart", "c-2", source="resume"), "claude")
    wait_for(lambda: record_of(lab, held)["conversation"]["id"] == "c-2")
    held.say("still here")
    assert held.alive("agent") and held.alive("helper") and other.alive("helper")


def test_R6_T26_the_fallback_acts(lab):
    lab.configure_agents(no_hooks=["1.1"])
    held = lab.hold("agy")
    held.say("/cfab-planner")
    assert record_of(lab, held)["type"] == "planner"
    assert {each["out"] for each in lab.agent_log(held.pid, "hook")} == {"{}"}


def native(text, number=0):
    return {"hookEventName": "PreInvocation", "conversationId": "c-1", "cwd": "/", "invocationNum": number,
            "lastUserInput": text}


def test_R6_T27_the_fallback_is_not_needed(lab):
    seen = lab.hold("agy")
    seen.say("hello")
    assert hook(lab, seen.pid, seen.first.type, native("/cfab-planner"), "agy", "native") == "{}"
    lab.configure_agents(no_hooks=["1.1", "native"])
    unseen = lab.hold("agy")
    assert hook(lab, unseen.pid, unseen.first.type, native("/cfab-planner", 1), "agy", "native") == "{}"
    assert lab.records() == []


def test_R6_T28_the_fallback_does_not_repeat(lab):
    lab.configure_agents(no_hooks=["1.1"])
    held = lab.hold("agy")
    held.say("/cfab-knowledge")
    lab.store_of_records.update(held.id, lambda record: records.set_type(record, "planner"), 2)
    held.first.type("again\r")
    lab.wait_agent("turn", count=2, pid=held.pid)
    assert record_of(lab, held)["type"] == "planner"


def holding(lab, text):
    """The files with *text* in them, the fake agents' own aside."""
    found = []
    for root in (lab.root, lab.runtime_root):
        for path in root.rglob("*"):
            own = path.relative_to(root).as_posix().startswith(("home/fake-", "home/.claude/sessions"))
            if path.is_file() and not own and text.encode() in path.read_bytes():
                found.append(path)
    return found


def test_R6_T29_the_fallback_keeps_a_digest(lab):
    lab.configure_agents(no_hooks=["1.1"])
    held = lab.hold("agy")
    held.say("/cfab-planner MARKER")
    assert record_of(lab, held) and list(Path(lab.places.live).glob("*.hook"))
    assert holding(lab, "MARKER") == []


def test_R6_T30_no_words_are_kept(lab):
    held = lab.hold()
    held.say("/cfab-planner MARKER do something secret")
    held.first.quiet()
    assert record_of(lab, held) and holding(lab, "MARKER") == []


def written(tmp_path, interpreter="/opt/py/python3", runtime="/h/.local/share/cfab/sessions"):
    files = setup_sessions.hook_files(SESSIONS_DIR, tmp_path / ".claude", tmp_path / ".gemini/config", interpreter,
                                      Path(runtime))
    return {each.dest.relative_to(tmp_path).as_posix(): each for each in files}


CLAUDE = ".claude/skills/cfab-hooks/"
AGY = ".gemini/config/plugins/cfab-hooks/"
FALLBACK = ".gemini/config/plugins/cfab-hooks-fallback/"
SCHEMAS = "https://agent-plugins.org/schemas/1.1.0/"


def test_R6_T31_the_manifests(tmp_path):
    files = written(tmp_path)
    assert set(files) == {CLAUDE + ".claude-plugin/plugin.json", CLAUDE + "hooks/hooks.json",
                          *(root + name for root in (AGY, FALLBACK) for name in ("plugin.json", "hooks.json", "hook"))}
    read = {name: json.loads(each.content) for name, each in files.items() if name.endswith(".json")}
    hooks = read[CLAUDE + "hooks/hooks.json"]["hooks"]
    assert set(hooks) == {"UserPromptSubmit", "SessionStart", "SessionEnd"}
    for groups in hooks.values():
        (only,), = [group["hooks"] for group in groups]
        assert only["command"] == "/opt/py/python3"
        assert only["args"] == ["-I", "-S", "/h/.local/share/cfab/sessions/hook.py", "claude"]
    assert read[AGY + "plugin.json"]["$schema"] == SCHEMAS + "plugin.schema.json"
    assert read[AGY + "hooks.json"]["$schema"] == SCHEMAS + "hooks.schema.json"
    assert read[AGY + "hooks.json"]["hooks"]["UserPromptSubmit"][0]["command"] == "./hook"
    assert "$schema" not in read[FALLBACK + "plugin.json"]
    group, = read[FALLBACK + "hooks.json"].values()
    assert group["PreInvocation"][0]["command"] == "./hook"


def test_R6_T32_no_other_path_and_no_skill(tmp_path):
    files = written(tmp_path)
    for name, each in files.items():
        for path in re.findall(r"(?<![:/\w.])/[^\s\"']+", each.content.decode()):
            assert path in ("/bin/sh", "/opt/py/python3") or path.startswith("/h/.local/share/cfab/sessions/"), name
        assert not each.template.split("/")[-1].startswith(".") and "/." not in each.template
        assert Path(name).name != "SKILL.md"


def test_R6_T33_modes_and_limits(tmp_path):
    files = written(tmp_path)
    assert {name for name, each in files.items() if each.executable} == {AGY + "hook", FALLBACK + "hook"}
    limits = {root: re.findall(r'"timeout": ?(\d+)', files[root].content.decode())
              for root in (CLAUDE + "hooks/hooks.json", AGY + "hooks.json", FALLBACK + "hooks.json")}
    # The 1.1 form has no field for a time limit: its schema refuses a hook that states one.
    assert list(limits.values()) == [["5"] * 3, [], ["5"]]


def test_R6_T34_a_space_and_a_quote_in_the_path(session_lab):
    runtime = session_lab.root / "it's a home" / "sessions"
    runtime.parent.mkdir()
    session_lab.runtime_copy("copy").rename(runtime)
    session_lab.install_agents()
    session_lab.deploy_hooks(runtime=runtime)
    for program in ("claude", "agy"):
        session_lab.hold(program).say("hello")
    done = [each for pid in session_lab.agent_pids() for each in session_lab.agent_log(pid, "hook")]
    assert {(each["form"], each["code"], each["out"], each["err"]) for each in done} == {
        ("claude", 0, "", ""), ("1.1", 0, "", ""), ("native", 0, "{}", "")}
    given = json.dumps(event("UserPromptSubmit", "c-1", prompt="x"))
    trace = subprocess.run(["/bin/sh", "-x", str(session_lab.home / AGY / "hook")], input=given, text=True,
                           capture_output=True, env=session_lab.env(CFAB_SESSIONS_RECORD="off"))
    assert "it's a home" in trace.stderr.replace("'\\''", "'").replace("'\"'\"'", "'") and trace.stdout == ""


@pytest.fixture
def registered(cli_lab):
    held = cli_lab.hold()
    held.say("/cfab-planner")
    held.first.quiet()
    return held


def locked(lab, session_id):
    return records.Lock(os.path.join(lab.places.records, session_id + ".lock"), 5)


def test_R6_T35_the_hook_gives_up(cli_lab, registered):
    with locked(cli_lab, registered.id):
        before = raw(cli_lab, registered.id)
        registered.say("/cfab-knowledge")
        done = cli_lab.agent_log(registered.pid, "hook")[-1]
        assert (done["code"], done["out"], done["err"]) == (0, "", "") and 0.2 <= done["took"] < 0.5
        assert raw(cli_lab, registered.id) == before


def test_R6_T36_a_call_succeeds(cli_lab, registered):
    with locked(cli_lab, registered.id):
        begun = time.monotonic()
        ran = cli_lab.ran(registered, "cfab create-epic price-rules Rules")
        assert ran["code"] == 0 and json.loads(ran["out"])["ok"] is True
        assert time.monotonic() - begun < 5


def test_R6_T37_waiting_does_not_hold_the_store(cli_lab):
    lab = cli_lab
    terminal = direct(lab)
    pid = terminal.process.pid
    lab.did(pid, "cfab list epics", terminal.send)
    record, = lab.records()
    lab.store_of_records.update(record["id"], lambda each: records.mark_ended(each, "ended", "exit"), 2)
    with locked(lab, record["id"]):
        terminal.send("run cfab create-epic price-rules Rules\r")
        time.sleep(0.3)
        begun = time.monotonic()
        assert lab.cfab("create-epic", "shop-floor", "Shop Floor").returncode == 0
        assert time.monotonic() - begun < 1.8
        assert len(lab.agent_log(pid, "ran")) == 1
        assert lab.wait_agent("ran", count=2, pid=pid)["code"] == 0


def test_R6_T38_the_newest_status_once_the_lock_is_free(cli_lab, registered):
    # Times are whole seconds, and the last status is to differ from the one before the lock.
    time.sleep(1.1)
    with locked(cli_lab, registered.id):
        for state in ("working", "blocked:kind=permission", "idle"):
            count = len(registered.first.named("status"))
            begun = time.monotonic()
            registered.first.type("raw " + f"\x1b]7501;state={state}\x1b\\".encode().hex() + "\r")
            registered.first.message("status", count + 1)
            registered.first.wait_output(">")
            assert time.monotonic() - begun < 0.5
        stale = record_of(cli_lab, registered)["revision"]
    newest = registered.info()["status"]
    record = cli_lab.wait_record(lambda each: each["revision"] > stale)
    assert record["status"]["state"] == "idle" and record["status"] == newest


def test_R6_T39_switched_off(cli_lab):
    lab = cli_lab
    held = lab.hold(env=lab.env(CFAB_SESSIONS_RECORD="off"))
    held.say("/cfab-planner")
    names = lab.root / "modules"
    path = lab.bin / "cfab"
    path.write_text(path.read_text().replace(
        "cli()", f"import atexit, sys; atexit.register(lambda: open({str(names)!r}, 'w').write(' '.join(sys.modules)));"
                 " cli()"))
    assert lab.ran(held, "cfab list epics")["code"] == 0
    loaded = names.read_text().split()
    assert "cfab_cli.verbs" in loaded and not [name for name in loaded if "sessionlib" in name]
    assert lab.records() == []


def test_a_caller_in_no_session(cli_lab):
    assert cli_lab.cfab("list", "epics").returncode == 0
    assert join.register(cli_lab.places, cli_lab.env()) is None
    assert cli_lab.records() == []
