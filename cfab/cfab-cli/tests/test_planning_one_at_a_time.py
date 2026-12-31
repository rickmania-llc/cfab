"""Two planning commands at the same moment: neither may lose what the other wrote."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held, cli_process, run_workers
from tests.roadmap_support import epic_dir, invoke, seed


def _epic(cfab_dir, epic="E"):
    return json.loads((epic_dir(cfab_dir, epic) / "epic.json").read_text())


def _slugs(cfab_dir, kind, epic="E"):
    return sorted(each["slug"] for each in _epic(cfab_dir, epic)[kind])


def _together(cfab_dir, *commands):
    """Every command has read what it wants to change before the first one may write."""
    held = Held(epic_dir(cfab_dir) / "epic.json")
    try:
        def job(at, command):
            def run():
                time.sleep(at * 0.4)
                return cli_process(*command)
            return run

        def let_go():
            time.sleep(0.4 * len(commands) + 1.2)
            held.release()
            return 0, {}

        results = run_workers([*(job(at, command) for at, command in enumerate(commands)), let_go])
    finally:
        if not held.fh.closed:
            held.release()
    assert [code for code, _ in results] == [0] * len(results), results


def test_two_new_features_are_both_listed(cfab_dir):
    seed(cfab_dir)
    _together(cfab_dir, ("create-feature", "E", "a", "A"), ("create-feature", "E", "b", "B"))
    assert _slugs(cfab_dir, "features") == ["a", "b"]


def test_a_new_feature_beside_a_deleted_one(cfab_dir):
    seed(cfab_dir)
    invoke(cfab_dir, ["create-feature", "E", "old", "Old"])
    _together(cfab_dir, ("delete-feature", "E", "old"), ("create-feature", "E", "new", "New"))
    assert _slugs(cfab_dir, "features") == ["new"]


def test_a_quest_beside_a_feature_and_a_new_name(cfab_dir):
    seed(cfab_dir)
    _together(cfab_dir, ("create-quest", "E", "q", "Q", "What it is for"), ("create-feature", "E", "f", "F"),
              ("refine-epic", "E", "--name", "Renamed"))
    assert (_slugs(cfab_dir, "quests"), _slugs(cfab_dir, "features"), _epic(cfab_dir)["name"]) == (["q"], ["f"], "Renamed")


def test_a_new_epic_beside_a_change_to_another_one(cfab_dir):
    seed(cfab_dir)
    _together(cfab_dir, ("create-feature", "E", "f", "F"), ("create-epic", "X", "Epic X"))
    registry = json.loads((cfab_dir / "planning" / "epics.json").read_text())
    assert sorted(each["slug"] for each in registry["epics"]) == ["E", "X"]


def test_every_planning_command_takes_its_turn():
    from cfab_cli.cli import cli

    planning = {name: command for name, command in cli.commands.items()
                if command.callback and command.callback.__module__.startswith("cfab_cli.verbs.planning")}
    assert len(planning) > 30
    assert [name for name, command in planning.items() if not getattr(command, "takes_turns", False)] == []


def test_a_turn_that_does_not_come_is_a_lock_timeout(cfab_dir, monkeypatch):
    seed(cfab_dir)
    before = _epic(cfab_dir)
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "planning" / "epics.json")
    try:
        code, env = invoke(cfab_dir, ["create-quest", "E", "q", "Q", "What it is for"])
    finally:
        held.release()
    assert (code, env["verb"], env["error"]["code"]) == (4, "create-quest", "LOCK_TIMEOUT")
    assert _epic(cfab_dir) == before


@pytest.mark.parametrize("text", ["# Epic E\n\nÄ long text ≥ 1\n", ""])
def test_a_text_that_comes_slowly_holds_nobody_up(cfab_dir, text):
    seed(cfab_dir)
    slow = subprocess.Popen([sys.executable, "-c", "from cfab_cli.cli import cli; cli()", "refine-epic", "E", "--body-file", "-"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        time.sleep(1.5)
        assert cli_process("create-feature", "E", "f", "F")[0] == 0
        out, _ = slow.communicate(text.encode(), timeout=30)
    finally:
        slow.kill()
    assert json.loads(out)["ok"] is True
    assert (epic_dir(cfab_dir) / "description.md").read_text() == text
    assert _slugs(cfab_dir, "features") == ["f"]
