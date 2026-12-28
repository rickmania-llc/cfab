"""``cfab sessions`` — agent sessions on this computer: which work they are about, and where they are.

Sessions belong to the computer and to no store, so the group runs without one and outside the store gate.
It speaks to a person: text on stdout, an error as one line on stderr. ``--json`` gives the gateway's envelopes.
"""

from __future__ import annotations

import functools
import os
import sys
from typing import Any, Callable, Optional

import click

from .. import envelope as env

ID_PREFIX = 4


class Refused(Exception):
    """A command that did nothing, with the reason and the sessions it could have meant."""

    def __init__(self, message: str, *, matches: Optional[list] = None, code: str = env.EC_PRECONDITION,
                 exit_code: int = env.EXIT_VALIDATION) -> None:
        super().__init__(message)
        self.matches = matches or []
        self.code = code
        self.exit_code = exit_code


def _brief(record: dict) -> dict:
    return {"id": record["id"], "name": record.get("name"), "agent": (record.get("agent") or {}).get("name"),
            "folder": record.get("folder"), "ended": bool(record.get("ended"))}


def _refuse(as_json: bool, exc: Refused) -> None:
    from ..sessionlib import listing

    verb = env.verb_path(click.get_current_context())
    matches = [_brief(record) for record in exc.matches]
    if as_json:
        env.error(verb, exc.code, str(exc), details={"sessions": matches} if matches else None,
                  exit_code=exc.exit_code)
    for each in matches:
        click.echo(listing.clean(f"{each['id']}  {each['name']}{'  (ended)' if each['ended'] else ''}"))
    click.echo(listing.clean(f"cfab {verb}: {exc}"), err=True)
    sys.exit(exc.exit_code)


def _speaks_both(command: Callable[..., None]) -> Callable[..., None]:
    """Give a command ``--json``, and turn what goes wrong in it into the form that was asked for."""
    @click.option("--json", "as_json", is_flag=True, default=False, help="Answer with one JSON envelope.")
    @functools.wraps(command)
    def wrapped(*args: Any, as_json: bool, **kwargs: Any) -> None:
        from ..sessionlib import records

        # "cfab sessions --json link …" means the same as the option at the end.
        above = click.get_current_context().parent
        as_json = as_json or bool(above is not None and above.params.get("as_json"))
        try:
            command(*args, as_json=as_json, **kwargs)
        except Refused as exc:
            _refuse(as_json, exc)
        except records.Busy as exc:
            _refuse(as_json, Refused(str(exc), code=env.EC_LOCK_TIMEOUT, exit_code=env.EXIT_LOCK_TIMEOUT))
        except records.RecordError as exc:
            _refuse(as_json, Refused(str(exc)))
        except OSError as exc:
            _refuse(as_json, Refused(str(exc), code=env.EC_IO, exit_code=env.EXIT_IO))

    return wrapped


def _answer(as_json: bool, text: str, **envelope: Any) -> None:
    if as_json:
        env.success(env.verb_path(click.get_current_context()), **envelope)
    click.echo(text)


def _records() -> Any:
    from ..sessionlib import places, records

    return records.Records(places.resolve())


def _matching(name: str, found: list) -> list:
    """The sessions a NAME can mean: an ID or its beginning, an exact name, then a part of a name.

    A session with a name of the user's own still goes by the agent's and by the one made from its work."""
    from ..sessionlib import records

    wanted = name.casefold()
    names = [({str(each).casefold() for each in (record.get("name"), record.get("given_name"), records.made_name(record))
               if each}, record) for record in found]
    for fits in ([record for record in found if record["id"] == name],
                 [record for record in found if len(name) >= ID_PREFIX and record["id"].startswith(name)],
                 [record for each, record in names if wanted in each],
                 [record for each, record in names if wanted and any(wanted in one for one in each)]):
        if fits:
            return fits
    return []


def _the_one(name: str, settle: bool = True) -> dict:
    """The session a NAME means, whether it runs or has ended; which of several is for the user to say."""
    from ..sessionlib import names

    store = _records()
    if settle:
        store.settle()
    names.follow(store)
    fits = _matching(name, store.scan()[0])
    if not fits:
        raise Refused(f"no session fits '{name}'")
    if len(fits) > 1:
        raise Refused(f"{len(fits)} sessions fit '{name}'; name one by its ID", matches=fits)
    return fits[0]


