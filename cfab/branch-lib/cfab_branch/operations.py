"""Branch operations for CFAB branch management.

Provides the complete branch management API:
- create_branch(): Create a new branch by copying active branch content or with empty scaffold
- switch_branch(): Atomically switch to a different branch
- list_branches(): List all branches with active status
- delete_branch(): Remove a branch from registry and disk
- rename_branch(): Rename a branch in registry and on disk
- get_current_branch(): Get the name of the active branch
"""

import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import (
    BRANCHES_ROOT,
    CFAB_SYMLINK,
    DERIVED_FILES,
    METADATA_FILE,
    SHARED_ARTIFACTS,
    SHARED_DIR,
    VERSIONED_CONTENT_DIRS,
    validate_branch_name,
)
from .lock import BranchLock
from .mcp_notify import find_mcp_processes, notify_restart_needed
from .paths import create_shared_symlinks, get_branch_dir
from .registry import BranchExistsError, BranchRegistry
from .staleness import check_staleness


def _create_empty_scaffold(branch_dir: Path) -> None:
    """Create a minimal empty knowledge base scaffold in a branch directory.

    Writes three JSON stub files and creates empty subdirectories
    for a fresh, independent knowledge base with zero indexed projects,
    zero epics, and no derived files.

    The scaffold matches the deploy template structure at
    cfab/deploy/cfab/.

    Args:
        branch_dir: Path to the branch directory to scaffold.
    """
    # Create knowledge directory structure
    knowledge_dir = branch_dir / "knowledge"
    knowledge_dir.mkdir(parents=True, exist_ok=True)
    (knowledge_dir / "projects").mkdir(exist_ok=True)
    (knowledge_dir / "integrations").mkdir(parents=True, exist_ok=True)

    # Create planning directory structure
    planning_dir = branch_dir / "planning"
    planning_dir.mkdir(parents=True, exist_ok=True)
    (planning_dir / "epics").mkdir(exist_ok=True)

    (branch_dir / "backlogs").mkdir(parents=True, exist_ok=True)

    # A stub is written only where no file exists, so a moved store keeps its own registries.
    stubs = (
        (knowledge_dir / "projects.json", {"projects": []}),
        (knowledge_dir / "integrations" / "index.json", {"integrations": []}),
        (planning_dir / "epics.json", {"version": "1.0", "epics": []}),
    )
    for path, content in stubs:
        if not os.path.lexists(path):
            path.write_text(json.dumps(content, indent=2) + "\n")


def create_branch(
    name: str, description: str | None = None, empty: bool = False
) -> Path:
    """Create a new branch by copying the active branch's content or with an empty scaffold.

    When empty=False (default), copies versioned content directories
    (knowledge/, planning/) and derived files (knowledge.db, embeddings.npz)
    from the currently active branch into a new branch directory.

    When empty=True, creates a minimal scaffold with empty JSON stubs
    and no derived files — suitable for starting a fresh knowledge base
    or initializing an empty workspace.

    Does NOT switch to the new branch.

    Args:
        name: The new branch name. Must pass validate_branch_name().
        description: Optional description of the branch's purpose.
        empty: If True, create an empty scaffold instead of forking.

    Returns:
        Path to the new branch directory.

    Raises:
        ValueError: If the branch name is invalid.
        BranchExistsError: If a branch with this name already exists.
        BranchNotInitializedError: If the branching system is not initialized.
        TimeoutError: If the branch lock cannot be acquired.
        OSError: If filesystem operations fail.
    """
    # Validate name first (fail fast before acquiring lock)
    valid, error = validate_branch_name(name)
    if not valid:
        raise ValueError(error)

    lock = BranchLock()
    lock.operation = "create"

    with lock:
        registry = BranchRegistry(METADATA_FILE)

        # Refuse a duplicate before touching disk: the copy below would overwrite
        # the existing branch, and the failure cleanup would then delete it.
        if registry.branch_exists(name):
            raise BranchExistsError(name)

        # Create the new branch directory
        new_dir = get_branch_dir(name)
        preexisting = new_dir.exists()

        try:
            new_dir.mkdir(parents=True, exist_ok=True)

            if empty:
                # Create empty scaffold with minimal JSON stubs
                _create_empty_scaffold(new_dir)
            else:
                # Get the active branch to copy from
                active_name = registry.get_active()
                active_dir = get_branch_dir(active_name)

                # Copy versioned content directories
                for content_dir in VERSIONED_CONTENT_DIRS:
                    source = active_dir / content_dir
                    dest = new_dir / content_dir
                    if source.exists() and source.is_dir():
                        shutil.copytree(source, dest, dirs_exist_ok=True)
                    else:
                        # Create empty directory if source doesn't have it
                        dest.mkdir(parents=True, exist_ok=True)

                # Copy derived files (skip if they don't exist)
                for derived_file in DERIVED_FILES:
                    source = active_dir / derived_file
                    if source.exists() and source.is_file():
                        shutil.copy2(source, new_dir / derived_file)

            # Create shared symlinks (same for both fork and empty)
            create_shared_symlinks(new_dir)

            # Register the branch in metadata (same for both fork and empty)
            registry.add_branch(name, description=description)

        except Exception:
            # Clean up a partially created branch directory, never one that was already there
            if not preexisting and new_dir.exists():
                shutil.rmtree(new_dir, ignore_errors=True)
            raise

    return new_dir


