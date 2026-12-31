"""Plain backlog commands: list, show, add, change, dismiss, close, reopen, plan, merge, unmerge."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import click

from ... import envelope as env
from ... import error_mapping, project_resolver
from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import likeness as lk
from ...engine import problem_filing as pf
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...index_engine import repo as git_repo
from ...validation.errors import PreconditionError, ValidationError
from . import backlog_group


def read_text_source(path_arg: str) -> str:
    """Read UTF-8 text from stdin when *path_arg* is '-', else from disk."""
    if path_arg == "-":
        return sys.stdin.read()
    path = Path(path_arg)
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(f"Could not read file '{path_arg}': {exc}", details={"path": path_arg}) from exc


def text_option(plain: str | None, file_arg: str | None, option: str) -> str | None:
    """Take a text from its option or from its file, never from both."""
    if file_arg is None:
        return plain
    if plain is not None:
        raise ValidationError(f"Pass either --{option} or --{option}-file, not both", details={"option": option})
    return read_text_source(file_arg).strip() or None


def read_json_source(path_arg: str) -> Any:
    """Read and parse JSON from stdin ('-') or a file path."""
    raw = read_text_source(path_arg)
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ValidationError(f"Invalid JSON in '{path_arg}': {exc}", details={"path": path_arg}) from exc


def resolve_project_repo(cfab_dir: Path, project_id: str) -> Path | None:
    """Return the resolved local repository path for *project_id*, or None if unavailable."""
    resolved = project_resolver.resolve_from_store(cfab_dir / "knowledge", project_id)
    if resolved and resolved.get("exists") and resolved.get("path"):
        return Path(resolved["path"])
    return None


def resolve_commit_for_project(cfab_dir: Path, project_id: str, commit: str) -> tuple[str, bool]:
    """Verify hex commit syntax before Git, expand via Git when repo exists, else accept unchecked."""
    cleaned = commit.strip() if isinstance(commit, str) else ""
    if not bl.HEX_SHA_RE.match(cleaned):
        raise ValidationError(
            f"Invalid commit '{commit}': expected hexadecimal SHA",
            details={"reason": "unknown_commit", "commit": commit, "project_id": project_id},
        )
    repo_dir = resolve_project_repo(cfab_dir, project_id)
    if repo_dir is None:
        return cleaned.lower(), False
    try:
        if not git_repo.is_work_tree(repo_dir):
            return cleaned.lower(), False
        completed = git_repo.run_git(
            repo_dir, ["rev-parse", "--verify", "--quiet", f"{cleaned}^{{commit}}"], ok_codes=(0, 1, 128)
        )
    except PreconditionError:
        return cleaned.lower(), False
    if completed.returncode != 0:
        raise PreconditionError(
            f"Commit '{commit}' not found in project '{project_id}'",
            details={"reason": "unknown_commit", "commit": commit, "project_id": project_id},
        )
    out = completed.stdout
    full_sha = (out.decode("utf-8", errors="replace") if isinstance(out, bytes) else out).strip()
    return full_sha, True


def parse_feature_ref(cfab_dir: Path, feature_ref: str) -> dict[str, str]:
    """Validate '<epic>/<feature>' against planning/epics and return {'epic', 'feature'}."""
    if not isinstance(feature_ref, str) or "/" not in feature_ref:
        raise PreconditionError(
            f"Unknown feature '{feature_ref}': expected '<epic>/<feature>'",
            details={"reason": "unknown_feature", "feature": feature_ref},
        )
    epic, feature = feature_ref.split("/", 1)
    if not epic or not feature or "/" in feature or ".." in (epic, feature):
        raise PreconditionError(
            f"Unknown feature '{feature_ref}'",
            details={"reason": "unknown_feature", "feature": feature_ref},
        )
    feature_file = cfab_dir / "planning" / "epics" / epic / "features" / feature / "feature.json"
    if not feature_file.is_file():
        raise PreconditionError(
            f"Unknown feature '{feature_ref}'",
            details={"reason": "unknown_feature", "feature": feature_ref},
        )
    return {"epic": epic, "feature": feature}


def _build_uid_index(cfab_dir: Path, cache: dict[str, bl.LoadedBacklog]) -> dict[str, tuple[str, int]]:
    uid_map: dict[str, tuple[str, int]] = {}
    for pid in bl.backlog_project_ids(cfab_dir):
        if pid not in cache:
            cache[pid] = bl.load_backlog(cfab_dir, pid)
        for num, item in cache[pid].items.items():
            uid = item.get("uid")
            if isinstance(uid, str):
                uid_map[uid] = (pid, num)
    return uid_map


def resolve_item_refs(
    cfab_dir: Path,
    refs: tuple[str, ...] | list[str],
) -> tuple[list[tuple[str, int]], dict[str, bl.LoadedBacklog]]:
    """Resolve item names or UIDs across backlogs, reporting every missing ref at once."""
    cache: dict[str, bl.LoadedBacklog] = {}
    uid_map: dict[str, tuple[str, int]] | None = None
    resolved: list[tuple[str, int]] = []
    missing: list[str] = []

    for ref in refs:
        if bl.is_uid(ref):
            if uid_map is None:
                uid_map = _build_uid_index(cfab_dir, cache)
            found = uid_map.get(ref)
            if found is None:
                missing.append(ref)
            else:
                resolved.append(found)
            continue

        parsed = bl.parse_item_ref(ref)
        if parsed is None:
            missing.append(ref)
            continue
        pid, num = parsed
        if pid not in cache:
            cache[pid] = bl.load_backlog(cfab_dir, pid)
        if num not in cache[pid].items:
            missing.append(ref)
        else:
            resolved.append((pid, num))

    if missing:
        raise PreconditionError(
            f"Unknown backlog item(s): {', '.join(missing)}",
            details={"reason": "unknown_item", "items": missing},
        )
    return resolved, cache


def _parse_csv_enum(raw: str | None, allowed: tuple[str, ...], option_name: str, *, allow_all: bool = False) -> set[str] | None:
    if raw is None:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return None
    if allow_all and "all" in parts:
        return set(allowed)
    invalid = [p for p in parts if p not in allowed]
    if invalid:
        raise ValidationError(
            f"Invalid {option_name}: {', '.join(invalid)}",
            details={"option": option_name, "invalid": invalid, "allowed": list(allowed)},
        )
    return set(parts)


def compute_counts(items_by_proj: dict[str, bl.LoadedBacklog]) -> dict[str, Any]:
    """Count non-merged items by state, impact, and type across the loaded backlogs."""
    by_state = {s: 0 for s in bl.STATES}
    by_impact = {i: 0 for i in bl.IMPACTS}
    by_type = {t: 0 for t in bl.TYPES}
    total = 0
    merged = 0
    for loaded in items_by_proj.values():
        for item in loaded.items.values():
            if item.get("merged_into") is not None:
                merged += 1
                continue
            total += 1
            st = item.get("state")
            if st in by_state:
                by_state[st] += 1
            imp = item.get("impact")
            if imp in by_impact:
                by_impact[imp] += 1
            tp = item.get("type")
            if tp in by_type:
                by_type[tp] += 1
    return {
        "total": total,
        "merged": merged,
        "by_state": by_state,
        "by_impact": by_impact,
        "by_type": by_type,
    }


def _file_matches(item_path: str | None, file_filter: str) -> bool:
    if not item_path:
        return False
    norm_filter = file_filter.rstrip("/")
    return item_path == norm_filter or item_path.startswith(norm_filter + "/")


def _words_match(view: dict[str, Any], words: list[str]) -> bool:
    haystack_parts = [
        str(view.get("title") or ""),
        str(view.get("description") or ""),
        str(view.get("consequence") or ""),
    ]
    for s in view.get("sightings") or []:
        if isinstance(s, dict):
            haystack_parts.append(str(s.get("title") or ""))
            haystack_parts.append(str(s.get("description") or ""))
    haystack = "\n".join(haystack_parts).lower()
    return all(w in haystack for w in words)


def _run_matches(view: dict[str, Any], run_id: str) -> bool:
    for s in view.get("sightings") or []:
        if isinstance(s, dict):
            src = s.get("source")
            if isinstance(src, dict) and src.get("run_id") == run_id:
                return True
    return False


def list_row_from_view(view: dict[str, Any]) -> dict[str, Any]:
    sightings = view.get("sightings") or []
    run_ids = {
        s["source"]["run_id"]
        for s in sightings
        if isinstance(s, dict) and isinstance(s.get("source"), dict) and s["source"].get("run_id")
    }
    return {
        "item": view["item"],
        "project_id": view["project_id"],
        "number": view["number"],
        "uid": view["uid"],
        "type": view["type"],
        "type_sure": view.get("type_sure", True),
        "impact": view["impact"],
        "title": view["title"],
        "state": view["state"],
        "place": view.get("place"),
        "plan": view.get("plan"),
        "reopened": view["reopened"],
        "feature_missing": view["feature_missing"],
        "maybe_same_as": view.get("maybe_same_as", []),
        "merged_into": view.get("merged_into"),
        "last_check": view.get("last_check"),
        "sighting_count": len(sightings),
        "run_count": len(run_ids),
        "created_at": view.get("created_at"),
        "updated_at": view.get("updated_at"),
    }


def filter_backlog_views(
    cfab_dir: Path,
    loaded_map: dict[str, bl.LoadedBacklog],
    *,
    types: set[str] | None = None,
    impacts: set[str] | None = None,
    states: set[str] | None = None,
    file_filter: str | None = None,
    words: str | None = None,
    run_id: str | None = None,
    unchecked: bool = False,
    maybe_only: bool = False,
    merged_only: bool = False,
) -> list[dict[str, Any]]:
    """Filter items across loaded backlogs and sort by impact rank then item number."""
    effective_states = states if states is not None else {"open", "planned"}
    word_tokens = [w.lower() for w in words.split() if w.strip()] if words else []
    views: list[dict[str, Any]] = []

    for pid in sorted(loaded_map):
        loaded = loaded_map[pid]
        for num in sorted(loaded.items):
            item = loaded.items[num]
            is_merged = item.get("merged_into") is not None
            if merged_only and not is_merged:
                continue
            if not merged_only and is_merged:
                continue
            if item.get("state") not in effective_states:
                continue
            if types is not None and item.get("type") not in types:
                continue
            if impacts is not None and item.get("impact") not in impacts:
                continue
            view = bl.resolved_item_view(cfab_dir, pid, loaded.items, num)
            if file_filter and not _file_matches((view.get("place") or {}).get("path"), file_filter):
                continue
            if word_tokens and not _words_match(view, word_tokens):
                continue
            if run_id and not _run_matches(view, run_id):
                continue
            if unchecked and view.get("last_check") is not None:
                continue
            if maybe_only and not view.get("maybe_same_as"):
                continue
            views.append(view)

    views.sort(key=lambda v: (bl.IMPACT_RANK.get(v.get("impact", "low"), 99), v["number"], v["project_id"]))
    return views


def _texts_of(view: dict[str, Any]) -> dict[str, Any]:
    sources = [sighting.get("source") or {} for sighting in view.get("sightings") or []]
    senders = dict.fromkeys(source["name"] for source in sources if source.get("kind") == "person" and source.get("name"))
    return {"description": view.get("description") or "", "senders": list(senders)}


@backlog_group.command("list")
@click.argument("project_id", required=False)
@click.option("--all-projects", "all_projects", is_flag=True, default=False)
@click.option("--type", "item_type", default=None)
@click.option("--impact", default=None)
@click.option("--state", default=None)
@click.option("--file", "file_filter", default=None)
@click.option("--words", default=None)
@click.option("--run", "run_id", default=None)
@click.option("--unchecked", is_flag=True, default=False)
@click.option("--maybe", "maybe_only", is_flag=True, default=False)
@click.option("--merged", "merged_only", is_flag=True, default=False)
@click.option("--with-text", "with_text", is_flag=True, default=False, help="Also give each item's description and the people whose lists named it.")
@click.pass_context
def list_cmd(
    ctx: click.Context,
    project_id: str | None,
    all_projects: bool,
    item_type: str | None,
    impact: str | None,
    state: str | None,
    file_filter: str | None,
    words: str | None,
    run_id: str | None,
    unchecked: bool,
    maybe_only: bool,
    merged_only: bool,
    with_text: bool,
) -> None:
    """List backlog items for one project or across all projects."""
    verb = "backlog list"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        if all_projects and project_id:
            raise ValidationError("Pass either <project> or --all-projects, not both")
        if not all_projects and not project_id:
            if run_id:
                all_projects = True
            else:
                raise ValidationError("Pass <project> or --all-projects")

        types_set = _parse_csv_enum(item_type, bl.TYPES, "--type")
        impacts_set = _parse_csv_enum(impact, bl.IMPACTS, "--impact")
        states_set = _parse_csv_enum(state, bl.STATES, "--state", allow_all=True)

        loaded_map: dict[str, bl.LoadedBacklog] = {}
        if all_projects:
            all_ids = sorted(bl.registered_project_ids(cfab_dir) | set(bl.backlog_project_ids(cfab_dir)))
            for pid in all_ids:
                loaded_map[pid] = bl.load_backlog(cfab_dir, pid)
        else:
            assert project_id is not None
            if not bl.project_exists_for_read(cfab_dir, project_id):
                raise PreconditionError(
                    f"Unknown project '{project_id}'",
                    details={"reason": "unknown_project", "project_id": project_id},
                )
            loaded_map[project_id] = bl.load_backlog(cfab_dir, project_id)

        counts = compute_counts(loaded_map)
        views = filter_backlog_views(
            cfab_dir,
            loaded_map,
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
        rows = [{**list_row_from_view(v), **(_texts_of(v) if with_text else {})} for v in views]
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, {"counts": counts, "shown": len(rows), "items": rows})


@backlog_group.command("show")
@click.argument("item_refs", nargs=-1, required=True)
@click.pass_context
def show_cmd(ctx: click.Context, item_refs: tuple[str, ...]) -> None:
    """Show full details for one or more backlog items."""
    verb = "backlog show"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        resolved, cache = resolve_item_refs(cfab_dir, item_refs)
        views = [bl.resolved_item_view(cfab_dir, pid, cache[pid].items, num) for pid, num in resolved]
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, {"items": views})


def _roadmap_source_key(source: Any) -> tuple[str, str, str, str] | None:
    if not isinstance(source, dict) or source.get("kind") != "roadmap":
        return None
    epic = source.get("epic")
    roadmap = source.get("roadmap")
    doc = source.get("doc")
    entry = source.get("entry")
    if epic and roadmap and doc and entry:
        return (str(epic), str(roadmap), str(doc), str(entry))
    return None


def _existing_roadmap_keys(loaded: bl.LoadedBacklog) -> set[tuple[str, str, str, str]]:
    keys: set[tuple[str, str, str, str]] = set()
    for item in loaded.items.values():
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                key = _roadmap_source_key(s.get("source"))
                if key is not None:
                    keys.add(key)
    return keys


def _validate_add_entry(
    cfab_dir: Path,
    project_id: str,
    raw: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Validate one add entry before locking, expanding any commit via Git."""
    if not isinstance(raw, dict):
        raise ValidationError("Each item entry must be a JSON object")
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValidationError("Title cannot be empty", details={"reason": "empty_title"})
    item_type = raw.get("type")
    if item_type not in bl.TYPES:
        raise ValidationError(
            f"Invalid or missing type {item_type!r}",
            details={"field": "type", "value": item_type, "allowed": list(bl.TYPES)},
        )
    impact = raw.get("impact")
    if impact not in bl.IMPACTS:
        raise ValidationError(
            f"Invalid or missing impact {impact!r}",
            details={"field": "impact", "value": impact, "allowed": list(bl.IMPACTS)},
        )

    raw_place = raw.get("place")
    if raw_place is not None and not isinstance(raw_place, dict):
        raise ValidationError("place must be a JSON object or null", details={"field": "place"})
    raw_place = raw_place if isinstance(raw_place, dict) else {}
    path_val = bl.validate_place_path(raw_place.get("path"))
    raw_line = raw_place.get("line")
    if raw_line is not None and (isinstance(raw_line, bool) or not isinstance(raw_line, int) or raw_line < 1):
        raise ValidationError(
            f"Invalid place.line {raw_line!r}: must be a positive integer",
            details={"field": "place.line", "value": raw_line},
        )
    raw_symbol = raw_place.get("symbol")
    if raw_symbol is not None and not isinstance(raw_symbol, str):
        raise ValidationError(
            f"Invalid place.symbol {raw_symbol!r}: must be a string",
            details={"field": "place.symbol", "value": raw_symbol},
        )
    line_val = raw_line if path_val is not None else None
    symbol_val = raw_symbol if path_val is not None else None
    commit_val = raw_place.get("commit")
    commit_checked = True
    if commit_val is not None and str(commit_val).strip():
        commit_val, commit_checked = resolve_commit_for_project(cfab_dir, project_id, str(commit_val))
    else:
        commit_val = None

    place = {"path": path_val, "line": line_val, "symbol": symbol_val, "commit": commit_val}
    raw_source = raw.get("source")
    if raw_source is None:
        source: dict[str, Any] = {"kind": "person"}
    else:
        if not isinstance(raw_source, dict) or raw_source.get("kind") not in bl.SOURCE_KINDS:
            raise ValidationError(
                f"Invalid source {raw_source!r}",
                details={"field": "source", "allowed": list(bl.SOURCE_KINDS)},
            )
        source = raw_source
    raw_evidence = raw.get("evidence")
    if raw_evidence is None:
        evidence: list[dict[str, Any]] = []
    else:
        if not isinstance(raw_evidence, list) or any(not isinstance(ev, dict) for ev in raw_evidence):
            raise ValidationError("evidence must be a JSON list of objects", details={"field": "evidence"})
        evidence = raw_evidence

    return (
        {
            "title": title.strip(),
            "type": item_type,
            "type_sure": True,
            "impact": impact,
            "description": str(raw.get("description") or ""),
            "consequence": str(raw.get("consequence") or ""),
            "place": place,
            "source": source,
            "evidence": evidence,
        },
        commit_checked,
    )


