"""``cfab config`` — read and edit the machine-local config (project roots, path overrides, exclusion list).

The config lives outside the store (``local_config.config_path()``), so
nothing here ever writes under ``CFAB_DIR``; the store is only read to
check that an overridden project is registered.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
from pathlib import Path
from typing import Callable, Optional

import click

from .. import envelope as env
from .. import error_mapping, local_config, project_resolver
from ..config import CFAB_DIR
from ..index_engine.exclusions import normalize_patterns
from ..local_config import LocalConfig
from ..validation.errors import ValidationError


def _expanded(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path))


def _written_form(path: str) -> str:
    """Keep ``~`` and absolute spellings as typed; anchor a relative one to the cwd."""
    if path.startswith("~") or os.path.isabs(path):
        return path
    return os.path.abspath(path)


def _require_directory(path: str, field: str) -> None:
    if not Path(_expanded(path)).is_dir():
        raise ValidationError(
            f"{field} '{path}' is not an existing directory",
            details={field: path},
        )


def _require_clean(cfg: LocalConfig) -> None:
    # Saving a config that loaded with warnings would silently drop the bad fields.
    if cfg.warnings:
        raise ValidationError(
            "local.json has problems; fix or remove it before editing it through the CLI",
            details={"config_path": str(local_config.config_path()), "warnings": cfg.warnings},
        )


def _roots_view(cfg: LocalConfig) -> dict:
    return {"project_roots": cfg.project_roots, "overrides": cfg.overrides}


def _apply(
    verb: str,
    mutate: Callable[[LocalConfig], LocalConfig],
    describe: Callable[[LocalConfig], dict] = _roots_view,
) -> None:
    """Run a locked read-modify-write of local.json and emit the mutation envelope."""

    def _guarded(cfg: LocalConfig) -> LocalConfig:
        _require_clean(cfg)
        return mutate(cfg)

    try:
        updated = local_config.update(_guarded)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)
    path = str(local_config.config_path())
    env.success(verb, files_touched=[path], extra={"config_path": path, **describe(updated)})


def _excludes_view(cfg: LocalConfig) -> dict:
    # A file that loads with warnings shows the starter, which is what the views use then.
    if cfg.warnings:
        cfg = dataclasses.replace(cfg, index_excludes=None)
    patterns, source = local_config.effective_index_excludes(cfg)
    return {"source": source, "patterns": patterns}


def _apply_excludes(verb: str, mutate: Callable[[LocalConfig], LocalConfig]) -> None:
    _apply(verb, mutate, lambda cfg: {"index_excludes": _excludes_view(cfg)})


def _normalized(verb: str, patterns: tuple[str, ...]) -> list[str]:
    try:
        return normalize_patterns(patterns)
    except ValidationError as exc:
        error_mapping.emit_mapped_error(verb, exc)


def _find_root(roots: list[str], target: str) -> Optional[int]:
    for i, root in enumerate(roots):
        if root == target or _expanded(root) == _expanded(target):
            return i
    return None


def _reject_duplicates(roots: list[str]) -> None:
    seen: set[str] = set()
    for root in roots:
        key = _expanded(root)
        if key in seen:
            raise ValidationError(f"project root '{root}' is listed twice", details={"root": root})
        seen.add(key)


@click.group("config", cls=env.GatewayGroup)
def config_group() -> None:
    """Machine-local config: project roots and per-project path overrides (outside the store)."""


@config_group.command("show")
def config_show() -> None:
    """Show the config file path, roots (as written and expanded), overrides and load warnings."""
    cfg = local_config.load()
    path = local_config.config_path()
    payload = {
        "ok": True,
        "verb": "config show",
        "data": {
            "config_path": str(path),
            "exists": path.exists(),
            "project_roots": cfg.project_roots,
            "effective_roots": [str(r) for r in local_config.effective_roots(cfg)],
            "overrides": cfg.overrides,
            "warnings": cfg.warnings,
            "index_excludes": _excludes_view(cfg),
        },
    }
    sys.stdout.write(json.dumps(payload, indent=2))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)


@config_group.group("project-roots", cls=env.GatewayGroup)
def project_roots_group() -> None:
    """Edit the ordered list of directories that hold project repos."""


@project_roots_group.command("set")
@click.argument("dirs", nargs=-1)
def project_roots_set(dirs: tuple[str, ...]) -> None:
    """Replace the whole ordered root list (no arguments clears it)."""
    verb = "config project-roots set"
    roots = [_written_form(d) for d in dirs]
    try:
        for root in roots:
            _require_directory(root, "root")
        _reject_duplicates(roots)
    except ValidationError as exc:
        error_mapping.emit_mapped_error(verb, exc)
    _apply(verb, lambda cfg: dataclasses.replace(cfg, project_roots=roots))


@project_roots_group.command("add")
@click.argument("directory")
@click.option("--position", type=int, default=None, help="Insert at this index (default: append).")
def project_roots_add(directory: str, position: Optional[int]) -> None:
    """Add one root, appended or inserted at --position."""
    verb = "config project-roots add"
    root = _written_form(directory)
    try:
        _require_directory(root, "root")
    except ValidationError as exc:
        error_mapping.emit_mapped_error(verb, exc)

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        roots = list(cfg.project_roots)
        if _find_root(roots, root) is not None:
            raise ValidationError(f"project root '{root}' is already configured", details={"root": root})
        index = len(roots) if position is None else position
        if not 0 <= index <= len(roots):
            raise ValidationError(
                f"--position must be between 0 and {len(roots)}",
                details={"position": position, "project_roots": roots},
            )
        roots.insert(index, root)
        return dataclasses.replace(cfg, project_roots=roots)

    _apply(verb, _mutate)


@project_roots_group.command("remove")
@click.argument("directory")
def project_roots_remove(directory: str) -> None:
    """Remove one configured root."""
    root = _written_form(directory)

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        roots = list(cfg.project_roots)
        index = _find_root(roots, root)
        if index is None:
            raise ValidationError(
                f"project root '{directory}' is not configured",
                details={"root": directory, "project_roots": roots},
            )
        del roots[index]
        return dataclasses.replace(cfg, project_roots=roots)

    _apply("config project-roots remove", _mutate)


@config_group.group("override", cls=env.GatewayGroup)
def override_group() -> None:
    """Pin a project to an explicit directory on this machine."""


@override_group.command("set")
@click.argument("project_id")
@click.argument("abs_path")
@click.pass_context
def override_set(ctx: click.Context, project_id: str, abs_path: str) -> None:
    """Point PROJECT_ID at ABS_PATH (the project must be registered in this store)."""
    verb = "config override set"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    target = _expanded(abs_path)
    try:
        entries = project_resolver.read_project_entries(cfab_dir / "knowledge") or []
        available = [e.get("id") for e in entries]
        if project_id not in available:
            raise ValidationError(
                f"Project '{project_id}' not found in the knowledge registry.",
                details={"project_id": project_id, "available_projects": available},
            )
        _require_directory(target, "path")
    except ValidationError as exc:
        error_mapping.emit_mapped_error(verb, exc)

    _apply(verb, lambda cfg: dataclasses.replace(cfg, overrides={**cfg.overrides, project_id: target}))


@override_group.command("remove")
@click.argument("project_id")
def override_remove(project_id: str) -> None:
    """Drop PROJECT_ID's override so it resolves through the roots again."""

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        if project_id not in cfg.overrides:
            raise ValidationError(
                f"No override is set for project '{project_id}'",
                details={"project_id": project_id, "overrides": sorted(cfg.overrides)},
            )
        overrides = {k: v for k, v in cfg.overrides.items() if k != project_id}
        return dataclasses.replace(cfg, overrides=overrides)

    _apply("config override remove", _mutate)


