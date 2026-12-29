"""What every agent's adapter answers, driven by the tables its module fills in."""

from __future__ import annotations

import os
import re
import signal
from typing import Iterator, Mapping, NamedTuple, Optional, Sequence

from .. import procs

WORD = re.compile(r"[A-Za-z][A-Za-z-]{0,19}")
MODEL = re.compile(r"[A-Za-z0-9._:/\[\]][A-Za-z0-9._:/\[\]-]{0,79}")
SWITCH = re.compile(r"[A-Za-z0-9]{1,8}")

# Programs that run an agent written as a script. A shell is not one: a shell script in the agent's place wraps it.
INTERPRETERS = re.compile(r"(node|bun|deno|python[0-9.]*)")


class Token(NamedTuple):
    option: Optional[str]
    value: Optional[str]


class Adapter:
    name = ""
    label = ""
    program = ""
    command_prefix = "/"
    conversation_env = ""
    other_words: frozenset[str] = frozenset()
    other_options: frozenset[str] = frozenset()
    # Options with a value, with one that may be left out, and with any number of them.
    value_options: frozenset[str] = frozenset()
    maybe_value_options: frozenset[str] = frozenset()
    many_value_options: frozenset[str] = frozenset()
    resume_options: tuple[str, ...] = ()
    copy_options: frozenset[str] = frozenset()
    hookless_options: frozenset[str] = frozenset()
    kept_switches: frozenset[str] = frozenset()
    kept_values: Mapping[str, re.Pattern] = {}
    kept_variables: Mapping[str, re.Pattern] = {}
    stop_code: Optional[int] = None
    # What stands before the text in the agent's prompt.
    prompt_signs: tuple[str, ...] = (">", "\u276f")
    # Whether it leaves the cursor in an empty row below its prompt.
    is_cursor_below = False
    # Whether the user's answers are typed into the agent's card, because no hook of it waits for one.
    is_typed = False
    # Hook events in which the agent asks its user something, and waits for the hook.
    asking_events: frozenset[str] = frozenset()
    # Hook events that only tell of the agent's work, each with what the helper calls it.
    work_events: Mapping[str, str] = {}

    def _tokens(self, argv: Sequence[str]) -> Iterator[Token]:
        """The options, each with its value, and the words; nothing after a bare ``--`` is looked at."""
        rest = list(argv)
        while rest:
            part = rest.pop(0)
            if part == "--":
                return
            if not part.startswith("-") or part == "-":
                yield Token(None, part)
                continue
            name, equals, value = part.partition("=")
            if equals:
                yield Token(name, value)
            elif part in self.value_options:
                yield Token(part, rest.pop(0) if rest else None)
            elif part in self.maybe_value_options:
                yield Token(part, rest.pop(0) if rest and not rest[0].startswith("-") else None)
            elif part in self.many_value_options:
                yield Token(part, None)
                while rest and not rest[0].startswith("-"):
                    rest.pop(0)
            else:
                yield Token(part, None)

    def is_session(self, argv: Sequence[str]) -> bool:
        first_word = True
        for token in self._tokens(argv):
            if token.option is not None:
                if token.option in self.other_options:
                    return False
            elif first_word:
                first_word = False
                if token.value in self.other_words:
                    return False
        return True

    def held_argv(self, argv: Sequence[str], environ: Optional[Mapping[str, str]] = None) -> list[str]:
        return list(argv)

    def resume_argv(self, conversation: str, options: Optional[Mapping] = None) -> list[str]:
        return [*(options or {}).get("args", []), self.resume_options[0], conversation]

    def resumes(self, argv: Sequence[str], environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
        """The conversation a start line continues; a start that copies one continues none."""
        found = None
        for option, value in self._tokens(argv):
            if option in self.copy_options:
                return None
            if option in self.resume_options and value:
                found = value
        return found

    def kept_options(self, argv: Sequence[str], environ: Optional[Mapping[str, str]] = None) -> dict:
        """The settings a reopening uses again, by a list of names and forms, so no other text gets through."""
        args: list[str] = []
        for option, value in self._tokens(argv):
            if option in self.kept_switches and value is None:
                args += [] if option in args else [option]
            elif option in self.kept_values and value is not None and self.kept_values[option].fullmatch(value):
                args += [option, value]
        env = {name: value for name, value in (environ or {}).items()
               if name in self.kept_variables and self.kept_variables[name].fullmatch(value)}
        return {"args": args, "env": env}

    def reports_hooks(self, argv: Sequence[str]) -> bool:
        """Whether a start leaves the agent's hooks on."""
        return not any(token.option in self.hookless_options for token in self._tokens(argv))

    def arguments_of(self, pid: int) -> Optional[list[str]]:
        """A process's arguments after the program's name, or None when it is not this agent."""
        argv = procs.argv(pid)
        if not argv:
            return None
        if os.path.basename(argv[0]) == self.program or procs.program_name(pid) == self.program:
            return argv[1:]
        if INTERPRETERS.fullmatch(os.path.basename(argv[0])):
            script = next((index for index, part in enumerate(argv[1:], 1) if not part.startswith("-")), None)
            if script is not None and os.path.basename(argv[script]) == self.program:
                return argv[script + 1:]
        return None

    def is_agent(self, pid: int) -> bool:
        return self.arguments_of(pid) is not None

    def ask_to_stop(self, pid: int) -> None:
        """Meant for the agent, which stops its own; it may run below a wrapper. Not found, all are asked."""
        agent = pid if self.is_agent(pid) else next(filter(self.is_agent, procs.below(pid)), None)
        asked = [procs.identity(each) for each in dict.fromkeys((agent or pid, pid))]
        # A stopped process takes the request only once it goes on.
        for number in (signal.SIGTERM, signal.SIGCONT):
            for each in asked:
                procs.signal_exact(each, number, group=agent is None)

    def read_event(self, payload: object) -> dict:
        """A hook's input under one set of names; anything of the wrong shape is left out."""
        given = payload if isinstance(payload, dict) else {}

        def text(*names: str) -> Optional[str]:
            return next((given[name] for name in names if isinstance(given.get(name), str)), None)

        return {"event": text("hook_event_name", "hookEventName"), "conversation": text("session_id", "conversationId"),
                "folder": text("cwd"), "prompt": text("prompt", "lastUserInput"),
                "source": text("source", "reason")}

    def block(self, text: str, form: str = "") -> str:
        raise NotImplementedError

    def read_request(self, given: object) -> Optional[dict]:
        """What an asking event asks, in the one form of all agents, or None for what has no such form."""
        return None

    def read_work(self, given: dict) -> Optional[dict]:
        """The fields of the message about a work event; None for one that says nothing."""
        return None

    def is_about(self, message: str, tool: str, given: dict, is_whole: bool = False) -> bool:
        """Whether the agent's report that it waits is about this call."""
        return False

    def is_from_helper(self, given: object) -> bool:
        """Whether an event is a helper agent's own, whose conversation and prompts are not the session's."""
        return False

    def decide(self, given: dict, answer: dict) -> str:
        """The text with which the hook hands the user's answer to the agent."""
        raise NotImplementedError

    def silent(self, form: str = "") -> str:
        return ""

    def open_elsewhere(self, conversation: str, environ: Optional[Mapping[str, str]] = None) -> Optional[dict]:
        return None

    def given_names(self, environ: Optional[Mapping[str, str]] = None) -> dict[str, Optional[str]]:
        """The name the user gave each running conversation, None for one without; empty when the agent keeps none."""
        return {}

    def stopped_by_request(self, exit_code: Optional[int]) -> bool:
        return self.stop_code is not None and exit_code == self.stop_code
