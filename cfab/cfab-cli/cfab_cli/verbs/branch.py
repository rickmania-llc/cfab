"""``cfab branch`` — gateway wrapper over ``cfab_branch.operations`` (R3).

Closes the C3 branch slice: the app targets one contract-compliant binary
(``cfab``) instead of the prose-only ``cfab-branch`` CLI. Every verb
emits a standard gateway JSON envelope; ``branch switch`` writes the R1
manifest marker as the final step of the switch cascade (after
``_atomic_symlink_swap`` + ``registry.set_active``, both already performed
inside ``operations.switch_branch``), closing C6 (the D:4 branch-switch
reload trigger).

Packaging seam
--------------
The branch library travels inside this package as ``cfab_cli.branchlib``, a
tracked link to ``cfab/branch-lib/cfab_branch`` that every build of the CLI
carries as real files, so ``_import_cfab_branch`` imports only that copy.
The standalone ``cfab-branch`` distribution stays for ``cfab-ui``.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path
from typing import Any

import click

from .. import envelope as env
from ..config import CFAB_DIR
from .. import manifest as _manifest


def _import_cfab_branch():
    """Return the operations and registry modules of the branch library this package carries."""
    from ..branchlib import operations as ops
    from ..branchlib import registry

    return ops, registry


def _serialize(obj: Any) -> Any:
    """JSON-serialize a branch-lib return value (dataclasses included)."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    return obj


def _serialize_result(result: dict) -> dict:
    return {k: _serialize(v) for k, v in result.items()}


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------


@click.group("branch", cls=env.GatewayGroup)
def branch_group() -> None:
    """Knowledge-base branch management (switch/list/current/create/delete/rename)."""


# ---------------------------------------------------------------------------
# branch switch — writes the R1 manifest marker as the final step
# ---------------------------------------------------------------------------


