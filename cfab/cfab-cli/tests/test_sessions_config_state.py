"""What ``cfab sessions config --json`` says about the switch: on or off, set up or not, and the start-up line."""

from __future__ import annotations

import json
import os

import pytest
from click.testing import CliRunner

from tests.test_sessions_r5_setup import CLOSING, OPENING, account, a_new_account  # noqa: F401

LEAVE_KEYS = ["ctrl+\\", "ctrl+]", "ctrl+^", *(f"f{number}" for number in range(1, 13)), "none"]


def ask(account) -> dict:
    return account.cfab("sessions", "config", "--json")["post_cascade"]


def off_file(account):
    return account.home / ".config/cfab/sessions.off"


def turn_off(account) -> None:
    off_file(account).parent.mkdir(parents=True, exist_ok=True)
    off_file(account).touch()


def record_path(account):
    return account.home / ".cfab-branches/_setup/record.json"


def set_answer(account, answer) -> None:
    record = account.record
    record["components"]["sessions"]["startup_line"] = answer and {"answer": answer, "file": str(account.rc)}
    record_path(account).write_text(json.dumps(record))


def test_R16_T1_the_state_stands_beside_the_shortcut(account):
    account.setup("--startup-line", "add")
    said = ask(account)
    assert (said["helper"], said["set_up"], said["reason"]) == ("on", True, None)
    line = said["startup_line"]
    assert (line["state"], line["shell"], line["file"]) == ("present", "bash", str(account.rc))
    assert said["leave_keys"] == LEAVE_KEYS and said["leave_key"] == "ctrl+\\"


def test_R16_T2_each_content_has_its_state(account):
    account.setup()
    right = account.block
    contents = [None, "export A=1\n", f"export A=1\n{right}", right.replace("&& .", "&& source"), f"{OPENING}\n",
                f"{right}export A=1\n{right}"]
    found = []
    for content in contents:
        account.rc.unlink(missing_ok=True)
        if content is not None:
            account.rc.write_text(content)
        found.append(ask(account)["startup_line"]["state"])
    assert found == ["missing", "missing", "present", "changed", "damaged", "changed"]


@pytest.mark.parametrize("answer", ["yes", "no", None])
def test_R16_T3_an_answer_changes_nothing(account, answer):
    account.setup()
    account.rc.write_text("export A=1\n")
    set_answer(account, answer)
    line = ask(account)["startup_line"]
    assert (line["state"], line["file"], line["lines"]) == ("missing", str(account.rc), account.block.splitlines())


def test_R16_T4_the_lines_are_the_ones_that_are_written(account):
    account.setup()
    named = ask(account)["startup_line"]["lines"]
    account.cfab("sessions", "on", "--yes", "--json")
    assert account.rc.read_text().splitlines() == named


@pytest.mark.parametrize("folder", ["zd", None])
def test_R16_T5_zsh_has_its_own_file(account, monkeypatch, folder):
    account.setup()
    monkeypatch.setenv("SHELL", "/usr/bin/zsh")
    if folder:
        monkeypatch.setenv("ZDOTDIR", str(account.home / folder))
    line = ask(account)["startup_line"]
    assert (line["shell"], line["file"]) == ("zsh", str(account.home / (folder or "") / ".zshrc"))


def test_R16_T6_a_shell_without_a_line(account, monkeypatch):
    account.setup()
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    assert ask(account)["startup_line"] == {"state": "no_line_for_shell", "shell": "fish", "file": None, "lines": None}


def test_R16_T7_turned_off(account):
    account.setup("--startup-line", "add")
    turn_off(account)
    said = ask(account)
    assert (said["helper"], said["startup_line"]["state"]) == ("off", "present")


@pytest.mark.parametrize("missing", ["record", "run.py"])
def test_R16_T8_not_set_up_has_a_reason(account, missing):
    if missing == "run.py":
        account.setup()
        (account.runtime / "run.py").unlink()
    said = ask(account)  # the call itself holds the exit code to 0
    assert said["set_up"] is False and said["reason"]


def test_R16_T9_no_store_is_needed_and_none_is_made(account):
    store = account.home / ".cfab"
    if store.exists():
        store.rmdir()
    assert ask(account)["set_up"] is False
    assert not os.path.lexists(store) and not (account.home / ".cfab-branches").exists()


def everything(root) -> dict:
    return {str(path): (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_R16_T10_asking_changes_no_file(a_new_account, monkeypatch, shell):
    def nothing(account):
        pass

    def off(account):
        account.setup("--startup-line", "add")
        turn_off(account)

    def content(text):
        def prepare(account):
            account.setup()
            account.rc.write_text(text or account.block)
        return prepare

    def without_run(account):
        account.setup()
        (account.runtime / "run.py").unlink()

    kinds = [nothing, off, content(None), content("export A=1\n"), content(f"{OPENING}\n"),
             content(f"{OPENING}\nx\n{CLOSING}\n"), without_run]
    for number, prepare in enumerate(kinds):
        account = a_new_account(f"account-{number}")
        monkeypatch.setenv("SHELL", f"/bin/{shell}")
        prepare(account)
        before = everything(account.home)
        assert "startup_line" in ask(account)
        assert everything(account.home) == before


def test_R16_T11_the_text_is_what_it_was(account):
    from cfab_cli.cli import cli

    account.setup()
    account.cfab("sessions", "config", "--leave-key", "f5", "--json")
    done = CliRunner().invoke(cli, ["sessions", "config"], obj={})
    assert (done.exit_code, done.stdout) == (0, "F5 leaves a session running\n")
