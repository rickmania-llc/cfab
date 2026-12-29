"""Claude Code."""

from __future__ import annotations

import glob
import json
import os
import re
from typing import Iterator, Mapping, Optional, Sequence

from .. import procs
from ._base import MODEL, SWITCH, WORD, Adapter

CONVERSATION = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

DENIED = "Denied in CFAB."
EDITS = ("Edit", "MultiEdit", "Write", "NotebookEdit")


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _helper_agent(given: dict) -> Optional[dict]:
    """The helper agent an event is about. One without a type is the agent's own business and none."""
    name, kind = given.get("agent_id"), given.get("agent_type")
    return {"id": name, "type": kind} if _text(name) and _text(kind) else None


def _permission(tool: str, given: dict) -> dict:
    if tool == "Bash" and isinstance(given.get("command"), str):
        return {"text": _command(given), "about": "command"}
    if tool == "ExitPlanMode":
        return {"text": "", "about": "plan"}
    if tool in EDITS:
        return {"text": _change(tool, given), "about": "edit"}
    return {"text": f"{tool}\n{json.dumps(given, ensure_ascii=False, indent=2)}", "about": "other"}


def _command(given: dict) -> str:
    """The command, below what else is allowed with it: the user may count on the sandbox."""
    how = [words for name, words in (("dangerouslyDisableSandbox", "outside the sandbox"),
                                     ("run_in_background", "in the background")) if given.get(name) is True]
    return f"[Runs {' and '.join(how)}]\n{given['command']}" if how else given["command"]


def _path(given: dict) -> str:
    return _text(given.get("file_path")) or _text(given.get("notebook_path"))


def _change(tool: str, given: dict) -> str:
    """The file's path, what is done to it as a whole, then each line that goes or comes behind its sign."""
    lines = [_path(given), *_of_whole(tool, given)]
    if tool == "NotebookEdit" and given.get("edit_mode") == "delete":
        return "\n".join(lines)
    edits = given.get("edits") if isinstance(given.get("edits"), list) else [given]
    for each in (each for each in edits if isinstance(each, dict)):
        if each.get("replace_all") is True:
            lines.append("@@ everywhere in the file @@")
        elif len(edits) > 1:
            lines.append("@@")
        lines += _marked("-", _text(each.get("old_string")))
        new = next((each[name] for name in ("new_string", "content", "new_source") if _text(each.get(name))), "")
        lines += _marked("+", new)
    return "\n".join(lines)


def _of_whole(tool: str, given: dict) -> list[str]:
    """What the lines alone do not show: nothing in them says that a cell or what a file held is gone."""
    if tool == "Write":
        return ["@@ this becomes the whole file @@" if _text(given.get("content")) else "@@ the file becomes empty @@"]
    mode, cell = _text(given.get("edit_mode")), " ".join(_text(given.get("cell_id")).split())
    if tool != "NotebookEdit" or not (mode or cell):
        return []
    if mode == "insert":
        return [f"@@ a new cell after the cell {cell} @@" if cell else "@@ a new cell at the start @@"]
    return [f"@@ {'deletes' if mode == 'delete' else 'replaces'} the cell {cell or 'that is not named'} @@"]


def _marked(sign: str, text: str) -> list[str]:
    return [sign + line for line in text.split("\n")] if text else []


def _questions(given: dict) -> Optional[dict]:
    asked = given.get("questions")
    if not isinstance(asked, list) or not asked:
        return None
    found = []
    for each in asked:
        options = each.get("options", []) if isinstance(each, dict) else None
        if not isinstance(options, list) or not isinstance(each.get("question"), str) or not all(
                isinstance(option, dict) and isinstance(option.get("label"), str) for option in options):
            return None
        found.append({"header": _text(each.get("header")), "text": each["question"],
                      "choices": [{"label": option["label"], "about": _text(option.get("description"))}
                                  for option in options],
                      "several": each.get("multiSelect") is True})
    return {"questions": found}


def _words(asked: dict, answer: dict) -> str:
    if answer.get("own") is not None:
        return answer["own"]
    return ", ".join(asked["options"][number]["label"] for number in answer["choices"])


