"""archive-project / unarchive-project verbs (R4/4a — knowledge-project archive).

Added 2026-07-06 refine: the CLI-side of the knowledge-navigator's project
context-menu Archive affordance (component-catalog §4.1), closing the
D:10/D:11 knowledge-archive gap.

Domain: knowledge, not planning — these write ``knowledge/projects.json``.
Per the RD's Verified Store-Layout Findings, there is NO second registry to
mirror the way the epic/quest/feature cascade requires: this is a
**single-file atomic write**. ``status`` on a projects.json entry is an
INDEXING status (owned by ``engine.hooks.update_project_freshness``), not a
lifecycle status — ``archived``/``archived_at`` is a SEPARATE, new lifecycle
partition. Both verbs write ONLY ``archived``/``archived_at``/``updated_at``
and never the freshness partition (``indexed_at``/``status``/``git_commit``/
``branch``), mirroring ``update_project_freshness``'s "write only your
partition" discipline.
"""

from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path
from typing import Any

import click

from ...config import CFAB_DIR
from ...engine.bundle import is_safe_id
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError, ValidationError
from ... import envelope as env
from ... import error_mapping


def _find_project(registry: dict[str, Any], project_id: str) -> dict[str, Any] | None:
    for p in registry.get("projects", []):
        if p.get("id") == project_id:
            return p
    return None


def _load_registry_or_raise(verb: str, projects_file: Path, project_id: str) -> tuple[dict, dict]:
    """Read projects.json and return (registry, entry); raise PreconditionError
    with `available_projects` in details if the registry or entry is absent."""
    registry = read_json_optional(projects_file) or {"projects": []}
    entry = _find_project(registry, project_id)
    if entry is None:
        available = [p.get("id") for p in registry.get("projects", [])]
        raise PreconditionError(
            f"{verb}: project '{project_id}' not found",
            details={"project_id": project_id, "available_projects": available},
        )
    return registry, entry


# ---------------------------------------------------------------------------
# archive-project
# ---------------------------------------------------------------------------


@click.command("archive-project")
@click.argument("project_id")
@click.pass_context
def archive_project(ctx: click.Context, project_id: str) -> None:
    """Archive a knowledge project (single-file atomic write to projects.json).

    Sets ``archived: true`` + ``archived_at`` on the target project's
    projects.json entry and bumps its ``updated_at``. Leaves the indexing
    freshness partition (``indexed_at``/``status``/``git_commit``/``branch``)
    byte-identical. Archiving an already-archived project is a precondition
    error (exit 1), not a silent ok:true.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    projects_file = cfab_dir / "knowledge" / "projects.json"

    try:
        with Transaction(cfab_dir, lock_files=[projects_file]) as txn:
            registry, entry = _load_registry_or_raise("archive-project", projects_file, project_id)
            if entry.get("archived", False):
                raise PreconditionError(
                    f"archive-project: project '{project_id}' is already archived",
                    details={"project_id": project_id, "archived": True},
                )

            now = now_utc()
            entry["archived"] = True
            entry["archived_at"] = now
            entry["updated_at"] = now
            txn.write_json(projects_file, registry)

    except Exception as exc:
        error_mapping.emit_mapped_error("archive-project", exc)

    env.success(
        "archive-project",
        statuses={project_id: "archived"},
        files_touched=[str(projects_file)],
    )


# ---------------------------------------------------------------------------
# unarchive-project
# ---------------------------------------------------------------------------


@click.command("unarchive-project")
@click.argument("project_id")
@click.pass_context
def unarchive_project(ctx: click.Context, project_id: str) -> None:
    """Unarchive a knowledge project (clears archived/archived_at).

    Unarchiving a project that is not currently archived is a precondition
    error (exit 1). A store whose entry has no ``archived`` key (a
    pre-refine store) reads as not-archived, so unarchiving it is also
    rejected as already-in-state.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    projects_file = cfab_dir / "knowledge" / "projects.json"

    try:
        with Transaction(cfab_dir, lock_files=[projects_file]) as txn:
            registry, entry = _load_registry_or_raise("unarchive-project", projects_file, project_id)
            if not entry.get("archived", False):
                raise PreconditionError(
                    f"unarchive-project: project '{project_id}' is not archived",
                    details={"project_id": project_id, "archived": False},
                )

            now = now_utc()
            entry["archived"] = False
            entry["archived_at"] = None
            entry["updated_at"] = now
            txn.write_json(projects_file, registry)

    except Exception as exc:
        error_mapping.emit_mapped_error("unarchive-project", exc)

    env.success(
        "unarchive-project",
        statuses={project_id: "active"},
        files_touched=[str(projects_file)],
    )


