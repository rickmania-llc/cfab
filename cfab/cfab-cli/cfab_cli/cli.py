"""CFAB CLI entry point — unified read/write gateway to ~/.cfab/.

JSON output contract
--------------------
Every verb emits a machine-readable JSON envelope on stdout (see
``cfab_cli.envelope`` for the four payload shapes: ``post_cascade``,
``data``, the compact ``search`` shape, and ``result``).  Nothing else is
written to stdout.  (R8: the previously-advertised ``--human`` flag was a
dead no-op — stored but never read by any verb — and has been REMOVED
rather than wired, per the RD's "removal is the lower-risk choice"
guidance; docs now match behavior.)

Artifact body channel
---------------------
Artifact bodies (grail.md content, shard content, RD/plan markdown, etc.)
are accepted via the ``--body-file`` option (a path to a file whose content
is read) or from stdin when ``--body-file=-`` is given.  The resolved bytes
are passed to the verb's cascade implementation.  This satisfies the
requirement that ``complete-shard`` bundles the markdown WRITE with the
status cascade.

Read verbs
----------
The read/retrieval surface is provided by:

  list epics | quests | features | projects | systems | integrations | candidates
  show quest | feature | grail | rd | plan | system | integration | code-map | index-status
  context quest | feature | epic | status | overview
  project path <id>
  index next | progress

Excluded verbs
--------------
The following verbs are intentionally NOT registered.  Each is detected
by the dispatch layer and returns a structured "unknown verb" error with
exit code 3:

  index run | remove
  finalize | reset | remove (top level)
  transaction | commit | lock | reconcile

See ``cfab_cli.envelope.unknown_verb`` for the error shape.
"""

from __future__ import annotations

import os
import sys

import click
from rich.console import Console

from . import envelope as env
from .config import CFAB_DIR
from .version import PRODUCT_VERSION

stderr = Console(file=sys.stderr)


# ---------------------------------------------------------------------------
# On-startup recovery-journal replay (R3 — "replay on startup / next op")
# ---------------------------------------------------------------------------


def _startup_replay(cfab_dir) -> None:
    """Drain any pending recovery-journal markers on CLI entry (R3).

    A crash can leave a durable journal marker for a ``.md`` that was committed
    to disk before its SQLite derive completed.  The per-verb next-op seam
    (``_hook_reindex``) only drains such a marker when the *next* invocation is
    a content-mutating gateway verb.  This startup seam additionally drains it
    on **any** ``cfab`` invocation — including read-only verbs (``search``,
    ``validate``, ``doctor``) — so SQLite converges to the committed filesystem
    state at the earliest possible moment.

    Cheap in the common case: ``journal.replay`` calls ``list_pending`` first,
    which returns ``[]`` (a single ``Path.exists()`` check) when the journal
    directory is absent or empty — so no SQLite connection is opened and no
    embedding model is loaded when there is nothing to recover.

    Best-effort and non-fatal: replay is idempotent, propagates nothing to
    stdout (preserving the JSON envelope contract), and any failure is swallowed
    so a corrupt/partial marker can never block the CLI from running.

    Args:
        cfab_dir: Root of the ``~/.cfab/`` store to replay against.
    """
    try:
        from .search import journal
        from .search.write_through import derive_from_disk

        journal.replay(cfab_dir, derive_from_disk)
    except Exception:  # pragma: no cover - defensive; replay is best-effort
        import logging

        logging.getLogger("cfab.cli").warning(
            "startup journal replay failed (non-fatal)", exc_info=True
        )


def _ensure_paths_migrated(cfab_dir) -> None:
    """Lazily migrate this store's project paths to folder names (best-effort, no stdout).

    A failure leaves the store on legacy absolute paths, which still resolve,
    so it is logged and never blocks the verb.
    """
    try:
        from pathlib import Path

        from .engine.path_migration import ensure_store_migrated

        ensure_store_migrated(Path(cfab_dir))
    except Exception as exc:
        import logging

        logging.getLogger("cfab.cli").warning("project path migration skipped: %s", exc)


# ---------------------------------------------------------------------------
# Excluded verb names — returning structured errors is R7 acceptance criterion
# ---------------------------------------------------------------------------

