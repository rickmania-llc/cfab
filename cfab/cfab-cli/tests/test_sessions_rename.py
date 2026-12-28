"""A name given in CFAB: how long it lasts beside the agent's own, and the command that gives and takes it."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

import pytest

from cfab_cli.sessionlib import live, places, procs, records
from tests.session_lab import SESSIONS_DIR, wait_for
from tests.test_sessions_r18_end import stored
from tests.test_sessions_rules_file import RULES, known_of

SID, OTHER = "3f9a1c0b7d2e4f68", "77aa1c0b7d2e4f68"
CART_SYNC = {"kind": "feature", "epic": "checkout-v2", "feature": "cart-sync"}
MADE = "planner: cart-sync"


def a_record(session_id=SID, **changes):
    record = records.new_record(session_id, {"name": "claude", "pid": 1, "start": 1, "boot": "b"}, "/work", connection="held")
    records.set_type(record, "planner")
    records.set_link(record, dict(CART_SYNC))
    record.update(changes)
    return record


def over(agents_name, name="Cart bot"):
    record = a_record()
    records.set_given_name(record, agents_name)
    records.set_cfab_name(record, name)
    return record


def test_R23_T1_a_name_from_cfab_remembers_the_agents():
    for given in (None, "Alpha"):
        record = over(given)
        assert (record["name"], record["given_name"]) == ("Cart bot", given)
        assert record["cfab_name"] == {"name": "Cart bot", "over": given}


def test_R23_T2_a_later_name_of_the_agent_wins():
    record = over(None)
    assert records.set_given_name(record, "Checkout")
    assert (record["name"], record["given_name"], record.get("cfab_name")) == ("Checkout", "Checkout", None)


def test_R23_T3_a_name_taken_away_in_the_agent():
    record = over("Alpha")
    records.set_given_name(record, None)
    assert (record["name"], record["given_name"]) == ("Cart bot", None)


def test_R23_T4_the_same_name_is_no_newer_one():
    record = over("Alpha")
    records.set_given_name(record, "Alpha")
    assert (record["name"], record["cfab_name"]) == ("Cart bot", {"name": "Cart bot", "over": "Alpha"})


def test_R23_T5_without_the_name_from_cfab():
    for given, name in (("Alpha", "Alpha"), (None, MADE)):
        record = over(given)
        assert record["name"] == "Cart bot"
        assert records.set_cfab_name(record, None)
        assert (record["name"], record.get("cfab_name")) == (name, None)


def test_R23_T6_what_does_not_change_a_given_name():
    record = over(None)
    for step in (lambda: records.set_type(record, "factory"),
                 lambda: records.set_link(record, {"kind": "feature", "epic": "store-ops", "feature": "stock-alerts"}),
                 lambda: records.mark_ended(record, "ended", "exit"),
                 lambda: records.revive(record)):
        step()
        assert record["name"] == records.build_name(record) == "Cart bot"


def build_name_of_1_0_3(record):
    return record.get("given_name") or records.made_name(record)


def set_given_name_of_1_0_3(record, name):
    given = records.title(name)
    if record.get("given_name") == given:
        return False
    record["given_name"] = given
    record["name"] = build_name_of_1_0_3(record)
    return True


def test_R23_T7_a_helper_of_1_0_3_keeps_the_name():
    record = over("Alpha")
    assert not set_given_name_of_1_0_3(record, "Alpha")
    record["status"] = {**record["status"], "state": "working"}
    assert (record["name"], record["cfab_name"]) == ("Cart bot", {"name": "Cart bot", "over": "Alpha"})


def test_R23_T8_a_new_name_from_a_helper_of_1_0_3():
    record = over(None)
    assert set_given_name_of_1_0_3(record, "Checkout")
    assert record["cfab_name"] and records.build_name(record) == "Checkout"


@pytest.mark.parametrize("case", [case for case in RULES["records"] if "CFAB name" in case["case"]], ids=lambda case: case["case"])
def test_R23_T10_a_record_with_a_wrong_kind_of_name(case, tmp_path):
    path = tmp_path / f"{SID}.json"
    path.write_text(case["text"], encoding="utf-8")
    try:
        found = records.Records._load(str(path), SID)
    except records.Unreadable:
        found = None
    assert known_of(found) == case["answer"]


@pytest.fixture
def session(session_lab):
    """A running session of a planner on cart-sync."""
    return a_session(session_lab)


def a_session(lab, session_id=SID, **changes):
    places.prepare(lab.places)
    who = {"name": "claude", **procs.identity(os.getpid())}
    record = a_record(session_id, agent=who, connection="not_connected", **changes)
    record["name"] = records.build_name(record)
    lab.store_of_records.create(record)
    return record


def rename(lab, *args, **options):
    return lab.cfab("sessions", "rename", *args, **options)


def answer(done):
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)["post_cascade"]


def renamed(lab, *args):
    return answer(rename(lab, "--json", *args))


def now(lab, session_id=SID):
    return lab.store_of_records.read(session_id)


def files(lab):
    return {path.name: path.read_bytes() for path in Path(lab.places.records).glob("*.json")}


def test_R23_T9_every_session_can_be_named(session_lab):
    ended = stored(session_lab, ended={"at": records.timestamp(), "how": "ended", "cause": "exit", "exit_code": 0, "signal": None})
    apart = stored(session_lab, alive=True)
    agy = stored(session_lab, "held", alive=True)
    session_lab.store_of_records.update(agy["id"], lambda record: record["agent"].update(name="agy"))
    for each in (ended, apart, agy):
        done = rename(session_lab, each["id"], "Cart bot")
        assert done.returncode == 0, done.stderr
        assert now(session_lab, each["id"])["name"] == "Cart bot"


def test_R23_T11_the_answer_in_one_line(session_lab, session):
    done = rename(session_lab, SID, "Cart bot")
    assert (done.returncode, done.stdout) == (0, f"{SID}  Cart bot  (was {MADE})\n"), done.stderr


def test_R23_T12_the_answer_for_a_program(session_lab, session):
    told = renamed(session_lab, SID, "Cart bot")
    assert told["statuses"] == {SID: "renamed"}
    assert told["files_touched"] == [session_lab.store_of_records.path(SID)]
    assert (told["name"], told["given_name"]) == ("Cart bot", None)


@pytest.mark.parametrize("name", ["cart BOT", "Alpha", MADE, "t-sy"])
def test_R23_T13_each_of_the_three_names(session_lab, name):
    a_session(session_lab, given_name="Alpha", cfab_name={"name": "Cart bot", "over": "Alpha"})
    assert renamed(session_lab, name, "Other")["statuses"] == {SID: "renamed"}


def test_R23_T14_a_name_of_two_sessions(session_lab):
    for session_id in (SID, OTHER):
        a_session(session_lab, session_id, cfab_name={"name": "Cart bot", "over": None})
    before = files(session_lab)
    done = rename(session_lab, "Cart bot", "Other")
    assert done.returncode == 1 and SID in done.stdout and OTHER in done.stdout
    assert files(session_lab) == before


def test_R23_T15_taking_the_name_away(session_lab):
    a_session(session_lab, cfab_name={"name": "Cart bot", "over": None})
    a_session(session_lab, OTHER)
    told = renamed(session_lab, SID, "--none")
    assert (told["statuses"], told["name"]) == ({SID: "renamed"}, MADE)
    assert renamed(session_lab, OTHER, "--none")["statuses"] == {OTHER: "unchanged"}


def test_R23_T16_a_name_and_none_or_neither(session_lab, session):
    before = files(session_lab)
    for args in ((SID, "Cart bot", "--none"), (SID,)):
        done = rename(session_lab, *args, "--json")
        assert (done.returncode, json.loads(done.stdout)["error"]["code"]) == (5, "USAGE_ERROR")
    assert files(session_lab) == before


def test_R23_T17_a_name_of_nothing_visible(session_lab, session):
    before = files(session_lab)
    for name in ("", "   ", "\u0007\u001b"):
        done = rename(session_lab, SID, name)
        assert done.returncode == 1 and "a name needs at least one visible character" in done.stderr
    assert files(session_lab) == before


def test_R23_T18_one_line_of_at_most_200(session_lab, session):
    assert "\n" not in renamed(session_lab, SID, "Cart\nbot")["name"]
    assert renamed(session_lab, SID, "a" * 201)["name"] == now(session_lab)["name"] == "a" * 200


def test_R23_T19_a_name_that_begins_with_a_dash(session_lab, session):
    assert renamed(session_lab, "--", SID, "-x cart")["name"] == now(session_lab)["name"] == "-x cart"


def test_R23_T20_the_same_name_again(session_lab, session):
    renamed(session_lab, SID, "Cart bot")
    revision = now(session_lab)["revision"]
    assert renamed(session_lab, SID, "Cart bot")["statuses"] == {SID: "unchanged"}
    assert now(session_lab)["revision"] == revision


def test_R23_T21_a_record_of_a_later_version(session_lab):
    a_session(session_lab, record_version=2)
    before = files(session_lab)
    done = rename(session_lab, SID, "Cart bot")
    assert done.returncode == 1 and "newer version" in done.stderr
    assert files(session_lab) == before


def test_R23_T22_nothing_but_the_name(session_lab):
    status = {"state": "waiting", "kind": "permission", "report": "blocked", "source": "agent", "since": "2026-12-26T10:00:00Z"}
    record = stored(session_lab, "held", alive=True, status=status, windows={"open": 2})
    for args in (("Cart bot",), ("--none",)):
        assert renamed(session_lab, record["id"], *args)["statuses"] == {record["id"]: "renamed"}
        found = now(session_lab, record["id"])
        assert (found["status"], found["windows"], found["ended"]) == (status, {"open": 2}, None)


def test_R23_T23_the_caller_is_not_registered(session_lab, session):
    session_lab.install_agents()
    session_lab.install_cfab()
    held = session_lab.hold()
    assert session_lab.ran(held, f"cfab sessions rename {SID} 'Cart bot'")["code"] == 0
    assert [(record["id"], record["name"]) for record in session_lab.records()] == [(SID, "Cart bot")]


def test_R23_T24_the_helper_is_told(session_lab, tmp_path):
    record = stored(session_lab, "held", alive=True)
    path = str(session_lab.runtime_root / "h")
    with socket.socket(socket.AF_UNIX) as helper:
        helper.bind(path)
        helper.listen()
        helper.settimeout(10)
        live.write_live(session_lab.places, {"live_version": 1, "id": record["id"], "agent": record["agent"],
                                             "helper": {**record["helper"], "socket": path}})
        renamed(session_lab, record["id"], "Cart bot")
        connection, _ = helper.accept()
        with connection:
            connection.settimeout(10)
            said = b"".join(iter(lambda: connection.recv(4096), b""))
    assert said.count(b"record_changed") == 1


def test_R23_T25_the_readme_names_both():
    text = (SESSIONS_DIR / "README.md").read_text(encoding="utf-8")
    assert "cfab sessions rename" in text and "cfab_name" in text


def test_a_name_from_cfab_lasts_until_the_agent_gets_another(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    held = session_lab.hold()
    held.say("/cfab-planner x")
    wait_for(session_lab.records)
    renamed(session_lab, held.id, "Cart bot")
    held.say("go on")
    assert now(session_lab, held.id)["name"] == "Cart bot"
    held.first.type("/rename Checkout\r")
    session_lab.wait_agent("renamed", pid=held.pid)
    assert json.loads(session_lab.cfab("sessions", "--json").stdout)["data"][0]["name"] == "Checkout"
    assert now(session_lab, held.id).get("cfab_name") is None
