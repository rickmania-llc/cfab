"""Helper agents: who they are, what they ask, and the files a session's agents touched."""

from __future__ import annotations

import base64
import json
import os
import signal
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import HOOK_LIMIT, helpers, live as live_mod, procs, records, requests, wire
from cfab_cli.setup import sessions as setup_sessions
from tests.session_lab import SESSIONS_DIR, wait_for
from tests.test_sessions_focus import desk, last_live, lives  # noqa: F401
from tests.test_sessions_r7_hook import Below
from tests.test_sessions_requests import (A, B, CLAUDE, Asked, answered, followed, let_go,
                                          names, of_size, request)

FIRST, SECOND = {"id": "a1", "type": "rd-writer"}, {"id": "a2", "type": "factory-execute"}


@pytest.fixture
def asked(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return Asked(session_lab)


def tell(asked, event: str, **fields) -> dict:
    """Have the agent run its hooks for this event."""
    path = asked.lab.root / f"event-{next(asked.count)}.json"
    path.write_text(json.dumps({"hook_event_name": event, **fields}), encoding="utf-8")
    before = len(asked.log("told"))
    asked.held.first.type(f"event {path}\r")
    told = asked.lab.wait_agent("told", count=before + 1, pid=asked.held.pid)
    assert told["codes"] and all(each[:3] == [0, "", ""] for each in told["codes"])
    return told


def of(agent: dict) -> dict:
    return {"agent_id": agent["id"], "agent_type": agent["type"]}


def titled(name: str, title: str) -> str:
    return f"working:id={name}:title={title}"


def encoded(title: str) -> str:
    return base64.b64encode(title.encode()).decode()


def work(desk, event: str, agent=None, **fields) -> None:  # noqa: F811
    desk.say(desk.window("control"), "work", event=event, of=agent, **fields)


def agents(desk, follower) -> list[dict]:  # noqa: F811
    desk.after(0.2)
    return lives(follower)[-1]["agents"]


def ids(desk, follower) -> list[str]:  # noqa: F811
    return [each["id"] for each in agents(desk, follower)]


def shown(desk, follower) -> dict:  # noqa: F811
    desk.after(0.11)
    return lives(follower)[-1]["status"]


def test_R4_T1_R3_a_helper_agent_is_there_until_it_stops(asked):
    tell(asked, "SubagentStart", **of(FIRST))
    asked.follower.wait(lambda each: last_live(each)["agents"])
    found, = last_live(asked.follower)["agents"]
    assert (found["id"], found["type"]) == ("a1", "rd-writer")
    assert records.seconds_of(found["since"]) == pytest.approx(time.time(), abs=10)
    tell(asked, "SubagentStop", **of(FIRST), background_tasks=[])
    asked.follower.wait(lambda each: not last_live(each)["agents"])


@pytest.mark.parametrize("title_first", [True, False])
def test_R4_T2_R3_its_title_comes_before_or_after_its_start(desk, title_first):  # noqa: F811
    follower = followed(desk)
    steps = [lambda: desk.report(titled("a1", encoded("Writing the RD"))),
             lambda: work(desk, "agent_started", FIRST)]
    for step in steps if title_first else steps[::-1]:
        step()
    assert [each["title"] for each in agents(desk, follower)] == ["Writing the RD"]


def test_R4_T3_R3_a_title_is_one_plain_line(desk):  # noqa: F811
    follower = followed(desk)
    work(desk, "agent_started", FIRST)
    desk.report(titled("a1", encoded("one\ntwo \x1b[31mred\x1b]0;t\x07\u202e\x00" + "x" * 200)))
    title = agents(desk, follower)[0]["title"]
    assert title.startswith("one two redxxx") and len(title) == 120 and title.isprintable()


@pytest.mark.parametrize("title", ["%%%", "é", "QQ"])
def test_R4_T4_R3_a_title_that_is_no_base64(desk, title):  # noqa: F811
    follower = followed(desk)
    work(desk, "agent_started", FIRST)
    desk.report(titled("a1", title))
    assert [each["title"] for each in agents(desk, follower)] == [""]


def test_R4_T5_R3_two_at_once_and_the_same_again(desk):  # noqa: F811
    follower = followed(desk)
    work(desk, "agent_started", FIRST)
    work(desk, "agent_started", SECOND)
    before = agents(desk, follower)
    assert [each["id"] for each in before] == ["a1", "a2"]
    desk.after(5)
    work(desk, "agent_stopped", FIRST)
    assert ids(desk, follower) == ["a2"]
    work(desk, "agent_started", FIRST)
    assert ids(desk, follower) == ["a2", "a1"]
    work(desk, "agent_stopped", SECOND)
    after, = agents(desk, follower)
    assert after["id"] == "a1" and after["since"] > before[0]["since"]


def test_R4_T6_R3_an_event_without_a_type_is_none(asked):
    tell(asked, "SubagentStart", agent_id="a1", agent_type="")
    tell(asked, "SubagentStart", **of(SECOND))
    asked.follower.wait(lambda each: last_live(each)["agents"])
    assert [each["id"] for each in last_live(asked.follower)["agents"]] == ["a2"]
    assert CLAUDE.read_request({"tool_name": "Bash", "tool_input": {"command": "x"}, "agent_id": "a1"}) is None


def test_R4_T7_R3_a_background_command_is_none(desk):  # noqa: F811
    follower = followed(desk)
    desk.report(titled("sh1", encoded("Sleep 15 seconds")))
    assert agents(desk, follower) == []


def test_R4_T8_R3_a_report_with_an_id_never_changes_the_status(desk):  # noqa: F811
    desk.report("idle")
    desk.helper.unheard_turns = 0
    work(desk, "agent_started", FIRST)
    before = desk.helper.status.current
    desk.after(5)
    desk.report("working:id=a1")
    desk.report("blocked:kind=permission:id=a1")
    assert desk.helper.status.current == before and desk.helper.unheard_turns == 0


def test_R4_T9_R3_the_end_of_a_turn_keeps_what_still_runs(asked):
    tell(asked, "SubagentStart", **of(FIRST))
    tell(asked, "SubagentStart", **of(SECOND))
    asked.follower.wait(lambda each: len(last_live(each)["agents"]) == 2)
    tell(asked, "Stop", background_tasks=[{"id": "a2", "type": "subagent", "status": "running"}, {"id": 7}, None])
    asked.follower.wait(lambda each: [found["id"] for found in last_live(each)["agents"]] == ["a2"])


def test_R4_T9_R3_a_stop_that_names_nothing_changes_nothing(desk):  # noqa: F811
    assert CLAUDE.read_work({"hook_event_name": "Stop"}) is None
    follower = followed(desk)
    work(desk, "agent_started", FIRST)
    work(desk, "stopped", background=None)
    assert ids(desk, follower) == ["a1"]


def test_R4_T10_R3_the_one_that_is_just_stopping(asked):
    tell(asked, "SubagentStart", **of(FIRST))
    asked.follower.wait(lambda each: last_live(each)["agents"])
    tell(asked, "SubagentStop", **of(FIRST), background_tasks=[{"id": "a1", "type": "subagent", "status": "running"}])
    asked.follower.wait(lambda each: not last_live(each)["agents"])


@pytest.mark.parametrize("how", ["idle", "another conversation", "the end"])
def test_R4_T11_R3_every_other_way_to_clean_up(desk, monkeypatch, how):  # noqa: F811
    monkeypatch.setattr(desk.helper, "_change_conversation", lambda conversation: None)
    monkeypatch.setattr(desk.helper, "_drain", lambda: None)
    monkeypatch.setattr(desk.helper, "_note_end", lambda: None)
    monkeypatch.setattr(live_mod, "note_contact", lambda *_: None)
    desk.helper.adapter, desk.helper.conversation = CLAUDE, "c-1"
    desk.report("working")
    for agent in (FIRST, SECOND):
        work(desk, "agent_started", agent)
    if how == "idle":
        desk.report("idle")
    elif how == "the end":
        desk.helper._agent_ended(0, None)
    else:
        desk.say(desk.window("control"), "event", event="SessionStart", conversation="c-2", source="clear")
    assert desk.helper.helpers.listed() == []


def test_R4_T12_R3_its_events_never_touch_the_session(asked):
    before = asked.lab.records()[0]
    for event in ("UserPromptSubmit", "SessionStart", "SessionEnd"):
        tell(asked, event, **of(FIRST), session_id="c-9", prompt="/cfab-factory run x", source="clear")
    after = asked.lab.records()[0]
    assert (after["conversation"], after["type"]) == (before["conversation"], before["type"])
    assert len(asked.lab.records()) == 1 and asked.held.info()["conversation"] == before["conversation"]["id"]


def helper_call(agent: dict = FIRST, text: str = "make test", **more) -> dict:
    return {"tool": "Bash", "input": {"command": text}, "more": of(agent), **more}


def away(asked) -> None:
    """The keys that made the agent ask came from this window, so it says that it has left them."""
    asked.held.first.say("pause")
    asked.follower.wait(lambda each: last_live(each)["at"] is False, what="nobody there")


def ask_later(asked, *calls) -> None:
    """Have helper agents ask once nobody is at the window that says so."""
    paths = []
    for call in calls:
        path = asked.lab.root / f"call-{next(asked.count)}.json"
        path.write_text(json.dumps(call), encoding="utf-8")
        paths.append(path)
    for path in paths:
        before = len(asked.log("later"))
        asked.held.first.type(f"later 0.4 permission {path}\r")
        asked.lab.wait_agent("later", count=before + 1, pid=asked.held.pid)
        away(asked)
        asked.lab.wait_agent("asking", count=len(asked.log("later")), pid=asked.held.pid)


def test_R4_T13_BC4_without_a_follower_it_is_let_go_at_once(asked):
    asked.follower.close()
    asked.ask(helper_call())
    ended = asked.hook_ended()
    assert (ended["out"], ended["code"]) == ("", 0)
    asked.held.first.wait_output("Do you want this? a1")


def test_R4_T14_R4_T15_BC4_held_shown_as_waiting_and_answered(asked):
    ask_later(asked, helper_call(SECOND))
    found = asked.open()
    assert (found["of"], found["can_answer"], found["input"]["text"]) == (SECOND, True, "make test")
    status = last_live(asked.follower)["status"]
    assert (status["state"], status["kind"], status["source"]) == ("waiting", "permission", "agent")
    assert asked.held.info()["status"] == status
    asked.lab.wait_record(lambda record: record["status"] == status)
    assert asked.decision({"allow": True}) == {"behavior": "allow"}
    asked.gone()
    asked.follower.wait(lambda each: last_live(each)["status"]["state"] == "idle")
    asked.lab.wait_record(lambda record: record["status"]["state"] == "idle")


def test_R4_T16_BC4_it_asks_while_the_main_agent_is_idle(desk):  # noqa: F811
    desk.report("idle")
    desk.helper.unheard_turns = 0
    follower = followed(desk)
    before = shown(desk, follower)
    request(desk, A, of=FIRST)
    assert shown(desk, follower)["state"] == "waiting"
    assert answered(desk, A, {"allow": True}) == (True, None)
    assert shown(desk, follower) == before and desk.helper.unheard_turns == 0


def test_R4_T17_BC4_two_are_answered_one_by_one(asked):
    ask_later(asked, helper_call(FIRST), helper_call(SECOND))
    asked.follower.wait(lambda each: len(asked.requests()) == 2)
    names_ = {each["of"]["id"]: each["request"] for each in asked.requests()}
    assert asked.answer(names_["a2"], {"allow": True})["is_sent"]
    asked.follower.wait(lambda each: len(asked.requests()) == 1)
    assert last_live(asked.follower)["status"]["state"] == "waiting"
    assert asked.answer(names_["a1"], {"allow": False})["is_sent"]
    asked.follower.wait(lambda each: last_live(each)["status"]["state"] == "idle")
    asked.hook_ended(count=2)
    assert {each["agent"]: each["behavior"] for each in asked.log("settled")} == {"a2": "allow", "a1": "deny"}


def test_R4_T18_BC4_all_are_let_go_when_somebody_comes(asked):
    ask_later(asked, helper_call(FIRST), helper_call(SECOND))
    asked.follower.wait(lambda each: len(asked.requests()) == 2)
    begun = time.monotonic()
    asked.held.first.say("focus", focus=True)
    asked.hook_ended(count=2, limit=1)
    assert {each["out"] for each in asked.log("hook ended")} == {""} and time.monotonic() - begun < 1
    asked.follower.wait(lambda each: [found["why"] for found in asked.requests()] == ["at_desk"] * 2)
    assert all(each["input"]["text"] == "make test" and not each["can_answer"] for each in asked.requests())
    asked.follower.wait(lambda each: last_live(each)["status"]["report"] == "blocked"
                        and asked.held.info()["status"]["state"] == "waiting")
    asked.held.first.type("1")
    asked.follower.wait(lambda each: not asked.requests())


def test_R4_T18_BC4_the_text_stays_until_the_prompt_is_over(desk):  # noqa: F811
    follower, window = followed(desk), desk.window()
    hooks = [request(desk, A, of=FIRST), request(desk, B, of=SECOND)]
    desk.say(window, "focus", focus=True)
    assert all(map(let_go, hooks)) and names(desk, follower) == [A, B]
    desk.report("working")
    assert names(desk, follower) == [A, B]
    desk.report("blocked:kind=permission")
    desk.after(60)
    assert names(desk, follower) == [A, B]
    desk.report("working")
    assert names(desk, follower) == []


def test_R4_T19_BC4_who_is_there_gets_the_prompt_at_once(desk):  # noqa: F811
    follower, window = followed(desk), desk.window()
    desk.say(window, "focus", focus=True)
    hook = request(desk, A, of=FIRST)
    desk.after(0.11)
    assert let_go(hook) and [each["why"] for each in lives(follower)[-1]["requests"]] == ["at_desk"]
    assert shown(desk, follower)["state"] == "idle"


def test_R4_T20_BC4_the_waiting_lasts_until_the_agents_own(desk):  # noqa: F811
    follower, window = followed(desk), desk.window()
    request(desk, A, of=FIRST)
    assert shown(desk, follower)["state"] == "waiting"
    desk.say(window, "focus", focus=True)
    desk.after(0.2)
    desk.report("blocked:kind=permission")
    desk.after(5)
    assert {each["status"]["state"] for each in lives(follower)[2:]} == {"waiting"}
    assert desk.helper.requests.deadline() is None


def test_R4_T20_BC4_the_waiting_is_over_after_a_second(desk):  # noqa: F811
    follower, window = followed(desk), desk.window()
    request(desk, A, of=FIRST)
    desk.say(window, "focus", focus=True)
    assert min(desk.helper._deadlines()) <= desk.clock.now + 1
    desk.after(0.8)
    assert shown(desk, follower)["state"] == "waiting"
    desk.after(0.2)
    assert shown(desk, follower)["state"] == "idle" and names(desk, follower) == []


def test_R4_T21_BC4_the_last_follower_leaves(desk):  # noqa: F811
    first, second = followed(desk), followed(desk)
    main = request(desk, B)
    hook = request(desk, A, of=FIRST)
    desk.helper._close(first)
    assert not let_go(hook)
    desk.helper._close(second)
    assert let_go(hook) and not let_go(main)
    assert names(desk, followed(desk)) == [B, A]


def test_R4_T22_BC4_it_ends_with_its_agent(desk):  # noqa: F811
    follower = followed(desk)
    hook, other = request(desk, A, of=FIRST), request(desk, B, of=SECOND)
    work(desk, "agent_stopped", FIRST)
    assert let_go(hook) and not let_go(other) and names(desk, follower) == [B]
    work(desk, "agent_stopped", SECOND)
    assert let_go(other) and names(desk, follower) == [] and shown(desk, follower)["state"] == "idle"


def test_BC4_it_ends_with_its_hook(desk):  # noqa: F811
    follower, hook = followed(desk), request(desk, A, of=FIRST)
    desk.helper._close(hook)
    assert names(desk, follower) == [] and shown(desk, follower)["state"] == "idle"


def test_R4_T23_BC4_an_answer_to_one_at_the_desk_is_not_sent(desk):  # noqa: F811
    window = desk.window()
    followed(desk)
    desk.say(window, "focus", focus=True)
    hook = request(desk, A, of=FIRST)
    assert answered(desk, A, {"allow": True}) == (False, "over")
    assert let_go(hook) and desk.helper.answers == b""


def test_R4_T24_BC3_the_requests_of_one_message(desk):  # noqa: F811
    follower = followed(desk)
    for index in range(4):
        request(desk, f"{index:016x}", of={"id": f"a{index}", "type": "x"},
                input={"text": of_size(200 * 1024), "about": "command"})
    desk.after(0.2)
    found = lives(follower)[-1]
    assert [each["input"] is not None for each in found["requests"]] == [True, True, True, False]
    assert requests.size_of(found["requests"]) < 768 * 1024
    assert len(wire.message("live", "helper", **{key: found[key] for key in found if key != "t"})) < wire.LARGEST


def files_of(asked) -> dict:
    asked.follower.say("files")
    return asked.follower.message("files", count=len(asked.follower.named("files")) + 1)


def test_R4_T25_D25_the_files_a_session_touched(asked):
    for path, tool in (("a.py", "Edit"), ("b.py", "Write"), ("a.py", "Edit")):
        tell(asked, "PostToolUse", tool_name=tool, tool_input={"file_path": f"/w/storefront/{path}"})
    wait_for(lambda: sum(each["count"] for each in files_of(asked)["files"]) == 3)
    found = files_of(asked)
    assert [(each["path"], each["count"]) for each in found["files"]] == [
        ("/w/storefront/b.py", 1), ("/w/storefront/a.py", 2)]
    assert all(records.seconds_of(each["at"]) for each in found["files"])
    assert found["since"] == asked.lab.sessions()[0]["started_at"]


def test_R4_T26_D25_only_the_latest_files_are_kept():
    found = helpers.Files()
    for number in range(501):
        found.touched(f"/w/{number}", "2026-12-28T10:00:00Z")
    kept = [each["path"] for each in found.listed()]
    assert len(kept) == 500 and "/w/0" not in kept and kept[-1] == "/w/500"


def test_D25_the_files_fit_into_one_message():
    found = helpers.Files()
    for number in range(500):
        found.touched(f"/w/{number}/" + "é" * 1000, "2026-12-28T10:00:00Z")
    listed = found.listed()
    assert 0 < len(listed) < 500 and listed[-1]["path"].startswith("/w/499/")
    assert len(wire.message("files", "helper", files=listed, since="x")) < wire.LARGEST


def test_R4_T27_R25_nothing_of_the_content_leaves_the_hook(asked):
    given = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_response": {"content": "zebra-4711"},
             "tool_input": {"file_path": "/w/a.py", "old_string": "zebra-4711", "new_string": "zebra-4711"}}
    assert CLAUDE.read_work(given) == {"event": "file", "of": None, "tool": "Edit", "file": "/w/a.py"}
    tell(asked, **{"event": "PostToolUse", **{key: given[key] for key in given if key != "hook_event_name"}})
    wait_for(lambda: files_of(asked)["files"])
    assert "zebra" not in json.dumps(asked.follower.messages)
    log = Path(asked.lab.places.log)
    assert not log.exists() or b"zebra" not in log.read_bytes()