_EXCLUDED_VERBS: frozenset[str] = frozenset(
    [
        # Not top-level verbs: `index finalize` and `index reset` live in the index group,
        # and `run` is the registered `cfab run` group.
        "finalize",
        "reset",
        "remove",
        # The transaction surface is engine-internal only.
        "transaction",
        "commit",
        "lock",
        "reconcile",
    ]
)


GATE_EXEMPT_VERBS: frozenset[str] = frozenset(
    {"list", "show", "context", "project", "search", "validate", "doctor", "store", "config",
     "branch", "run", "export", "import", "model", "setup", "sessions"}
)

# Setup needs no store and creates the only one the CLI ever creates, and sessions belong to no store:
# both skip the store work below.
SETUP_VERBS: frozenset[str] = frozenset({"setup", "sessions"})


# Looking after CFAB itself is no work a session would be listed for.
UNCOUNTED_VERBS: frozenset[str] = frozenset({"sessions", "setup", "config", "model", "doctor", "validate"})


def is_gated(verb: str | None) -> bool:
    """Every top-level verb holds the shared store gate unless it is exempt, so new verbs are gated."""
    return verb is not None and verb not in GATE_EXEMPT_VERBS


def _gate_deadline() -> float:
    import time

    from .engine import transaction

    return time.monotonic() + transaction._LOCK_TIMEOUT


def _settle_failed(verb, exc: Exception) -> None:
    details = getattr(exc, "details", None)
    env.error(verb, env.EC_IO, str(exc), details=details, exit_code=env.EXIT_IO)


def _recover_swaps(cfab_dir, gated: bool, deadline: float, verb=None) -> bool:
    """Settle swap records a crashed import left; True while records are still pending."""
    import logging
    import time
    from pathlib import Path

    from .engine import tree_swap

    try:
        return tree_swap.recover_pending(Path(cfab_dir), wait=gated, timeout=max(0.0, deadline - time.monotonic()))
    except Exception as exc:
        if gated:
            _settle_failed(verb, exc)
        logging.getLogger("cfab.cli").warning("swap recovery failed (non-fatal): %s", exc)
        return True


