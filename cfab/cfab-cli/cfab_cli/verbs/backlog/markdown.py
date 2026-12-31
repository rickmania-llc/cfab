"""Backlog Markdown export verb (`cfab backlog markdown`)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import backlog_markdown as bmd
from ...engine import problem_place as pp
from ...engine.backlog_rows import standing
from ...engine.private_context import private_context
from ...engine.transaction import atomic_write_text
from ...validation.errors import PreconditionError, ValidationError
from . import backlog_group
from .items import _parse_csv_enum, filter_backlog_views


def _check_out_path(cfab_dir: Path, out_raw: str, *, force: bool) -> Path:
    out = Path(os.path.abspath(out_raw))
    if not out.parent.is_dir():
        raise ValidationError(
            f"The --out directory does not exist: {out.parent}",
            details={"reason": "missing_parent", "out": str(out)},
        )
    store_real = cfab_dir.resolve()
    parent_real = out.parent.resolve()
    target_real = out.resolve()
    if parent_real.is_relative_to(store_real) or target_real.is_relative_to(store_real):
        raise ValidationError(
            "--out must not be inside the store",
            details={"reason": "out_in_store", "out": str(out)},
        )
    if out.exists() and not force:
        raise ValidationError(
            f"{out} already exists; pass --force to replace it",
            details={"reason": "file_exists", "out": str(out)},
        )
    return out


def _atomic_write_text(path: Path, text: str) -> None:
    atomic_write_text(path, text)


def _wanted_numbers(project_id: str, items: dict[int, dict[str, Any]], items_csv: str | None) -> set[int] | None:
    """The named items; a joined one stands for the item that holds it now."""
    if items_csv is None:
        return None
    names = [name.strip() for name in items_csv.split(",") if name.strip()]
    numbers = {name: standing(project_id, items, name) for name in names}
    if missing := [name for name, number in numbers.items() if number is None] or ([] if names else ["--items"]):
        raise PreconditionError(
            f"Unknown item(s) of '{project_id}': {', '.join(missing)}", details={"reason": "unknown_item", "items": missing}
        )
    return {number for number in numbers.values() if number is not None}


@backlog_group.command("markdown")
@click.argument("project_id")
@click.option("--out", "out_path", required=True, help="Destination Markdown file outside the store.")
@click.option("--force", is_flag=True, help="Overwrite an existing --out file.")
@click.option("--items", "items_csv", default=None, help="Only these items, such as shop-api-1,shop-api-3; without a filter.")
@click.option("--with-vulnerabilities", "with_vulnerabilities", is_flag=True, help="Include vulnerabilities and items with unsure type.")
@click.option("--type", "types_csv", default=None, help="Comma-separated types (bug, fix, vulnerability).")
@click.option("--impact", "impacts_csv", default=None, help="Comma-separated impacts (critical, high, medium, low).")
@click.option("--state", "states_csv", default=None, help="Comma-separated states or 'all' (default: open,planned).")
@click.option("--file", "file_filter", default=None, help="Filter by relative file or folder prefix.")
@click.option("--words", "words", default=None, help="Match items containing all given words.")
@click.option("--run", "run_id", default=None, help="Filter to items with a sighting from this run UUID.")
@click.option("--unchecked", is_flag=True, help="Only items without a last_check.")
@click.option("--maybe", "maybe_only", is_flag=True, help="Only items with maybe_same_as.")
@click.option("--merged", "merged_only", is_flag=True, help="Only merged items.")
@click.pass_context
def markdown_cmd(
    ctx: click.Context,
    project_id: str,
    out_path: str,
    force: bool,
    items_csv: str | None,
    with_vulnerabilities: bool,
    types_csv: str | None,
    impacts_csv: str | None,
    states_csv: str | None,
    file_filter: str | None,
    words: str | None,
    run_id: str | None,
    unchecked: bool,
    maybe_only: bool,
    merged_only: bool,
) -> None:
    """Render a project's backlog to a clean, privacy-scrubbed Markdown file."""
    verb = "backlog markdown"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        bl.require_safe_project_id(project_id)
        if not bl.project_exists_for_read(cfab_dir, project_id):
            raise PreconditionError(
                f"Unknown project '{project_id}'",
                details={"reason": "unknown_project", "project_id": project_id},
            )
        out = _check_out_path(cfab_dir, out_path, force=force)
        filters = (types_csv, impacts_csv, states_csv, file_filter, words, run_id, unchecked, maybe_only, merged_only)
        if items_csv is not None:
            if any(filters):
                raise ValidationError("--items goes with no filter", details={"reason": "bad_input"})
            states_csv = "all"
        types_set = _parse_csv_enum(types_csv, bl.TYPES, "type")
        impacts_set = _parse_csv_enum(impacts_csv, bl.IMPACTS, "impact")
        if states_csv is None:
            states_set: set[str] | None = {"open", "planned"}
        elif states_csv.strip().lower() == "all":
            states_set = set(bl.STATES)
        else:
            states_set = _parse_csv_enum(states_csv, bl.STATES, "state")

        loaded = bl.load_backlog(cfab_dir, project_id)
        wanted = _wanted_numbers(project_id, loaded.items, items_csv)
        views = filter_backlog_views(
            cfab_dir,
            {project_id: loaded},
            types=types_set,
            impacts=impacts_set,
            states=states_set,
            file_filter=file_filter,
            words=words,
            run_id=run_id,
            unchecked=unchecked,
            maybe_only=maybe_only,
            merged_only=merged_only,
        )

        if wanted is not None:
            views = [view for view in views if view.get("number") in wanted]

        # Exclude vulnerabilities and unsure-type items unless explicitly requested.
        explicit_vuln_type = types_set is not None and "vulnerability" in types_set
        included_items: list[dict[str, Any]] = []
        vulnerabilities_left_out = 0
        unsure_type_left_out = 0
        for view in views:
            raw_sure = view.get("type_sure")
            is_sure = True if raw_sure is None else (raw_sure is True)
            is_vuln = view.get("type") == "vulnerability"
            if not with_vulnerabilities:
                if not is_sure:
                    unsure_type_left_out += 1
                    continue
                if is_vuln and not explicit_vuln_type:
                    vulnerabilities_left_out += 1
                    continue
            included_items.append(view)

        projects = pp.registered_projects(cfab_dir)
        entry = next((p for p in projects if p.project_id == project_id), None)
        project_name = entry.name if entry is not None else project_id
        project_root = entry.root if entry is not None else None
        toplevel = pp.git_toplevel(project_root) if (project_root is not None and project_root.is_dir()) else None
        head_commit = pp.branch_tip(toplevel, "HEAD") if toplevel is not None else None

        private_ctx = private_context(cfab_dir, project_id)

        utc_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        markdown_text, warnings = bmd.render_backlog_markdown(
            project_id=project_id,
            project_name=project_name,
            items=included_items,
            utc_date=utc_date,
            head_commit=head_commit,
            private_ctx=private_ctx,
        )
        _atomic_write_text(out, markdown_text)

        by_impact = {imp: sum(1 for it in included_items if it.get("impact") == imp) for imp in bl.IMPACTS}
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(
        verb,
        {
            "path": str(out),
            "items": len(included_items),
            "by_impact": by_impact,
            "vulnerabilities_left_out": vulnerabilities_left_out,
            "unsure_type_left_out": unsure_type_left_out,
            "warnings": warnings,
        },
    )