logger = logging.getLogger(__name__)


def _atomic_symlink_swap(target: Path) -> None:
    """Atomically repoint ~/.cfab symlink to a new target.

    Creates a temporary symlink, then uses os.rename() to atomically
    replace the existing ~/.cfab symlink. This ensures consumers
    always see a valid symlink — never a broken or missing one.

    Args:
        target: The new target directory for the symlink.

    Raises:
        OSError: If the symlink swap fails.
    """
    tmp_link = CFAB_SYMLINK.parent / f".cfab-tmp-{os.getpid()}"

    try:
        # Create temp symlink pointing to new target
        os.symlink(target, tmp_link)
    except OSError as e:
        raise OSError(f"Failed to create temporary symlink {tmp_link}: {e}") from e

    try:
        # Atomically replace the existing symlink
        os.rename(tmp_link, CFAB_SYMLINK)
    except OSError:
        # Clean up the temp symlink on failure
        try:
            tmp_link.unlink()
        except OSError:
            pass  # Best-effort cleanup
        raise


# ---------------------------------------------------------------------------
# In-flight-run switch guard (execution-gateway-surface R6)
# ---------------------------------------------------------------------------

ABANDONED_RUN_THRESHOLD_SECONDS = 24 * 60 * 60
"""A ``status == "running"`` run counts as in-flight for the switch guard
unless its ``last_heartbeat_at`` is parseable AND older than this
threshold (clearly abandoned — e.g. a killed terminal that never wrote a
terminal state). Heartbeats are OPTIONAL for CLI runs and structurally
impossible to send while a sub-agent phase is in flight — which is most
of a run's wall-clock — so a merely-stale heartbeat must never release
the guard; only unmistakable abandonment does. Missing, unparseable, or
tz-naive timestamps count as in-flight (fail-safe). Retune here; nothing
else needs to change."""


class RunInFlightError(Exception):
    """Raised by ``switch_branch`` when the currently active branch has a
    ``status == "running"`` factory run (not clearly abandoned) and
    ``force`` is False. Switching away would strand that run's worktree
    and run dir (they live under the branch you're leaving, no longer
    reachable via the ``~/.cfab`` symlink once it repoints)."""

    def __init__(self, branch: str, run_ids: list[str]):
        super().__init__(
            f"Branch '{branch}' has {len(run_ids)} in-flight factory run(s): "
            f"{', '.join(run_ids)}. Use force=True to override."
        )
        self.branch = branch
        self.run_ids = run_ids


