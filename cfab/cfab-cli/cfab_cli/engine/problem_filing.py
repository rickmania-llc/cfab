"""Convert factory run findings into backlog items with Reading 1 lock-retry filing."""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from ..index_engine import repo as git_repo
from ..validation.errors import PreconditionError
from . import backlog as bl
from . import likeness as lk
from . import problem_place as pp
from .hooks import now_utc
from .transaction import Transaction

SUPPORTED_FINDINGS_VERSIONS = (1, 2)
MAX_LOCK_RETRIES = 5
PRIORITY_IMPACT: dict[str, str] = {"P0": "high", "P1": "medium", "P2": "low"}
VALID_DISPOSITIONS: tuple[str, ...] = ("approved", "changes-requested", "blocked")

_DIFF_PROJECT_RE = re.compile(r"(?m)^-\s+\*\*Project:\*\*\s+`?([^`\n]+?)`?\s*$")
_CHECK_TITLE_RE = re.compile(r"^\s*(lint|type_check|unit_tests)\s*:", re.IGNORECASE)


class RetryWithFreshFacts(Exception):
    """Internal control flow to release locks and gather missing Git facts before retrying."""


@dataclass
class PreparedProblem:
    project_id: str
    finding_id: str
    title: str
    description: str
    consequence: str
    item_type: str
    type_sure: bool
    impact: str
    check: str | None
    place: dict[str, Any]
    evidence: list[dict[str, Any]]
    source: dict[str, Any]
    last_check: dict[str, Any] | None
    compared: dict[str, Any] | None = None
    known: dict[str, Any] | None = None


@dataclass
class PreparedRunFiling:
    run_id: str
    run_project_id: str | None
    problems_by_project: dict[str, list[PreparedProblem]] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=bl.empty_backlog_summary)
    unreadable_projects: dict[str, str] = field(default_factory=dict)
    pre_snapshots: dict[str, tuple[str | None, int]] = field(default_factory=dict)
    renames_by_project: dict[str, dict[tuple[str, str], dict[str, str]]] = field(default_factory=dict)
    ancestry_by_project: dict[str, dict[tuple[str, str], bool | None]] = field(default_factory=dict)
    project_repos: dict[str, Path | None] = field(default_factory=dict)


def parse_diff_project_folder(diff_path: Path) -> str | None:
    """Extract the repository path/folder name from DIFF.md's `- **Project:**` line."""
    if not diff_path.is_file():
        return None
    try:
        text = diff_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _DIFF_PROJECT_RE.search(text)
    if not match:
        return None
    return match.group(1).strip()


def match_project_from_diff_path(projects: list[pp.ProjectEntry], diff_proj_raw: str | None) -> str | None:
    """Match a DIFF.md project path against registered projects by full path or folder basename."""
    if not diff_proj_raw:
        return None
    cleaned = diff_proj_raw.strip().rstrip("/")
    if not cleaned:
        return None
    by_id = {p.project_id: p for p in projects}
    if cleaned in by_id:
        return cleaned
    abs_target = Path(os.path.abspath(os.path.expanduser(cleaned)))
    for p in projects:
        if p.root is not None and p.root == abs_target:
            return p.project_id
    base = Path(cleaned).name
    if base in by_id:
        return base
    for p in projects:
        if p.root is not None and p.root.name == base:
            return p.project_id
    return None


def _read_json_optional_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def clean_text_paths(
    text: str,
    *,
    worktree_prefixes: list[str],
    project_root: Path | None,
    toplevel: Path | None,
    projects: list[pp.ProjectEntry],
    target_project_id: str | None,
) -> str:
    """Strip run worktree/project prefixes and rewrite other registered project paths as '<id>:<rel>'."""
    if not text:
        return text

    replacements: list[tuple[str, str]] = []

    # Other registered projects -> '<id>:'
    for p in projects:
        if p.root is None:
            continue
        root_str = str(p.root).rstrip("/")
        if p.project_id == target_project_id:
            replacements.append((root_str + "/", ""))
        else:
            replacements.append((root_str + "/", f"{p.project_id}:"))

    # Worktree and neighbour prefixes -> relative to repo (or subproject)
    for wt in worktree_prefixes:
        wt_clean = wt.rstrip("/")
        if wt_clean:
            replacements.append((wt_clean + "/", ""))

    if project_root is not None:
        pr_str = str(project_root).rstrip("/")
        if pr_str:
            replacements.append((pr_str + "/", ""))
    if toplevel is not None:
        tl_str = str(toplevel).rstrip("/")
        if tl_str:
            replacements.append((tl_str + "/", ""))

    # Longest prefix first so nested subprojects match before parent directories.
    seen: set[str] = set()
    ordered: list[tuple[str, str]] = []
    for src, dst in sorted(replacements, key=lambda pair: len(pair[0]), reverse=True):
        if src not in seen:
            seen.add(src)
            ordered.append((src, dst))

    out = text
    for src, dst in ordered:
        if src in out:
            out = out.replace(src, dst)
    return out


def clean_evidence_list(
    evidence: list[Any] | None,
    *,
    worktree_prefixes: list[str],
    project_root: Path | None,
    toplevel: Path | None,
    projects: list[pp.ProjectEntry],
    target_project_id: str | None,
) -> list[dict[str, Any]]:
    """Clean paths in evidence refs/notes and drop refs that point into scratch folders."""
    cleaned_list: list[dict[str, Any]] = []
    for entry in evidence or []:
        if not isinstance(entry, dict):
            continue
        item = copy.deepcopy(entry)
        if "note" in item and isinstance(item["note"], str):
            item["note"] = clean_text_paths(
                item["note"],
                worktree_prefixes=worktree_prefixes,
                project_root=project_root,
                toplevel=toplevel,
                projects=projects,
                target_project_id=target_project_id,
            )
        if "ref" in item and isinstance(item["ref"], str):
            raw_ref = item["ref"].strip()
            cleaned_ref = clean_text_paths(
                raw_ref,
                worktree_prefixes=worktree_prefixes,
                project_root=project_root,
                toplevel=toplevel,
                projects=projects,
                target_project_id=target_project_id,
            )
            if pp.is_scratch_or_traversal(cleaned_ref):
                item["ref"] = None
            else:
                item["ref"] = cleaned_ref
        if "output" in item and isinstance(item["output"], str):
            item["output"] = clean_text_paths(
                item["output"],
                worktree_prefixes=worktree_prefixes,
                project_root=project_root,
                toplevel=toplevel,
                projects=projects,
                target_project_id=target_project_id,
            )
        cleaned_list.append(item)
    return cleaned_list


