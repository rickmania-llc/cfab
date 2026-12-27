"""Setup places the session helper, and asks before it touches a shell's start-up file."""

from __future__ import annotations

import compileall
import json
import os
import re
import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.session_lab import SESSIONS_DIR, wait_for

OPENING, CLOSING = "# >>> cfab sessions >>>", "# <<< cfab sessions <<<"


def snapshot(root: Path) -> dict:
    return {str(path.relative_to(root)): os.readlink(path) if path.is_symlink() else
            path.read_bytes() if path.is_file() else None for path in sorted(root.rglob("*"))}


class Account:
    """An account that setup runs in, inside this process, with a payload that carries the helper."""

    def __init__(self, base, monkeypatch) -> None:
        self.base = base
        self.home = base.home
        self.mp = monkeypatch
        self.payload = base.sessions_payload()
        self.runtime = self.home / ".local/share/cfab/sessions"
        self.rc = self.home / ".bashrc"
        self.plugins = self.home / ".gemini/config/plugins"
        for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "ZDOTDIR", "GEMINI_CONFIG_DIR"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("SHELL", "/bin/bash")
        self.error = ""

    def cfab(self, *args, answer=None):
        """Run a command; with *answer* as if a person sat at a terminal and typed it."""
        from cfab_cli.cli import cli
        from cfab_cli.verbs import setup

        self.mp.setattr(setup, "can_ask", lambda: answer is not None)
        result = CliRunner().invoke(cli, list(args), obj={}, input=answer)
        self.error = result.stderr
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    def setup(self, *extra, answer=None, payload=None) -> dict:
        return self.cfab("setup", "--payload", str(payload or self.payload), *extra, answer=answer)["post_cascade"]

    def check(self, *extra, payload=None) -> dict:
        return self.cfab("setup", "--check", "--payload", str(payload or self.payload), *extra)["data"]

    @property
    def record(self) -> dict:
        return json.loads((self.home / ".cfab-branches/_setup/record.json").read_text())

    @property
    def part(self) -> dict:
        return self.record["components"]["sessions"]

    @property
    def block(self) -> str:
        shell = f"{self.runtime}/shell.sh"
        return f'{OPENING}\n[ -r "{shell}" ] && . "{shell}"\n{CLOSING}\n'

    @property
    def asked(self) -> bool:
        return "Type yes" in self.error


@pytest.fixture
def account(setup_account, monkeypatch) -> Account:
    return Account(setup_account, monkeypatch)


@pytest.fixture
def a_new_account(tmp_path, monkeypatch):
    """Another account on the same computer, for the cases that need a fresh one each time."""
    from tests.conftest import SetupAccount

    def make(name: str) -> Account:
        folder = tmp_path / name
        (folder / "home").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(folder / "home"))
        monkeypatch.setenv("CFAB_DIR", str(folder / "home/.cfab"))
        monkeypatch.setenv("CODEX_HOME", str(folder / "home/.codex"))
        return Account(SetupAccount(folder, monkeypatch), monkeypatch)
    return make


def runtime_names() -> set[str]:
    package = {str(path.relative_to(SESSIONS_DIR)) for path in (SESSIONS_DIR / "cfab_sessions").rglob("*.py")}
    return package | {"run.py", "hook.py", "shell.sh", "interpreter", "version"}


def files_in(folder: Path) -> set[str]:
    return {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}


def test_R5_T1_the_runtime_and_the_hooks_are_placed(account):
    result = account.setup()
    assert result["statuses"]["sessions"] == "deployed"
    assert files_in(account.runtime) == runtime_names()
    assert (account.runtime / "interpreter").read_text().splitlines() == ["/usr/bin/python3"]
    hooks = account.home / ".claude/skills/cfab-hooks"
    assert files_in(hooks) == {".claude-plugin/plugin.json", "hooks/hooks.json"}
    from cfab_cli.setup.record import sha256_of

    recorded = {each["dest"]: each["sha256"] for each in account.record["files"] if each["component"] == "sessions"}
    placed = [path for root in (account.runtime, hooks) for path in root.rglob("*") if path.is_file()]
    assert recorded == {str(path): sha256_of(path) for path in placed}
    assert not list(account.home.glob(".gemini/config/plugins/cfab-hooks*"))


