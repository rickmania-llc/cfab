"""The entry to held sessions: starts agents, runs their helpers and shows the list."""

import os
import sys

FOLDER = os.path.dirname(os.path.realpath(__file__))


def start_directly(reason: str, arguments: list) -> int:
    """The last way to start the agent, which needs nothing of what may have failed."""
    import importlib.util
    import shutil

    program = arguments[0]
    print(f"cfab: this session is not held ({reason}); starting {program} directly", file=sys.stderr, flush=True)
    env = None
    try:
        spec = importlib.util.spec_from_file_location("procs", os.path.join(FOLDER, "cfab_sessions", "procs.py"))
        procs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(procs)
        env = procs.environ()
    except Exception:  # noqa: BLE001
        pass
    path = shutil.which(program) or program
    try:
        os.execve(path, arguments, env or os.environ)
    except OSError as exc:
        print(f"{path}: {exc.strerror}", file=sys.stderr)
        return 126 if isinstance(exc, PermissionError) else 127


def note_run(arguments: list) -> int:
    """Say which factory run the session above works on now."""
    import argparse

    parser = argparse.ArgumentParser(prog="run.py note-run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--epic")
    parser.add_argument("--feature")
    given = parser.parse_args(arguments)
    if os.environ.get("CFAB_SESSIONS_RECORD") != "off":
        from cfab_sessions import join

        join.note_run(os.environ, given.run_id, given.epic, given.feature)
    return 0


def main() -> int:
    command, arguments = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    sys.path.insert(0, FOLDER)
    if command == "start":
        try:
            from cfab_sessions import launch

            return launch.start(arguments)
        except Exception as exc:  # noqa: BLE001
            if "launch" in locals() and launch.running:
                raise
            return start_directly(type(exc).__name__, arguments)
    if command == "helper":
        from cfab_sessions import helper

        return helper.main(arguments)
    if command in ("list", "open"):
        from cfab_sessions import launch

        return (launch.show_list if command == "list" else launch.open_session)(arguments)
    if command == "note-run":
        return note_run(arguments)
    print("usage: run.py start|helper|list|open|note-run ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