@backlog_group.command("add")
@click.argument("project_id")
@click.option("--title", default=None)
@click.option("--type", "item_type", default=None)
@click.option("--impact", default=None)
@click.option("--description", default=None)
@click.option("--description-file", "description_file", default=None)
@click.option("--consequence", default=None)
@click.option("--file", "file_path", default=None)
@click.option("--line", type=int, default=None)
@click.option("--symbol", default=None)
@click.option("--commit", default=None)
@click.option("--items-file", "items_file", default=None)
@click.option("--as-new", "as_new", is_flag=True, default=False)
@click.option("--by", default="user")
@click.pass_context
def add_cmd(
    ctx: click.Context,
    project_id: str,
    title: str | None,
    item_type: str | None,
    impact: str | None,
    description: str | None,
    description_file: str | None,
    consequence: str | None,
    file_path: str | None,
    line: int | None,
    symbol: str | None,
    commit: str | None,
    items_file: str | None,
    as_new: bool,
    by: str,
) -> None:
    """Add one item or a batch of items to a project's backlog."""
    verb = "backlog add"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    summary = bl.empty_backlog_summary()
    touched: list[str] = []
    commit_checked = True

    try:
        bl.require_safe_project_id(project_id)
        if not bl.project_exists_for_add(cfab_dir, project_id):
            raise PreconditionError(
                f"Unknown project '{project_id}'",
                details={"reason": "unknown_project", "project_id": project_id},
            )

        raw_entries: list[dict[str, Any]]
        if items_file is not None:
            parsed = read_json_source(items_file)
            if not isinstance(parsed, list):
                raise ValidationError("--items-file must contain a JSON list")
            raw_entries = parsed
        else:
            if line is not None and line < 1:
                raise ValidationError(
                    f"Invalid --line {line!r}: must be a positive integer",
                    details={"field": "line", "value": line},
                )
            desc_text = read_text_source(description_file) if description_file is not None else (description or "")
            raw_entries = [{
                "title": title,
                "type": item_type,
                "impact": impact,
                "description": desc_text,
                "consequence": consequence or "",
                "place": {"path": file_path, "line": line, "symbol": symbol, "commit": commit},
                "source": {"kind": "person"},
                "evidence": [],
            }]

        validated: list[dict[str, Any]] = []
        for entry in raw_entries:
            spec, checked = _validate_add_entry(cfab_dir, project_id, entry)
            commit_checked = commit_checked and checked
            validated.append(spec)

        # Fail fast if existing backlog is unreadable or newer schema, and gather Git facts outside the lock.
        pre_loaded = bl.load_backlog(cfab_dir, project_id)

        if validated:
            stamp = now_utc()
            meta_file = bl.backlog_meta_path(cfab_dir, project_id)
            repo_dir = resolve_project_repo(cfab_dir, project_id)
            new_commits = {
                s["place"]["commit"]
                for s in validated
                if isinstance(s["place"].get("commit"), str) and s["place"]["commit"]
            }
            ren_cache: dict[tuple[str, str], dict[str, str]] = {}
            anc_cache: dict[tuple[str, str], bool | None] = {}
            pf.gather_git_facts_for_commits(repo_dir, pre_loaded, new_commits, ren_cache, anc_cache)

            for attempt in range(pf.MAX_LOCK_RETRIES + 1):
                attempt_summary = bl.empty_backlog_summary()
                attempt_touched: list[str] = []
                try:
                    with Transaction(cfab_dir, lock_files=[meta_file]) as txn:
                        loaded = bl.load_backlog(cfab_dir, project_id)
                        if attempt < pf.MAX_LOCK_RETRIES and pf.missing_git_facts_for_commits(
                            repo_dir, loaded, new_commits, ren_cache, anc_cache
                        ):
                            raise pf.RetryWithFreshFacts(project_id)

                        existing_rm = _existing_roadmap_keys(loaded)
                        next_num = bl.allocate_next_number(loaded.meta, loaded.items)
                        dirty: dict[int, dict[str, Any]] = {}

                        for spec in validated:
                            rm_key = _roadmap_source_key(spec["source"])
                            if rm_key is not None and rm_key in existing_rm:
                                attempt_summary["already_there"] += 1
                                continue
                            if rm_key is not None:
                                existing_rm.add(rm_key)

                            new_c = spec["place"].get("commit")
                            renames_by_commit: dict[str, dict[str, str]] = {}
                            if isinstance(new_c, str) and new_c:
                                for (old_c, nc), rmap in ren_cache.items():
                                    if nc == new_c:
                                        renames_by_commit[old_c] = rmap

                            decision = lk.match_against_items(
                                project_id, spec, loaded.items, renames_by_commit=renames_by_commit
                            )
                            if decision.outcome == "same" and not as_new and decision.target_number is not None:
                                target = loaded.items[decision.target_number]
                                fix_contained: bool | None = None
                                if target.get("state") == "fixed" and isinstance(new_c, str) and new_c:
                                    res = target.get("resolution")
                                    fix_c = res.get("commit") if isinstance(res, dict) else None
                                    if isinstance(fix_c, str) and fix_c:
                                        fix_contained = anc_cache.get((fix_c, new_c))
                                bl.record_sighting_on_item(
                                    project_id,
                                    target,
                                    spec,
                                    how=decision.how,
                                    source=spec["source"],
                                    by=by,
                                    now=stamp,
                                    summary=attempt_summary,
                                    fix_contained=fix_contained,
                                )
                                dirty[decision.target_number] = target
                                continue

                            maybe_nums = list(decision.maybe_numbers)
                            note_val: str | None = None
                            if as_new:
                                if decision.target_number is not None:
                                    note_val = f"filed as new (--as-new); like {bl.item_name(project_id, decision.target_number)}"
                                else:
                                    note_val = "filed as new (--as-new)"

                            sighting = {
                                "at": stamp,
                                "source": spec["source"],
                                "how": "filed",
                                "check": None,
                                "title": spec["title"],
                                "description": spec["description"],
                                "impact": spec["impact"],
                                "place": dict(spec["place"]),
                                "evidence": list(spec["evidence"]),
                            }
                            item = bl.make_item(
                                number=next_num,
                                title=spec["title"],
                                item_type=spec["type"],
                                impact=spec["impact"],
                                type_sure=True,
                                description=spec["description"],
                                consequence=spec["consequence"],
                                place=spec["place"],
                                maybe_same_as=maybe_nums,
                                sightings=[sighting],
                                by=by,
                                now=stamp,
                                note=note_val,
                            )
                            dirty[next_num] = item
                            loaded.items[next_num] = item
                            new_name = bl.item_name(project_id, next_num)
                            attempt_summary["filed"].append(new_name)
                            for m_num in maybe_nums:
                                attempt_summary["maybe"].append({"item": new_name, "same_as": bl.item_name(project_id, m_num)})
                            next_num += 1

                        if dirty:
                            meta_obj = dict(loaded.meta) if isinstance(loaded.meta, dict) else bl.default_meta(project_id, next_num, stamp)
                            meta_obj["next_number"] = next_num
                            attempt_touched = bl.stage_backlog_writes(
                                txn,
                                cfab_dir,
                                project_id,
                                meta_obj,
                                dirty,
                                all_numbers=set(loaded.items.keys()),
                                now=stamp,
                            )
                    summary = attempt_summary
                    touched = attempt_touched
                    break
                except pf.RetryWithFreshFacts:
                    fresh_ro = bl.load_backlog(cfab_dir, project_id)
                    pf.gather_git_facts_for_commits(repo_dir, fresh_ro, new_commits, ren_cache, anc_cache)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    extra: dict[str, Any] = {"backlog": summary}
    if not commit_checked:
        extra["commit_checked"] = False
    env.success(verb, statuses={name: "filed" for name in summary["filed"]}, files_touched=touched, extra=extra)