def _infer_check_name(item: Mapping[str, Any]) -> str | None:
    if item.get("kind") != "check_failure":
        return None
    title = str(item.get("title") or "")
    m = _CHECK_TITLE_RE.match(title)
    return m.group(1).lower() if m else None


def _resolve_type_from_item(item: Mapping[str, Any]) -> tuple[str, bool]:
    check = item.get("check") if isinstance(item.get("check"), Mapping) else None
    chk_type = check.get("type") if isinstance(check, Mapping) else None
    if chk_type in bl.TYPES:
        return str(chk_type), True
    if item.get("kind") == "check_failure":
        return "fix", True
    return "bug", False


def _sighting_exists(loaded: bl.LoadedBacklog, run_id: str, finding_id: str) -> bool:
    for item in loaded.items.values():
        for s in item.get("sightings") or []:
            if not isinstance(s, dict):
                continue
            src = s.get("source")
            if isinstance(src, dict) and src.get("run_id") == run_id and src.get("finding") == finding_id:
                return True
    return False


def _gather_git_facts_for_project(
    repo_dir: Path | None,
    loaded: bl.LoadedBacklog,
    problems: list[PreparedProblem],
    renames_cache: dict[tuple[str, str], dict[str, str]],
    ancestry_cache: dict[tuple[str, str], bool | None],
) -> None:
    """Collect rename maps and fix-commit ancestry outside any lock."""
    if repo_dir is None or not repo_dir.is_dir():
        return
    new_commits = {p.place["commit"] for p in problems if isinstance(p.place.get("commit"), str) and p.place["commit"]}
    if not new_commits:
        return

    old_commits: set[str] = set()
    fix_commits: set[str] = set()
    for item in loaded.items.values():
        if item.get("state") == "fixed":
            res = item.get("resolution")
            if isinstance(res, dict) and isinstance(res.get("commit"), str) and res["commit"]:
                fix_commits.add(res["commit"])
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                sp = s.get("place")
                if isinstance(sp, dict) and isinstance(sp.get("commit"), str) and sp["commit"]:
                    old_commits.add(sp["commit"])

    for old_c in old_commits:
        for new_c in new_commits:
            if old_c == new_c or (old_c, new_c) in renames_cache:
                continue
            renames_cache[(old_c, new_c)] = pp.renames_between(repo_dir, old_c, new_c)

    for fix_c in fix_commits:
        for new_c in new_commits:
            if (fix_c, new_c) in ancestry_cache:
                continue
            try:
                ancestry_cache[(fix_c, new_c)] = git_repo.is_ancestor(repo_dir, fix_c, new_c)
            except PreconditionError:
                ancestry_cache[(fix_c, new_c)] = None


def _missing_git_facts(
    repo_dir: Path | None,
    loaded: bl.LoadedBacklog,
    problems: list[PreparedProblem],
    renames_cache: dict[tuple[str, str], dict[str, str]],
    ancestry_cache: dict[tuple[str, str], bool | None],
) -> bool:
    if repo_dir is None or not repo_dir.is_dir():
        return False
    new_commits = {p.place["commit"] for p in problems if isinstance(p.place.get("commit"), str) and p.place["commit"]}
    if not new_commits:
        return False
    for item in loaded.items.values():
        if item.get("state") == "fixed":
            res = item.get("resolution")
            if isinstance(res, dict) and isinstance(res.get("commit"), str) and res["commit"]:
                for nc in new_commits:
                    if (res["commit"], nc) not in ancestry_cache:
                        return True
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                sp = s.get("place")
                if isinstance(sp, dict) and isinstance(sp.get("commit"), str) and sp["commit"]:
                    for nc in new_commits:
                        if sp["commit"] != nc and (sp["commit"], nc) not in renames_cache:
                            return True
    return False