def _enter_store_gate(ctx: click.Context, deadline: float) -> None:
    """Hold the shared gate for the whole verb, so an import's tree swap cannot interleave with it."""
    import time
    from pathlib import Path

    from .engine import store_gate, tree_swap
    from .engine.transaction import LockTimeoutError

    cfab_dir = Path(ctx.obj["cfab_dir"])
    if not cfab_dir.is_dir():
        return
    verb = ctx.invoked_subcommand
    while True:
        try:
            handle = store_gate.acquire_shared(cfab_dir, timeout=max(0.0, deadline - time.monotonic()))
        except LockTimeoutError as exc:
            env.error(verb, env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
        except store_gate.GateUnsupportedError as exc:
            import logging

            logging.getLogger("cfab.cli").warning("store gate unavailable, running ungated: %s", exc)
            _recover_swaps(cfab_dir, True, deadline, verb)
            return
        if not tree_swap.pending_records(cfab_dir.resolve()):
            ctx.call_on_close(handle.release)
            ctx.meta[env.STORE_GATE] = handle
            return
        handle.release()
        if time.monotonic() >= deadline:
            env.error(verb, env.EC_LOCK_TIMEOUT,
                      "An interrupted import's swap records could not be settled before the lock timeout",
                      exit_code=env.EXIT_LOCK_TIMEOUT)
        _recover_swaps(cfab_dir, True, deadline, verb)


def _join_session(ctx: click.Context) -> None:
    """Register the agent session this call comes from. Nothing that goes wrong here may show in the answer."""
    if os.environ.get("CFAB_SESSIONS_RECORD") == "off" or ctx.invoked_subcommand is None:
        return
    # Click also runs the root callback for a verb's own help, which is no use of CFAB.
    if ctx.invoked_subcommand in UNCOUNTED_VERBS or "--help" in ctx.meta.get("cfab.arguments", ()):
        return
    try:
        from .sessionlib import join

        join.register_call(os.environ)
    except Exception:
        pass


# ``env.GatewayGroup`` answers an unregistered or excluded verb with the structured UNKNOWN_VERB envelope.


@click.group(cls=env.GatewayGroup, invoke_without_command=True)
@click.version_option(version=PRODUCT_VERSION, prog_name="cfab")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """CFAB CLI — single write gateway to ~/.cfab/.

    Every verb emits a machine-readable JSON envelope on stdout.
    """
    ctx.ensure_object(dict)
    # Only set cfab_dir if not already injected (e.g. by tests via CliRunner obj=)
    if "cfab_dir" not in ctx.obj:
        ctx.obj["cfab_dir"] = CFAB_DIR
    if ctx.invoked_subcommand in SETUP_VERBS:
        return
    # A dangling link counts as no store; refusing here keeps every gated verb from creating one.
    if is_gated(ctx.invoked_subcommand) and not os.path.exists(ctx.obj["cfab_dir"]):
        from .verbs.setup import no_store

        no_store(ctx.invoked_subcommand, ctx.obj["cfab_dir"])
    # Before the gate, so that waiting for a record never holds the store.
    _join_session(ctx)
    deadline = _gate_deadline()
    # A gated verb lists the swap records once, under its shared gate, so the normal case costs one listing.
    if is_gated(ctx.invoked_subcommand):
        _enter_store_gate(ctx, deadline)
        pending = False
    else:
        pending = _recover_swaps(ctx.obj["cfab_dir"], False, deadline)
    # Replaying a marker against a half-swapped tree would drop rows the settle restores.
    if not pending:
        _startup_replay(ctx.obj["cfab_dir"])
    # Tests opt out with obj={"auto_migrate": False} to keep a legacy store byte-identical.
    if ctx.obj.get("auto_migrate") is not False:
        _ensure_paths_migrated(ctx.obj["cfab_dir"])
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


# ---------------------------------------------------------------------------
# Planning-layer write verbs
# ---------------------------------------------------------------------------

# Lazy import so the verb modules can be added incrementally without
# breaking the entry point.

from .verbs.planning.turn import takes_turns  # noqa: E402
from .verbs.planning import (  # noqa: E402
    create_epic,
    archive_epic,
    unarchive_epic,
    refine_epic,
    create_quest,
    refine_quest,
    archive_quest,
    unarchive_quest,
    status_set,
    complete_shard,
    complete_quest,
    refine_grail,
    create_feature,
    refine_frd,
    refine_feature,
    archive_feature,
    unarchive_feature,
    create_rd,
    refine_rd,
    create_plan,
    refine_plan,
    mark_executed,
    delete_quest,
    delete_feature,
    delete_epic,
    record_factory_run,
    record_sign_off,
    mark_hand_off_handled,
    create_roadmap,
    refine_roadmap,
    write_roadmap_doc,
    delete_roadmap_doc,
    append_roadmap_log,
    delete_roadmap,
)
from .verbs.knowledge import (  # noqa: E402
    index_group,
    system_group,
    integration_group,
    candidate_group,
    archive_project,
    unarchive_project,
    register_project,
    testconfig_group,
)
from .verbs.diagnostic import validate_cmd, doctor_cmd  # noqa: E402
from .verbs.search import search_cmd  # noqa: E402
from .verbs.rebuild import rebuild_cmd  # noqa: E402
from .verbs.branch import branch_group  # noqa: E402
from .verbs.run import run_group  # noqa: E402
from .views.list_views import list_group  # noqa: E402
from .views.show_views import show_group  # noqa: E402
from .views.context_views import context_group  # noqa: E402
from .views.project_path import project_group  # noqa: E402
from .verbs.config_cmd import config_group  # noqa: E402
from .verbs.migrate_paths import migrate_paths_cmd  # noqa: E402
from .verbs.bundle_export import export_cmd  # noqa: E402
from .verbs.setup import setup_cmd  # noqa: E402
from .verbs.sessions import sessions_group  # noqa: E402
from .verbs.bundle_import import import_cmd  # noqa: E402
from .views.store_views import store_group  # noqa: E402
from .verbs.model import model_group  # noqa: E402
from .verbs.backlog import backlog_group  # noqa: E402

cli.add_command(takes_turns(create_epic), name="create-epic")
cli.add_command(takes_turns(archive_epic), name="archive-epic")
cli.add_command(takes_turns(unarchive_epic), name="unarchive-epic")
cli.add_command(takes_turns(refine_epic), name="refine-epic")
cli.add_command(takes_turns(create_quest), name="create-quest")
cli.add_command(takes_turns(refine_quest), name="refine-quest")
cli.add_command(takes_turns(archive_quest), name="archive-quest")
cli.add_command(takes_turns(unarchive_quest), name="unarchive-quest")
cli.add_command(takes_turns(status_set), name="status-set")
cli.add_command(takes_turns(complete_shard), name="complete-shard")
cli.add_command(takes_turns(complete_quest), name="complete-quest")
cli.add_command(takes_turns(complete_quest), name="synthesize")  # alias
cli.add_command(takes_turns(refine_grail), name="refine-grail")
cli.add_command(takes_turns(create_feature), name="create-feature")
cli.add_command(takes_turns(refine_frd), name="refine-frd")
cli.add_command(takes_turns(refine_feature), name="refine-feature")
cli.add_command(takes_turns(archive_feature), name="archive-feature")
cli.add_command(takes_turns(unarchive_feature), name="unarchive-feature")
cli.add_command(takes_turns(create_rd), name="create-rd")
cli.add_command(takes_turns(refine_rd), name="refine-rd")
cli.add_command(takes_turns(create_plan), name="create-plan")
cli.add_command(takes_turns(refine_plan), name="refine-plan")
cli.add_command(takes_turns(mark_executed), name="mark-executed")
cli.add_command(takes_turns(delete_quest), name="delete-quest")
cli.add_command(takes_turns(delete_feature), name="delete-feature")
cli.add_command(takes_turns(delete_epic), name="delete-epic")
cli.add_command(takes_turns(record_factory_run), name="record-factory-run")
cli.add_command(takes_turns(record_sign_off), name="record-sign-off")
cli.add_command(takes_turns(mark_hand_off_handled), name="mark-hand-off-handled")
cli.add_command(takes_turns(create_roadmap), name="create-roadmap")
cli.add_command(takes_turns(refine_roadmap), name="refine-roadmap")
cli.add_command(takes_turns(write_roadmap_doc), name="write-roadmap-doc")
cli.add_command(takes_turns(delete_roadmap_doc), name="delete-roadmap-doc")
cli.add_command(takes_turns(append_roadmap_log), name="append-roadmap-log")
cli.add_command(takes_turns(delete_roadmap), name="delete-roadmap")

cli.add_command(index_group, name="index")
cli.add_command(system_group, name="system")
cli.add_command(integration_group, name="integration")
cli.add_command(candidate_group, name="candidate")
cli.add_command(archive_project, name="archive-project")
cli.add_command(unarchive_project, name="unarchive-project")
cli.add_command(register_project, name="register-project")
cli.add_command(testconfig_group, name="testconfig")

cli.add_command(validate_cmd, name="validate")
cli.add_command(doctor_cmd, name="doctor")
cli.add_command(search_cmd, name="search")
cli.add_command(rebuild_cmd, name="rebuild")
cli.add_command(migrate_paths_cmd, name="migrate-paths")
cli.add_command(export_cmd, name="export")
cli.add_command(import_cmd, name="import")
cli.add_command(branch_group, name="branch")
cli.add_command(run_group, name="run")

# Read-views surface (R1-R4, R7)
cli.add_command(list_group, name="list")
cli.add_command(show_group, name="show")
cli.add_command(context_group, name="context")
cli.add_command(project_group, name="project")
cli.add_command(config_group, name="config")
cli.add_command(store_group, name="store")
cli.add_command(model_group, name="model")
cli.add_command(setup_cmd, name="setup")
cli.add_command(sessions_group, name="sessions")
cli.add_command(backlog_group, name="backlog")


# ---------------------------------------------------------------------------
# R7 — excluded-verb guard
# ---------------------------------------------------------------------------

# The excluded-verb / unknown-verb guard is enforced at the Click dispatch
# level by ``_GatewayGroup.resolve_command`` (above): any top-level verb that
# does not resolve to a registered sub-command — including every name in
# ``_EXCLUDED_VERBS`` (which are never registered) — emits the structured
# ``UNKNOWN_VERB`` JSON envelope on stdout and exits with code 3.
# ``_EXCLUDED_VERBS`` documents the intentionally-excluded surface and is
# asserted by the R7 test-suite.
# Note: ``list``, ``show``, ``context``, and ``project`` are now registered
# read-views verbs (not excluded); ``search`` is registered by search-absorption.


if __name__ == "__main__":
    cli()
