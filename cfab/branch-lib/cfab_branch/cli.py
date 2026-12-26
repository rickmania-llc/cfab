"""CFAB Branch CLI entry point.

Provides the cfab-branch command with subcommands for managing
knowledge base branches: create, switch, list, delete, rename, current.
"""

import click
from rich.console import Console
from rich.table import Table

from .operations import (
    create_branch,
    switch_branch,
    list_branches,
    delete_branch,
    rename_branch,
    get_current_branch,
    RunInFlightError,
)
from .registry import (
    BranchNotInitializedError,
    BranchNotFoundError,
    BranchExistsError,
    ProtectedBranchError,
    ActiveBranchError,
)

console = Console()


def _handle_not_initialized():
    """Print standard error for uninitialized branching system."""
    console.print("[red]Error: Branching system is not initialized.[/]")
    console.print("Run 'cfab setup' to create or migrate the branch layout.")
    raise SystemExit(1)


@click.group()
def main():
    """CFAB knowledge base branch management."""
    pass


@main.command()
def init():
    """Point to cfab setup, which creates and migrates the branch layout; changes nothing."""
    console.print("[yellow]cfab-branch init no longer changes anything.[/]")
    console.print("Run 'cfab setup': it creates the branch layout on a fresh account and migrates a plain store.")
    raise SystemExit(1)


@main.command()
@click.argument("name")
@click.option("--description", "-d", default=None, help="Description of the branch's purpose.")
@click.option("--empty", is_flag=True, default=False, help="Create an empty scaffold instead of forking the active branch.")
def create(name: str, description: str | None, empty: bool):
    """Create a new branch from the active branch.

    Copies versioned content (knowledge/, planning/) and derived files
    from the current branch. Does NOT switch to the new branch.

    Use --empty to create a fresh knowledge base scaffold with no
    inherited content or derived files.
    """
    try:
        branch_dir = create_branch(name, description=description, empty=empty)
    except BranchNotInitializedError:
        _handle_not_initialized()
    except ValueError as e:
        console.print(f"[red]Error: Invalid branch name: {e}[/]")
        raise SystemExit(1)
    except BranchExistsError:
        console.print(f"[red]Error: Branch '{name}' already exists.[/]")
        raise SystemExit(1)
    except TimeoutError:
        console.print("[red]Error: Could not acquire branch lock. Another operation may be in progress.[/]")
        raise SystemExit(1)
    except OSError as e:
        console.print(f"[red]Error: Filesystem operation failed: {e}[/]")
        raise SystemExit(1)

    if empty:
        console.print(f"[bold green]Branch '{name}' created (empty scaffold).[/]")
    else:
        console.print(f"[bold green]Branch '{name}' created.[/]")
    if description:
        console.print(f"  Description: {description}")
    console.print(f"  Directory: {branch_dir}")
    console.print()
    console.print(f"Switch to it with: [bold]cfab-branch switch {name}[/]")


@main.command()
@click.argument("name")
@click.option(
    "--force", is_flag=True, default=False,
    help="Proceed even if the current branch has an in-flight factory run.",
)
def switch(name: str, force: bool):
    """Switch to a different branch.

    Atomically repoints ~/.cfab to the target branch directory.
    Refuses when the current branch has a heartbeat-fresh running
    factory run unless --force is given. Reports staleness of derived
    files and advises on MCP restart.
    """
    try:
        result = switch_branch(name, force=force)
    except BranchNotInitializedError:
        _handle_not_initialized()
    except BranchNotFoundError:
        console.print(f"[red]Error: Branch '{name}' does not exist.[/]")
        console.print("Use 'cfab-branch list' to see available branches.")
        raise SystemExit(1)
    except RunInFlightError as e:
        console.print(f"[red]Error: {e}[/]")
        console.print(
            "Use --force to switch anyway (the in-flight run's worktree and "
            "run dir will be stranded on the current branch)."
        )
        raise SystemExit(1)
    except TimeoutError:
        console.print("[red]Error: Could not acquire branch lock. Another operation may be in progress.[/]")
        raise SystemExit(1)
    except OSError as e:
        console.print(f"[red]Error: Filesystem operation failed: {e}[/]")
        raise SystemExit(1)

    previous = result["previous"]
    current = result["current"]
    staleness = result["staleness"]
    mcp_message = result["mcp_message"]
    in_flight_message = result.get("in_flight_message", "")

    if previous == current:
        console.print(f"Already on branch [bold]{current}[/].")
    else:
        console.print(f"Switched from [bold]{previous}[/] to [bold green]{current}[/].")

    if in_flight_message:
        console.print(f"[yellow]{in_flight_message}[/]")

    # Staleness warnings
    if staleness.fts_stale:
        console.print(f"  [yellow]FTS index: stale[/] - {staleness.fts_reason}")
    if staleness.vector_stale:
        console.print(f"  [yellow]Vector index: stale[/] - {staleness.vector_reason}")

    # MCP restart advice
    if mcp_message:
        console.print()
        console.print(f"[yellow]{mcp_message}[/]")


