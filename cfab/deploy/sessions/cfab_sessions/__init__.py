"""Held agent sessions: the helper, its windows, the records and the list. Standard library only."""

from __future__ import annotations

RECORD_VERSION = 1
LIVE_VERSION = 1
PROTO = 1
MIN_PROTO = 1

# How long each side waits, in seconds. Technical limits, kept together so they can be compared.
# A little less than the half second a hook may take, because its start has used some of that.
HOOK_LIMIT = 0.45
HOOK_LOCK_WAIT = 0.2
HOOK_LIST_WAIT = 0.3
HOOK_LIST_SOON = 0.05
CLI_LOCK_WAIT = 2.0
NOTE_LOCK_WAIT = 1.5
LIST_EVERY = 1.0
END_WAIT = 0.5
HELLO_WAIT = 2.0
FACTS_WAIT = 1.0
QUESTION_WAIT = 1.0
START_WAIT = 5.0
KILL_WAIT = 5.0
LAST_OUTPUT_WAIT = 3.0
END_ANSWER_WAIT = 2.0
SETTLE_AFTER = 3.0
WINDOWS_EVERY = 1.0
LIVE_EVERY = 0.1
AT_AFTER_TYPING = 30.0
PARENT_EVERY = 5.0
# How long a waiting that the agent does not show yet is told on after its hook was let go.
MADE_UP_LASTS = 1.0
# For an answer that is typed: the next picture after a key, the prompt after a reply, and the rest after an Escape,
# which together with the next byte would be another key.
PICTURE_AFTER_KEY = 2.0
PROMPT_AFTER_TEXT = 1.0
AFTER_ESCAPE = 0.05
REDRAW_AFTER = 0.05
ESCAPE_WAIT = 0.02
LOCK_POLL = 0.005
SCOPE_WAIT = 2.0
TERMINAL_WAIT = 2.0
PICTURE_WAIT = 1.0
WINDOW_GRACE = 0.1
PASTE_WAIT = 1.0
LOCK_RETRY = 0.05
LOOK_EVERY = 0.02
GONE_WAIT = 1.0
GONE_POLL = 0.005
ENDING_EVERY = 0.1
SOCKET_PROBE_WAIT = 1.0
TELL_WAIT = 0.2
# How long output after a redraw the helper asked for counts as that redraw.
REDRAW_LASTS = 1.0

# Turns of one session after which a hook that never arrived is called silent.
SILENT_TURNS = 3

KEPT_OUTPUT = 1024 * 1024
WINDOW_QUEUE = 256 * 1024
AGENT_INPUT = 256 * 1024
LOG_LIMIT = 256 * 1024
# The largest input of one request, as it is encoded, and of all requests in one message.
INPUT_LIMIT = 256 * 1024
REQUESTS_LIMIT = 768 * 1024
OWN_WORDS = 4000
# A choice that is typed is one digit.
MOST_CHOICES = 9
TITLE_LENGTH = 120
FILES_KEPT = 500
CALLS_KEPT = 8

# What this helper can do beyond protocol 1.
REQUESTS = "requests"
FEATURES = (REQUESTS,)


def product_version() -> str:
    """The version text beside the package, written at deployment; a checkout has none."""
    import os

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "version")
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(80).strip() or "0.0.0.dev0"
    except OSError:
        return "0.0.0.dev0"