@config_group.group("index-excludes", cls=env.GatewayGroup)
def index_excludes_group() -> None:
    """Edit this machine's exclusion list, the list new projects copy (default: the starter list)."""


@index_excludes_group.command("set")
@click.argument("patterns", nargs=-1)
def index_excludes_set(patterns: tuple[str, ...]) -> None:
    """Replace the machine list (no arguments: an empty list, so nothing is excluded)."""
    verb = "config index-excludes set"
    new = _normalized(verb, patterns)
    _apply_excludes(verb, lambda cfg: dataclasses.replace(cfg, index_excludes=new))


@index_excludes_group.command("add")
@click.argument("patterns", nargs=-1, required=True)
def index_excludes_add(patterns: tuple[str, ...]) -> None:
    """Add patterns at the end of the machine list."""
    verb = "config index-excludes add"
    new = _normalized(verb, patterns)

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        current, _ = local_config.effective_index_excludes(cfg)
        for pattern in new:
            if pattern in current:
                raise ValidationError(
                    f"'{pattern}' is already in the exclusion list",
                    details={"reason": "pattern_in_list", "pattern": pattern},
                )
            current.append(pattern)
        return dataclasses.replace(cfg, index_excludes=current)

    _apply_excludes(verb, _mutate)


@index_excludes_group.command("remove")
@click.argument("patterns", nargs=-1, required=True)
def index_excludes_remove(patterns: tuple[str, ...]) -> None:
    """Remove patterns from the machine list; any name can go, the starter's included."""
    verb = "config index-excludes remove"
    gone = _normalized(verb, patterns)

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        current, _ = local_config.effective_index_excludes(cfg)
        for pattern in gone:
            if pattern not in current:
                raise ValidationError(
                    f"'{pattern}' is not in the exclusion list",
                    details={"reason": "pattern_not_in_list", "pattern": pattern},
                )
            current.remove(pattern)
        return dataclasses.replace(cfg, index_excludes=current)

    _apply_excludes(verb, _mutate)


@index_excludes_group.command("reset")
def index_excludes_reset() -> None:
    """Drop this machine's own list, so the starter list applies again."""
    verb = "config index-excludes reset"

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        if cfg.index_excludes is None:
            raise ValidationError(
                "This machine has no exclusion list of its own; the starter list already applies",
                details={"reason": "no_machine_list"},
            )
        return dataclasses.replace(cfg, index_excludes=None)

    _apply_excludes(verb, _mutate)