@main.command("list")
def list_cmd():
    """List all branches.

    Shows a table of all branches with their name, creation date,
    active status, and description.
    """
    try:
        branches = list_branches()
    except BranchNotInitializedError:
        _handle_not_initialized()

    if not branches:
        console.print("[dim]No branches found.[/]")
        console.print("Use 'cfab-branch create <name>' to create a branch.")
        return

    table = Table(title="Branches")
    table.add_column("Name", style="bold cyan")
    table.add_column("Created")
    table.add_column("Active")
    table.add_column("Description", style="dim")

    for branch in branches:
        is_active = branch.get("is_active", False)
        name = branch["name"]

        # Active branch styling
        if is_active:
            name_display = f"[bold green]* {name}[/]"
            active_display = "[bold green]yes[/]"
        else:
            name_display = f"  {name}"
            active_display = ""

        # Format created date (truncate to date portion)
        created = branch.get("created_at", "")
        if created and "T" in created:
            created = created.split("T")[0]

        description = branch.get("description") or ""

        table.add_row(name_display, created, active_display, description)

    console.print()
    console.print(table)
    console.print()


@main.command()
@click.argument("name")
@click.option("--force", is_flag=True, help="Skip confirmation prompt.")
def delete(name: str, force: bool):
    """Delete a branch.

    Removes the branch from the registry and deletes its directory.
    Cannot delete the 'main' branch or the currently active branch.
    """
    if not force:
        if not click.confirm(f"Delete branch '{name}'? This cannot be undone."):
            console.print("[dim]Cancelled.[/]")
            return

    try:
        delete_branch(name)
    except BranchNotInitializedError:
        _handle_not_initialized()
    except ProtectedBranchError:
        console.print(f"[red]Error: Branch '{name}' is protected and cannot be deleted.[/]")
        raise SystemExit(1)
    except ActiveBranchError:
        console.print(f"[red]Error: Cannot delete the active branch '{name}'.[/]")
        console.print("Switch to a different branch first with 'cfab-branch switch <name>'.")
        raise SystemExit(1)
    except BranchNotFoundError:
        console.print(f"[red]Error: Branch '{name}' does not exist.[/]")
        raise SystemExit(1)
    except TimeoutError:
        console.print("[red]Error: Could not acquire branch lock. Another operation may be in progress.[/]")
        raise SystemExit(1)
    except OSError as e:
        console.print(f"[red]Error: Filesystem operation failed: {e}[/]")
        raise SystemExit(1)

    console.print(f"[green]Branch '{name}' deleted.[/]")


@main.command()
@click.argument("old")
@click.argument("new")
def rename(old: str, new: str):
    """Rename a branch.

    Renames the branch in the registry and on disk. Cannot rename
    the 'main' branch.
    """
    try:
        rename_branch(old, new)
    except BranchNotInitializedError:
        _handle_not_initialized()
    except ValueError as e:
        console.print(f"[red]Error: Invalid branch name: {e}[/]")
        raise SystemExit(1)
    except ProtectedBranchError:
        console.print(f"[red]Error: Branch '{old}' is protected and cannot be renamed.[/]")
        raise SystemExit(1)
    except BranchNotFoundError:
        console.print(f"[red]Error: Branch '{old}' does not exist.[/]")
        raise SystemExit(1)
    except BranchExistsError:
        console.print(f"[red]Error: Branch '{new}' already exists.[/]")
        raise SystemExit(1)
    except TimeoutError:
        console.print("[red]Error: Could not acquire branch lock. Another operation may be in progress.[/]")
        raise SystemExit(1)
    except OSError as e:
        console.print(f"[red]Error: Filesystem operation failed: {e}[/]")
        raise SystemExit(1)

    console.print(f"[green]Branch '{old}' renamed to '{new}'.[/]")


@main.command()
def current():
    """Show the current active branch."""
    try:
        name = get_current_branch()
    except BranchNotInitializedError:
        _handle_not_initialized()

    console.print(name)


if __name__ == "__main__":
    main()