def _run_multi_item_mutation(
    cfab_dir: Path,
    item_refs: tuple[str, ...],
    mutate_fn,
    *,
    now: str,
) -> tuple[dict[str, str], list[str]]:
    """Apply *mutate_fn(pid, num, loaded, item)* atomically across one or more projects."""
    resolved, _ = resolve_item_refs(cfab_dir, item_refs)
    project_ids = sorted({pid for pid, _ in resolved})
    lock_files = [bl.backlog_meta_path(cfab_dir, pid) for pid in project_ids]
    statuses: dict[str, str] = {}
    touched: list[str] = []

    with Transaction(cfab_dir, lock_files=lock_files) as txn:
        loaded_by_proj = {pid: bl.load_backlog(cfab_dir, pid) for pid in project_ids}
        dirty_by_proj: dict[str, dict[int, dict[str, Any]]] = {pid: {} for pid in project_ids}

        for pid, num in resolved:
            loaded = loaded_by_proj[pid]
            if num not in loaded.items:
                raise PreconditionError(
                    f"Unknown backlog item: {bl.item_name(pid, num)}",
                    details={"reason": "unknown_item", "items": [bl.item_name(pid, num)]},
                )
            item = loaded.items[num]
            try:
                changed, label = mutate_fn(pid, num, loaded, item)
            except PreconditionError as exc:
                # Of several items the refusal has to say which one it means.
                if len(resolved) == 1 or bl.item_name(pid, num) in exc.message:
                    raise
                raise PreconditionError(
                    f"{bl.item_name(pid, num)}: {exc.message}", details={**exc.details, "item": bl.item_name(pid, num)}
                ) from exc
            statuses[bl.item_name(pid, num)] = label if changed else "unchanged"
            if changed:
                dirty_by_proj[pid][num] = item

        for pid in project_ids:
            dirty = dirty_by_proj[pid]
            if dirty:
                loaded = loaded_by_proj[pid]
                touched.extend(
                    bl.stage_backlog_writes(
                        txn,
                        cfab_dir,
                        pid,
                        loaded.meta,
                        dirty,
                        all_numbers=set(loaded.items.keys()),
                        now=now,
                    )
                )

    return statuses, touched