def _derive_id(folder: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "-", folder.lower())


def _check_id(project_id: str) -> None:
    if not is_safe_id(project_id):
        raise ValidationError(
            f"register-project: '{project_id}' is not a valid project id (letters, digits, '.', '_', '-'; "
            f"starting with a letter or digit; no '..'). Choose one with --id.",
            details={"reason": "invalid_id", "project_id": project_id},
        )


def _registered_as(registry: dict, directory: Path, cfg) -> str | None:
    from ... import project_resolver

    for other in registry.get("projects", []):
        if not isinstance(other, dict):
            continue
        resolved = project_resolver.resolve(other.get("id"), other, cfg)
        if resolved["path"] and os.path.realpath(resolved["path"]) == str(directory):
            return other.get("id")
    return None


@click.command("register-project")
@click.argument("path")
@click.option("--id", "project_id", default=None, help="Project id (default: derived from the folder name).")
@click.option("--name", "display_name", default=None, help="Display name (default: the folder name).")
@click.pass_context
def register_project(ctx: click.Context, path: str, project_id: str | None, display_name: str | None) -> None:
    """Register a git repository as a pending knowledge project, with its own exclusion list."""
    from ... import local_config, project_resolver
    from ...engine.path_migration import capture_git_remote
    from ...index_engine import repo, store

    verb = "register-project"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    registry_file = store.registry_path(cfab_dir)

    try:
        directory = Path(os.path.realpath(os.path.abspath(os.path.expanduser(path))))
        if not directory.is_dir():
            raise ValidationError(
                f"register-project: '{path}' is not an existing directory",
                details={"reason": "not_a_directory", "path": path},
            )
        if not repo.is_work_tree(directory):
            raise ValidationError(
                f"register-project: '{path}' is not inside a git work tree",
                details={"reason": "not_a_git_work_tree", "path": path},
            )
        folder = directory.name
        project_id = _derive_id(folder) if project_id is None else project_id
        _check_id(project_id)
        exclude, copied_from = store.machine_list_for_copy()
        cfg = local_config.load()
        branch = repo.branch_name(directory)
        remote = capture_git_remote(directory)

        with store.registry_lock(cfab_dir):
            registry = store.load_registry(cfab_dir) or {"projects": []}
            registry.setdefault("projects", [])
            if store.find_entry(registry, project_id) is not None:
                raise store.refuse(
                    "id_taken", f"register-project: the id '{project_id}' is already taken", project_id=project_id
                )
            existing = _registered_as(registry, directory, cfg)
            if existing is not None:
                raise store.refuse(
                    "already_registered",
                    f"register-project: this directory is already registered as '{existing}'",
                    registered_as=existing,
                )
            entry: dict[str, Any] = {
                "id": project_id,
                "display_name": display_name or folder,
                "path": folder,
                "branch": branch,
                "indexed_at": None,
                "status": "pending",
                "git_commit": None,
            }
            if remote:
                entry["git_remote"] = remote
            entry["index_config"] = {"exclude": list(exclude)}
            entry["updated_at"] = now_utc()
            registry["projects"].append(entry)
            with Transaction(cfab_dir) as txn:
                txn.write_json(registry_file, registry)
            store.code_map_dir(cfab_dir, project_id).mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    touched = [str(registry_file)]
    resolved = project_resolver.resolve(project_id, entry, local_config.load())
    resolves_via = resolved["source"]
    if resolved["path"] is None or os.path.realpath(resolved["path"]) != str(directory):
        try:
            local_config.update(
                lambda c: dataclasses.replace(c, overrides={**c.overrides, project_id: str(directory)})
            )
        except Exception as exc:
            env.error(
                verb,
                env.EC_IO,
                f"register-project: project '{project_id}' is registered, but it could not be made to resolve "
                f"({exc}). Run `cfab config override set {project_id} <dir>` to fix it.",
                exit_code=env.EXIT_IO,
            )
        touched.append(str(local_config.config_path()))
        resolves_via = "override"

    env.success(
        verb,
        statuses={project_id: "pending"},
        files_touched=touched,
        extra={
            "project_id": project_id,
            "folder": folder,
            "branch": branch,
            "resolves_via": resolves_via,
            "exclude_copied_from": copied_from,
            "exclude_count": len(exclude),
        },
    )
