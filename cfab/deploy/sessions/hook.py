"""The agents' hook: silent, quick and successful whatever happens. Only a request that a helper holds may wait."""

import os
import signal
import sys

FOLDER = os.path.dirname(os.path.realpath(__file__))


def finish(text):
    try:
        os.write(1, text.encode())
    finally:
        os._exit(0)


def main(agent="", form="", what=""):
    # Chosen before anything is read: the limit may strike first. Before a tool is used any answer would be a decision.
    silent = "{}" if form == "native" and what != "tool" else ""
    try:
        sys.path.insert(0, FOLDER)
        from cfab_sessions import HOOK_LIMIT

        for number in (signal.SIGALRM, signal.SIGTERM):
            signal.signal(number, lambda *_: finish(silent))
        signal.setitimer(signal.ITIMER_REAL, HOOK_LIMIT)
        os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
        from cfab_sessions import hooking

        answer = hooking.answer(agent, form, sys.stdin.buffer.read())
    except BaseException:  # noqa: B036
        answer = None
    finish(silent if answer is None else answer)


if __name__ == "__main__":
    main(*sys.argv[1:4])