def prepare_run_filing(
    cfab_dir: Path,
    *,
    run_id: str,
    reports_dir: Path,
    epic_slug: str | None = None,
    feature_slug: str | None = None,
    fallback_project: str | None = None,
    explicit_findings: set[str] | None = None,
    now: str | None = None,
) -> PreparedRunFiling:
    """Read findings.json, resolve places/projects, clean texts, and pre-gather Git facts."""
    stamp = now or now_utc()
    projects = pp.registered_projects(cfab_dir)
    proj_by_id = {p.project_id: p for p in projects}

    run_state = _read_json_optional_dict(reports_dir / "run-state.json")
    project_root_str = run_state.get("project_root") if isinstance(run_state, dict) else None
    project_root = Path(os.path.abspath(project_root_str)) if isinstance(project_root_str, str) and project_root_str else None
    project_name = run_state.get("project_name") if isinstance(run_state, dict) else None
    worktree_str = run_state.get("worktree_path") if isinstance(run_state, dict) else None
    worktree_prefixes: list[str] = []
    if isinstance(worktree_str, str) and worktree_str.strip():
        wt = worktree_str.rstrip("/")
        worktree_prefixes = [f"{wt}-review", f"{wt}-base", wt]

    run_project_id = pp.resolve_run_project(projects, project_root, project_name if isinstance(project_name, str) else None)
    if run_project_id is None and fallback_project and fallback_project in proj_by_id:
        run_project_id = fallback_project
    if run_project_id is None:
        diff_proj = parse_diff_project_folder(reports_dir / "DIFF.md")
        run_project_id = match_project_from_diff_path(projects, diff_proj)

    plan = PreparedRunFiling(run_id=run_id, run_project_id=run_project_id)

    findings_path = reports_dir / "findings.json"
    if not findings_path.is_file():
        return plan

    try:
        doc = json.loads(findings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        plan.summary["problem"] = f"Unreadable findings.json: {exc}"
        return plan

    if not isinstance(doc, dict):
        plan.summary["problem"] = "Unreadable findings.json: root is not an object"
        return plan

    schema_ver = doc.get("schema_version")
    if schema_ver not in SUPPORTED_FINDINGS_VERSIONS:
        plan.summary["problem"] = f"Unsupported findings.json schema_version: {schema_ver!r}"
        return plan

    toplevel = pp.git_toplevel(project_root) if project_root is not None else None
    raw_items = doc.get("items")
    if not isinstance(raw_items, list):
        return plan

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("id") or item.get("key") or "")
        key = str(item.get("key") or "")
        known_obj = item.get("known") if isinstance(item.get("known"), dict) else None
        compared_obj = item.get("compared") if isinstance(item.get("compared"), dict) else None
        check = item.get("check") if isinstance(item.get("check"), dict) else None

        if explicit_findings is not None:
            if fid not in explicit_findings and key not in explicit_findings:
                continue
        else:
            if known_obj is not None:
                pass  # Known items are always filed as sightings (Requirement 8).
            elif check is None:
                if item.get("kind") == "finding" and (
                    item.get("rule") == "unchecked-low" or item.get("lens_impact_guess") == "low"
                ):
                    plan.summary["unchecked"] += 1
                continue
            else:
                if check.get("verdict") != "real" or check.get("origin") != "pre-existing":
                    continue
                impact_val = check.get("impact")
                if impact_val == "low":
                    plan.summary["left_in_report"] += 1
                    continue
                if impact_val not in ("critical", "high", "medium"):
                    continue
                outcome = item.get("outcome")
                if isinstance(outcome, dict) and outcome.get("value") == "dismissed":
                    plan.summary["skipped"].append({"finding": fid, "reason": "dismissed_in_review"})
                    continue

        loc = item.get("location") if isinstance(item.get("location"), dict) else {}
        raw_evidence = (
            known_obj.get("evidence")
            if known_obj is not None
            else (check.get("evidence") if check is not None else [])
        )
        place_res = pp.resolve_finding_place(
            projects,
            raw_path=loc.get("path"),
            line=loc.get("line") if isinstance(loc.get("line"), int) else None,
            symbol=loc.get("symbol") if isinstance(loc.get("symbol"), str) else None,
            evidence=raw_evidence if isinstance(raw_evidence, list) else [],
            run_state=run_state,
            fallback_project=run_project_id,
        )
        if place_res.skipped_reason or place_res.project_id is None:
            plan.summary["skipped"].append({"finding": fid, "reason": place_res.skipped_reason or "no_project"})
            continue

        pid = place_res.project_id
        clean_title = clean_text_paths(
            str(item.get("title") or ""),
            worktree_prefixes=worktree_prefixes,
            project_root=project_root,
            toplevel=toplevel,
            projects=projects,
            target_project_id=pid,
        )
        clean_desc = clean_text_paths(
            str(item.get("description") or ""),
            worktree_prefixes=worktree_prefixes,
            project_root=project_root,
            toplevel=toplevel,
            projects=projects,
            target_project_id=pid,
        )
        raw_cons = str(check.get("consequence") or "") if check is not None else ""
        clean_cons = clean_text_paths(
            raw_cons,
            worktree_prefixes=worktree_prefixes,
            project_root=project_root,
            toplevel=toplevel,
            projects=projects,
            target_project_id=pid,
        )
        clean_ev = clean_evidence_list(
            raw_evidence if isinstance(raw_evidence, list) else [],
            worktree_prefixes=worktree_prefixes,
            project_root=project_root,
            toplevel=toplevel,
            projects=projects,
            target_project_id=pid,
        )
        item_type, type_sure = _resolve_type_from_item(item)
        impact = (
            str(known_obj.get("impact") or "medium")
            if known_obj is not None
            else str((check or {}).get("impact") or item.get("lens_impact_guess") or "medium")
        )
        if impact not in bl.IMPACTS:
            impact = "medium"

        source = {
            "kind": "run",
            "run_id": run_id,
            "finding": fid,
            "epic": epic_slug,
            "feature": feature_slug,
        }
        last_check = {
            "at": stamp,
            "commit": place_res.place.get("commit"),
            "by": "factory",
            "result": "still_there",
            "note": None,
            "evidence": copy.deepcopy(clean_ev),
        }

        plan.problems_by_project.setdefault(pid, []).append(
            PreparedProblem(
                project_id=pid,
                finding_id=fid,
                title=clean_title,
                description=clean_desc,
                consequence=clean_cons,
                item_type=item_type,
                type_sure=type_sure,
                impact=impact,
                check=_infer_check_name(item),
                place=place_res.place,
                evidence=clean_ev,
                source=source,
                last_check=last_check,
                compared=compared_obj,
                known=known_obj,
            )
        )

    # Pre-load each target backlog and gather Git facts before any lock is taken.
    for pid, probs in list(plan.problems_by_project.items()):
        try:
            loaded = bl.load_backlog(cfab_dir, pid)
        except PreconditionError as exc:
            plan.unreadable_projects[pid] = exc.message
            plan.problems_by_project.pop(pid, None)
            continue
        plan.pre_snapshots[pid] = (
            loaded.meta.get("updated_at") if isinstance(loaded.meta, dict) else None,
            len(loaded.items),
        )
        repo_path = proj_by_id[pid].root if pid in proj_by_id else None
        plan.project_repos[pid] = repo_path
        ren_cache: dict[tuple[str, str], dict[str, str]] = {}
        anc_cache: dict[tuple[str, str], bool | None] = {}
        _gather_git_facts_for_project(repo_path, loaded, probs, ren_cache, anc_cache)
        plan.renames_by_project[pid] = ren_cache
        plan.ancestry_by_project[pid] = anc_cache

    if plan.unreadable_projects:
        msgs = [f"{pid}: {msg}" for pid, msg in sorted(plan.unreadable_projects.items())]
        plan.summary["problem"] = "; ".join(msgs)

    return plan


