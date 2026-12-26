"""The adapter of a made-up agent. Copied beside the real ones, it is all that agent needs."""

from __future__ import annotations

import json

from ._base import MODEL, WORD, Adapter


class Quill(Adapter):
    name = "quill"
    label = "Quill"
    program = "quill"
    command_prefix = "$"
    conversation_env = "QUILL_CONVERSATION"
    other_words = frozenset({"update", "help"})
    other_options = frozenset({"--print", "--version"})
    value_options = frozenset({"--model", "--mode", "--continue-with"})
    resume_options = ("--continue-with",)
    kept_switches = frozenset({"--careful"})
    kept_values = {"--mode": WORD, "--model": MODEL}

    def block(self, text: str, form: str = "") -> str:
        return json.dumps({"stop": text})


adapter = Quill()