def test_the_runtime_is_private_and_a_folder_that_was_opened_is_closed_again(account):
    account.setup()
    found = {stat.S_IMODE(path.stat().st_mode) for path in [account.runtime, *account.runtime.rglob("*")]
             if path.is_dir()}
    assert found == {0o700}
    assert {stat.S_IMODE(path.stat().st_mode) for path in account.runtime.rglob("*") if path.is_file()} == {0o600}
    account.runtime.chmod(0o755)
    account.setup()
    assert stat.S_IMODE(account.runtime.stat().st_mode) == 0o700


def test_R5_T2_the_plugins_of_antigravity(account):
    account.base.add_stub("agy")
    account.setup()
    for name in ("cfab-hooks", "cfab-hooks-fallback"):
        files = [path for path in (account.plugins / name).rglob("*") if path.is_file()]
        assert {path.name for path in files} == {"plugin.json", "hooks.json", "hook"}
        assert [path.name for path in files if path.stat().st_mode & 0o111] == ["hook"]
    (account.plugins / "cfab-hooks/hook").chmod(0o644)
    assert [each["path"] for each in account.check()["differences"]] == [str(account.plugins / "cfab-hooks/hook")]
    (account.base.stubs / "agy").unlink()
    account.setup()
    assert (account.plugins / "cfab-hooks/hook").exists()
    account.setup("--remove")
    assert not list(account.plugins.glob("cfab-hooks*"))


def test_R5_T3_a_second_setup_writes_nothing(account):
    account.setup()
    before = snapshot(account.home)
    second = account.setup()
    assert (second["written"], second["files_touched"]) == (0, [])
    assert account.check()["state"] == "current"
    assert snapshot(account.home) == before


@pytest.mark.parametrize("extra", [(), ("--startup-line", "add")])
def test_R5_T4_a_dry_run_writes_nothing(account, extra):
    account.rc.write_text("export A=1\n")
    before = snapshot(account.home)
    data = account.cfab("setup", "--dry-run", "--payload", str(account.payload), *extra, answer="yes\n")["data"]
    assert {str(account.runtime / name) for name in runtime_names()} <= set(data["files_touched"])
    assert (str(account.rc) in data["files_touched"], account.asked) == (bool(extra), False)
    assert snapshot(account.home) == before


def test_R5_T5_a_changed_or_missing_file_is_repaired(account):
    account.setup()
    with open(account.runtime / "run.py", "a") as handle:
        handle.write("# mine\n")
    (account.runtime / "shell.sh").unlink()
    found = account.check()
    assert found["state"] == "drifted"
    assert {(Path(each["path"]).name, each["kind"]) for each in found["differences"]} == {
        ("run.py", "modified"), ("shell.sh", "missing")}
    assert len(account.setup()["backups"]) == 1
    assert account.check()["state"] == "current"


def test_R5_T6_an_account_of_an_older_version(account):
    account.setup("--components", "store,claude")
    path = account.home / ".cfab-branches/_setup/record.json"
    old = account.record
    del old["components"]["sessions"]
    path.write_text(json.dumps(old))
    before = [each for each in old["files"]]
    assert account.check()["state"] == "drifted"
    account.setup()
    assert account.check()["state"] == "current"
    assert [each for each in account.record["files"] if each["component"] != "sessions"] == before


def test_R5_T7_other_components_leave_it_alone(account):
    account.setup("--startup-line", "add")
    (account.runtime / "run.py").write_text("# mine\n")
    files, part = snapshot(account.runtime), account.part
    recorded = [each for each in account.record["files"] if each["component"] == "sessions"]
    result = account.setup("--components", "store,claude", answer="yes\n")
    assert (result["statuses"]["sessions"], result["startup_line"], account.asked) == ("not_selected", None, False)
    assert (snapshot(account.runtime), account.part) == (files, part)
    assert [each for each in account.record["files"] if each["component"] == "sessions"] == recorded


def test_R5_T8_a_payload_without_it(account):
    small = account.base.small_payload()
    first = account.setup(payload=small)
    assert first["statuses"]["sessions"] == "skipped"
    assert "the session helper: the payload has no sessions/" in first["skipped"]
    assert not account.runtime.exists()
    assert account.setup(payload=small)["files_touched"] == []
    assert account.check(payload=small)["state"] == "current"
    account.setup()
    part = account.part
    account.setup(payload=small)
    assert account.part == part and (account.runtime / "run.py").exists()
    assert account.check()["state"] == "current"


