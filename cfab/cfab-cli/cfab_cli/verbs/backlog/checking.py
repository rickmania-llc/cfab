"""Backlog checking commands: changes and record-check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import problem_place as pp
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...validation.errors import PreconditionError, ValidationError
from . import backlog_group
from .items import read_json_source, resolve_item_refs


@backlog_group.command("changes")
@click.argument("project_id")
@click.argument("item_refs", nargs=-1)
@click.pass_context
def changes_cmd(
    ctx: click.Context,
    project_id: str,
    item_refs: tuple[str, ...],
) -> None:
    """Classify code changes for open/planned (or named) items of a project."""
    verb = "backlog changes"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        bl.require_safe_project_id(project_id)
        if not bl.project_exists_for_read(cfab_dir, project_id):
            raise PreconditionError(
                f"Unknown project '{project_id}'",
                details={"reason": "unknown_project", "project_id": project_id},
            )
        loaded = bl.load_backlog(cfab_dir, project_id)
        if item_refs:
            resolved, _cache = resolve_item_refs(cfab_dir, item_refs)
            selected: list[dict[str, Any]] = []
            for pid, num in resolved:
                if pid != project_id:
                    raise PreconditionError(
                        f"Item '{bl.item_name(pid, num)}' does not belong to project '{project_id}'",
                        details={"reason": "wrong_project", "project_id": project_id, "item": bl.item_name(pid, num)},
                    )
                selected.append(loaded.items[num])
        else:
            selected = [
                item
                for num, item in sorted(loaded.items.items())
                if item.get("merged_into") is None and item.get("state") in ("open", "planned")
            ]
        data = pp.compute_backlog_changes(cfab_dir, project_id, selected)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, data)


@backlog_group.command("record-check")
@click.option("--checks-file", "checks_file", required=True, help="JSON file (or '-') with a list of check records.")
@click.option("--by", default="user")
@click.pass_context
def record_check_cmd(
    ctx: click.Context,
    checks_file: str,
    by: str,
) -> None:
    """Validate and apply one or more check records atomically across backlogs."""
    verb = "backlog record-check"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        raw_records = read_json_source(checks_file)
        if not isinstance(raw_records, list):
            raise ValidationError(
                f"{verb}: --checks-file must contain a JSON list",
                details={"reason": "bad_input"},
            )
        if not raw_records:
            env.success(verb, statuses={}, files_touched=[])
            return

        # Resolve all item refs and project repos BEFORE taking any lock, collecting every fault.
        projects = pp.registered_projects(cfab_dir)
        proj_by_id = {p.project_id: p for p in projects}
        repo_info: dict[str, tuple[Path | None, str]] = {}
        line_cache: dict[tuple[str, str, str], int | None] = {}
        commit_cache: dict[tuple[str, str], bool] = {}
        history_cache: dict[tuple[str, str, str], bool] = {}

        def _repo_for(pid: str) -> tuple[Path | None, str]:
            if pid not in repo_info:
                entry = proj_by_id.get(pid)
                proot = entry.root if entry is not None else None
                tl = pp.git_toplevel(proot) if (proot is not None and proot.is_dir()) else None
                sub = pp.subproject_prefix(proot, tl) if tl is not None else ""
                repo_info[pid] = (tl, sub)
            return repo_info[pid]

        all_faults: list[dict[str, Any]] = []
        resolved_records: list[tuple[str, int, dict[str, Any]]] = []
        loaded_cache: dict[str, bl.LoadedBacklog] = {}
        # Track projected impact/path across records targeting the same item in one batch.
        effective_impact: dict[tuple[str, int], str | None] = {}
        effective_place_path: dict[tuple[str, int], str | None] = {}

        for idx, rec in enumerate(raw_records):
            if not isinstance(rec, dict):
                all_faults.append({"index": idx, "item": None, "field": "", "message": "record must be an object"})
                continue
            ref = rec.get("item")
            if not isinstance(ref, str) or not ref.strip():
                all_faults.append({"index": idx, "item": None, "field": "item", "message": "missing item reference"})
                continue
            try:
                pairs, cache = resolve_item_refs(cfab_dir, (ref,))
            except PreconditionError as exc:
                all_faults.append({"index": idx, "item": ref, "field": "item", "message": exc.message})
                continue
            pid, num = pairs[0]
            if pid not in loaded_cache:
                loaded_cache[pid] = cache[pid]
            item = loaded_cache[pid].items[num]
            if item.get("merged_into") is not None:
                standing = bl.standing_number(loaded_cache[pid].items, num)
                all_faults.append({
                    "index": idx,
                    "item": ref,
                    "field": "item",
                    "message": f"item is merged into {bl.item_name(pid, standing)}",
                })
                continue

            tl, sub = _repo_for(pid)
            p_line_cache: dict[tuple[str, str], int | None] = {}
            p_commit_cache: dict[str, bool] = {}
            p_hist_cache: dict[tuple[str, str], bool] = {}
            # Reuse caches per project across records
            for (c_pid, c_sha), val in commit_cache.items():
                if c_pid == pid:
                    p_commit_cache[c_sha] = val
            for (l_pid, l_sha, l_path), val in line_cache.items():
                if l_pid == pid:
                    p_line_cache[(l_sha, l_path)] = val
            for (h_pid, h_sha, h_path), val in history_cache.items():
                if h_pid == pid:
                    p_hist_cache[(h_sha, h_path)] = val

            cur_place = item.get("place") if isinstance(item.get("place"), dict) else {}
            item_key = (pid, num)
            cur_imp = effective_impact.get(item_key, item.get("impact"))
            cur_path = effective_place_path.get(item_key, cur_place.get("path"))
            faults = bl.validate_check_record_standalone(
                rec,
                item_label=bl.item_name(pid, num),
                current_impact=cur_imp,
                current_place_path=cur_path,
                repo_toplevel=tl,
                sub_prefix=sub,
                line_cache=p_line_cache,
                commit_cache=p_commit_cache,
                history_cache=p_hist_cache,
            )
            for sha, val in p_commit_cache.items():
                commit_cache[(pid, sha)] = val
            for (sha, gp), val in p_line_cache.items():
                line_cache[(pid, sha, gp)] = val
            for (sha, gp), val in p_hist_cache.items():
                history_cache[(pid, sha, gp)] = val

            if faults:
                for f in faults:
                    all_faults.append({"index": idx, **f})
            else:
                resolved_records.append((pid, num, rec))
                if rec.get("result") == "impact_changed" and rec.get("impact") in bl.IMPACTS:
                    effective_impact[item_key] = rec["impact"]
                rec_place = rec.get("place")
                if (
                    rec.get("result") in ("still_there", "moved", "impact_changed")
                    and isinstance(rec_place, dict)
                    and "path" in rec_place
                ):
                    raw_p = rec_place["path"]
                    effective_place_path[item_key] = raw_p.strip() if isinstance(raw_p, str) and raw_p.strip() else None

        if all_faults:
            raise ValidationError(
                f"{verb}: {len(all_faults)} invalid check record(s)",
                details={"reason": "invalid_check_records", "faults": all_faults},
            )

        # Acquire locks for all affected projects in sorted order and apply atomically.
        stamp = now_utc()
        touched_projects = sorted({pid for pid, _, _ in resolved_records})
        lock_files = [bl.backlog_meta_path(cfab_dir, pid) for pid in touched_projects]
        statuses: dict[str, str] = {}
        files_touched: list[str] = []

        with Transaction(cfab_dir, lock_files=lock_files) as txn:
            fresh_by_proj = {pid: bl.load_backlog(cfab_dir, pid) for pid in touched_projects}
            dirty_by_proj: dict[str, dict[int, dict[str, Any]]] = {pid: {} for pid in touched_projects}
            for pid, num, rec in resolved_records:
                loaded = fresh_by_proj[pid]
                if num not in loaded.items:
                    raise PreconditionError(
                        f"Unknown backlog item: {bl.item_name(pid, num)}",
                        details={"reason": "unknown_item", "items": [bl.item_name(pid, num)]},
                    )
                item = loaded.items[num]
                bl._require_not_merged(pid, loaded.items, item)
                if rec.get("result") == "impact_changed" and rec.get("impact") == item.get("impact"):
                    raise ValidationError(
                        f"{verb}: impact for {bl.item_name(pid, num)} is already {rec.get('impact')!r}",
                        details={
                            "reason": "invalid_check_records",
                            "faults": [{
                                "item": bl.item_name(pid, num),
                                "field": "impact",
                                "message": f"impact is already {rec.get('impact')!r}",
                            }],
                        },
                    )
                bl.apply_check_record(item, rec, by=by, now=stamp)
                dirty_by_proj[pid][num] = item
                statuses[bl.item_name(pid, num)] = item["state"]
            for pid in touched_projects:
                loaded = fresh_by_proj[pid]
                meta = loaded.meta or bl.default_meta(pid, bl.allocate_next_number(None, loaded.items), stamp)
                meta["updated_at"] = stamp
                files_touched.extend(
                    bl.stage_backlog_writes(
                        txn,
                        cfab_dir,
                        pid,
                        meta,
                        dirty_by_proj[pid],
                        all_numbers=set(loaded.items.keys()),
                        now=stamp,
                    )
                )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=statuses, files_touched=files_touched)
