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

    def block(self, text: str, form: str = "") -> str:
        return json.dumps({"decision": "block", "reason": text, "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}})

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