def apply_prepared_filing_in_txn(
    txn: Transaction,
    cfab_dir: Path,
    plan: PreparedRunFiling,
    *,
    by: str = "factory",
    now: str | None = None,
    allow_retry: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Apply *plan* under locks held by *txn*, raising RetryWithFreshFacts if new Git facts are needed."""
    stamp = now or now_utc()
    summary = copy.deepcopy(plan.summary)
    touched: list[str] = []

    for pid in sorted(plan.problems_by_project):
        probs = plan.problems_by_project[pid]
        if not probs:
            continue
        try:
            loaded = bl.load_backlog(cfab_dir, pid)
        except PreconditionError as exc:
            prev_prob = summary.get("problem")
            entry_msg = f"{pid}: {exc.message}"
            summary["problem"] = f"{prev_prob}; {entry_msg}" if prev_prob else entry_msg
            continue

        snap = (
            loaded.meta.get("updated_at") if isinstance(loaded.meta, dict) else None,
            len(loaded.items),
        )
        repo_dir = plan.project_repos.get(pid)
        ren_cache = plan.renames_by_project.setdefault(pid, {})
        anc_cache = plan.ancestry_by_project.setdefault(pid, {})

        if allow_retry and snap != plan.pre_snapshots.get(pid):
            if _missing_git_facts(repo_dir, loaded, probs, ren_cache, anc_cache):
                plan.pre_snapshots[pid] = snap
                raise RetryWithFreshFacts(pid)

        next_num = bl.allocate_next_number(loaded.meta, loaded.items)
        dirty: dict[int, dict[str, Any]] = {}

        for prob in probs:
            if _sighting_exists(loaded, prob.source.get("run_id") or "", prob.finding_id):
                summary["already_there"] += 1
                continue

            # Build per-old-commit rename map for this problem's commit.
            new_c = prob.place.get("commit")
            renames_by_commit: dict[str, dict[str, str]] = {}
            if isinstance(new_c, str) and new_c:
                for (old_c, nc), rmap in ren_cache.items():
                    if nc == new_c:
                        renames_by_commit[old_c] = rmap

            prob_dict = {
                "title": prob.title,
                "description": prob.description,
                "impact": prob.impact,
                "check": prob.check,
                "place": prob.place,
                "evidence": prob.evidence,
                "run_id": prob.source.get("run_id"),
                "source": prob.source,
            }

            # Direct known item takes precedence if still present in backlog (Requirement 8).
            known_target: int | None = None
            if prob.known is not None:
                parsed_k = bl.parse_item_ref(str(prob.known.get("item") or ""))
                if parsed_k is not None and parsed_k[0] == pid and parsed_k[1] in loaded.items:
                    known_target = bl.standing_number(loaded.items, parsed_k[1])

            if known_target is not None:
                decision = lk.MatchDecision("same", known_target, 1.0, [], "known")
            else:
                decision = lk.match_against_items(
                    pid,
                    prob_dict,
                    loaded.items,
                    renames_by_commit=renames_by_commit,
                    compared=prob.compared,
                )

            if decision.outcome == "same" and decision.target_number is not None:
                target = loaded.items[decision.target_number]
                fix_contained: bool | None = None
                if target.get("state") == "fixed":
                    fix_c = (target.get("resolution") or {}).get("commit")
                    if isinstance(fix_c, str) and fix_c and isinstance(new_c, str) and new_c:
                        fix_contained = anc_cache.get((fix_c, new_c))
                bl.record_sighting_on_item(
                    pid,
                    target,
                    prob_dict,
                    how=decision.how,
                    source=prob.source,
                    by=by,
                    now=stamp,
                    summary=summary,
                    fix_contained=fix_contained,
                    update_last_check=prob.last_check,
                )
                dirty[decision.target_number] = target
            else:
                maybe_nums = list(decision.maybe_numbers)
                sighting = {
                    "at": stamp,
                    "source": copy.deepcopy(prob.source),
                    "how": "filed",
                    "check": prob.check,
                    "title": prob.title,
                    "description": prob.description,
                    "impact": prob.impact,
                    "place": bl.normalize_place(prob.place),
                    "evidence": copy.deepcopy(prob.evidence),
                }
                new_item = bl.make_item(
                    number=next_num,
                    title=prob.title,
                    item_type=prob.item_type,
                    impact=prob.impact,
                    type_sure=prob.type_sure,
                    description=prob.description,
                    consequence=prob.consequence,
                    place=prob.place,
                    maybe_same_as=maybe_nums,
                    last_check=prob.last_check,
                    sightings=[sighting],
                    by=by,
                    now=stamp,
                )
                dirty[next_num] = new_item
                loaded.items[next_num] = new_item
                new_name = bl.item_name(pid, next_num)
                summary["filed"].append(new_name)
                for m_num in maybe_nums:
                    summary["maybe"].append({"item": new_name, "same_as": bl.item_name(pid, m_num)})
                next_num += 1

        if dirty:
            meta_obj = dict(loaded.meta) if isinstance(loaded.meta, dict) else bl.default_meta(pid, next_num, stamp)
            meta_obj["next_number"] = next_num
            touched.extend(
                bl.stage_backlog_writes(
                    txn,
                    cfab_dir,
                    pid,
                    meta_obj,
                    dirty,
                    all_numbers=set(loaded.items.keys()),
                    now=stamp,
                )
            )

    return summary, touched


def refresh_missing_git_facts(cfab_dir: Path, plan: PreparedRunFiling) -> None:
    """Gather any newly-needed Git facts outside locks before a Reading 1 retry."""
    for pid, probs in plan.problems_by_project.items():
        try:
            loaded = bl.load_backlog(cfab_dir, pid)
        except PreconditionError:
            continue
        _gather_git_facts_for_project(
            plan.project_repos.get(pid),
            loaded,
            probs,
            plan.renames_by_project.setdefault(pid, {}),
            plan.ancestry_by_project.setdefault(pid, {}),
        )
        plan.pre_snapshots[pid] = (
            loaded.meta.get("updated_at") if isinstance(loaded.meta, dict) else None,
            len(loaded.items),
        )


def backlog_lock_files_for_plan(cfab_dir: Path, plan: PreparedRunFiling) -> list[Path]:
    """Return lock paths only for projects that actually have eligible items to file."""
    return [
        bl.backlog_meta_path(cfab_dir, pid)
        for pid in sorted(plan.problems_by_project)
        if plan.problems_by_project[pid]
    ]


def locate_run_reports(cfab_dir: Path, run_id: str) -> tuple[Path | None, str | None, str | None, str | None]:
    """Locate a run's reports dir from factory/runs/<id> or a feature's mirrored factory-runs/<id>.

    Returns (reports_dir, epic_slug, feature_slug, recorded_project_id).
    """
    direct = cfab_dir / "factory" / "runs" / run_id
    epic_slug: str | None = None
    feature_slug: str | None = None
    recorded_project: str | None = None

    # Scan recorded features for metadata and mirrored fallback.
    mirrored: Path | None = None
    epics_root = cfab_dir / "planning" / "epics"
    if epics_root.is_dir():
        for epic_dir in sorted(p for p in epics_root.iterdir() if p.is_dir()):
            feats_dir = epic_dir / "features"
            if not feats_dir.is_dir():
                continue
            for feat_dir in sorted(p for p in feats_dir.iterdir() if p.is_dir()):
                feat_data = _read_json_optional_dict(feat_dir / "feature.json")
                if not feat_data:
                    continue
                for run_entry in feat_data.get("factory_runs") or []:
                    if isinstance(run_entry, dict) and run_entry.get("run_id") == run_id:
                        epic_slug = epic_dir.name
                        feature_slug = feat_dir.name
                        if isinstance(run_entry.get("project_id"), str) and run_entry["project_id"]:
                            recorded_project = run_entry["project_id"]
                        cand = feat_dir / "factory-runs" / run_id
                        if cand.is_dir():
                            mirrored = cand
                        break

    if direct.is_dir():
        # Read epic/feature from project.json or run-state.json if not recorded yet.
        rs = _read_json_optional_dict(direct / "run-state.json") or {}
        if epic_slug is None and isinstance(rs.get("epic_slug"), str):
            epic_slug = rs["epic_slug"]
        if feature_slug is None and isinstance(rs.get("feature_slug"), str):
            feature_slug = rs["feature_slug"]
        return direct, epic_slug, feature_slug, recorded_project

    if mirrored is not None:
        return mirrored, epic_slug, feature_slug, recorded_project

    return None, None, None, None


def execute_standalone_filing(
    cfab_dir: Path,
    plan: PreparedRunFiling,
    *,
    by: str = "factory",
    now: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Run filing in its own Transaction with Reading 1 retry loop (up to MAX_LOCK_RETRIES)."""
    lock_files = backlog_lock_files_for_plan(cfab_dir, plan)
    if not lock_files:
        return copy.deepcopy(plan.summary), []

    stamp = now or now_utc()
    for attempt in range(MAX_LOCK_RETRIES + 1):
        try:
            with Transaction(cfab_dir, lock_files=lock_files) as txn:
                return apply_prepared_filing_in_txn(
                    txn,
                    cfab_dir,
                    plan,
                    by=by,
                    now=stamp,
                    allow_retry=(attempt < MAX_LOCK_RETRIES),
                )
        except RetryWithFreshFacts:
            refresh_missing_git_facts(cfab_dir, plan)
    return copy.deepcopy(plan.summary), []


def prepare_review_filing(
    cfab_dir: Path,
    *,
    run_id: str,
    reports_dir: Path,
    payload: Mapping[str, Any],
    epic_slug: str | None = None,
    feature_slug: str | None = None,
    fallback_project: str | None = None,
    now: str | None = None,
) -> tuple[PreparedRunFiling, list[dict[str, Any]], str]:
    """Validate and prepare a review's deferred/extra items for filing per R8 and D14."""
    from ..validation.errors import ValidationError

    if not isinstance(payload, Mapping):
        raise ValidationError("file-review input must be a JSON object")
    disposition = payload.get("disposition")
    if disposition not in VALID_DISPOSITIONS:
        raise ValidationError(
            f"Invalid disposition {disposition!r}; expected one of {', '.join(VALID_DISPOSITIONS)}",
            details={"reason": "invalid_disposition", "disposition": disposition},
        )
    by = str(payload.get("by") or "cfab-review")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise ValidationError("file-review input 'items' must be a JSON list")

    stamp = now or now_utc()
    projects = pp.registered_projects(cfab_dir)
    proj_by_id = {p.project_id: p for p in projects}

    run_state = _read_json_optional_dict(reports_dir / "run-state.json")
    project_root_str = run_state.get("project_root") if isinstance(run_state, dict) else None
    project_root = Path(os.path.abspath(project_root_str)) if isinstance(project_root_str, str) and project_root_str else None
    project_name = run_state.get("project_name") if isinstance(run_state, dict) else None
    worktree_str = run_state.get("worktree_path") if isinstance(run_state, dict) else None
    worktree_prefixes: list[str] = []
    if isinstance(worktree_str, str) and worktree_str.strip():
        wt = worktree_str.rstrip("/")
        worktree_prefixes = [f"{wt}-review", f"{wt}-base", wt]

    run_project_id = pp.resolve_run_project(projects, project_root, project_name if isinstance(project_name, str) else None)
    if run_project_id is None and fallback_project and fallback_project in proj_by_id:
        run_project_id = fallback_project
    if run_project_id is None:
        diff_proj = parse_diff_project_folder(reports_dir / "DIFF.md")
        run_project_id = match_project_from_diff_path(projects, diff_proj)

    toplevel = pp.git_toplevel(project_root) if project_root is not None else None
    findings_doc = _read_json_optional_dict(reports_dir / "findings.json") or {}
    e2e_doc = _read_json_optional_dict(reports_dir / "e2e-results.json") or {}
    findings_by_id = {
        str(it.get("id")): it
        for it in (findings_doc.get("items") or [])
        if isinstance(it, dict) and it.get("id")
    }
    e2e_items_by_id = {
        str(it.get("id")): it
        for it in (e2e_doc.get("items") or [])
        if isinstance(it, dict) and it.get("id")
    }
    e2e_cases_by_id = {
        str(c.get("id")): c
        for c in (e2e_doc.get("cases") or [])
        if isinstance(c, dict) and c.get("id")
    }

    plan = PreparedRunFiling(run_id=run_id, run_project_id=run_project_id)
    not_filed: list[dict[str, Any]] = []

    for entry in raw_items:
        if not isinstance(entry, Mapping):
            raise ValidationError("Each entry in 'items' must be a JSON object")

        if "extra" in entry:
            extra = entry.get("extra")
            if not isinstance(extra, Mapping):
                raise ValidationError("extra must be a JSON object")
            n = extra.get("n")
            if not isinstance(n, int) or isinstance(n, bool) or n < 1:
                raise ValidationError("extra.n must be a positive integer")
            title_raw = str(extra.get("title") or "").strip()
            if not title_raw:
                raise ValidationError("extra.title cannot be empty", details={"reason": "empty_title"})
            impact = str(extra.get("impact") or "medium")
            if impact not in bl.IMPACTS:
                raise ValidationError(f"Invalid impact {impact!r}", details={"field": "impact", "value": impact})
            explicit_type = extra.get("type")
            if explicit_type in bl.TYPES:
                item_type, type_sure = str(explicit_type), True
            else:
                item_type, type_sure = "bug", False
            is_pre_existing = bool(extra.get("pre_existing", False))
            fid = f"extra-{n}"
            desc_raw = str(extra.get("description") or "")
            cons_raw = str(extra.get("consequence") or "")
            place_in = extra.get("place") if isinstance(extra.get("place"), Mapping) else {}
            raw_path = place_in.get("path")
            raw_line = place_in.get("line") if isinstance(place_in.get("line"), int) else None
            raw_symbol = place_in.get("symbol") if isinstance(place_in.get("symbol"), str) else None
            raw_evidence = extra.get("evidence") if isinstance(extra.get("evidence"), list) else []
            source_kind = "review"
            check_name = None
            note = entry.get("note") or extra.get("note")
        elif "id" in entry:
            fid = str(entry.get("id") or "").strip()
            note = entry.get("note")
            if fid.startswith("T-"):
                t_item = e2e_items_by_id.get(fid)
                if t_item is None:
                    raise PreconditionError(
                        f"Unknown test item '{fid}' in run '{run_id}'",
                        details={"reason": "unknown_finding", "id": fid, "run_id": run_id},
                    )
                case_id = t_item.get("case")
                case_obj = e2e_cases_by_id.get(str(case_id)) if case_id else None
                priority = t_item.get("priority") or (case_obj.get("priority") if case_obj else None)
                impact = PRIORITY_IMPACT.get(str(priority), "medium")
                explicit_type = entry.get("type")
                if explicit_type in bl.TYPES:
                    item_type, type_sure = str(explicit_type), True
                else:
                    item_type, type_sure = "bug", False
                is_pre_existing = False
                title_raw = str(t_item.get("title") or (case_obj.get("title") if case_obj else fid))
                desc_raw = str(t_item.get("description") or "")
                cons_raw = str(t_item.get("consequence") or "")
                loc = t_item.get("location") if isinstance(t_item.get("location"), Mapping) else {}
                raw_path = loc.get("path")
                raw_line = loc.get("line") if isinstance(loc.get("line"), int) else None
                raw_symbol = loc.get("symbol") if isinstance(loc.get("symbol"), str) else None
                raw_evidence = t_item.get("evidence") if isinstance(t_item.get("evidence"), list) else []
                source_kind = "review"
                check_name = None
            else:
                f_item = findings_by_id.get(fid)
                if f_item is None:
                    raise PreconditionError(
                        f"Unknown finding '{fid}' in run '{run_id}'",
                        details={"reason": "unknown_finding", "id": fid, "run_id": run_id},
                    )
                chk = f_item.get("check") if isinstance(f_item.get("check"), Mapping) else None
                is_pre_existing = bool(chk and chk.get("origin") == "pre-existing")
                explicit_type = entry.get("type")
                if explicit_type in bl.TYPES:
                    item_type, type_sure = str(explicit_type), True
                else:
                    item_type, type_sure = _resolve_type_from_item(f_item)
                impact = str((chk or {}).get("impact") or f_item.get("lens_impact_guess") or "medium")
                if impact not in bl.IMPACTS:
                    impact = "medium"
                title_raw = str(f_item.get("title") or fid)
                desc_raw = str(f_item.get("description") or "")
                cons_raw = str((chk or {}).get("consequence") or "")
                loc = f_item.get("location") if isinstance(f_item.get("location"), Mapping) else {}
                raw_path = loc.get("path")
                raw_line = loc.get("line") if isinstance(loc.get("line"), int) else None
                raw_symbol = loc.get("symbol") if isinstance(loc.get("symbol"), str) else None
                raw_evidence = chk.get("evidence") if (chk and isinstance(chk.get("evidence"), list)) else []
                source_kind = "run"
                check_name = _infer_check_name(f_item)
        else:
            raise ValidationError("Each entry in 'items' must specify 'id' or 'extra'")

        if disposition != "approved" and not is_pre_existing:
            not_filed.append({
                "id": fid,
                "title": title_raw,
                "description": desc_raw,
                "impact": impact,
                "place": {"path": raw_path, "line": raw_line, "symbol": raw_symbol},
                "note": note,
            })
            continue

        place_res = pp.resolve_finding_place(
            projects,
            raw_path=raw_path if isinstance(raw_path, str) else None,
            line=raw_line,
            symbol=raw_symbol,
            evidence=raw_evidence,
            run_state=run_state,
            fallback_project=run_project_id,
            deferred_new=(not is_pre_existing),
        )
        if place_res.skipped_reason or place_res.project_id is None:
            plan.summary["skipped"].append({"finding": fid, "reason": place_res.skipped_reason or "no_project"})
            continue

        pid = place_res.project_id
        clean_title = clean_text_paths(
            title_raw, worktree_prefixes=worktree_prefixes, project_root=project_root,
            toplevel=toplevel, projects=projects, target_project_id=pid,
        )
        clean_desc = clean_text_paths(
            desc_raw, worktree_prefixes=worktree_prefixes, project_root=project_root,
            toplevel=toplevel, projects=projects, target_project_id=pid,
        )
        clean_cons = clean_text_paths(
            cons_raw, worktree_prefixes=worktree_prefixes, project_root=project_root,
            toplevel=toplevel, projects=projects, target_project_id=pid,
        )
        clean_ev = clean_evidence_list(
            raw_evidence, worktree_prefixes=worktree_prefixes, project_root=project_root,
            toplevel=toplevel, projects=projects, target_project_id=pid,
        )
        source = {
            "kind": source_kind,
            "run_id": run_id,
            "finding": fid,
            "epic": epic_slug,
            "feature": feature_slug,
        }
        last_check = {
            "at": stamp,
            "commit": place_res.place.get("commit"),
            "by": by,
            "result": "still_there",
            "note": str(note) if note else None,
            "evidence": copy.deepcopy(clean_ev),
        }
        plan.problems_by_project.setdefault(pid, []).append(
            PreparedProblem(
                project_id=pid,
                finding_id=fid,
                title=clean_title,
                description=clean_desc,
                consequence=clean_cons,
                item_type=item_type,
                type_sure=type_sure,
                impact=impact,
                check=check_name,
                place=place_res.place,
                evidence=clean_ev,
                source=source,
                last_check=last_check,
            )
        )

    # Pre-load target backlogs and gather Git facts before locking.
    for pid, probs in list(plan.problems_by_project.items()):
        loaded = bl.load_backlog(cfab_dir, pid)
        plan.pre_snapshots[pid] = (
            loaded.meta.get("updated_at") if isinstance(loaded.meta, dict) else None,
            len(loaded.items),
        )
        repo_path = proj_by_id[pid].root if pid in proj_by_id else None
        plan.project_repos[pid] = repo_path
        ren_cache: dict[tuple[str, str], dict[str, str]] = {}
        anc_cache: dict[tuple[str, str], bool | None] = {}
        _gather_git_facts_for_project(repo_path, loaded, probs, ren_cache, anc_cache)
        plan.renames_by_project[pid] = ren_cache
        plan.ancestry_by_project[pid] = anc_cache

    return plan, not_filed, by


KNOWN_DESC_LIMIT = 1500
KNOWN_CANDIDATE_LIMIT = 3
KNOWN_OTHER_TITLES_LIMIT = 3
KNOWN_OFFERED_FILENAME = "known-offered.json"
_KNOWN_ELIGIBLE_STATES = frozenset({"open", "planned", "dismissed"})


def _atomic_write_json(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def _subproject_renames(
    raw_renames: Mapping[str, str],
    repo_toplevel: Path | None,
    project_root: Path | None,
) -> dict[str, str]:
    if not raw_renames:
        return {}
    if repo_toplevel is None or project_root is None or repo_toplevel == project_root:
        return dict(raw_renames)
    try:
        sub = project_root.relative_to(repo_toplevel).as_posix().rstrip("/")
    except ValueError:
        return dict(raw_renames)
    if not sub:
        return dict(raw_renames)
    prefix = sub + "/"
    translated: dict[str, str] = {}
    for old_p, new_p in raw_renames.items():
        if old_p.startswith(prefix) and new_p.startswith(prefix):
            translated[old_p[len(prefix):]] = new_p[len(prefix):]
    return translated


def _resolve_registered_run_project(
    run_dir: Path,
    projects: list[pp.ProjectEntry],
) -> tuple[str | None, Path | None, Path | None, str | None, str | None]:
    """Return (project_id, project_root, worktree_path, base_branch, dev_branch) for a registered project."""
    run_state = _read_json_optional_dict(run_dir / "run-state.json") or {}
    proj_json = _read_json_optional_dict(run_dir / "project.json") or {}
    proj_by_id = {p.project_id: p for p in projects}

    raw_root = run_state.get("project_root") or proj_json.get("project_root")
    raw_wt = run_state.get("worktree_path") or proj_json.get("worktree_path")
    raw_name = run_state.get("project_name") or proj_json.get("project_name")
    base_branch = run_state.get("base_branch") or proj_json.get("base_branch")
    dev_branch = run_state.get("dev_branch") or proj_json.get("dev_branch")

    wt_path = Path(os.path.abspath(raw_wt)) if isinstance(raw_wt, str) and raw_wt.strip() else None
    pr_path = Path(os.path.abspath(raw_root)) if isinstance(raw_root, str) and raw_root.strip() else None

    pid: str | None = None
    if pr_path is not None:
        for p in projects:
            if p.root is not None and p.root == pr_path:
                pid = p.project_id
                break
    if pid is None and isinstance(raw_name, str) and raw_name.strip() in proj_by_id:
        pid = raw_name.strip()
    if pid is None:
        diff_proj = parse_diff_project_folder(run_dir / "DIFF.md")
        matched = match_project_from_diff_path(projects, diff_proj)
        if matched in proj_by_id:
            pid = matched

    resolved_root = proj_by_id[pid].root if pid in proj_by_id else None
    return (
        pid,
        resolved_root or pr_path,
        wt_path,
        base_branch if isinstance(base_branch, str) else None,
        dev_branch if isinstance(dev_branch, str) else None,
    )


def _other_titles_for_group(standing: Mapping[str, Any], joined: list[dict[str, Any]]) -> list[str]:
    standing_title = str(standing.get("title") or "").strip()
    all_sightings: list[dict[str, Any]] = []
    for entry in [standing, *joined]:
        for s in entry.get("sightings") or []:
            if isinstance(s, dict):
                all_sightings.append(s)
    seen: set[str] = set()
    picked: list[str] = []
    for s in reversed(all_sightings):
        t = str(s.get("title") or "").strip()
        if not t or t == standing_title or t in seen:
            continue
        seen.add(t)
        picked.append(t)
        if len(picked) >= KNOWN_OTHER_TITLES_LIMIT:
            break
    picked.reverse()
    return picked


def find_known_candidates(
    cfab_dir: Path,
    *,
    run_id: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Select up to three ranked backlog candidates per QC finding and update known-offered.json."""
    raw_findings = payload.get("findings")
    if not isinstance(raw_findings, list):
        raise PreconditionError(
            "backlog known: input must contain a 'findings' list",
            details={"reason": "bad_input"},
        )
    asked = len(raw_findings)
    run_dir = cfab_dir / "factory" / "runs" / run_id
    if not run_dir.is_dir() or (not (run_dir / "run-state.json").is_file() and not (run_dir / "project.json").is_file()):
        return {
            "project_id": None,
            "asked": asked,
            "with_candidates": 0,
            "candidates": [],
            "problem": f"unknown run '{run_id}'",
        }

    projects = pp.registered_projects(cfab_dir)
    project_id, project_root, worktree_path, base_branch, dev_branch = _resolve_registered_run_project(run_dir, projects)
    if project_id is None:
        return {
            "project_id": None,
            "asked": asked,
            "with_candidates": 0,
            "candidates": [],
            "problem": "run project is not registered",
        }

    try:
        loaded = bl.load_backlog(cfab_dir, project_id)
    except PreconditionError as exc:
        return {
            "project_id": project_id,
            "asked": asked,
            "with_candidates": 0,
            "candidates": [],
            "problem": exc.message,
        }

    # Determine target commit (merge base or HEAD) for tracking renamed files.
    git_dir = worktree_path if (worktree_path is not None and worktree_path.is_dir()) else project_root
    toplevel = pp.git_toplevel(git_dir) if git_dir is not None else None
    target_commit: str | None = None
    if git_dir is not None and git_dir.is_dir():
        if base_branch and dev_branch:
            target_commit = pp.merge_base(git_dir, base_branch, dev_branch)
        if not target_commit and base_branch:
            target_commit = pp.branch_tip(git_dir, base_branch)
        if not target_commit:
            target_commit = pp.branch_tip(git_dir, "HEAD")

    # Group joined items under their standing open/planned/dismissed items.
    standing_by_num: dict[int, dict[str, Any]] = {}
    joined_by_standing: dict[int, list[dict[str, Any]]] = {}
    for num, item in loaded.items.items():
        if item.get("merged_into") is None:
            if item.get("state") in _KNOWN_ELIGIBLE_STATES:
                standing_by_num[num] = item
                joined_by_standing.setdefault(num, [])
    for num, item in loaded.items.items():
        if item.get("merged_into") is not None:
            root_num = bl.standing_number(loaded.items, num)
            if root_num in standing_by_num:
                joined_by_standing[root_num].append(item)

    # Pre-fetch renames once per distinct historical commit.
    rename_cache: dict[str, dict[str, str]] = {}

    def renames_for(old_commit: Any) -> dict[str, str] | None:
        if not target_commit or not isinstance(old_commit, str) or not old_commit or old_commit == target_commit:
            return None
        if git_dir is None or not git_dir.is_dir():
            return None
        if old_commit not in rename_cache:
            raw = pp.renames_between(git_dir, old_commit, target_commit)
            rename_cache[old_commit] = _subproject_renames(raw, toplevel, project_root)
        return rename_cache[old_commit] or None

    # Pre-extract signatures for every eligible standing item (including its sightings and joined children).
    standing_sigs: dict[int, list[lk.Signature]] = {}
    for num, standing in standing_by_num.items():
        sigs: list[lk.Signature] = []
        for entry in [standing, *joined_by_standing.get(num, [])]:
            entry_commit = (entry.get("place") or {}).get("commit") if isinstance(entry.get("place"), dict) else None
            sigs.append(lk.extract_signature(entry, renames=renames_for(entry_commit)))
            for s in entry.get("sightings") or []:
                if isinstance(s, dict):
                    s_commit = (s.get("place") or {}).get("commit") if isinstance(s.get("place"), dict) else None
                    sigs.append(lk.extract_signature(s, renames=renames_for(s_commit)))
        standing_sigs[num] = sigs

    candidates_out: list[dict[str, Any]] = []
    newly_offered: dict[str, list[dict[str, str]]] = {}

    for raw_f in raw_findings:
        if not isinstance(raw_f, Mapping):
            continue
        key = str(raw_f.get("key") or "").strip()
        if not key:
            continue
        prob = {
            "title": raw_f.get("title") or "",
            "check": raw_f.get("check"),
            "place": {
                "path": raw_f.get("path"),
                "line": raw_f.get("line"),
                "symbol": raw_f.get("symbol"),
            },
            "path": raw_f.get("path"),
            "line": raw_f.get("line"),
            "symbol": raw_f.get("symbol"),
            "evidence": [],
        }
        f_sig = lk.extract_signature(prob)

        scored: list[tuple[tuple[int, float, int, int, int], int]] = []
        for num, sigs in standing_sigs.items():
            best_tier = 0
            best_overlap = 0.0
            best_marks = 0
            best_words = 0
            for old_sig in sigs:
                cmp = lk.compare_signatures(f_sig, old_sig)
                if cmp.verdict == "same":
                    tier = 3
                elif cmp.verdict == "maybe":
                    tier = 2
                elif f_sig.file and old_sig.file == f_sig.file and bool(f_sig.words & old_sig.words):
                    tier = 1
                else:
                    tier = 0
                if (tier, cmp.overlap, cmp.common_marks, cmp.common_words) > (
                    best_tier, best_overlap, best_marks, best_words
                ):
                    best_tier = tier
                    best_overlap = cmp.overlap
                    best_marks = cmp.common_marks
                    best_words = cmp.common_words
            if best_tier > 0:
                scored.append(((best_tier, best_overlap, best_marks, best_words, -num), num))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_nums = [num for _, num in scored[:KNOWN_CANDIDATE_LIMIT]]
        if not top_nums:
            continue

        cand_items: list[dict[str, Any]] = []
        offered_entries: list[dict[str, str]] = []
        for num in top_nums:
            st = standing_by_num[num]
            name = bl.item_name(project_id, num)
            desc = str(st.get("description") or "")[:KNOWN_DESC_LIMIT]
            entry_out: dict[str, Any] = {
                "item": name,
                "uid": st["uid"],
                "state": st["state"],
                "type": st["type"],
                "impact": st["impact"],
                "title": st["title"],
                "description": desc,
                "place": copy.deepcopy(st.get("place")),
                "other_titles": _other_titles_for_group(st, joined_by_standing.get(num, [])),
            }
            if st["state"] == "dismissed":
                res = st.get("resolution") if isinstance(st.get("resolution"), dict) else {}
                entry_out["impact_when_dismissed"] = res.get("impact") or st["impact"]
            cand_items.append(entry_out)
            offered_entries.append({"item": name, "uid": st["uid"]})

        candidates_out.append({"key": key, "items": cand_items})
        newly_offered[key] = offered_entries

    if newly_offered:
        offered_path = run_dir / KNOWN_OFFERED_FILENAME
        existing = _read_json_optional_dict(offered_path) or {}
        merged_offered = dict(existing.get("offered")) if isinstance(existing.get("offered"), dict) else {}
        merged_offered.update(newly_offered)
        _atomic_write_json(
            offered_path,
            {"run_id": run_id, "project_id": project_id, "offered": merged_offered},
        )

    return {
        "project_id": project_id,
        "asked": asked,
        "with_candidates": len(candidates_out),
        "candidates": candidates_out,
        "problem": None,
    }