class Claude(Adapter):
    name = "claude"
    label = "Claude Code"
    program = "claude"
    conversation_env = "CLAUDE_CODE_SESSION_ID"
    other_words = frozenset(
        "accept-program agents attach auth auto-mode doctor gateway import install logs mcp plugin plugins purge "
        "respawn rm setup-token stop kill ultrareview update upgrade".split())
    other_options = frozenset(
        "-p --print -v --version -h --help --bg --background --cloud --desktop --tmux".split())
    value_options = frozenset(
        "--model --permission-mode --effort --append-system-prompt --append-system-prompt-file --system-prompt "
        "--system-prompt-file --settings --setting-sources --agent --agents --session-id --output-format "
        "--input-format --fallback-model --json-schema --max-budget-usd --max-turns --permission-prompt-tool "
        "--plugin-dir --debug-file --name -n --teammate-mode".split())
    maybe_value_options = frozenset("--resume -r --from-pr --worktree -w --debug -d --remote-control".split())
    many_value_options = frozenset(
        "--add-dir --allowedTools --allowed-tools --disallowedTools --disallowed-tools --tools --mcp-config --betas "
        "--file --channels".split())
    resume_options = ("--resume", "-r")
    copy_options = frozenset({"--fork-session"})
    hookless_options = frozenset({"--bare", "--safe-mode"})
    kept_switches = frozenset({"--dangerously-skip-permissions", "--allow-dangerously-skip-permissions"})
    kept_values = {"--permission-mode": WORD, "--model": MODEL, "--effort": WORD}
    kept_variables = {"CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS": SWITCH}
    stop_code = 143
    is_cursor_below = True
    asking_events = frozenset({"PermissionRequest"})
    work_events = {"SubagentStart": "agent_started", "SubagentStop": "agent_stopped", "Stop": "stopped",
                   "PostToolUse": "file"}

    def block(self, text: str, form: str = "") -> str:
        return json.dumps({"decision": "block", "reason": text, "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}})

    def read_request(self, given: object) -> Optional[dict]:
        found = given if isinstance(given, dict) else {}
        tool, tool_input = found.get("tool_name"), found.get("tool_input")
        if not isinstance(tool, str) or not isinstance(tool_input, dict):
            return None
        if self.is_from_helper(found) and _helper_agent(found) is None:
            return None
        asked = _questions(tool_input) if tool == "AskUserQuestion" else _permission(tool, tool_input)
        if asked is None:
            return None
        return {"kind": "question" if tool == "AskUserQuestion" else "permission", "tool": tool, "input": asked,
                "of": _helper_agent(found)}

    def is_from_helper(self, given: object) -> bool:
        return isinstance(given, dict) and bool(_text(given.get("agent_id")))

    def read_work(self, given: dict) -> Optional[dict]:
        event, of = self.work_events[given["hook_event_name"]], _helper_agent(given)
        if event == "file":
            tool, tool_input = given.get("tool_name"), given.get("tool_input")
            path = _path(tool_input) if isinstance(tool_input, dict) else ""
            return {"event": event, "of": of, "tool": _text(tool), "file": path} if path else None
        if event == "stopped":
            tasks = given.get("background_tasks")
            if self.is_from_helper(given) or not isinstance(tasks, list):
                return None
            return {"event": event, "background": [each["id"] for each in tasks
                                                   if isinstance(each, dict) and _text(each.get("id"))]}
        return {"event": event, "of": of} if of else None

    def decide(self, given: dict, answer: dict) -> str:
        """An answer to questions is the tool's own input with the labels filled in under each question's text."""
        if "questions" in answer:
            tool_input = given["tool_input"]
            answers = {asked["question"]: _words(asked, each)
                       for asked, each in zip(tool_input["questions"], answer["questions"])}
            decision = {"behavior": "allow", "updatedInput": {**tool_input, "answers": answers}}
        else:
            decision = {"behavior": "allow"} if answer["allow"] else {"behavior": "deny", "message": DENIED}
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})

    def resumes(self, argv: Sequence[str], environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
        """Only an ID names a conversation for good; a name counts while a running session has it, a search never."""
        given = super().resumes(argv, environ)
        if given is None or CONVERSATION.fullmatch(given):
            return given
        named = {each["sessionId"] for each in self._running(environ) if each.get("name") == given}
        return named.pop() if len(named) == 1 else None

    def open_elsewhere(self, conversation: str, environ: Optional[Mapping[str, str]] = None) -> Optional[dict]:
        found = next((each for each in self._running(environ) if each["sessionId"] == conversation), None)
        return {"pid": found["pid"]} if found else None

    def given_names(self, environ: Optional[Mapping[str, str]] = None) -> dict[str, Optional[str]]:
        """A name Claude made up is left out: it comes from what was said, which no record may hold."""
        return {each["sessionId"]: each.get("name") if each.get("nameSource") == "user" else None
                for each in self._running(environ)}

    def _running(self, environ: Optional[Mapping[str, str]]) -> Iterator[dict]:
        """The files the agent keeps of its sessions, without those of a process that is gone."""
        env = os.environ if environ is None else environ
        root = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env.get("HOME", ""), ".claude")
        for path in sorted(glob.glob(os.path.join(glob.escape(root), "sessions", "*.json"))):
            try:
                with open(path, encoding="utf-8") as handle:
                    found = json.load(handle)
            except (OSError, ValueError, RecursionError):
                continue
            if not isinstance(found, dict) or not isinstance(found.get("sessionId"), str):
                continue
            pid, start = found.get("pid"), found.get("procStart")
            # A crash leaves the file behind, and another process may have the number by now.
            if (type(pid) is int and pid > 0 and self.is_agent(pid) and procs.alive(procs.identity(pid))
                    and (start is None or str(start) == str(procs.start_time(pid)))):
                yield found


adapter = Claude()