def _tell_helper(session_id: str) -> None:
    from ..sessionlib import join, places, wire

    connection = join.tell(places.resolve(), os.environ, session_id, wire.message("record_changed", "control"))
    if connection is not None:
        connection.close()


def _on_terminal() -> bool:
    return os.isatty(0) and os.isatty(1)


def _runtime(*arguments: str) -> int:
    """Become the runtime's own program, so that no packaged CLI stays for hours; without its files, do the same here."""
    from ..sessionlib import launch, places

    data = places.resolve().data
    entry = os.path.join(data, "run.py")
    sys.stdout.flush()
    try:
        with open(os.path.join(data, "interpreter"), encoding="utf-8") as handle:
            interpreter = handle.read().strip()
        if os.path.isfile(entry):
            os.execve(interpreter, [interpreter, "-I", "-S", entry, *arguments], _plain_environment())
    except OSError:
        pass
    return {"list": launch.show_list, "open": launch.open_session}[arguments[0]](list(arguments[1:]))


def _plain_environment() -> dict[str, str]:
    """The user's environment, without what a packaged program puts in its own."""
    found = dict(os.environ)
    if getattr(sys, "frozen", False):
        before = found.pop("LD_LIBRARY_PATH_ORIG", None)
        found.pop("LD_LIBRARY_PATH", None)
        if before is not None:
            found["LD_LIBRARY_PATH"] = before
    return found


def _check_folders() -> None:
    from ..sessionlib import listing, places

    reason = listing.refusal(places.resolve())
    if reason:
        raise Refused(reason)


@click.group("sessions", cls=env.GatewayGroup, invoke_without_command=True)
@click.option("--ended", is_flag=True, default=False, help="List the sessions that have ended, the latest first.")
@_speaks_both
def sessions_group(ended: bool, as_json: bool) -> None:
    """Agent sessions on this computer; without a command, the list of them."""
    if click.get_current_context().invoked_subcommand is not None:
        return
    import time

    from ..sessionlib import listing, places

    _check_folders()
    if not as_json and _on_terminal():
        sys.exit(_runtime("list", *["--ended"] * ended))
    now = time.time()
    found = listing.ended(places.resolve()) if ended else listing.running(places.resolve(), now)
    if as_json:
        env.data("sessions", [{key: value for key, value in entry.items() if key != "same_conversation"}
                              for entry in found.entries])
    lines = listing.plain(found, now)
    click.echo("\n".join(lines) if lines else "No ended sessions." if ended else "No sessions.")


@sessions_group.command("open")
@click.argument("name")
def open_cmd(name: str) -> None:
    """Show a running session in this terminal, or start an ended one again."""
    from ..sessionlib import listing

    try:
        _check_folders()
        if not _on_terminal():
            raise Refused("a session can only be opened in a terminal")
        session = _the_one(name)
        if session.get("connection") != "held" and not session.get("ended"):
            click.echo(listing.clean(listing.not_connected(session)), err=True)
            sys.exit(env.EXIT_VALIDATION)
    except Refused as exc:
        _refuse(False, exc)
    sys.exit(_runtime("open", session["id"]))


@sessions_group.command("end")
@click.argument("names", metavar="NAME...", nargs=-1, required=True)
@click.option("--yes", is_flag=True, default=False, help="End them without a question.")
@_speaks_both
def end_cmd(names: tuple[str, ...], yes: bool, as_json: bool) -> None:
    """End running sessions, and the agents in them."""
    from ..sessionlib import ending, listing, places

    sessions = list({session["id"]: session for session in (_the_one(name) for name in names)}.values())
    held = [session for session in sessions if session.get("connection") == "held" and not session.get("ended")]
    if held and not yes:
        if not os.isatty(0):
            raise Refused("without a terminal to answer in, --yes is needed; nothing was ended")
        click.echo("\n".join(ending.question(held, places.store_path())), err=as_json)
        click.echo("Type y to end, anything else to go back: ", nl=False, err=as_json)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            raise Refused("nothing was ended")
    results = ending.end(places.resolve(), sessions)
    failed = [each for each in results if each.how == "failed"]
    listed = [each._asdict() for each in results]
    if as_json and failed:
        env.error(env.verb_path(click.get_current_context()), env.EC_PRECONDITION,
                  f"{len(failed)} of {len(results)} sessions not ended", details={"sessions": listed},
                  exit_code=env.EXIT_VALIDATION)
    for each in results if not as_json else []:
        text = listing.clean(each.reason or f"{each.how}  {each.id}  {each.name}")
        click.echo(text, err=each.how == "failed")
    if failed:
        sys.exit(env.EXIT_VALIDATION)
    if as_json:
        env.success(env.verb_path(click.get_current_context()), statuses={each.id: each.how for each in results},
                    extra={"sessions": listed})


