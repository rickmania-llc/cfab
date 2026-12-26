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
            "folder": record.get("folder")}


def _refuse(as_json: bool, exc: Refused) -> None:
    verb = env.verb_path(click.get_current_context())
    matches = [_brief(record) for record in exc.matches]
    if as_json:
        env.error(verb, exc.code, str(exc), details={"sessions": matches} if matches else None,
                  exit_code=exc.exit_code)
    for each in matches:
        click.echo(f"{each['id']}  {each['name']}")
    click.echo(f"cfab {verb}: {exc}", err=True)
    sys.exit(exc.exit_code)


def _speaks_both(command: Callable[..., None]) -> Callable[..., None]:
    """Give a command ``--json``, and turn what goes wrong in it into the form that was asked for."""
    @click.option("--json", "as_json", is_flag=True, default=False, help="Answer with one JSON envelope.")
    @functools.wraps(command)
    def wrapped(*args: Any, as_json: bool, **kwargs: Any) -> None:
        from ..sessionlib import records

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
    """The sessions a NAME can mean: an ID or its beginning, an exact name, then a part of a name."""
    wanted = name.casefold()
    names = [(str(record.get("name") or "").casefold(), record) for record in found]
    for fits in ([record for record in found if record["id"] == name],
                 [record for record in found if len(name) >= ID_PREFIX and record["id"].startswith(name)],
                 [record for each, record in names if each == wanted],
                 [record for each, record in names if wanted and wanted in each]):
        if fits:
            return fits
    return []


def _the_one(name: str) -> dict:
    fits = _matching(name, _records().scan()[0])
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


@click.group("sessions", cls=env.GatewayGroup)
def sessions_group() -> None:
    """Agent sessions on this computer."""


def _pair(option: str, value: str) -> list[str]:
    parts = value.split("/")
    if len(parts) != 2 or not all(parts):
        raise Refused(f"--{option} takes an epic and a name, as in store-ops/stock-alerts", code=env.EC_USAGE,
                      exit_code=env.EXIT_USAGE)
    return parts


def _work(given: dict[str, str]) -> Optional[dict]:
    """The work one of the link options names, which has to exist in this store."""
    from ..sessionlib import links, places

    (option, value), = given.items()
    if option == "none":
        return None
    store = links.Work(places.store_path())
    names = _pair(option, value) if option in ("feature", "roadmap") else [value]
    find = store.run_like if option == "run" else getattr(store, option)
    found = find(*names)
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
    from ..sessionlib import CLI_LOCK_WAIT, links, records

    given = {option: value for option, value in options.items() if value}
    if len(given) != 1:
        raise Refused("give exactly one of --epic, --feature, --roadmap, --project, --run and --none",
                      code=env.EC_USAGE, exit_code=env.EXIT_USAGE)
    session = _the_one(name)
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
    _answer(as_json, text, statuses={record["id"]: "linked" if shown else "unlinked"},
            files_touched=[store.path(record["id"])], extra={"link": record["link"]})
