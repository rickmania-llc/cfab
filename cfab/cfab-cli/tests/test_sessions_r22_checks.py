"""What doctor says about the session helper, removing it with sessions running, and the documents."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
from pathlib import Path

import pytest

from cfab_cli import envelope
from cfab_cli.sessionlib import adapters, places, procs, records, wire
from tests.session_lab import SESSIONS_DIR, wait_for
from tests.test_sessions_r12_list import put
from tests.test_sessions_r18_end import stored
from tests.test_sessions_r5_setup import login_shell
from tests.test_sessions_r8_records import _readme_blocks, _shape, a_link, a_record

REPO = Path(__file__).resolve().parents[3]
DEPLOY = REPO / "cfab" / "deploy"
OFF = {"CFAB_SESSIONS_RECORD": "off"}


def setup(lab, *extra):
    done = lab.cfab("setup", *extra, env=lab.env(**OFF))
    assert done.returncode == 0, done.stdout
    return json.loads(done.stdout)["post_cascade"]


def ask(lab, verb="doctor", **env):
    done = lab.cfab(verb, env=lab.env(**OFF, **env))
    assert "Traceback" not in done.stderr
    return done.returncode, json.loads(done.stdout)


def codes(lab):
    code, answer = ask(lab)
    found = answer["result"]["sessions"]
    assert all(each["message"] and each["remedy"] for each in found)
    assert (code, answer["ok"], answer["result"]["clean"]) == ((1, False, False) if found else (0, True, True))
    return [each["code"] for each in found]


@pytest.fixture
def lab(session_lab):
    """An account that setup completed, with the start-up line and both agents."""
    session_lab.install_agents()
    (session_lab.home / ".profile").write_text('. "$HOME/.bashrc"\n')
    (session_lab.home / ".bashrc").write_text("PS1='$ '\n")
    setup(session_lab, "--startup-line", "add")
    return session_lab


def break_store(lab):
    lab.make_store()
    path = lab.store / "planning/epics/store-ops/epic.json"
    epic = json.loads(path.read_text())
    epic["quests"] = [{"slug": "phantom", "name": "Phantom", "status": "pending"}]
    path.write_text(json.dumps(epic))


def stale(lab, name="planner: stock-alerts", **changes):
    return stored(lab, "held", name=name, **changes)


def test_R22_T1_a_clean_account(lab):
    assert ask(lab) == (0, {"ok": True, "verb": "doctor", "result": {"clean": True, "issues": [], "sessions": []}})


def test_R22_T2_validate_is_unchanged(lab):
    stale(lab)
    assert ask(lab, "validate") == (0, {"ok": True, "verb": "validate", "result": {"clean": True, "issues": []}})
    break_store(lab)
    code, answer = ask(lab, "validate")
    assert (code, answer["ok"], answer["verb"], sorted(answer["result"])) == (1, False, "validate",
                                                                              ["clean", "issues"])
    assert answer["result"]["issues"] == ["epic/store-ops/quest/phantom: quest.json missing"]


def _rc(lab, change):
    path = lab.home / ".bashrc"
    path.write_text(change(path.read_text()))


def _socket(lab):
    places.prepare(lab.places)
    with socket.socket(socket.AF_UNIX) as made:
        made.bind(lab.places.socket(records.new_id()))
    os.chmod(next(Path(lab.places.runtime).glob("*.sock")), 0o600)


def _unreadable(lab):
    places.prepare(lab.places)
    Path(lab.places.records, "3f9a1c0b7d2e4f68.json").write_text("not JSON")


def _silent(lab):
    places.prepare(lab.places)
    Path(lab.places.agents, "claude.json").write_text(
        json.dumps({"agent": "claude", "silent_since": "2026-01-01T10:00:00Z", "session": "3f9a1c0b7d2e4f68"}))


def _open_records(lab):
    places.prepare(lab.places)
    os.chmod(lab.places.records, 0o755)


def _no_python(lab):
    """Make the recorded interpreter one that has gone since, in the file and in what setup wrote down."""
    path = lab.deployed / "interpreter"
    path.write_text(str(lab.root / "gone/python3") + "\n")
    record = lab.home / ".cfab-branches/_setup/record.json"
    from cfab_cli.setup.record import sha256_of

    found = json.loads(record.read_text())
    next(each for each in found["files"] if each["dest"] == str(path))["sha256"] = sha256_of(path)
    record.write_text(json.dumps(found))


HOOKS = ".claude/skills/cfab-hooks"
FAULTS = {
    "startup_line_missing": lambda lab: _rc(lab, lambda text: "PS1='$ '\n"),
    "startup_line_changed": lambda lab: _rc(lab, lambda text: text.replace("shell.sh", "old.sh")),
    "startup_line_bypassed": lambda lab: _rc(lab, lambda text: text + "alias claude='/opt/claude'\n"),
    "runtime_missing": lambda lab: (lab.deployed / "run.py").unlink(),
    "runtime_changed": lambda lab: (lab.deployed / "run.py").write_text("# mine\n"),
    "interpreter_missing": _no_python,
    "hooks_missing": lambda lab: (lab.home / HOOKS / "hooks/hooks.json").unlink(),
    "hooks_changed": lambda lab: (lab.home / HOOKS / ".claude-plugin/plugin.json").write_text("{}"),
    "hooks_disabled": lambda lab: (lab.home / ".claude/settings.json").write_text('{"disableAllHooks": true}'),
    "hooks_silent": _silent,
    "record_stale": stale,
    "record_unreadable": _unreadable,
    "leftover_files": _socket,
    "not_private": _open_records,
}


@pytest.mark.parametrize("code", FAULTS)
def test_R22_T3_each_code_for_its_own_fault(lab, code):
    FAULTS[code](lab)
    assert codes(lab) == [code]


@pytest.mark.parametrize("code, change", [
    ("startup_line_changed", lambda lab: _rc(lab, lambda text: text.replace("# <<< cfab sessions <<<\n", ""))),
    ("startup_line_missing", lambda lab: (lab.home / ".bashrc").unlink()),
    ("startup_line_bypassed", lambda lab: _rc(lab, lambda text: text + "agy() { /opt/agy; }\n")),
    ("hooks_disabled", lambda lab: (lab.home / ".claude/settings.json").write_text(
        '{"enabledPlugins": {"cfab-hooks@skills-dir": false}}'))])
def test_other_forms_of_the_same_faults(lab, code, change):
    change(lab)
    assert codes(lab) == [code]


def test_R22_a_changed_line_is_still_named_after_a_setup_without_a_terminal(lab):
    FAULTS["startup_line_changed"](lab)
    assert setup(lab)["startup_line"] == "changed" and codes(lab) == ["startup_line_changed"]
    setup(lab, "--startup-line", "skip")
    assert codes(lab) == []


def test_R22_T4_store_issues_come_first(lab):
    break_store(lab)
    record = stale(lab)
    store_issues = ask(lab, "validate")[1]["result"]["issues"]
    code, answer = ask(lab)
    found = answer["result"]
    assert store_issues and found["issues"] == [*store_issues, found["sessions"][0]["message"]]
    assert ([each["code"] for each in found["sessions"]], code) == (["record_stale"], 1)
    assert record["id"] in found["issues"][-1]


def test_R22_T5_without_a_store(session_lab):
    code, answer = ask(session_lab, CFAB_DIR=str(session_lab.root / "none"))
    assert (code, answer) == (0, {"ok": True, "verb": "doctor",
                                  "result": {"clean": True, "issues": [], "sessions": []}})
    stale(session_lab)
    code, answer = ask(session_lab, CFAB_DIR=str(session_lab.root / "none"))
    assert (code, [each["code"] for each in answer["result"]["sessions"]]) == (1, ["record_stale"])
    assert not (session_lab.root / "none").exists()


def everything(*roots: Path) -> dict:
    found = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            facts = path.lstat()
            content = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
            found[str(path)] = (facts.st_mode, facts.st_mtime_ns if not path.is_dir() else None, content)
    return found


def test_R22_T6_nothing_is_changed(lab):
    break_store(lab)
    ask(lab, "validate")
    for change in FAULTS.values():
        if change is not FAULTS["startup_line_missing"] and change is not FAULTS["runtime_missing"]:
            change(lab)
    before = everything(lab.home, lab.runtime_root)
    found = codes(lab)
    assert len(found) >= 10
    assert everything(lab.home, lab.runtime_root) == before


@pytest.mark.parametrize("extra", [("--startup-line", "skip"), ()])
def test_R22_T7_no_line_is_no_fault_without_a_yes(session_lab, extra):
    (session_lab.home / ".bashrc").write_text("PS1='$ '\n")
    setup(session_lab, *extra)
    assert codes(session_lab) == []


def test_R22_T8_the_shared_folders_may_be_open(lab):
    for path in (Path(lab.places.config), lab.deployed.parent):
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o775)
    assert codes(lab) == []


def test_R22_T9_what_is_no_bypass(lab):
    _rc(lab, lambda text: "alias claude='claude --model opus'\n" + text + "alias yolo='x claude=1'\n# alias agy=no\n")
    assert codes(lab) == []


def test_R22_T10_a_newer_record_and_a_live_one(lab):
    newer = put(lab, name="newer", record_version=2)
    put(lab, name="live")
    _code, answer = ask(lab)
    found = answer["result"]["sessions"]
    assert [each["code"] for each in found] == ["record_unreadable"]
    assert newer["id"] in found[0]["message"]


def silence(lab, name="claude"):
    path = Path(lab.places.agents, name + ".json")
    return json.loads(path.read_text()) if path.exists() else None


@pytest.mark.parametrize("name, label", [("claude", "Claude Code"), ("agy", "Antigravity")])
def test_R22_T11_R22_T14_hooks_that_never_arrive(session_lab, name, label):
    session_lab.install_agents()
    held = session_lab.hold(name)
    held.say("one")
    held.say("two")
    held.info()
    assert silence(session_lab, name) is None
    held.say("three")
    found = wait_for(lambda: silence(session_lab, name))
    assert found["agent"] == name and records.seconds_of(found["silent_since"])
    _code, answer = ask(session_lab)
    each, = answer["result"]["sessions"]
    assert (each["code"], label in each["message"]) == ("hooks_silent", True)
    assert "disableAllHooks" in each["remedy"] if name == "claude" else "outside your control" in each["remedy"]


def test_R22_T12_one_contact_clears_it(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    for word in ("one", "two", "three"):
        held.say(word)
    wait_for(lambda: silence(session_lab))
    session_lab.deploy_hooks()
    held.say("four")
    wait_for(lambda: silence(session_lab) is None)
    assert codes(session_lab) == []


@pytest.mark.parametrize("option", ["--bare", "--safe-mode"])
def test_R22_T13_a_start_without_hooks_is_not_counted(session_lab, option):
    session_lab.install_agents()
    held = session_lab.hold("claude", option)
    for word in ("one", "two", "three", "four"):
        held.say(word)
    held.info()
    assert silence(session_lab) is None


def test_an_answered_question_begins_no_turn(session_lab):
    session_lab.install_agents()
    held = session_lab.hold()
    for number in range(3):
        held.first.type("ask\r")
        session_lab.wait_agent("asked", count=number + 1, pid=held.pid)
        held.first.type("y")
        session_lab.wait_agent("answer", count=number + 1, pid=held.pid)
    held.info()
    assert silence(session_lab) is None


def test_R22_T15_removing_with_a_session_running(lab):
    held = lab.hold(runtime=lab.deployed)
    held.say("/cfab-planner")
    wait_for(lab.records)
    lab.store_of_records.update(held.id, lambda record: record.update(name="planner: stock-alerts"), 2)
    result = setup(lab, "--remove")
    assert any("planner: stock-alerts" in each for each in result["warnings"])
    assert held.alive("agent") and held.alive("helper") and not lab.deployed.exists()
    listed = json.loads(lab.cfab("sessions", "--json", env=lab.env(**OFF)).stdout)["data"]
    assert [each["id"] for each in listed] == [held.id]
    lab.install_cfab()
    window = lab.terminal(lab.bin / "cfab", "sessions", "open", held.id)
    window.wait_text("rennalp", 30)
    window.send("still here\r")
    lab.wait_agent("turn", count=2, pid=held.pid)
    done = lab.cfab("sessions", "end", "--yes", "stock-alerts", env=lab.env(**OFF))
    assert done.returncode == 0, done.stdout + done.stderr
    held.wait_gone()
    assert lab.store_of_records.read(held.id)["ended"]["cause"] == "end"


def test_R22_T16_after_removing_agents_start_directly(lab):
    old = login_shell(lab)
    setup(lab, "--remove")
    for shell in (old, login_shell(lab)):
        count = len(lab.agent_pids())
        shell.line("claude")
        wait_for(lambda: len(lab.agent_pids()) > count and lab.agent_log(lab.agent_pids()[-1], "ready"))
        assert "cfab" not in shell.screen.text().lower()
    assert lab.sessions() == []


def text_of(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


def test_R22_T17_the_readme_names_every_command():
    text = text_of(REPO / "README.md")
    for command in ("cfab sessions --ended", "cfab sessions open", "cfab sessions end", "cfab sessions remove",
                    "cfab sessions link", "cfab sessions on", "cfab sessions off", "cfab sessions config --leave-key",
                    "loginctl enable-linger", "~/.local/state/cfab/sessions/records",
                    "`cfab setup --remove` comes before the package is removed"):
        assert command in text, command


def test_R22_T18_the_gateway_skill():
    text = (DEPLOY / "claude-skills/cfab/SKILL.md").read_text(encoding="utf-8")
    section = re.search(r"^### For the operator: `cfab sessions`.*?(?=^#{2,3} |^---$)", text, re.M | re.S)
    said = re.sub(r"\s+", " ", section.group(0))
    assert "cfab sessions --json" in said
    assert "An agent never opens, ends or removes a session on its own" in said
    assert not re.search(r"doctor`? is an alias|alias:? `?(of|for|cfab doctor)", text)


def test_R22_T19_the_other_documents():
    for name in ("cfab", "cfab-planner", "cfab-knowledge"):
        text = text_of(DEPLOY / f"claude-skills/{name}/SKILL.md")
        assert not re.search(r"alias:? (of |for )?`?cfab doctor|`validate`/`doctor`|validate`/`doctor`", text), name
    skills = [path for path in (DEPLOY / "claude-skills").iterdir() if (path / "SKILL.md").exists()]
    assert len(skills) == 8
    assert "8 CFAB **skills**" in text_of(DEPLOY / "claude-skills/README.md")
    assert "7 cfab skill dirs" in text_of(DEPLOY / "README.md")
    said = re.sub(r"\s+", " ", envelope.__doc__)
    assert "One group is an exception: ``cfab sessions``" in said and "``--json``" in said


def test_R22_T20_the_runtimes_readme_and_the_code(session_lab):
    text = (SESSIONS_DIR / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"^## (\d)\.", text, re.M) == ["1", "2", "3", "4", "5"]
    example = next(block for block in _readme_blocks() if "record_version" in block)
    record = a_record(conversation="c-1", windows=1)
    record["conversation"]["earlier"].append("c-0")
    records.set_type(record, "knowledge")
    records.set_type(record, "planner")
    records.set_link(record, a_link())
    assert _shape(record) == _shape(example)
    session_lab.install_agents()
    session_lab.hold()
    live_file, = session_lab.sessions()
    del live_file["helper"]["boot"]
    documented = next(block for block in _readme_blocks() if "live_version" in block)
    assert _shape(live_file) == _shape(documented)
    for (name, _sender) in wire.MESSAGES:
        assert f"`{name}`" in text
    here = session_lab.places
    for path in (here.records, here.agents, here.live, here.procs, here.claims, here.settings, here.off, here.log):
        assert os.path.basename(path) in text


RUNTIME = [path for path in SESSIONS_DIR.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
CLI = [REPO / "cfab/cfab-cli/cfab_cli" / name for name in (
    "verbs/sessions.py", "setup/sessions.py", "setup/startup_line.py", "setup/session_checks.py")]
SHIPPED = [*RUNTIME, *CLI, DEPLOY / "claude-skills/cfab-sessions/SKILL.md"]


def test_R22_T21_no_private_name_and_no_requirement_number():
    assert len(SHIPPED) > 35
    for path in SHIPPED:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"/home/\w|/Users/\w", text), path
        assert not re.search(r"\b(R\d+(-T\d+)?|SC-\d+|FR-?\d+|D\d{1,2}|M\d|Q-\d+|(?!SHA-|UTF-)[A-Z]{2,}-\d{2,})\b", text), path


@pytest.mark.parametrize("path", [".cfab-branches/_setup/record.json", ".claude/settings.json"])
def test_R22_T22_a_file_that_cannot_be_read(lab, path):
    (lab.home / path).write_text("{ not JSON")
    record = stale(lab)
    code, answer = ask(lab)
    assert (code, answer["verb"]) == (1, "doctor")
    assert [(each["code"], record["id"] in each["message"]) for each in answer["result"]["sessions"]] == [
        ("record_stale", True)]


def test_a_setup_record_of_another_shape(lab):
    path = lab.home / ".cfab-branches/_setup/record.json"
    for content in ([], {"components": []}, {"components": {"sessions": {"status": "deployed", "startup_line": 3}},
                                             "files": {"a": 1}}):
        path.write_text(json.dumps(content))
        assert codes(lab) == []