@sessions_group.command("remove")
@click.argument("names", metavar="NAME...", nargs=-1, required=True)
@_speaks_both
def remove_cmd(names: tuple[str, ...], as_json: bool) -> None:
    """Take ended sessions off the list. The agent's own conversation stays where it is."""
    from ..sessionlib import CLI_LOCK_WAIT, listing, records

    sessions = list({session["id"]: session for session in (_the_one(name) for name in names)}.values())
    running = [session for session in sessions if records.is_live(session)]
    if running:
        raise Refused(f"{running[0]['name']} is running; end it first with: cfab sessions end {running[0]['id']}")
    store = _records()
    for session in sessions:
        if not store.remove(session["id"], CLI_LOCK_WAIT, lambda record: not records.is_live(record)):
            raise Refused(f"{session['name']} is running again")
    text = "\n".join(listing.clean(f"removed  {session['id']}  {session['name']}") for session in sessions)
    _answer(as_json, text, statuses={session["id"]: "removed" for session in sessions},
            files_touched=[store.path(session["id"]) for session in sessions])


@sessions_group.command("config")
@click.option("--leave-key", default=None, metavar="KEY",
              help="The shortcut that leaves a session running: ctrl+\\, ctrl+], ctrl+^, f1 to f12, or none.")
@_speaks_both
def config_cmd(leave_key: Optional[str], as_json: bool) -> None:
    """Show or change the settings of held sessions."""
    from ..sessionlib import places, settings, typed

    here = places.resolve()
    if leave_key is not None:
        key = leave_key.lower()
        if key not in typed.LEAVE_KEYS:
            raise Refused(f"'{leave_key}' cannot be the shortcut, because the agents use such keys themselves; "
                          "take ctrl+\\, ctrl+], ctrl+^, f1 to f12, or none", code=env.EC_VALIDATION)
        settings.change(here, leave_key=key)
    key = settings.leave_key(here)
    text = "no key leaves a session" if key == "none" else f"{settings.key_label(key)} leaves a session running"
    _answer(as_json, text, files_touched=[here.settings] if leave_key is not None else [],
            extra={"leave_key": key, **(_switch_state(here) if as_json and leave_key is None else {})})


def _switch_state(here: Any) -> dict:
    """How the switch stands, for a program that shows it."""
    from ..sessionlib import typed
    from ..setup import engine

    return {"leave_keys": list(typed.LEAVE_KEYS), "helper": "off" if os.path.lexists(here.off) else "on",
            **engine.sessions_state()}


def _start_up_line(yes: bool) -> dict:
    """Ask the question setup asks, unless it is answered, and put the line where it says."""
    from ..setup import engine, payload
    from . import setup

    question = None if yes else engine.startup_question(payload.locate(None), again=True)
    choice = "add" if yes else setup.ask(question) if question and setup.can_ask() else None
    try:
        return engine.set_startup_line(choice)
    except engine.SetupRefused as exc:
        raise Refused(exc.message) from exc
    except engine.SetupLockTimeout as exc:
        raise Refused(exc.message, code=env.EC_LOCK_TIMEOUT, exit_code=env.EXIT_LOCK_TIMEOUT) from exc
    except engine.SetupIOError as exc:
        raise Refused(exc.message, code=env.EC_IO, exit_code=env.EXIT_IO) from exc


@sessions_group.command("on")
@click.option("--yes", is_flag=True, default=False, help="Add the start-up line without a question.")
@_speaks_both
def on_cmd(yes: bool, as_json: bool) -> None:
    """Hold new agent sessions, so that they go on without their terminal."""
    from ..sessionlib import places

    line = _start_up_line(yes)
    off = places.resolve().off
    touched = list(line["files_touched"])
    if os.path.lexists(off):
        os.unlink(off)
        touched.append(off)
    for text in line["warnings"] + line["notes"]:
        click.echo(text, err=True)
    held = line["startup_line"] in ("added", "present", "repaired")
    text = ("New sessions are held. A terminal that was open before may have to be opened again." if held else
            "The helper is on, but its start-up line was changed, so new sessions may not be held."
            if line["startup_line"] == "changed" else
            "The helper is on, but no shell uses it: its start-up line is not there.")
    _answer(as_json, text, files_touched=touched,
            extra={"helper": "on", "startup_line": line["startup_line"], "warnings": line["warnings"]})


