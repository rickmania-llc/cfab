"""Backlog Markdown export verb (`cfab backlog markdown`)."""

from __future__ import annotations

import getpass
import os
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import backlog_markdown as bmd
from ...engine import private_text as pt
from ...engine import problem_place as pp
from ...engine.transaction import atomic_write_text
from ...index_engine import repo as git_repo
from ...validation.errors import PreconditionError, ValidationError
from . import backlog_group
from .items import _parse_csv_enum, filter_backlog_views


def _read_git_config(repo_dir: Path | None, key: str) -> str | None:
    if repo_dir is None or not repo_dir.is_dir():
        return None
    try:
        completed = git_repo.run_git(repo_dir, ["config", "--get", key], ok_codes=(0,))
    except PreconditionError:
        return None
    raw = completed.stdout.decode("utf-8", errors="replace").strip() if isinstance(completed.stdout, bytes) else (completed.stdout or "").strip()
    return raw or None


def _collect_store_run_ids_and_plans(cfab_dir: Path) -> tuple[set[str], set[str]]:
    run_ids: set[str] = set()
    epic_features: set[str] = set()
    runs_dir = cfab_dir / "factory" / "runs"
    if runs_dir.is_dir():
        for p in runs_dir.iterdir():
            if p.is_dir() and not p.is_symlink():
                run_ids.add(p.name)
    epics_dir = cfab_dir / "planning" / "epics"
    if epics_dir.is_dir():
        for epic_dir in epics_dir.iterdir():
            if not epic_dir.is_dir() or epic_dir.is_symlink():
                continue
            feats_dir = epic_dir / "features"
            if not feats_dir.is_dir():
                continue
            for feat_dir in feats_dir.iterdir():
                if not feat_dir.is_dir() or feat_dir.is_symlink():
                    continue
                epic_features.add(f"{epic_dir.name}/{feat_dir.name}")
                fr_dir = feat_dir / "factory-runs"
                if fr_dir.is_dir():
                    for r in fr_dir.iterdir():
                        if r.is_dir() and not r.is_symlink():
                            run_ids.add(r.name)
    return run_ids, epic_features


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


@backlog_group.command("markdown")
@click.argument("project_id")
@click.option("--out", "out_path", required=True, help="Destination Markdown file outside the store.")
@click.option("--force", is_flag=True, help="Overwrite an existing --out file.")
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
        types_set = _parse_csv_enum(types_csv, bl.TYPES, "type")
        impacts_set = _parse_csv_enum(impacts_csv, bl.IMPACTS, "impact")
        if states_csv is None:
            states_set: set[str] | None = {"open", "planned"}
        elif states_csv.strip().lower() == "all":
            states_set = set(bl.STATES)
        else:
            states_set = _parse_csv_enum(states_csv, bl.STATES, "state")

        loaded = bl.load_backlog(cfab_dir, project_id)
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

        login_name = os.environ.get("USER") or os.environ.get("LOGNAME")
        if not login_name:
            try:
                login_name = getpass.getuser()
            except Exception:
                login_name = None
        try:
            host = socket.gethostname()
        except Exception:
            host = ""
        hostnames = [host] if host else []
        if "." in host:
            hostnames.append(host.split(".", 1)[0])

        git_name = _read_git_config(toplevel, "user.name")
        git_email = _read_git_config(toplevel, "user.email")
        run_ids, epic_features = _collect_store_run_ids_and_plans(cfab_dir)
        other_projects = {
            p.project_id: (str(p.root) if p.root is not None else None)
            for p in projects
            if p.project_id != project_id
        }
        store_real = str(cfab_dir.resolve())
        store_given = os.path.abspath(str(cfab_dir))
        extra_store_roots = [store_given] if store_given != store_real else []
        private_ctx = pt.PrivateTextContext(
            project_id=project_id,
            project_root=str(project_root) if project_root is not None else None,
            other_projects=other_projects,
            store_root=store_real,
            extra_store_roots=extra_store_roots,
            login_name=login_name,
            git_user_name=git_name,
            git_user_email=git_email,
            hostnames=hostnames,
            run_ids=run_ids,
            epic_features=epic_features,
        )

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