def python(folder: Path, version: tuple) -> str:
    """The system's Python under another version number."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "python3"
    path.write_text(f"""#!/bin/sh
exec /usr/bin/python3 -I -S -c 'import sys; code = sys.argv[1]; sys.version_info = {version}; exec(code)' "$4"
""")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def computer(account, tmp_path, monkeypatch):
    """Choose which Python programs this computer has, and whether the CLI is a packaged one."""
    from cfab_cli.setup import sessions

    def make(system=None, frozen=False, path=()):
        folder = tmp_path / "pythons"
        monkeypatch.setattr(sessions, "SYSTEM_PYTHON",
                            python(folder / "system", system) if system else str(folder / "none"))
        monkeypatch.setattr("sys.frozen", frozen, raising=False)
        found = [python(folder / f"path{number}", version) for number, version in enumerate(path)]
        monkeypatch.setenv("PATH", os.pathsep.join([str(account.base.stubs), *map(os.path.dirname, found)]))
        return sessions.SYSTEM_PYTHON, found
    return make


def test_R5_T9_the_order_of_the_interpreters(computer):
    import sys

    from cfab_cli.setup.sessions import choose_interpreter

    system, _ = computer(system=(3, 12, 0), frozen=True, path=[(3, 13, 0)])
    assert choose_interpreter() == system
    computer(system=(3, 8, 0), path=[(3, 13, 0)])
    assert choose_interpreter() == sys.executable
    _, found = computer(system=(3, 8, 0), frozen=True, path=[(3, 9, 0), (3, 10, 0)])
    assert choose_interpreter() == found[1]
    computer()
    assert choose_interpreter() == sys.executable


def test_R5_T10_without_a_suitable_python(account, computer):
    computer(system=(3, 8, 0), frozen=True)
    first = account.setup("--startup-line", "add")
    assert first["statuses"]["sessions"] == "skipped"
    assert any("Python 3.10" in each for each in first["skipped"])
    assert not account.runtime.exists() and not account.rc.exists()
    assert account.setup()["files_touched"] == []
    assert account.check()["state"] == "current"


def cfab_on_terminal(lab, *args: str) -> tuple:
    """Run the CLI on a test terminal with its standard output in a file."""
    if not (lab.bin / "cfab").exists():
        lab.install_cfab()
    out = lab.root / f"answer-{len(lab.terminals)}.json"
    return lab.terminal("/bin/sh", "-c", f'cfab {" ".join(args)} > "{out}"', cols=500), out


def finish(terminal, out: Path) -> dict:
    assert terminal.wait_exit(60) == 0
    return json.loads(out.read_text())


def test_R5_T11_R5_T15_a_yes_in_a_terminal(session_lab):
    session_lab.stub("agy", "exit 0")
    rc = session_lab.home / ".bashrc"
    rc.write_text("export A=1\n")
    terminal, out = cfab_on_terminal(session_lab, "setup")
    terminal.wait_text("Add them?", 60)
    lines = [OPENING, f'[ -r "{session_lab.deployed}/shell.sh" ] && . "{session_lab.deployed}/shell.sh"', CLOSING]
    shown = terminal.screen.text()
    assert str(rc) in shown and all(line in shown for line in lines)
    assert out.read_text() == "" and rc.read_text() == "export A=1\n"
    terminal.line("yes")
    first = finish(terminal, out)["post_cascade"]
    assert (first["startup_line"], str(rc) in first["files_touched"]) == ("added", True)
    assert rc.read_text() == "export A=1\n" + "\n".join(lines) + "\n"
    terminal, out = cfab_on_terminal(session_lab, "setup")
    assert finish(terminal, out)["post_cascade"]["startup_line"] == "present"
    assert "Add them?" not in terminal.screen.text()
    assert rc.read_text().count(OPENING) == 1


@pytest.mark.parametrize("answer", ["no\n", "\n", ""])
def test_R5_T12_any_other_answer(account, answer):
    account.rc.write_bytes(b"export A=1\r\nlast")
    result = account.setup(answer=answer)
    assert account.asked
    assert account.rc.read_bytes() == b"export A=1\r\nlast"
    assert result["startup_line"] == ("skipped" if answer else "not_asked")
    account.setup(answer="yes\n")
    assert account.asked is not bool(answer)


def test_R5_T13_without_a_terminal(session_lab):
    for name in (".bashrc", ".zshrc"):
        (session_lab.home / name).write_text("export A=1\n")
    bare = {"HOME": str(session_lab.home)}
    done = session_lab.cfab("setup", env=bare)
    result = json.loads(done.stdout)["post_cascade"]
    assert result["startup_line"] == "not_asked"
    assert any("cfab sessions on" in each for each in result["notes"])
    assert "Add them?" not in done.stderr
    assert {(session_lab.home / name).read_text() for name in (".bashrc", ".zshrc")} == {"export A=1\n"}
    assert json.loads(session_lab.cfab("setup", "--check", env=bare).stdout)["data"]["state"] == "current"


def test_R5_T14_an_answer_in_advance(a_new_account):
    for name, choice, status in (("one", "add", "added"), ("two", "skip", "skipped")):
        account = a_new_account(name)
        account.rc.write_text("export A=1\n")
        assert account.setup("--startup-line", choice, answer="no\n")["startup_line"] == status
        assert not account.asked
        assert account.rc.read_text() == "export A=1\n" + (account.block if choice == "add" else "")
        assert account.check()["state"] == "current"


def test_R5_T15_one_json_object_each_time(a_new_account):
    for number, answer in enumerate(("yes\n", "no\n", None)):
        account = a_new_account(f"account{number}")
        account.setup(answer=answer)
        assert account.asked is (answer is not None)


@pytest.mark.parametrize("before, mode, linked", [
    (b"", 0o644, False), (b"export A=1", 0o644, False), (b"export A=1\r\nexport B=2\r\n", 0o644, False),
    (b"export A=1\n", 0o644, True), (b"export A=1\n\n", 0o600, False)])
def test_R5_T16_every_kind_of_file_gets_back_its_bytes(account, before, mode, linked):
    path = account.rc
    if linked:
        path = account.home / "dotfiles/bashrc"
        path.parent.mkdir()
        account.rc.symlink_to("dotfiles/bashrc")
    path.write_bytes(before)
    path.chmod(mode)
    account.setup("--startup-line", "add")
    assert account.block.encode() in path.read_bytes()
    account.setup("--remove")
    assert (path.read_bytes(), stat.S_IMODE(path.stat().st_mode)) == (before, mode)
    assert not linked or os.readlink(account.rc) == "dotfiles/bashrc"


def test_R5_T17_a_block_of_its_own_line(account):
    account.rc.write_text("export A=1")
    account.setup("--startup-line", "add")
    assert account.rc.read_text().splitlines()[:2] == ["export A=1", OPENING]
    with open(account.rc, "a") as handle:
        handle.write("export B=2\n")
    account.setup("--remove")
    assert account.rc.read_text() == "export A=1\nexport B=2\n"


@pytest.mark.parametrize("own", ["", "export A=1\n"])
def test_R5_T18_a_file_setup_created(account, own):
    account.setup("--startup-line", "add")
    with open(account.rc, "a") as handle:
        handle.write(own)
    account.setup("--remove")
    assert (account.rc.read_text() if account.rc.exists() else "") == own
    assert account.rc.exists() is bool(own)


def test_R5_T19_a_read_only_file_keeps_its_mode(account):
    account.rc.write_text("export A=1\n")
    account.rc.chmod(0o444)
    assert account.setup(answer="yes\n")["startup_line"] == "added"
    assert account.rc.read_text() == "export A=1\n" + account.block
    assert stat.S_IMODE(account.rc.stat().st_mode) == 0o444


@pytest.mark.parametrize("why", ["folder", "owner"])
def test_R5_T20_a_file_that_cannot_be_replaced(account, monkeypatch, why):
    folder = account.home / "zsh"
    folder.mkdir()
    path = folder / ".zshrc"
    path.write_text("export A=1\n")
    monkeypatch.setenv("SHELL", "/usr/bin/zsh")
    monkeypatch.setenv("ZDOTDIR", str(folder))
    if why == "folder":
        folder.chmod(0o500)
    else:
        def refuse(*_args):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(os, "fchown", refuse)
    try:
        result = account.setup(answer="yes\n")
    finally:
        folder.chmod(0o700)
    assert result["startup_line"] == "failed"
    assert any(str(path) in each for each in result["warnings"])
    assert snapshot(folder) == {".zshrc": b"export A=1\n"}
    assert (account.runtime / "run.py").exists()


def test_R5_T21_a_damaged_block_is_left_alone(account):
    account.setup("--startup-line", "add")
    account.rc.write_text(account.rc.read_text().replace(CLOSING + "\n", "export A=1\n"))
    before = account.rc.read_bytes()
    result = account.setup("--remove")
    assert account.rc.read_bytes() == before
    assert any(str(account.rc) in each for each in result["warnings"])


def test_R5_T22_a_block_that_is_there_twice(account):
    account.rc.write_text("export A=1\n")
    account.setup("--startup-line", "add")
    changed = account.block.replace("shell.sh", "old.sh")
    account.rc.write_text(f"export A=1\n{changed}export B=2\n{account.block}export C=3\n")
    assert [each["kind"] for each in account.check()["differences"]] == ["modified"]
    account.setup("--startup-line", "add")
    assert account.rc.read_text() == f"export A=1\n{account.block}export B=2\nexport C=3\n"
    assert account.check()["state"] == "current"


def test_R5_T23_a_block_the_user_deleted(account):
    account.rc.write_text("export A=1\n")
    account.setup("--startup-line", "add")
    account.rc.write_text("export A=1\n")
    assert account.setup()["startup_line"] == "missing"
    assert account.rc.read_text() == "export A=1\n"
    assert account.check()["state"] == "current"
    account.setup(answer="no\n")
    assert account.asked and account.check()["state"] == "current"


@pytest.mark.parametrize("answer", [None, "yes\n", "no\n"])
def test_R5_a_block_the_user_changed(account, answer):
    account.setup("--startup-line", "add")
    changed = account.rc.read_text().replace("&& .", "&& source")
    account.rc.write_text(changed)
    assert [each["kind"] for each in account.check()["differences"]] == ["modified"]
    for _ in range(2):
        result = account.setup()
        assert result["startup_line"] == "changed" and any("cfab sessions on" in each for each in result["notes"])
        assert account.rc.read_text() == changed and account.check()["state"] == "current"
    if answer is None:
        account.setup("--remove")
        assert not account.rc.exists()
        return
    account.setup(answer=answer)
    assert account.asked and account.check()["state"] == "current"
    assert (account.rc.read_text() if account.rc.exists() else None) == (account.block if answer == "yes\n" else None)


@pytest.mark.parametrize("there, words, no", [
    (None, "would be added at the end of", "leave the file as it is"),
    ("changed", "would replace the changed ones in", "take the changed ones out"),
    ("right", "are already in", "take them out")])
def test_R5_the_question_says_what_happens_to_the_file(account, there, words, no):
    account.rc.write_text("export A=1\n")
    if there:
        account.setup("--startup-line", "add")
        added = account.rc.read_text()
        account.rc.write_text(added.replace("&& .", "&& source"))
        account.setup()
        account.rc.write_text(account.rc.read_text() if there == "changed" else added)
    account.setup(answer="no\n")
    assert f"these lines {words} {account.rc}:" in account.error and f"anything else to {no}: " in account.error
    assert account.rc.read_text() == "export A=1\n"


def test_R5_another_shell_without_a_question(account, monkeypatch):
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    result = account.setup()
    assert result["startup_line"] == "not_asked"
    assert any("no start-up line for the shell 'fish'" in each for each in result["notes"])


@pytest.mark.parametrize("choice, state", [("add", "drifted"), ("skip", "current"), (None, "current")])
def test_R5_T24_a_missing_line_is_a_difference_only_after_a_yes(account, choice, state):
    account.setup(*["--startup-line", choice] * bool(choice))
    account.rc.unlink(missing_ok=True)
    assert account.check()["state"] == state


def test_R5_T25_a_later_no(account):
    account.rc.write_text("export A=1")
    account.setup("--startup-line", "add")
    assert account.setup("--startup-line", "skip")["startup_line"] == "removed"
    assert account.rc.read_text() == "export A=1"
    assert account.check()["state"] == "current"


@pytest.mark.parametrize("shell, folder, name", [
    ("/bin/bash", None, ".bashrc"), ("/usr/bin/zsh", "z", "z/.zshrc"), ("/usr/bin/zsh", None, ".zshrc"),
    ("/usr/bin/fish", None, None)])
def test_R5_T26_the_file_of_the_login_shell(account, monkeypatch, shell, folder, name):
    monkeypatch.setenv("SHELL", shell)
    if folder:
        (account.home / folder).mkdir()
        monkeypatch.setenv("ZDOTDIR", str(account.home / folder))
    result = account.setup("--startup-line", "add")
    found = [str(path.relative_to(account.home)) for path in account.home.rglob(".*rc")]
    assert found == ([name] if name else [])
    if not name:
        assert result["startup_line"] == "no_line_for_shell"
        assert any("fish" in each for each in result["notes"])


def test_another_login_shell_takes_the_line_along(account, monkeypatch):
    account.rc.write_text("export A=1\n")
    account.setup("--startup-line", "add")
    monkeypatch.setenv("SHELL", "/usr/bin/zsh")
    account.setup("--startup-line", "add")
    assert account.rc.read_text() == "export A=1\n"
    assert (account.home / ".zshrc").read_text() == account.block
    account.setup("--remove")
    assert not (account.home / ".zshrc").exists()


def login_shell(lab, **options):
    made = lab.terminal("/bin/bash", "-l", **options)
    made.wait_text("$")
    return made


@pytest.fixture
def user(session_lab):
    """An account whose user said yes, with a bash that reads its start-up file in every new terminal."""
    session_lab.install_agents()
    (session_lab.home / ".profile").write_text('. "$HOME/.bashrc"\n')
    (session_lab.home / ".bashrc").write_text("PS1='$ '\n")
    done = session_lab.cfab("setup", "--startup-line", "add")
    assert done.returncode == 0, done.stdout
    return session_lab


def test_R5_T27_off_and_on(user):
    off = user.home / ".config/cfab/sessions.off"
    rc = (user.home / ".bashrc").read_bytes()
    assert user.cfab("sessions", "off").returncode == 0
    assert stat.S_IMODE(off.stat().st_mode) == 0o600
    shell = login_shell(user)
    shell.line("claude")
    user.wait_agent("ready")
    assert user.sessions() == []
    done = user.cfab("sessions", "on")
    assert (done.returncode, off.exists()) == (0, False)
    count = len(user.agent_pids())
    login_shell(user).line("claude")
    wait_for(lambda: len(user.agent_pids()) > count and user.agent_log(user.agent_pids()[-1], "ready"))
    assert len(user.sessions()) == 1
    assert (user.home / ".bashrc").read_bytes() == rc


def test_R5_T28_on_asks_the_same_question(session_lab, a_new_account):
    rc = session_lab.home / ".bashrc"
    assert session_lab.cfab("setup").returncode == 0
    session_lab.install_cfab()
    terminal = session_lab.terminal("/bin/sh", "-c", "cfab sessions on", cols=200)
    terminal.wait_text("Add them?", 60)
    assert str(rc) in terminal.screen.text()
    terminal.line("yes")
    assert terminal.wait_exit(60) == 0
    record = json.loads((session_lab.home / ".cfab-branches/_setup/record.json").read_text())
    assert record["components"]["sessions"]["startup_line"]["answer"] == "yes"
    assert rc.read_text().count(OPENING) == 1
    account = a_new_account("other")
    account.setup()
    assert account.cfab("sessions", "on", "--yes", "--json")["post_cascade"]["startup_line"] == "added"
    assert account.rc.read_text() == account.block and account.part["startup_line"]["answer"] == "yes"
    assert not account.asked


def test_on_in_an_account_that_is_not_set_up(session_lab):
    done = session_lab.cfab("sessions", "on", "--yes")
    assert (done.returncode, "cfab setup" in done.stderr) == (1, True)
    assert not (session_lab.home / ".bashrc").exists()


def test_R5_T29_a_shell_starts_without_a_program(user):
    # Debian's own start-up file for all users runs this one.
    user.stub("groups", "exit 0")
    user.stub("python3", "exec /usr/bin/python3 \"$@\"")
    (user.bin / "claude").unlink()
    env = user.env(PATH=str(user.bin))
    for step in range(2):
        shell = user.terminal("/bin/bash", "-i", env=env)
        shell.wait_text("$")
        shell.line("echo $((20 + 1))")
        shell.wait_text("21")
        assert re.findall(r"\S[^\n]*", shell.screen.text()) == ["$ echo $((20 + 1))", "21", "$"]
        assert user.stub_log("python3") == []
        if step == 0:
            import shutil

            shutil.rmtree(user.deployed)


def test_R5_T30_a_shell_that_is_not_interactive(user):
    found = user.popen(["/bin/bash", "-c", f'. "{user.deployed}/shell.sh"; type -t claude'], stdout=-1).communicate()[0]
    assert found == b"file\n"


def test_R5_T31_removing_takes_all_of_it(account):
    account.base.add_stub("agy")
    account.rc.write_text("export A=1\n")
    account.setup("--startup-line", "add")
    assert compileall.compile_dir(account.runtime, quiet=1)
    assert list(account.runtime.rglob("*.pyc"))
    kept = [account.home / ".local/state/cfab/sessions/records/3f9a1c0b7d2e4f68.json",
            account.home / ".config/cfab/sessions.json"]
    for path in kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    account.setup("--remove")
    assert not account.runtime.exists()
    assert not list(account.home.rglob("cfab-hooks*"))
    assert account.rc.read_text() == "export A=1\n"
    assert [path.read_text() for path in kept] == ["{}", "{}"]


def test_R5_T32_a_file_of_the_user_stays(account):
    mine = [account.home / ".claude/skills/mine/SKILL.md", account.runtime.parent / "notes.txt"]
    for path in mine:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("mine")
    account.setup()
    account.setup("--remove")
    assert [path.read_text() for path in mine] == ["mine", "mine"]
    assert not account.runtime.exists()


def test_R5_T34_the_hooks_equal_the_tested_ones(account):
    from cfab_cli.setup.sessions import hook_files

    account.base.add_stub("agy")
    account.setup()
    files = hook_files(SESSIONS_DIR, account.home / ".claude", account.home / ".gemini/config", "/usr/bin/python3",
                       account.runtime)
    assert len(files) == 8
    assert {each.dest: each.dest.read_bytes() for each in files} == {each.dest: each.content for each in files}


def test_R5_T35_the_whole_way(session_lab):
    session_lab.install_agents()
    (session_lab.home / ".profile").write_text('. "$HOME/.bashrc"\n')
    (session_lab.home / ".bashrc").write_text("PS1='$ '\n")
    terminal, out = cfab_on_terminal(session_lab, "setup")
    terminal.wait_text("Add them?", 60)
    terminal.line("yes")
    finish(terminal, out)
    for count, name in enumerate(("claude", "agy")):
        shell = login_shell(session_lab)
        shell.line(name)
        wait_for(lambda: len(session_lab.agent_pids()) > count)
        pid = session_lab.agent_pids()[-1]
        session_lab.wait_agent("ready", pid=pid)
        shell.send("/cfab-planner\r")
        wait_for(lambda: len(session_lab.records()) > count, what=f"the record of {name}")
    listed = json.loads(session_lab.cfab("sessions", "--json").stdout)["data"]
    assert sorted((each["agent"]["name"], each["type"], each["folder"]) for each in listed) == [
        ("agy", "planner", str(session_lab.work)), ("claude", "planner", str(session_lab.work))]


def test_R5_T36_the_line_about_the_helper(session_lab):
    from cfab_cli.sessionlib import listing

    env = session_lab.env(CFAB_SESSIONS_RECORD="off")
    assert session_lab.cfab("setup", env=env).returncode == 0
    assert "cfab sessions on" in session_lab.cfab("sessions", env=env).stdout.splitlines()[-1]
    assert session_lab.cfab("sessions", "on", "--yes", env=env).returncode == 0
    assert session_lab.cfab("sessions", env=env).stdout == "No sessions.\n"
    session_lab.cfab("sessions", "off", env=env)
    assert session_lab.cfab("sessions", env=env).stdout.splitlines()[-1] == listing.HELPER_OFF


@pytest.mark.parametrize("other", ["--check", "--remove"])
def test_the_answer_goes_with_a_setup_only(account, other):
    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, ["setup", other, "--startup-line", "add"], obj={})
    assert (result.exit_code, "--startup-line" in result.output) == (1, True)
