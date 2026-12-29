"""Antigravity."""

from __future__ import annotations

import json
import os
from typing import Mapping, Optional, Sequence

from ._base import MODEL, WORD, Adapter

NATIVE = "native"
APPROVES = "Approve Bash: "
# A message that is shorter than what it is about says enough from so many characters on.
ENOUGH = 40


def _is_text(*values: object) -> bool:
    return all(isinstance(value, str) for value in values)


def _names(shown: str, whole: str, is_whole: bool) -> bool:
    shown, whole = " ".join(shown.split()), " ".join(whole.split())
    cut = shown.rstrip(".\u2026")
    return bool(shown) and (shown == whole or (not is_whole and len(cut) >= ENOUGH and whole.startswith(cut)))


def _questions(given: object) -> Optional[dict]:
    if not isinstance(given, list) or not given:
        return None
    found = []
    for each in given:
        options = each.get("options") if isinstance(each, dict) else None
        if not isinstance(options, list) or not _is_text(each.get("question"), *options):
            return None
        found.append({"header": "", "text": each["question"], "several": each.get("is_multi_select") is True,
                      "choices": [{"label": option, "about": ""} for option in options]})
    return {"questions": found}


class Antigravity(Adapter):
    name = "agy"
    label = "Antigravity"
    program = "agy"
    conversation_env = "ANTIGRAVITY_CONVERSATION_ID"
    other_words = frozenset(
        "acp agent agents agentview changelog conversations help install login logout mcp mic-serve models plugin "
        "plugins remote-control server update usage".split())
    other_options = frozenset("-p --print --prompt --version -h --help --hub --server".split())
    value_options = frozenset(
        "--model --mode --effort --agent --conversation --add-dir --print-timeout --log-file --project "
        "--output-format --prompt-interactive -i".split())
    maybe_value_options = frozenset("--resume -r".split())
    resume_options = ("--conversation", "--resume", "-r")
    hookless_options = frozenset({"--bare", "--safe-mode"})
    kept_switches = frozenset({"--dangerously-skip-permissions", "--sandbox"})
    is_typed = True
    work_events = {"PreToolUse": "tool", "SessionStart": "agent_started", "Stop": "stopped"}
    kept_values = {"--mode": WORD, "--model": MODEL, "--effort": WORD}

    def held_argv(self, argv: Sequence[str], environ: Optional[Mapping[str, str]] = None) -> list[str]:
        """Keep the conversation in this process: the user's shared server would hold it outside the helper."""
        given = list(argv)
        own = given[:given.index("--")] if "--" in given else given
        if "--no-server" in own or self._shared_server(environ) not in ("attach", "auto-start"):
            return given
        return ["--no-server", *given]

    @staticmethod
    def _shared_server(environ: Optional[Mapping[str, str]]) -> object:
        env = os.environ if environ is None else environ
        path = os.path.join(env.get("HOME", ""), ".gemini", "antigravity-cli", "settings.json")
        try:
            with open(path, encoding="utf-8") as handle:
                found = json.load(handle)
        except (OSError, ValueError, RecursionError):
            return None
        return found.get("sharedServer") if isinstance(found, dict) else None

    def block(self, text: str, form: str = "") -> str:
        if form == NATIVE:
            return json.dumps({"injectSteps": [{"errorMessage": {"userMessage": text}}],
                               "terminationBehavior": "terminate"})
        return json.dumps({"decision": "deny", "reason": text})

    def silent(self, form: str = "") -> str:
        return "{}" if form == NATIVE else ""

    def is_from_helper(self, given: object) -> bool:
        return isinstance(given, dict) and _is_text(given.get("conversationId"), given.get("rootConversationId")) \
            and given["conversationId"] != given["rootConversationId"]

    def read_work(self, given: dict) -> Optional[dict]:
        event = given.get("hookEventName")
        child = {"id": given["conversationId"], "type": "subagent"} if self.is_from_helper(given) else None
        if event == "PreToolUse":
            return self._read_call(given.get("toolCall"), child)
        if event == "SessionStart":
            return {"event": "agent_started", "of": child} if child else None
        if given.get("fullyIdle") is not True:
            return None
        return {"event": "agent_stopped", "of": child} if child else {"event": "stopped", "background": []}

    @staticmethod
    def _read_call(call: object, child: Optional[dict]) -> Optional[dict]:
        """A call before it is made. Of a file only the path is told, of a helper agent's calls only its files."""
        name = call.get("name") if isinstance(call, dict) else None
        args = call.get("args") if isinstance(call, dict) else None
        if not isinstance(name, str) or not isinstance(args, dict):
            return None
        if name in ("write_file", "edit_file"):
            path = args.get("Path")
            return {"event": "file", "of": child, "tool": name, "file": path} if _is_text(path) and path else None
        if child is not None:
            return None
        asked = None
        if name == "run_command" and _is_text(args.get("CommandLine")):
            asked = {"text": args["CommandLine"], "about": "command"}
        elif name == "ask_question":
            asked = _questions(args.get("questions"))
        elif name == "invoke_subagent" and _is_text(args.get("TypeName")):
            asked = {"type": args["TypeName"], "title": args["Role"] if _is_text(args.get("Role")) else ""}
        return {"event": "tool", "tool": name, "input": asked} if asked is not None else None

    def is_about(self, message: str, tool: str, given: dict, is_whole: bool = False) -> bool:
        """The report names the command behind a fixed word, or the question that stands there; both may be cut."""
        if tool == "run_command":
            return message.startswith(APPROVES) and _names(message[len(APPROVES):], given["text"], is_whole)
        return tool == "ask_question" and any(_names(message, each["text"], is_whole) for each in given["questions"])


adapter = Antigravity()
