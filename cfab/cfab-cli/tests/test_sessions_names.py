"""The name a user gives a session in the agent: where it shows, how long it lasts, and what is never taken for one."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cfab_cli.sessionlib import records
from tests.session_lab import wait_for


def listed(lab, *options):
    done = lab.cfab("sessions", *options, "--json")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["data"]


def named(lab, held, name, command="/rename"):
    count = len(lab.agent_log(held.pid, "renamed"))
    held.first.type(f"{command} {name}\r")
    lab.wait_agent("renamed", count=count + 1, pid=held.pid)


@pytest.fixture
def held(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    held = session_lab.hold()
    held.say("/cfab-planner x")
    wait_for(session_lab.records)
    return held


def test_the_list_shows_the_name_and_follows_a_new_one(session_lab, held):
    assert listed(session_lab)[0]["name"] == "planner: store-ops"
    for name in ("Checkout planner", "Cart sync 2"):
        named(session_lab, held, name)
        only, = listed(session_lab)
        assert (only["name"], only["given_name"], only["type"]) == (name, name, "planner")
    assert "Cart sync 2" in session_lab.cfab("sessions").stdout


def test_the_helper_keeps_the_name_that_no_list_ever_saw(session_lab, held):
    named(session_lab, held, "Checkout planner")
    held.say("go on")
    session_lab.wait_record(lambda record: record["name"] == "Checkout planner")
    held.leave()
    ended, = listed(session_lab, "--ended")
    assert ended["name"] == "Checkout planner"


def test_a_name_the_agent_made_up_is_neither_shown_nor_stored(session_lab, held):
    named(session_lab, held, "Secret plans", "/guess")
    held.say("go on")
    assert listed(session_lab)[0]["name"] == "planner: store-ops"
    assert "Secret plans" not in "".join(path.read_text() for path in Path(session_lab.places.records).glob("*.json"))


def test_without_the_name_the_made_one_comes_back(session_lab, held):
    named(session_lab, held, "Checkout planner")
    assert listed(session_lab)[0]["name"] == "Checkout planner"
    named(session_lab, held, "")
    assert listed(session_lab)[0]["name"] == "planner: store-ops"


@pytest.mark.parametrize("name", ["Checkout planner", "checkout", "planner: store-ops", "store-op"])
def test_a_command_takes_either_name(session_lab, held, name):
    named(session_lab, held, "Checkout planner")
    done = session_lab.cfab("sessions", "end", name, "--yes")
    assert done.returncode == 0 and "Checkout planner" in done.stdout, done.stderr
    held.wait_gone()


def test_a_type_or_a_link_does_not_replace_the_name():
    record = records.new_record(records.new_id(), {"name": "claude", "pid": 1, "start": 1, "boot": "b"}, "/work",
                                connection="held")
    assert records.set_given_name(record, "  Check\x1b[2Jout\n") and record["name"] == "Check[2Jout"
    records.set_type(record, "planner")
    records.set_link(record, {"kind": "epic", "epic": "store-ops"})
    assert record["name"] == "Check[2Jout" and records.made_name(record) == "planner: store-ops"
    assert not records.set_given_name(record, "Check[2Jout")
    assert records.set_given_name(record, " ") and record["name"] == "planner: store-ops"


def test_a_record_of_an_earlier_version_goes_on(session_lab, held):
    def forget(record):
        del record["given_name"]

    session_lab.store_of_records.update(held.id, forget, 2)
    assert listed(session_lab)[0]["name"] == "planner: store-ops"
    named(session_lab, held, "Checkout planner")
    assert listed(session_lab)[0]["name"] == "Checkout planner"


def test_an_agent_reports_its_status_to_the_real_answer(session_lab, held):
    """The fakes take the answer about status reports only in the form the real agents take."""
    held.first.type("ask\r")
    session_lab.wait_agent("asked", pid=held.pid)
    found = session_lab.wait_record(lambda record: record["status"]["state"] == "waiting")
    assert (found["status"]["kind"], found["status"]["source"]) == ("permission", "agent")