def test_R4_T28_D25_a_file_event_without_a_path(asked):
    for tool_input in ({"content": "x"}, {"file_path": 7}):
        tell(asked, "PostToolUse", tool_name="Write", tool_input=tool_input)
    tell(asked, "SubagentStart", **of(FIRST))
    asked.follower.wait(lambda each: last_live(each)["agents"])
    assert files_of(asked)["files"] == []


def test_R4_T29_BC2_the_hook_file(tmp_path):
    files = setup_sessions.hook_files(SESSIONS_DIR, tmp_path / "claude", tmp_path / "agy", "/opt/py/python3", Path("/r"))
    hooks = json.loads(next(each for each in files if each.dest.name == "hooks.json").content)["hooks"]
    for name in ("SubagentStart", "SubagentStop", "Stop", "PostToolUse"):
        group, = hooks[name]
        assert group["hooks"][0]["timeout"] == 5
        assert group.get("matcher") == ("Edit|Write|NotebookEdit" if name == "PostToolUse" else None)


@pytest.mark.parametrize("is_stopped", [False, True])
def test_R4_T30_BC2_they_stay_below_the_limit(session_lab, is_stopped):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    held = session_lab.hold()
    below = Below(session_lab, session=False)
    below.name_session("claude", procs.identity(os.getpid()))
    path = Path(session_lab.places.live) / "3f9a1c0b7d2e4f68.json"
    live = json.loads(path.read_text())
    live["helper"]["socket"] = held.socket
    if is_stopped:
        held.signal("helper", signal.SIGSTOP)
    below.name_session = lambda agent, who: (live_mod.write_index(session_lab.places, who, "3f9a1c0b7d2e4f68"),
                                             path.write_text(json.dumps({**live, "agent": {"name": agent, **who}})))
    below.session = True
    try:
        for given in ({"hook_event_name": "SubagentStart", **of(FIRST)},
                      {"hook_event_name": "Stop", "background_tasks": []},
                      {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": "/w/a"}}):
            code, out, err, took = below.run("claude", given)
            assert (code, out, err) == (0, "", "") and took < 2 * HOOK_LIMIT
    finally:
        held.signal("helper", signal.SIGCONT)
        path.unlink()
