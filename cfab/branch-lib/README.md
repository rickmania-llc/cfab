# cfab-branch

CLI tool for managing CFAB knowledge base branches. Creates isolated copies of your knowledge base (`knowledge/`, `planning/`, search indexes) while sharing common assets (`templates/`, `guides/`, `scripts/`, `CLAUDE.md`) via symlinks.

## How It Works

The branching system transforms `~/.cfab` from a plain directory into a symlink that points to the active branch under `~/.cfab-branches/`. All CFAB consumers (MCP server, cfab-ui, planning agents) continue reading from `~/.cfab` — they don't need to know about branches.

```
~/.cfab  -->  symlink to ~/.cfab-branches/<active-branch>/

~/.cfab-branches/
  metadata.json          # branch registry (active branch, creation dates)
  .branch-lock           # write-quiescence lock (auto-cleaned)
  _shared/               # shared artifacts (one copy)
    templates/
    guides/
    scripts/
    CLAUDE.md
  main/                  # the default branch
    knowledge/           # versioned content (copied per branch)
    planning/            # versioned content (copied per branch)
    knowledge.db         # derived file (FTS index)
    embeddings.npz       # derived file (vector embeddings)
    templates -> ../_shared/templates
    guides    -> ../_shared/guides
    scripts   -> ../_shared/scripts
    CLAUDE.md -> ../_shared/CLAUDE.md
  feature-x/             # another branch (same structure)
    ...
```

## Installation

```bash
# Install system-wide with pipx
cd cfab/branch-lib
pipx install .

# Verify
cfab-branch --help
```

### Upgrading

After pulling new changes, reinstall with `--force`:

```bash
cd cfab/branch-lib
pipx install --force .
```

### Uninstalling

```bash
pipx uninstall cfab-branch
```

## Commands

### Setting up the layout: `cfab setup`

The branch layout is created and migrated by `cfab setup`, not by this tool. On a fresh account it creates `~/.cfab-branches/` with `_shared/`, `_setup/` (setup's record and backups), `main/` and the registry, and links `~/.cfab` to `main`; a plain `~/.cfab` directory is moved to become `main` with one rename (refused while a `cfab-mcp` process runs, a factory run is in flight, an interrupted import has left swap records, or `~/.cfab-branches` is already in use). The `init` subcommand changes nothing: it points to `cfab setup` and exits 1.

### `cfab-branch create <name> [-d DESCRIPTION]`

Create a new branch from the currently active branch. Copies `knowledge/`, `planning/`, `knowledge.db`, and `embeddings.npz`. Does **not** switch to the new branch.

```bash
cfab-branch create feature-x -d "Experimenting with new system docs"
```

Branch names must be lowercase, start with a letter, contain only `[a-z0-9-]`, no consecutive hyphens, no trailing hyphens, max 50 characters. `main` and `_shared` are reserved.

### `cfab-branch switch <name>`

Switch the active branch. Atomically repoints the `~/.cfab` symlink to the target branch directory and reports staleness of search indexes.

```bash
cfab-branch switch feature-x
```

If the MCP server is running, you'll see a restart advisory — the server caches indexes in memory and won't pick up the new branch until restarted.

### `cfab-branch list`

List all branches with creation date, active status, and description.

```bash
cfab-branch list
```

### `cfab-branch current`

Print the name of the active branch (useful for scripts).

```bash
cfab-branch current
```

### `cfab-branch rename <old> <new>`

Rename a branch. Cannot rename `main`.

```bash
cfab-branch rename feature-x feature-y
```

### `cfab-branch delete <name> [--force]`

Delete a branch. Cannot delete `main` or the currently active branch. Prompts for confirmation unless `--force` is passed.

```bash
cfab-branch delete feature-x
cfab-branch delete feature-x --force
```

## Testing

### Dry-run walkthrough

Before using the commands on your real `~/.cfab`, you can verify the CLI is installed and responding:

```bash
# Check the CLI loads and all subcommands are registered
cfab-branch --help
cfab-branch create --help
cfab-branch switch --help
cfab-branch list --help
cfab-branch delete --help
cfab-branch rename --help
cfab-branch current --help
```

### Full integration test (on a real system)

```bash
# 1. Stop all CFAB consumers
#    (stop cfab-mcp, cfab-ui, any planning agents)

# 2. Create or migrate the branch layout
cfab setup

# 3. Verify structure
ls -la ~/.cfab              # should be a symlink
ls ~/.cfab-branches/        # should contain main/, _shared/, metadata.json
cat ~/.cfab-branches/metadata.json

# 4. Create a branch
cfab-branch create test-branch -d "Testing branch system"
cfab-branch list            # should show main (active) and test-branch

# 5. Switch to it
cfab-branch switch test-branch
cfab-branch current         # should print "test-branch"
ls -la ~/.cfab              # symlink should now point to test-branch/

# 6. Switch back
cfab-branch switch main

# 7. Rename
cfab-branch rename test-branch renamed-branch
cfab-branch list

# 8. Delete
cfab-branch delete renamed-branch --force
cfab-branch list            # should only show main

# 9. Restart CFAB consumers
```

### Rollback

`cfab setup` keeps no copy of the store, so a migration is undone by hand, in the steps the deploy README's "cfab setup" section gives: remove the `~/.cfab` link, move the shared entries from `_shared/` back into `main/`, and rename `main/` back to `~/.cfab`. Take `cfab export --all-projects --include-planning` first if you want a backup.

## Dependencies

- Python >= 3.10
- [click](https://click.palletsprojects.com/) >= 8.0 (CLI framework)
- [rich](https://rich.readthedocs.io/) >= 13.0 (terminal formatting)
