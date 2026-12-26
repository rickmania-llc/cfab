"""Claude Code."""

from __future__ import annotations

import glob
import json
import os
from typing import Mapping, Optional

from .. import procs
from ._base import MODEL, SWITCH, WORD, Adapter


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

    def open_elsewhere(self, conversation: str, environ: Optional[Mapping[str, str]] = None) -> Optional[dict]:
        """The process that has the conversation open, by the files the agent keeps of its running sessions."""
        env = os.environ if environ is None else environ
        root = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env.get("HOME", ""), ".claude")
        for path in sorted(glob.glob(os.path.join(glob.escape(root), "sessions", "*.json"))):
            try:
                with open(path, encoding="utf-8") as handle:
                    found = json.load(handle)
            except (OSError, ValueError, RecursionError):
                continue
            if not isinstance(found, dict) or found.get("sessionId") != conversation:
                continue
            pid = found.get("pid")
            who = procs.identity(pid) if isinstance(pid, int) and pid > 0 else None
            if procs.alive(who):
                return {"pid": pid}
        return None


adapter = Claude()