@backlog_group.command("change")
@click.argument("item_refs", nargs=-1, required=True)
@click.option("--title", default=None)
@click.option("--type", "item_type", default=None)
@click.option("--impact", default=None)
@click.option("--description", default=None)
@click.option("--description-file", "description_file", default=None)
@click.option("--consequence", default=None)
@click.option("--file", "file_path", default=None)
@click.option("--line", type=int, default=None)
@click.option("--symbol", default=None)
@click.option("--commit", default=None)
@click.option("--not-same-as", "not_same_as", multiple=True)
@click.option("--by", default="user")
@click.pass_context
def change_cmd(
    ctx: click.Context,
    item_refs: tuple[str, ...],
    title: str | None,
    item_type: str | None,
    impact: str | None,
    description: str | None,
    description_file: str | None,
    consequence: str | None,
    file_path: str | None,
    line: int | None,
    symbol: str | None,
    commit: str | None,
    not_same_as: tuple[str, ...],
    by: str,
) -> None:
    """Update fields or clear maybe_same_as on one or more backlog items."""
    verb = "backlog change"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    commit_checked = True
    try:
        desc_val = read_text_source(description_file) if description_file is not None else description
        if file_path is not None:
            bl.validate_place_path(file_path)
        if line is not None and line < 1:
            raise ValidationError(
                f"Invalid --line {line!r}: must be a positive integer",
                details={"field": "line", "value": line},
            )
        resolved, _ = resolve_item_refs(cfab_dir, item_refs)

        # Resolve commits per project before taking any locks.
        resolved_commits: dict[str, str] = {}
        if commit is not None:
            for pid in sorted({p for p, _ in resolved}):
                sha, checked = resolve_commit_for_project(cfab_dir, pid, commit)
                resolved_commits[pid] = sha
                commit_checked = commit_checked and checked

        not_same_nums_by_proj: dict[str, list[int]] = {}
        if not_same_as:
            nsa_resolved, _ = resolve_item_refs(cfab_dir, not_same_as)
            for pid, num in nsa_resolved:
                not_same_nums_by_proj.setdefault(pid, []).append(num)

        stamp = now_utc()

        def mutate(pid: str, num: int, loaded: bl.LoadedBacklog, item: dict[str, Any]) -> tuple[bool, str]:
            bl._require_not_merged(pid, loaded.items, item)
            place_updates: dict[str, Any] = {}
            if file_path is not None:
                place_updates["path"] = file_path
            if line is not None:
                place_updates["line"] = line
            if symbol is not None:
                place_updates["symbol"] = symbol
            if pid in resolved_commits:
                place_updates["commit"] = resolved_commits[pid]
            given = not_same_nums_by_proj.get(pid) or []
            joined = [m for m in item.get("maybe_same_as") or [] if bl.standing_number(loaded.items, m) in given]
            changed = bl.change_item(
                item,
                title=title,
                item_type=item_type,
                impact=impact,
                description=desc_val,
                consequence=consequence,
                place_updates=place_updates or None,
                not_same_as=[*given, *joined],
                by=by,
                now=stamp,
            )
            return changed, "changed"

        statuses, touched = _run_multi_item_mutation(cfab_dir, item_refs, mutate, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    extra = {"commit_checked": False} if not commit_checked else None
    env.success(verb, statuses=statuses, files_touched=touched, extra=extra)


@backlog_group.command("dismiss")
@click.argument("item_refs", nargs=-1, required=True)
@click.option("--reason", default=None)
@click.option("--reason-file", "reason_file", default=None)
@click.option("--by", default="user")
@click.pass_context
def dismiss_cmd(
    ctx: click.Context, item_refs: tuple[str, ...], reason: str | None, reason_file: str | None, by: str
) -> None:
    """Dismiss one or more open or planned backlog items."""
    verb = "backlog dismiss"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        reason = text_option(reason, reason_file, "reason")
        if reason is None or not reason.strip():
            raise ValidationError("Dismiss reason cannot be empty", details={"reason": "reason_missing"})
        stamp = now_utc()

        def mutate(pid: str, num: int, loaded: bl.LoadedBacklog, item: dict[str, Any]) -> tuple[bool, str]:
            bl._require_not_merged(pid, loaded.items, item)
            changed = bl.dismiss_item(item, reason=reason, by=by, now=stamp)
            return changed, "dismissed"

        statuses, touched = _run_multi_item_mutation(cfab_dir, item_refs, mutate, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=statuses, files_touched=touched)


@backlog_group.command("close")
@click.argument("item_refs", nargs=-1, required=True)
@click.option("--commit", default=None)
@click.option("--feature", default=None)
@click.option("--note", default=None)
@click.option("--note-file", "note_file", default=None)
@click.option("--by", default="user")
@click.pass_context
def close_cmd(
    ctx: click.Context,
    item_refs: tuple[str, ...],
    commit: str | None,
    feature: str | None,
    note: str | None,
    note_file: str | None,
    by: str,
) -> None:
    """Close one or more items as fixed with a commit, a feature or a note that says how."""
    verb = "backlog close"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    commit_checked = True
    try:
        note = text_option(note, note_file, "note")
        if commit is None and feature is None and not (note or "").strip():
            raise ValidationError("close requires --commit, --feature or --note")
        feature_obj = parse_feature_ref(cfab_dir, feature) if feature is not None else None
        resolved, _ = resolve_item_refs(cfab_dir, item_refs)

        resolved_commits: dict[str, str | None] = {}
        if commit is not None:
            for pid in sorted({p for p, _ in resolved}):
                sha, checked = resolve_commit_for_project(cfab_dir, pid, commit)
                resolved_commits[pid] = sha
                commit_checked = commit_checked and checked

        stamp = now_utc()

        def mutate(pid: str, num: int, loaded: bl.LoadedBacklog, item: dict[str, Any]) -> tuple[bool, str]:
            bl._require_not_merged(pid, loaded.items, item)
            changed = bl.close_item(
                item,
                commit=resolved_commits.get(pid),
                feature=feature_obj,
                by=by,
                note=note,
                now=stamp,
            )
            return changed, "fixed"

        statuses, touched = _run_multi_item_mutation(cfab_dir, item_refs, mutate, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    extra = {"commit_checked": False} if not commit_checked else None
    env.success(verb, statuses=statuses, files_touched=touched, extra=extra)


@backlog_group.command("reopen")
@click.argument("item_refs", nargs=-1, required=True)
@click.option("--note", default=None)
@click.option("--note-file", "note_file", default=None)
@click.option("--by", default="user")
@click.pass_context
def reopen_cmd(
    ctx: click.Context, item_refs: tuple[str, ...], note: str | None, note_file: str | None, by: str
) -> None:
    """Reopen one or more fixed, dismissed, or planned backlog items."""
    verb = "backlog reopen"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        note = text_option(note, note_file, "note")
        stamp = now_utc()

        def mutate(pid: str, num: int, loaded: bl.LoadedBacklog, item: dict[str, Any]) -> tuple[bool, str]:
            bl._require_not_merged(pid, loaded.items, item)
            changed = bl.reopen_item(item, by=by, note=note, now=stamp, found_again=False)
            return changed, "open"

        statuses, touched = _run_multi_item_mutation(cfab_dir, item_refs, mutate, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=statuses, files_touched=touched)


@backlog_group.command("plan")
@click.argument("item_refs", nargs=-1, required=True)
@click.option("--feature", required=True)
@click.option("--by", default="user")
@click.pass_context
def plan_cmd(ctx: click.Context, item_refs: tuple[str, ...], feature: str, by: str) -> None:
    """Mark one or more open backlog items as planned for a feature."""
    verb = "backlog plan"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        feature_obj = parse_feature_ref(cfab_dir, feature)
        stamp = now_utc()

        def mutate(pid: str, num: int, loaded: bl.LoadedBacklog, item: dict[str, Any]) -> tuple[bool, str]:
            bl._require_not_merged(pid, loaded.items, item)
            changed = bl.plan_item(item, feature_obj["epic"], feature_obj["feature"], by=by, now=stamp)
            return changed, "planned"

        statuses, touched = _run_multi_item_mutation(cfab_dir, item_refs, mutate, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=statuses, files_touched=touched)


@backlog_group.command("merge")
@click.argument("source_ref")
@click.option("--into", "target_ref", required=True)
@click.option("--by", default="user")
@click.pass_context
def merge_cmd(ctx: click.Context, source_ref: str, target_ref: str, by: str) -> None:
    """Join one backlog item into another item of the same project."""
    verb = "backlog merge"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    impact_notice: dict[str, Any] | None = None
    touched: list[str] = []
    statuses: dict[str, str] = {}

    try:
        resolved, _ = resolve_item_refs(cfab_dir, (source_ref, target_ref))
        (src_pid, src_num), (dst_pid, dst_num) = resolved
        if src_pid != dst_pid:
            raise PreconditionError(
                f"Cannot merge items from different projects ('{src_pid}' and '{dst_pid}')",
                details={"reason": "different_projects", "source_project": src_pid, "target_project": dst_pid},
            )
        stamp = now_utc()
        meta_file = bl.backlog_meta_path(cfab_dir, src_pid)
        with Transaction(cfab_dir, lock_files=[meta_file]) as txn:
            loaded = bl.load_backlog(cfab_dir, src_pid)
            src_item = loaded.items[src_num]
            dst_item = loaded.items[dst_num]
            if dst_item.get("merged_into") is not None:
                standing = bl.standing_number(loaded.items, dst_num)
                if standing == src_num:
                    raise PreconditionError(
                        f"Cannot merge {bl.item_name(src_pid, src_num)} into {bl.item_name(src_pid, dst_num)}: would create a cycle",
                        details={"reason": "invalid_merge"},
                    )
                raise PreconditionError(
                    f"Target item {bl.item_name(src_pid, dst_num)} is already merged into {bl.item_name(src_pid, standing)}",
                    details={
                        "reason": "item_is_merged",
                        "item": bl.item_name(src_pid, dst_num),
                        "merged_into": bl.item_name(src_pid, standing),
                    },
                )
            changed = bl.join_items(src_item, dst_item, by=by, now=stamp)
            src_imp = src_item.get("impact", "low")
            dst_imp = dst_item.get("impact", "low")
            if bl.IMPACT_RANK.get(src_imp, 99) < bl.IMPACT_RANK.get(dst_imp, 99):
                impact_notice = {
                    "source": bl.item_name(src_pid, src_num),
                    "source_impact": src_imp,
                    "target": bl.item_name(src_pid, dst_num),
                    "target_impact": dst_imp,
                }
            statuses = {
                bl.item_name(src_pid, src_num): "merged" if changed else "unchanged",
                bl.item_name(src_pid, dst_num): "target" if changed else "unchanged",
            }
            if changed:
                touched = bl.stage_backlog_writes(
                    txn,
                    cfab_dir,
                    src_pid,
                    loaded.meta,
                    {src_num: src_item, dst_num: dst_item},
                    all_numbers=set(loaded.items.keys()),
                    now=stamp,
                )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    extra = {"impact_notice": impact_notice} if impact_notice else None
    env.success(verb, statuses=statuses, files_touched=touched, extra=extra)


@backlog_group.command("unmerge")
@click.argument("source_ref")
@click.option("--by", default="user")
@click.pass_context
def unmerge_cmd(ctx: click.Context, source_ref: str, by: str) -> None:
    """Undo a previous merge on a backlog item."""
    verb = "backlog unmerge"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    touched: list[str] = []
    statuses: dict[str, str] = {}

    try:
        (src_pid, src_num), = resolve_item_refs(cfab_dir, (source_ref,))[0]
        stamp = now_utc()
        meta_file = bl.backlog_meta_path(cfab_dir, src_pid)
        with Transaction(cfab_dir, lock_files=[meta_file]) as txn:
            loaded = bl.load_backlog(cfab_dir, src_pid)
            src_item = loaded.items[src_num]
            prev_target_num = src_item.get("merged_into")
            valid_prev = isinstance(prev_target_num, int) and not isinstance(prev_target_num, bool)
            target_item = loaded.items.get(prev_target_num) if valid_prev else None
            changed = bl.unmerge_item(src_item, target_item, by=by, now=stamp)
            statuses = {bl.item_name(src_pid, src_num): "unmerged" if changed else "unchanged"}
            if changed:
                dirty = {src_num: src_item}
                if target_item is not None and valid_prev:
                    dirty[prev_target_num] = target_item
                touched = bl.stage_backlog_writes(
                    txn,
                    cfab_dir,
                    src_pid,
                    loaded.meta,
                    dirty,
                    all_numbers=set(loaded.items.keys()),
                    now=stamp,
                )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=statuses, files_touched=touched)
