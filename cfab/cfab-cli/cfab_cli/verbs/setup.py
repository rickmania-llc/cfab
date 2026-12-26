"""``cfab setup`` — bring this account to a complete and current install from the payload this CLI carries.

The verb needs no store and creates the only one the CLI ever creates. The
root callback does none of its store work for it; the engine is imported
inside the command, as the other verbs import theirs.
"""

from __future__ import annotations

from typing import Optional

import click

from .. import envelope as env

VERB = "setup"
COMPONENT_NAMES = ("store", "claude", "codex", "agy")


def no_store(verb: Optional[str], store_path) -> None:
    """Refuse a verb that needs a store when there is none; only cfab setup creates one."""
    env.error(
        verb=verb or "",
        code=env.EC_PRECONDITION,
        message=f"There is no store at {store_path}. Run 'cfab setup' to create it, then run this command again.",
        details={"store_path": str(store_path), "remedy": "cfab setup"},
        exit_code=env.EXIT_VALIDATION,
    )


def _components(value: Optional[str]) -> Optional[list[str]]:
    """The --components list; None for auto. A bad value is a validation error, not a usage error."""
    if value is None or value.strip() == "auto":
        return None
    names = [n.strip() for n in value.split(",") if n.strip()]
    if not names:
        env.error(VERB, env.EC_VALIDATION, "--components needs at least one of store, claude, codex, agy",
                  {"components": value}, exit_code=env.EXIT_VALIDATION)
    unknown = [n for n in names if n not in COMPONENT_NAMES]
    if unknown:
        env.error(VERB, env.EC_VALIDATION,
                  f"unknown component(s) {', '.join(unknown)}; choose from store, claude, codex, agy",
                  {"unknown": unknown, "allowed": list(COMPONENT_NAMES)}, exit_code=env.EXIT_VALIDATION)
    return names


def _echo(line: str) -> None:
    click.echo(line, err=True)


def _summary(result: dict, planned: bool) -> None:
    """A readable account of the run on stderr; stdout carries only the envelope."""
    verb = "would" if planned else "did"
    statuses = result.get("statuses") or {}
    _echo(f"cfab setup ({'dry run' if planned else 'apply'}): store {result.get('store_state')}")
    if result.get("refusal"):
        _echo(f"  refused: {result['refusal']['message']}")
    for name in ("store", "claude", "codex", "agy", "record"):
        if name in statuses:
            _echo(f"  {name}: {statuses[name]}")
    _echo(f"  {verb} write {result.get('written', 0)}, remove {result.get('removed', 0)}; "
          f"{result.get('unchanged', 0)} unchanged")
    for path in result.get("backups") or []:
        _echo(f"  backup: {path}")
    for name, info in (result.get("prerequisites") or {}).items():
        _echo(f"  {name}: {'present at ' + info['path'] if info['present'] else 'missing'}")
    for line in result.get("skipped") or []:
        _echo(f"  skipped: {line}")
    for line in result.get("notes") or []:
        _echo(f"  note: {line}")
    for line in result.get("warnings") or []:
        _echo(f"  warning: {line}")


def _check_summary(result: dict) -> None:
    _echo(f"cfab setup --check: {result['state']} (store {result['store']['state']})")
    for diff in result["differences"]:
        _echo(f"  {diff['kind']}: {diff['path']}")
    if result["store"]["migration"]["needed"]:
        _echo("  a migration of the plain store is pending")


def _remove_summary(result: dict, planned: bool) -> None:
    _echo(f"cfab setup --remove{' (dry run)' if planned else ''}: "
          f"{'would remove' if planned else 'removed'} {len(result.get('removed') or [])} file(s)")
    for path in result.get("removed") or []:
        _echo(f"  remove: {path}")
    for path in result.get("kept") or []:
        _echo(f"  kept: {path}")
    for path in result.get("backups") or []:
        _echo(f"  backup: {path}")
    for line in result.get("warnings") or []:
        _echo(f"  warning: {line}")


def _fail(exc: Exception) -> None:
    from ..setup import engine, payload

    if isinstance(exc, payload.PayloadError):
        env.error(VERB, exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    if isinstance(exc, engine.SetupRefused):
        _echo(f"cfab setup refused: {exc.message}")
        env.error(VERB, env.EC_PRECONDITION, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    if isinstance(exc, engine.SetupLockTimeout):
        env.error(VERB, env.EC_LOCK_TIMEOUT, exc.message, exc.details, exit_code=env.EXIT_LOCK_TIMEOUT)
    if isinstance(exc, engine.SetupIOError):
        _echo(f"cfab setup stopped: {exc.message}")
        env.error(VERB, env.EC_IO, exc.message, exc.details, exit_code=env.EXIT_IO)
    env.error(VERB, env.EC_IO, str(exc), exit_code=env.EXIT_IO)


_EXTRA = ("state_before", "store_state", "components", "written", "removed", "unchanged", "backups", "skipped",
          "warnings", "notes", "prerequisites", "payload", "in_flight_runs", "codex", "agy")


@click.command("setup")
@click.option("--check", is_flag=True, default=False, help="Report drift against the record; read-only, takes no lock.")
@click.option("--remove", is_flag=True, default=False, help="Remove what the record lists; branch data stays.")
@click.option("--dry-run", "dry_run", is_flag=True, default=False, help="Plan the actions and write nothing.")
@click.option("--payload", "payload_dir", default=None, help="Deploy from this directory instead of the package's own payload.")
@click.option("--components", default=None, help="Comma-separated subset of store, claude, codex, agy (default: auto).")
def setup_cmd(check: bool, remove: bool, dry_run: bool, payload_dir: Optional[str],
              components: Optional[str]) -> None:
    """Create or migrate the store's branch layout and deploy the shared assets, agents and skills."""
    from ..setup import engine, payload

    if check and (dry_run or remove):
        other = "--dry-run" if dry_run else "--remove"
        env.error(VERB, env.EC_VALIDATION, f"--check is read-only and does not take {other}",
                  {"options": ["--check", other]}, exit_code=env.EXIT_VALIDATION)
    selected = _components(components)
    try:
        root = payload.locate(payload_dir)
        if check:
            result = engine.check(root, explicit=payload_dir is not None, components=selected)
        elif remove:
            result = engine.remove(root, explicit=payload_dir is not None, components=selected, dry_run=dry_run)
        elif dry_run:
            result = engine.dry_run(root, explicit=payload_dir is not None, components=selected)
        else:
            result = engine.apply(root, explicit=payload_dir is not None, components=selected)
    except Exception as exc:
        _fail(exc)
    if check:
        _check_summary(result)
        env.data(VERB, result)
    if remove:
        _remove_summary(result, planned=dry_run)
        if dry_run:
            env.data(VERB, result)
        env.success(VERB, statuses=result["statuses"], files_touched=result["files_touched"],
                    extra={k: result.get(k) for k in ("removed", "kept", "backups", "warnings", "store_state",
                                                       "components", "source")})
    _summary(result, planned=dry_run)
    if dry_run:
        env.data(VERB, result)
    env.success(VERB, statuses=result["statuses"], files_touched=result["files_touched"],
                extra={k: result.get(k) for k in _EXTRA})
