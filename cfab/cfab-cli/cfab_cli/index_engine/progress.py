"""The state of a project's index, shared by the two read views; reads only, never locks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..validation.errors import PreconditionError
from . import repo, store
from .plan import Plan, build_plan, choose_plan_commit
from .units import Unit, child_nodes, form_units, is_done, ready_units, remaining, waiting_on

STABLE_READ_ATTEMPTS = 3


@dataclass
class Survey:
    project_id: str
    entry: dict
    status: Optional[str]
    run_state: Optional[dict]
    nodes: list[str]
    exclude_missing: bool
    config: Optional[store.EffectiveConfig] = None
    warnings: list[str] = field(default_factory=list)
    project_dir: Optional[Path] = None
    unresolved: Optional[PreconditionError] = None
    head: Optional[str] = None
    branch: Optional[str] = None
    plan_commit: Optional[str] = None
    plan_source: Optional[str] = None
    plan: Optional[Plan] = None
    plan_error: Optional[PreconditionError] = None
    documented: set[str] = field(default_factory=set)
    units: Optional[list[Unit]] = None
    on_baseline: Optional[bool] = None

    @property
    def state(self) -> Optional[str]:
        if self.status == "complete":
            return "complete"
        if self.exclude_missing:
            return None
        if self.run_state is None:
            return "needs_reset" if self.nodes else "needs_orientation"
        if self.plan is None:
            return None
        return "finalize" if self.documented >= set(self.plan.directories) else "units"

    def remaining_count(self) -> Optional[int]:
        return None if self.plan is None else len(self.plan) - len(self.documented)

    def ready(self) -> list[Unit]:
        if self.plan is None or self.units is None:
            return []
        return ready_units(self.units, self.plan, self.documented)


def _baseline_unavailable(project_id: str, commit: Optional[str]) -> PreconditionError:
    return store.refuse(
        "baseline_unavailable",
        f"The commit {commit} that '{project_id}' is planned at is not in its repository. "
        f"Restore it, or run `cfab index reset {project_id} --confirm`.",
        project_id=project_id,
        commit=commit,
    )


def survey(cfab_dir: Path, project_id: str, with_git_when_complete: bool = False) -> Survey:
    """Everything the views report about a project, computed fresh; only registration refuses."""
    entry = store.require_entry(cfab_dir, project_id)
    # Finalize commits the status before it removes the run state: read until the status holds still.
    # Pair the run state with the registry read taken after it, or orient's two renames can split them.
    for _ in range(STABLE_READ_ATTEMPTS):
        run_state = store.read_run_state(cfab_dir, project_id, attempts=store.REGISTRY_ATTEMPTS)
        again = store.require_entry(cfab_dir, project_id)
        held_still = again.get("status") == entry.get("status")
        entry = again
        if held_still:
            break
    status = entry.get("status")
    result = Survey(
        project_id=project_id,
        entry=entry,
        status=status,
        run_state=run_state,
        nodes=store.nodes_on_disk(cfab_dir, project_id),
        exclude_missing=run_state is not None and not store.has_stored_list(entry),
    )
    if status == "complete" and not with_git_when_complete:
        result.config = store.effective_config(entry, None)
        return result
    if result.exclude_missing:
        # The limits come from the entry alone; only the list is withheld.
        result.config = store.effective_config(entry, None)
        return result

    machine_list: Optional[list[str]] = None
    if not store.has_stored_list(entry):
        machine_list, result.warnings = store.machine_list_for_view()
    result.config = store.effective_config(entry, machine_list)

    try:
        result.project_dir = store.resolve_project_dir(entry)
    except PreconditionError as exc:
        result.unresolved = exc
        return result
    try:
        _plan_from_git(result, status, run_state, entry)
    except PreconditionError as exc:
        if (exc.details or {}).get("reason") != "git_failed":
            raise
        result.plan_error = exc
        result.plan = None
    return result


def _plan_from_git(result: Survey, status: Optional[str], run_state: Optional[dict], entry: dict) -> None:
    project_id = result.project_id
    result.head = repo.head_commit(result.project_dir)
    result.branch = repo.branch_name(result.project_dir)
    result.plan_commit, result.plan_source = choose_plan_commit(
        status, run_state, entry.get("git_commit"), lambda: result.head
    )
    if result.plan_commit is None:
        result.plan_error = store.refuse(
            "no_commit", f"The repository of '{project_id}' has no commit yet.", project_id=project_id
        )
        return
    if not repo.commit_exists(result.project_dir, result.plan_commit):
        result.plan_error = _baseline_unavailable(project_id, result.plan_commit)
        return
    if run_state is not None:
        result.on_baseline = result.head is not None and repo.is_ancestor(
            result.project_dir, result.plan_commit, result.head
        )
    result.plan = build_plan(
        repo.ls_tree(result.project_dir, result.plan_commit), result.plan_commit, result.config.exclude
    )
    result.documented = {d for d in result.nodes if d in result.plan.directories}
    result.units = form_units(result.plan, result.config.max_dirs, result.config.max_files)


def plan_totals(plan: Plan, documented: set[str]) -> dict:
    return {"total": len(plan), "documented": len(documented), "remaining": len(plan) - len(documented)}


def directory_totals(result: Survey) -> Optional[dict]:
    if result.plan is None:
        return None
    return plan_totals(result.plan, result.documented)


def unit_payload(result: Survey, unit: Unit, summary: bool) -> dict:
    """One unit as the views show it: what remains, deepest first, and what the worker must read."""
    plan = result.plan
    left = remaining(unit, result.documented)
    payload: dict = {
        "unit": unit.id,
        "roots": list(unit.roots),
        "directories_total": len(unit.members),
        "directory_count": len(left),
        "file_count": sum(len(plan.directories[d].files) for d in left),
    }
    if summary:
        payload["directories"] = [{"path": d} for d in left]
        return payload
    payload["directories"] = [{"path": d, "files": list(plan.directories[d].files)} for d in left]
    payload["child_nodes"] = child_nodes(unit, plan, result.documented)
    payload["orientation"] = (result.run_state or {}).get("orientation")
    return payload


def find_unit(result: Survey, unit_id: str) -> Optional[Unit]:
    for unit in result.units or []:
        if unit.id == unit_id:
            return unit
    return None


def unit_waiting_on(result: Survey, unit: Unit) -> list[str]:
    return [] if is_done(unit, result.documented) else waiting_on(unit, result.plan, result.documented)


REPORT_LIMIT = 20


def _problem(code: str, message: str, **fields) -> dict:
    return {"code": code, "message": message, **fields}


def _read_index_json(path: Path) -> Optional[dict]:
    """None when absent; a file that cannot be read as an object counts as one with no files."""
    import json

    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        # A commit moves index.json aside for an instant; that is not a file with no entries.
        return None
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def excluded_report(plan: Plan) -> list[dict]:
    return [
        {
            "pattern": e.pattern,
            "directories": e.directories,
            "files": e.files,
            "top_count": len(e.matched),
            "top": list(e.matched[:REPORT_LIMIT]),
        }
        for e in plan.excluded
    ]


def skipped_report(plan: Plan) -> list[dict]:
    return [
        {
            "reason": e.reason,
            "directories": e.directories,
            "files": e.files,
            "top_count": len(e.top),
            "top": list(e.top[:REPORT_LIMIT]),
        }
        for e in plan.skipped
    ]


def problems(cfab_dir: Path, result: Survey) -> list[dict]:
    """Every gap between the project and a whole index, in a fixed order."""
    from .plan import node_path

    pid = result.project_id
    found: list[dict] = []
    complete = result.status == "complete"
    if not complete:
        found.append(_problem("not_complete", f"Project '{pid}' is '{result.status}', not complete."))
    if result.plan is not None:
        missing = [d for d in result.plan.directories if d not in result.documented]
        if missing:
            found.append(_problem(
                "missing_nodes", f"{len(missing)} plan directories have no node.",
                count=len(missing), paths=missing[:REPORT_LIMIT],
            ))
    knowledge = store.project_dir(cfab_dir, pid)
    index = _read_index_json(knowledge / "index.json")
    if index is not None:
        listed = {f for f in store.listed_files(index) if isinstance(f, str) and f.startswith("code-map/")}
        on_disk = {node_path(d) for d in result.nodes}
        if listed != on_disk:
            found.append(_problem(
                "files_mismatch", "The code-map entries of index.json files differ from the nodes on disk.",
                missing_from_index=sorted(on_disk - listed)[:REPORT_LIMIT],
                not_on_disk=sorted(listed - on_disk)[:REPORT_LIMIT],
            ))
    if complete and result.run_state is not None:
        found.append(_problem(
            "run_state_present",
            f"A run-state file is left on a complete project; run `cfab index finalize {pid}` to clear it.",
        ))
    if complete:
        absent = [n for n in ("overview.md", "tech-stack.md", "index.json") if not (knowledge / n).is_file()]
        if absent:
            found.append(_problem("missing_artifact", "Finalize artifacts are missing.", files=absent))
    if result.state == "needs_reset":
        found.append(_problem(
            "nodes_without_run_state",
            f"Nodes exist but no run is in progress; run `cfab index reset {pid} --confirm`.",
        ))
    if result.exclude_missing:
        found.append(_problem(
            "exclude_list_missing",
            f"A run is in progress with no stored exclusion list; run `cfab index reset {pid} --confirm`.",
        ))
    elif result.plan is None:
        error = result.unresolved or result.plan_error
        cause = (error.details or {}).get("reason") if error is not None else "plan_unavailable"
        found.append(_problem(
            "plan_unavailable",
            error.message if error is not None else "The plan cannot be made on this machine.",
            cause=cause,
        ))
    return found


def progress_report(cfab_dir: Path, result: Survey) -> dict:
    """The data of ``index progress``."""
    knowledge = store.project_dir(cfab_dir, result.project_id)
    plan = result.plan
    run_state = result.run_state
    config = result.config
    found = problems(cfab_dir, result)
    if result.status == "complete":
        only_plan = [p["code"] for p in found] == ["plan_unavailable"]
        whole: Optional[bool] = True if not found else (None if only_plan else False)
    else:
        whole = False
    plan_dirs = set(plan.directories) if plan is not None else None
    units = result.units
    return {
        "project_id": result.project_id,
        "status": result.status,
        "state": result.state,
        "indexed_at": result.entry.get("indexed_at"),
        "git_commit": result.entry.get("git_commit"),
        "plan": {
            "available": plan is not None,
            "commit": result.plan_commit,
            "source": result.plan_source,
            "exclude_source": None if result.exclude_missing else config.exclude_source,
        },
        "directories": {
            "total": len(plan) if plan is not None else None,
            "documented": len(result.documented) if plan is not None else None,
            "remaining": result.remaining_count(),
            "extra_nodes": len([d for d in result.nodes if d not in plan_dirs]) if plan_dirs is not None else None,
        },
        "files_total": plan.files_total if plan is not None else None,
        "units": None if units is None else {
            "total": len(units),
            "remaining": len([u for u in units if not is_done(u, result.documented)]),
            "ready": len(result.ready()),
        },
        "finalize": {
            "done": result.status == "complete",
            "overview_md": (knowledge / "overview.md").is_file(),
            "tech_stack_md": (knowledge / "tech-stack.md").is_file(),
            "index_json": (knowledge / "index.json").is_file(),
        },
        "run": {
            "present": run_state is not None,
            "baseline_commit": (run_state or {}).get("baseline_commit"),
            "started_at": (run_state or {}).get("started_at"),
            "orientation_stored": bool((run_state or {}).get("orientation")),
        },
        "repository": {
            "resolved": result.project_dir is not None,
            "head": result.head,
            "branch": result.branch,
            "on_baseline": result.on_baseline,
        },
        "config": {
            "exclude": None if result.exclude_missing or config is None else list(config.exclude),
            "unit_max_dirs": config.max_dirs if config is not None else None,
            "unit_max_files": config.max_files if config is not None else None,
        },
        "excluded": excluded_report(plan) if plan is not None else None,
        "skipped": skipped_report(plan) if plan is not None else None,
        "warnings": list(result.warnings),
        "whole": whole,
        "problems": found,
    }