@branch_group.command("switch")
@click.argument("name")
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Proceed even if the current branch has an in-flight factory run.",
)
@click.pass_context
def branch_switch(ctx: click.Context, name: str, force: bool) -> None:
    """Atomically switch the active branch.

    Idempotent/safe when already on the target branch (no symlink swap, no
    in-flight-run guard). Writes the R1 manifest marker
    (``active_branch``, bumped ``generation``) as the final step, so a
    watch on ``manifest.json`` alone observes exactly one change event per
    switch (the D:4 reload trigger contract).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)

    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch switch", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        result = ops.switch_branch(name, force=force)
    except registry.BranchNotFoundError as exc:
        env.error(
            "branch switch", env.EC_VALIDATION, str(exc),
            details={"branch": name}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchNotInitializedError as exc:
        env.error("branch switch", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except ops.RunInFlightError as exc:
        env.error(
            "branch switch", env.EC_PRECONDITION, str(exc),
            details={"branch": exc.branch, "run_ids": exc.run_ids},
            exit_code=env.EXIT_VALIDATION,
        )
    except TimeoutError as exc:
        env.error("branch switch", env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
    except OSError as exc:
        env.error("branch switch", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch switch", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    # R1: write the manifest marker as the FINAL step of the switch, after
    # the symlink swap + registry.set_active (both already done inside
    # switch_branch). Best-effort: a manifest hiccup must never fail an
    # otherwise-successful switch — the generic write-through hook (any
    # subsequent Transaction commit) would bump it again regardless.
    manifest_data = _manifest.bump_manifest_best_effort(cfab_dir, active_branch=result["current"])

    payload = _serialize_result(result)
    if manifest_data is not None:
        payload["manifest_generation"] = manifest_data["generation"]

    env.success(
        "branch switch",
        statuses={result["current"]: "active"},
        files_touched=[],
        extra={"result": payload},
    )


# ---------------------------------------------------------------------------
# branch list / current — read-only
# ---------------------------------------------------------------------------


@branch_group.command("list")
@click.pass_context
def branch_list(ctx: click.Context) -> None:
    """List all branches with active status."""
    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch list", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        branches = ops.list_branches()
    except registry.BranchNotInitializedError as exc:
        env.error("branch list", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except OSError as exc:
        env.error("branch list", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch list", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env._emit({"ok": True, "verb": "branch list", "data": branches})
    sys.exit(env.EXIT_OK)


@branch_group.command("current")
@click.pass_context
def branch_current(ctx: click.Context) -> None:
    """Show the current active branch."""
    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch current", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        name = ops.get_current_branch()
    except registry.BranchNotInitializedError as exc:
        env.error("branch current", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except OSError as exc:
        env.error("branch current", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch current", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env._emit({"ok": True, "verb": "branch current", "data": {"active_branch": name}})
    sys.exit(env.EXIT_OK)


# ---------------------------------------------------------------------------
# branch create
# ---------------------------------------------------------------------------


@branch_group.command("create")
@click.argument("name")
@click.option("--description", default=None, help="Description of the branch's purpose.")
@click.option(
    "--empty", is_flag=True, default=False,
    help="Create an empty scaffold instead of forking the active branch.",
)
@click.pass_context
def branch_create(ctx: click.Context, name: str, description: str | None, empty: bool) -> None:
    """Create a new branch from the active branch (or an empty scaffold). Does not switch to it."""
    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch create", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        branch_dir = ops.create_branch(name, description=description, empty=empty)
    except ValueError as exc:
        env.error("branch create", env.EC_VALIDATION, str(exc), details={"branch": name}, exit_code=env.EXIT_VALIDATION)
    except registry.BranchNotInitializedError as exc:
        env.error("branch create", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except registry.BranchExistsError as exc:
        env.error(
            "branch create", env.EC_PRECONDITION, str(exc),
            details={"branch": name}, exit_code=env.EXIT_VALIDATION,
        )
    except TimeoutError as exc:
        env.error("branch create", env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
    except OSError as exc:
        env.error("branch create", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch create", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "branch create",
        statuses={name: "created"},
        files_touched=[str(branch_dir)],
    )


# ---------------------------------------------------------------------------
# branch delete — non-interactive by construction (no click.confirm)
# ---------------------------------------------------------------------------


@branch_group.command("delete")
@click.argument("name")
@click.pass_context
def branch_delete(ctx: click.Context, name: str) -> None:
    """Delete a branch (registry entry + on-disk directory).

    Non-interactive by construction: unlike ``cfab_branch/cli.py``'s
    ``delete`` command (which uses ``click.confirm``), this gateway verb
    NEVER prompts — it calls ``operations.delete_branch`` directly. The app
    spawns every verb in a subprocess with no TTY (D2); any "are you sure"
    guard belongs in the caller (the app's own confirmation UI), not here.
    Cannot delete ``main`` or the currently active branch.
    """
    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch delete", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        ops.delete_branch(name)
    except registry.ProtectedBranchError as exc:
        env.error(
            "branch delete", env.EC_PRECONDITION, str(exc),
            details={"branch": name}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.ActiveBranchError as exc:
        env.error(
            "branch delete", env.EC_PRECONDITION, str(exc),
            details={"branch": name}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchNotFoundError as exc:
        env.error(
            "branch delete", env.EC_VALIDATION, str(exc),
            details={"branch": name}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchNotInitializedError as exc:
        env.error("branch delete", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except TimeoutError as exc:
        env.error("branch delete", env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
    except OSError as exc:
        env.error("branch delete", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch delete", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success("branch delete", statuses={name: "deleted"}, files_touched=[])


# ---------------------------------------------------------------------------
# branch rename
# ---------------------------------------------------------------------------


@branch_group.command("rename")
@click.argument("old")
@click.argument("new")
@click.pass_context
def branch_rename(ctx: click.Context, old: str, new: str) -> None:
    """Rename a branch in the registry and on disk. Cannot rename ``main``."""
    try:
        ops, registry = _import_cfab_branch()
    except ImportError as exc:
        env.error(
            "branch rename", env.EC_IO,
            f"cfab_branch is not importable: {exc}",
            exit_code=env.EXIT_IO,
        )

    try:
        ops.rename_branch(old, new)
    except ValueError as exc:
        env.error("branch rename", env.EC_VALIDATION, str(exc), details={"new": new}, exit_code=env.EXIT_VALIDATION)
    except registry.ProtectedBranchError as exc:
        env.error(
            "branch rename", env.EC_PRECONDITION, str(exc),
            details={"branch": old}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchNotFoundError as exc:
        env.error(
            "branch rename", env.EC_VALIDATION, str(exc),
            details={"branch": old}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchExistsError as exc:
        env.error(
            "branch rename", env.EC_PRECONDITION, str(exc),
            details={"branch": new}, exit_code=env.EXIT_VALIDATION,
        )
    except registry.BranchNotInitializedError as exc:
        env.error("branch rename", env.EC_PRECONDITION, str(exc), exit_code=env.EXIT_VALIDATION)
    except TimeoutError as exc:
        env.error("branch rename", env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
    except OSError as exc:
        env.error("branch rename", env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    except Exception as exc:  # noqa: BLE001
        env.error("branch rename", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "branch rename",
        statuses={new: "renamed"},
        files_touched=[],
        extra={"old_name": old},
    )