@sessions_group.command("off")
@_speaks_both
def off_cmd(as_json: bool) -> None:
    """Start agents directly from now on; the sessions that are held go on."""
    from ..sessionlib import places

    off = places.resolve().off
    there = os.path.lexists(off)
    if not there:
        os.makedirs(os.path.dirname(off), exist_ok=True)
        places.write_private(off, b"")
    _answer(as_json, "New sessions start without the helper. Those that are held go on.",
            files_touched=[] if there else [off], extra={"helper": "off"})


def _work(given: dict[str, str]) -> Optional[dict]:
    """The work one of the link options names, which has to exist in this store."""
    from ..sessionlib import links, places

    (option, value), = given.items()
    if option == "none":
        return None
    store = links.Work(places.store_path())
    try:
        found = store.named(option, value)
    except ValueError as exc:
        raise Refused(str(exc), code=env.EC_USAGE, exit_code=env.EXIT_USAGE) from None
    if found is None:
        raise Refused(f"there is no {option} '{value}' in {store.store}")
    return found


@sessions_group.command("link")
@click.argument("name")
@click.option("--epic", default=None, help="Link to this epic.")
@click.option("--feature", default=None, metavar="EPIC/FEATURE", help="Link to this feature.")
@click.option("--roadmap", default=None, metavar="EPIC/ROADMAP", help="Link to this roadmap.")
@click.option("--project", default=None, help="Link to this project.")
@click.option("--run", default=None, help="Link to this factory run.")
@click.option("--none", "none", is_flag=True, default=False, help="Clear the link.")
@_speaks_both
def link_cmd(name: str, as_json: bool, **options: Any) -> None:
    """Correct what a session is about."""
    from ..sessionlib import CLI_LOCK_WAIT, links, listing, records

    given = {option: value for option, value in options.items() if value}
    if len(given) != 1:
        raise Refused("give exactly one of --epic, --feature, --roadmap, --project, --run and --none",
                      code=env.EC_USAGE, exit_code=env.EXIT_USAGE)
    session = _the_one(name, settle=False)
    target = _work(given)

    def change(record: dict) -> bool:
        if target is not None:
            return links.place(record, target, "user")
        if record.get("link") is None:
            return False
        records.set_link(record, None)
        return True

    store = _records()
    record = store.update(session["id"], change, CLI_LOCK_WAIT)
    _tell_helper(session["id"])
    shown = records.work_name(record["link"])
    text = f"{record['id']}  {record['name']}: " + (f"linked to {record['link']['kind']} {shown}" if shown
                                                    else "no link")
    _answer(as_json, listing.clean(text), statuses={record["id"]: "linked" if shown else "unlinked"},
            files_touched=[store.path(record["id"])], extra={"link": record["link"]})


@sessions_group.command("rename")
@click.argument("name")
@click.argument("new_name", required=False)
@click.option("--none", "none", is_flag=True, default=False, help="Take the name given in CFAB away.")
@_speaks_both
def rename_cmd(name: str, new_name: Optional[str], none: bool, as_json: bool) -> None:
    """Give a session a name; one that begins with a dash comes after --."""
    from ..sessionlib import CLI_LOCK_WAIT, listing, records

    if (new_name is None) != none:
        raise Refused("give either a new name or --none", code=env.EC_USAGE, exit_code=env.EXIT_USAGE)
    wanted = None if none else records.title(new_name)
    if wanted is None and not none:
        raise Refused("a name needs at least one visible character")
    session = _the_one(name, settle=False)
    before, is_changed = None, False

    def change(record: dict) -> bool:
        nonlocal before, is_changed
        before = record.get("name")
        is_changed = records.set_cfab_name(record, wanted)
        return is_changed

    store = _records()
    record = store.update(session["id"], change, CLI_LOCK_WAIT)
    if is_changed:
        _tell_helper(record["id"])
    text = f"{record['id']}  {record['name']}  ({f'was {before}' if is_changed else 'unchanged'})"
    _answer(as_json, listing.clean(text), statuses={record["id"]: "renamed" if is_changed else "unchanged"},
            files_touched=[store.path(record["id"])] if is_changed else [],
            extra={"name": record["name"], "given_name": record.get("given_name")})
