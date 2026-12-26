"""Antigravity."""

from __future__ import annotations

import json
import os
from typing import Mapping, Optional, Sequence

from ._base import MODEL, WORD, Adapter

NATIVE = "native"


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


adapter = Antigravity()
