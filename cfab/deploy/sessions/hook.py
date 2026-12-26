"""The agents' hook. It never holds an agent up: whatever happens, it is silent, quick and successful."""

import os
import signal
import sys

FOLDER = os.path.dirname(os.path.realpath(__file__))
# A little less than the whole time, because starting has used some of it.
LIMIT = 0.45


def finish(text):
    try:
        os.write(1, text.encode())
    finally:
        os._exit(0)


def main(agent="", form=""):
    silent = "{}" if form == "native" else ""
    try:
        signal.signal(signal.SIGALRM, lambda *_: finish(silent))
        signal.setitimer(signal.ITIMER_REAL, LIMIT)
        os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
        sys.path.insert(0, FOLDER)
        from cfab_sessions import hooking

        answer = hooking.answer(agent, form, sys.stdin.buffer.read())
    except BaseException:  # noqa: B036
        answer = None
    finish(silent if answer is None else answer)


if __name__ == "__main__":
    main(*sys.argv[1:3])