def _parse_iso(ts: str) -> datetime | None:
    """Parse an ISO-8601 timestamp (accepting a trailing 'Z'). Returns
    None on any malformed/empty input rather than raising."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _find_in_flight_runs(branch_dir: Path) -> list[str]:
    """Return run_ids under ``{branch_dir}/factory/runs/`` that are
    ``status == "running"`` and not clearly abandoned.

    Fail-safe policy: a running run is in-flight by default — its
    heartbeat only *releases* the guard when it is parseable and older
    than ``ABANDONED_RUN_THRESHOLD_SECONDS``. (CLI runs cannot heartbeat
    while a sub-agent phase executes, so a merely-stale heartbeat proves
    nothing; a missing or unparseable one proves even less.)

    Canonicalizes ``branch_dir`` before scanning (path-canonicalization
    contract shared with factory_bookkeeping's ``_remove_worktree`` and
    ``record-factory-run``'s report-mirror matching). A run dir with a
    missing or unparseable ``run-state.json`` is skipped, not an error.
    """
    branch_dir = Path(branch_dir).expanduser().resolve()
    runs_dir = branch_dir / "factory" / "runs"
    if not runs_dir.exists():
        return []

    now = datetime.now(timezone.utc)
    in_flight: list[str] = []
    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir():
            continue
        state_file = run_dir / "run-state.json"
        if not state_file.exists():
            continue
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if data.get("status") != "running":
            continue
        # A run paused in testing waits for the user with no heartbeat and no timeout; it is never abandoned.
        paused = isinstance(data.get("testing_pause"), dict)
        heartbeat = None if paused else _parse_iso(data.get("last_heartbeat_at") or "")
        if heartbeat is not None:
            if heartbeat.tzinfo is None:
                # tz-naive timestamp: assume UTC rather than crash — one
                # hand-edited run-state must never brick `switch`.
                heartbeat = heartbeat.replace(tzinfo=timezone.utc)
            age = (now - heartbeat).total_seconds()
            if age > ABANDONED_RUN_THRESHOLD_SECONDS:
                continue  # clearly abandoned — releases the guard
        in_flight.append(data.get("run_id", run_dir.name))
    return in_flight


def switch_branch(name: str, force: bool = False) -> dict:
    """Switch to a different branch by atomically repointing the symlink.

    Acquires the branch lock, validates the target branch exists,
    scans the CURRENTLY active branch for an in-flight factory run
    (R6 — a mid-run switch would otherwise strand that run's worktree
    and run dir), atomically swaps the ~/.cfab symlink to point to the
    target branch directory, updates the registry, and checks for
    staleness and running MCP processes.

    Args:
        name: The branch name to switch to.
        force: If True, proceed even when the active branch has an
            in-flight run — the result carries a warning message
            instead of raising.

    Returns:
        Dict with keys:
            - "previous": Name of the previously active branch.
            - "current": Name of the now-active branch.
            - "staleness": StalenessResult for the target branch.
            - "mcp_message": Advisory message if MCP processes are running,
              empty string if none.
            - "in_flight_message": Warning if `force` overrode an
              in-flight run, empty string otherwise.

    Raises:
        BranchNotFoundError: If the branch does not exist.
        BranchNotInitializedError: If the branching system is not initialized.
        RunInFlightError: If the active branch has a heartbeat-fresh
            running factory run and `force` is False.
        TimeoutError: If the branch lock cannot be acquired.
        OSError: If the symlink swap fails.
    """
    lock = BranchLock()
    lock.operation = "switch"

    with lock:
        registry = BranchRegistry()

        # Validate branch exists
        if not registry.branch_exists(name):
            from .registry import BranchNotFoundError

            raise BranchNotFoundError(name)

        previous = registry.get_active()

        # If already on this branch, skip the symlink swap (and the
        # in-flight-run guard — no branch change is happening).
        if previous == name:
            target_dir = get_branch_dir(name)
            staleness = check_staleness(target_dir)
            mcp_message = notify_restart_needed()
            return {
                "previous": previous,
                "current": name,
                "staleness": staleness,
                "mcp_message": mcp_message,
                "in_flight_message": "",
            }

        # Guard: refuse to switch AWAY from a branch with an in-flight run
        # unless force=True.
        active_dir = get_branch_dir(previous)
        in_flight_runs = _find_in_flight_runs(active_dir)
        in_flight_message = ""
        if in_flight_runs:
            if not force:
                raise RunInFlightError(previous, in_flight_runs)
            in_flight_message = (
                f"Warning: proceeding despite {len(in_flight_runs)} "
                f"in-flight factory run(s) on '{previous}': "
                f"{', '.join(in_flight_runs)}"
            )

        # Perform atomic symlink swap
        target_dir = get_branch_dir(name)
        _atomic_symlink_swap(target_dir)

        # Update registry
        registry.set_active(name)

        # Post-switch diagnostics
        staleness = check_staleness(target_dir)
        mcp_message = notify_restart_needed()

    return {
        "previous": previous,
        "current": name,
        "staleness": staleness,
        "mcp_message": mcp_message,
        "in_flight_message": in_flight_message,
    }


def list_branches() -> list[dict]:
    """List all branches with their metadata and active status.

    Returns the registry's branch list enriched with an is_active flag.
    This is a read-only operation that does not require a lock.

    Returns:
        List of dicts, each with keys: name, created_at, description,
        is_active.

    Raises:
        BranchNotInitializedError: If the branching system is not initialized.
    """
    registry = BranchRegistry()
    active = registry.get_active()
    branches = registry.list_branches()

    for branch in branches:
        branch["is_active"] = branch["name"] == active

    return branches


def _remove_branch_worktrees(branch_dir: Path) -> None:
    """Best-effort ``git worktree remove`` for every worktree registered
    under ``{branch_dir}/trees/`` before the branch directory is deleted.

    Without this, deleting a branch directory that still has live
    worktrees leaves dangling ``git worktree`` admin entries in the
    owning project repositories (R6). ``git worktree remove`` is run
    with ``cwd`` set to the worktree itself — any linked worktree can
    drive its own removal since it resolves the common git dir via its
    ``.git`` file, so no separate "owning project root" lookup is
    needed. Canonicalizes ``branch_dir`` before scanning, per the
    path-canonicalization contract shared with the switch guard and
    factory_bookkeeping's ``_remove_worktree``. Failures are logged and
    do not block the branch deletion.
    """
    branch_dir = Path(branch_dir).expanduser().resolve()
    trees_dir = branch_dir / "trees"
    if not trees_dir.exists():
        return

    for worktree_dir in sorted(trees_dir.iterdir()):
        if not worktree_dir.is_dir():
            continue
        try:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(worktree_dir)],
                cwd=str(worktree_dir),
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
            logger.warning(
                "delete_branch: failed to remove worktree %s (best-effort, "
                "continuing): %s",
                worktree_dir,
                exc,
            )


def delete_branch(name: str) -> bool:
    """Delete a branch by removing it from the registry and disk.

    Acquires the branch lock, removes the branch from the registry
    (which enforces protected/active branch checks), removes any git
    worktrees registered under ``{branch_dir}/trees/`` (R6 — otherwise
    a blanket ``rmtree`` leaves dangling worktree admin entries in the
    owning project repos), then removes the branch directory from disk.

    Args:
        name: The branch name to delete.

    Returns:
        True on successful deletion.

    Raises:
        ProtectedBranchError: If attempting to delete "main".
        ActiveBranchError: If attempting to delete the active branch.
        BranchNotFoundError: If the branch does not exist.
        BranchNotInitializedError: If the branching system is not initialized.
        TimeoutError: If the branch lock cannot be acquired.
    """
    lock = BranchLock()
    lock.operation = "delete"

    with lock:
        registry = BranchRegistry()

        # Registry enforces protected/active checks
        registry.remove_branch(name)

        # Safety check: verify directory is under BRANCHES_ROOT
        branch_dir = get_branch_dir(name)
        try:
            branch_dir.resolve().relative_to(BRANCHES_ROOT.resolve())
        except ValueError:
            raise ValueError(
                f"Branch directory {branch_dir} is not under {BRANCHES_ROOT}. "
                "Refusing to delete for safety."
            )

        # Remove any live worktrees before the blanket rmtree (R6).
        _remove_branch_worktrees(branch_dir)

        # Remove branch directory
        if branch_dir.exists():
            shutil.rmtree(branch_dir)

    return True


def rename_branch(old: str, new: str) -> bool:
    """Rename a branch in the registry and on disk.

    Acquires the branch lock, validates the new name, renames in the
    registry, then renames the directory on disk. If the renamed branch
    is the currently active branch, the symlink is repointed first.

    Args:
        old: The current branch name.
        new: The desired new branch name.

    Returns:
        True on successful rename.

    Raises:
        ValueError: If the new name is invalid.
        ProtectedBranchError: If attempting to rename "main".
        BranchNotFoundError: If the old branch does not exist.
        BranchExistsError: If the new name already exists.
        BranchNotInitializedError: If the branching system is not initialized.
        TimeoutError: If the branch lock cannot be acquired.
    """
    # Validate new name first (fail fast before acquiring lock)
    valid, error = validate_branch_name(new)
    if not valid:
        raise ValueError(error)

    lock = BranchLock()
    lock.operation = "rename"

    with lock:
        registry = BranchRegistry()

        # Check if this is the active branch before rename
        active = registry.get_active()
        is_active = active == old

        # Registry enforces protected/not-found/exists checks
        # and updates active_branch if the renamed branch was active
        registry.rename_branch(old, new)

        old_dir = get_branch_dir(old)
        new_dir = get_branch_dir(new)

        if is_active:
            # Active branch rename: repoint symlink first, then rename directory.
            # Brief non-atomic window: symlink points to new_dir (which doesn't
            # exist yet) until os.rename() completes on the directory.
            logger.warning(
                "Renaming active branch '%s' to '%s': brief non-atomic window "
                "where symlink may be dangling (sub-millisecond).",
                old,
                new,
            )
            _atomic_symlink_swap(new_dir)
            os.rename(old_dir, new_dir)
        else:
            # Non-active branch rename: safe, no symlink involved
            os.rename(old_dir, new_dir)

    return True


def get_current_branch() -> str:
    """Get the name of the currently active branch.

    This is a read-only operation that does not require a lock.

    Returns:
        The name of the active branch.

    Raises:
        BranchNotInitializedError: If the branching system is not initialized.
    """
    registry = BranchRegistry()
    return registry.get_active()
