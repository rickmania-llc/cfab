"""Convert factory run findings into backlog items with lock-retry filing."""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from ..index_engine import repo as git_repo
from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import likeness as lk
from . import problem_place as pp
from .hooks import now_utc
from .transaction import Transaction, advisory_lock, atomic_write_json

SUPPORTED_FINDINGS_VERSIONS = (1, 2)
MAX_LOCK_RETRIES = 5
PRIORITY_IMPACT: dict[str, str] = {"P0": "high", "P1": "medium", "P2": "low"}
VALID_DISPOSITIONS: tuple[str, ...] = ("approved", "changes-requested", "blocked")

_DIFF_PROJECT_RE = re.compile(r"(?m)^-\s+\*\*Project:\*\*\s+`?([^`\n]+?)`?\s*$")
_CHECK_TITLE_RE = re.compile(r"^\s*(lint|type_check|unit_tests)\s*:", re.IGNORECASE)
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _replace_path_prefix(text: str, prefix: str, replacement: str) -> str:
    """Replace *prefix* only at a path boundary so unrelated paths and URLs stay intact."""
    if not text or not prefix or prefix not in text:
        return text
    pat = re.compile(r"(?<![A-Za-z0-9_:/.-])" + re.escape(prefix))
    return pat.sub(lambda _m: replacement, text)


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
        if not root_str:
            continue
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
        out = _replace_path_prefix(out, src, dst)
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


def gather_git_facts_for_commits(
    repo_dir: Path | None,
    loaded: bl.LoadedBacklog,
    new_commits: set[str],
    renames_cache: dict[tuple[str, str], dict[str, str]],
    ancestry_cache: dict[tuple[str, str], bool | None],
) -> None:
    """Collect subproject-relative rename maps and fix-commit ancestry outside any lock."""
    if repo_dir is None or not repo_dir.is_dir():
        return
    valid_new = {c for c in new_commits if isinstance(c, str) and bl.HEX_SHA_RE.fullmatch(c)}
    if not valid_new:
        return

    toplevel = pp.git_toplevel(repo_dir)
    git_root = toplevel or repo_dir

    old_commits: set[str] = set()
    fix_commits: set[str] = set()
    for item in loaded.items.values():
        if item.get("state") == "fixed":
            res = item.get("resolution")
            if isinstance(res, dict) and isinstance(res.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(res["commit"]):
                fix_commits.add(res["commit"])
        place = item.get("place")
        if isinstance(place, dict) and isinstance(place.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(place["commit"]):
            old_commits.add(place["commit"])
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                sp = s.get("place")
                if isinstance(sp, dict) and isinstance(sp.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(sp["commit"]):
                    old_commits.add(sp["commit"])

    for old_c in old_commits:
        for new_c in valid_new:
            if old_c == new_c or (old_c, new_c) in renames_cache:
                continue
            raw = pp.renames_between(git_root, old_c, new_c)
            renames_cache[(old_c, new_c)] = _subproject_renames(raw, toplevel, repo_dir)

    for fix_c in fix_commits:
        for new_c in valid_new:
            if (fix_c, new_c) in ancestry_cache:
                continue
            try:
                ancestry_cache[(fix_c, new_c)] = git_repo.is_ancestor(git_root, fix_c, new_c)
            except PreconditionError:
                ancestry_cache[(fix_c, new_c)] = None


def missing_git_facts_for_commits(
    repo_dir: Path | None,
    loaded: bl.LoadedBacklog,
    new_commits: set[str],
    renames_cache: dict[tuple[str, str], dict[str, str]],
    ancestry_cache: dict[tuple[str, str], bool | None],
) -> bool:
    if repo_dir is None or not repo_dir.is_dir():
        return False
    valid_new = {c for c in new_commits if isinstance(c, str) and bl.HEX_SHA_RE.fullmatch(c)}
    if not valid_new:
        return False
    for item in loaded.items.values():
        if item.get("state") == "fixed":
            res = item.get("resolution")
            if isinstance(res, dict) and isinstance(res.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(res["commit"]):
                for nc in valid_new:
                    if (res["commit"], nc) not in ancestry_cache:
                        return True
        place = item.get("place")
        if isinstance(place, dict) and isinstance(place.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(place["commit"]):
            oc = place["commit"]
            for nc in valid_new:
                if oc != nc and (oc, nc) not in renames_cache:
                    return True
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                sp = s.get("place")
                if isinstance(sp, dict) and isinstance(sp.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(sp["commit"]):
                    oc = sp["commit"]
                    for nc in valid_new:
                        if oc != nc and (oc, nc) not in renames_cache:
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
    new_commits = {p.place["commit"] for p in problems if isinstance(p.place.get("commit"), str) and p.place["commit"]}
    gather_git_facts_for_commits(repo_dir, loaded, new_commits, renames_cache, ancestry_cache)


def _missing_git_facts(
    repo_dir: Path | None,
    loaded: bl.LoadedBacklog,
    problems: list[PreparedProblem],
    renames_cache: dict[tuple[str, str], dict[str, str]],
    ancestry_cache: dict[tuple[str, str], bool | None],
) -> bool:
    new_commits = {p.place["commit"] for p in problems if isinstance(p.place.get("commit"), str) and p.place["commit"]}
    return missing_git_facts_for_commits(repo_dir, loaded, new_commits, renames_cache, ancestry_cache)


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
    project_root = (
        Path(os.path.abspath(os.path.expanduser(project_root_str)))
        if isinstance(project_root_str, str) and project_root_str
        else None
    )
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
    if isinstance(schema_ver, bool) or schema_ver not in SUPPORTED_FINDINGS_VERSIONS:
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
                pass  # Known items are always filed as sightings.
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
        raw_loc_line = loc.get("line")
        place_res = pp.resolve_finding_place(
            projects,
            raw_path=loc.get("path"),
            line=raw_loc_line if isinstance(raw_loc_line, int) and not isinstance(raw_loc_line, bool) and raw_loc_line >= 1 else None,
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

        repo_dir = plan.project_repos.get(pid)
        ren_cache = plan.renames_by_project.setdefault(pid, {})
        anc_cache = plan.ancestry_by_project.setdefault(pid, {})

        # Always check in-memory fact coverage rather than gating on 1-second updated_at.
        if allow_retry and _missing_git_facts(repo_dir, loaded, probs, ren_cache, anc_cache):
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

            # Direct known item takes precedence if still present in backlog.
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
    """Gather any newly-needed Git facts outside locks before retrying."""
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

    return None, epic_slug, feature_slug, recorded_project


def execute_standalone_filing(
    cfab_dir: Path,
    plan: PreparedRunFiling,
    *,
    by: str = "factory",
    now: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Run filing in its own Transaction with a lock-retry loop (up to MAX_LOCK_RETRIES)."""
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
    """Validate and prepare a review's deferred and extra items for filing."""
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
    project_root = (
        Path(os.path.abspath(os.path.expanduser(project_root_str)))
        if isinstance(project_root_str, str) and project_root_str
        else None
    )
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
            if explicit_type is not None:
                if explicit_type not in bl.TYPES:
                    raise ValidationError(
                        f"Invalid type {explicit_type!r}",
                        details={"field": "type", "value": explicit_type},
                    )
                item_type, type_sure = str(explicit_type), True
            else:
                item_type, type_sure = "bug", False
            is_pre_existing = bool(extra.get("pre_existing", False))
            fid = f"extra-{n}"
            desc_raw = str(extra.get("description") or "")
            cons_raw = str(extra.get("consequence") or "")
            place_in = extra.get("place") if isinstance(extra.get("place"), Mapping) else {}
            raw_path = place_in.get("path")
            raw_line_val = place_in.get("line")
            raw_line = raw_line_val if isinstance(raw_line_val, int) and not isinstance(raw_line_val, bool) and raw_line_val >= 1 else None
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
                if explicit_type is not None:
                    if explicit_type not in bl.TYPES:
                        raise ValidationError(
                            f"Invalid type {explicit_type!r}",
                            details={"field": "type", "value": explicit_type},
                        )
                    item_type, type_sure = str(explicit_type), True
                else:
                    item_type, type_sure = "bug", False
                is_pre_existing = False
                title_raw = str(t_item.get("title") or (case_obj.get("title") if case_obj else fid))
                desc_raw = str(t_item.get("description") or "")
                cons_raw = str(t_item.get("consequence") or "")
                loc = t_item.get("location") if isinstance(t_item.get("location"), Mapping) else {}
                raw_path = loc.get("path")
                raw_line_val = loc.get("line")
                raw_line = raw_line_val if isinstance(raw_line_val, int) and not isinstance(raw_line_val, bool) and raw_line_val >= 1 else None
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
                if explicit_type is not None:
                    if explicit_type not in bl.TYPES:
                        raise ValidationError(
                            f"Invalid type {explicit_type!r}",
                            details={"field": "type", "value": explicit_type},
                        )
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
                raw_line_val = loc.get("line")
                raw_line = raw_line_val if isinstance(raw_line_val, int) and not isinstance(raw_line_val, bool) and raw_line_val >= 1 else None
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
    atomic_write_json(path, data)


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

    wt_path = (
        Path(os.path.abspath(os.path.expanduser(raw_wt)))
        if isinstance(raw_wt, str) and raw_wt.strip()
        else None
    )
    pr_path = (
        Path(os.path.abspath(os.path.expanduser(raw_root)))
        if isinstance(raw_root, str) and raw_root.strip()
        else None
    )

    pid = pp.resolve_run_project(
        projects,
        pr_path,
        raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None,
    )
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
    if not isinstance(run_id, str) or not _SAFE_RUN_ID_RE.fullmatch(run_id):
        raise ValidationError(
            f"backlog known: invalid run_id '{run_id}'",
            details={"reason": "invalid_run_id", "run_id": run_id},
        )
    asked = len(raw_findings)
    runs_root = (cfab_dir / "factory" / "runs").resolve()
    run_dir = (cfab_dir / "factory" / "runs" / run_id).resolve()
    if not run_dir.is_relative_to(runs_root):
        raise ValidationError(
            f"backlog known: invalid run_id '{run_id}'",
            details={"reason": "invalid_run_id", "run_id": run_id},
        )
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
    # Compute subproject toplevel from project_root (not worktree_path) so relative_to works in monorepos.
    git_dir = worktree_path if (worktree_path is not None and worktree_path.is_dir()) else project_root
    project_toplevel = pp.git_toplevel(project_root) if (project_root is not None and project_root.is_dir()) else None
    toplevel = project_toplevel if project_toplevel is not None else (pp.git_toplevel(git_dir) if git_dir is not None else None)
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
        if (
            not target_commit
            or not isinstance(old_commit, str)
            or not bl.HEX_SHA_RE.fullmatch(old_commit)
            or old_commit == target_commit
        ):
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
        with advisory_lock(offered_path):
            existing: dict[str, Any] = {}
            if offered_path.exists():
                try:
                    raw_existing = json.loads(offered_path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, ValueError) as exc:
                    raise PreconditionError(
                        f"Unreadable {KNOWN_OFFERED_FILENAME}: {exc}",
                        details={"reason": "unreadable_known_offered", "path": str(offered_path)},
                    ) from exc
                if not isinstance(raw_existing, dict):
                    raise PreconditionError(
                        f"Unreadable {KNOWN_OFFERED_FILENAME}: expected JSON object",
                        details={"reason": "unreadable_known_offered", "path": str(offered_path)},
                    )
                existing = raw_existing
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


def _strip_foreign_and_rename(
    raw_path: str | None,
    *,
    foreign_root: str | None,
    projects: list[pp.ProjectEntry],
    target_project_id: str,
    renames: list[tuple[str, str]],
) -> str | None:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    cleaned = raw_path.strip()
    if foreign_root:
        fr = foreign_root.strip().rstrip("/")
        if fr:
            stripped = pp.strip_prefix_component(cleaned, fr)
            if stripped is not None:
                cleaned = stripped
    # Also strip any registered project root for target_project_id.
    for p in projects:
        if p.project_id == target_project_id and p.root is not None:
            stripped = pp.strip_prefix_component(cleaned, str(p.root))
            if stripped is not None:
                cleaned = stripped
                break
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    for old_pref, new_pref in renames:
        if old_pref and cleaned.startswith(old_pref):
            cleaned = new_pref + cleaned[len(old_pref):]
    if (
        not cleaned
        or cleaned.startswith(("/", "~", "\\"))
        or "://" in cleaned
        or bl._DRIVE_PREFIX_RE.match(cleaned)
        or ".." in cleaned.replace("\\", "/").split("/")
    ):
        return None
    m_other = bl._OTHER_PROJ_REF_RE.match(cleaned)
    if m_other and not re.fullmatch(r"\d+(?:-\d+)?", m_other.group(2)):
        return None
    return cleaned


def _existing_sighting_pairs(loaded: bl.LoadedBacklog) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for item in loaded.items.values():
        for s in item.get("sightings") or []:
            if isinstance(s, dict):
                src = s.get("source")
                if isinstance(src, dict) and src.get("run_id") and src.get("finding"):
                    pairs.add((str(src["run_id"]), str(src["finding"])))
    return pairs


def _resolve_historical_run_project(
    run_dir: Path,
    feat_data: Mapping[str, Any],
    run_entry: Mapping[str, Any],
    projects: list[pp.ProjectEntry],
    target_names: set[str],
) -> tuple[str | None, str | None]:
    """Return (matched_project_or_alias, foreign_root_from_diff) for a historical recorded run."""
    diff_raw = parse_diff_project_folder(run_dir / "DIFF.md")
    if diff_raw:
        matched = match_project_from_diff_path(projects, diff_raw)
        if matched is not None:
            return matched, diff_raw
        base = Path(diff_raw.rstrip("/")).name
        if base in target_names:
            return base, diff_raw
        if diff_raw.strip() in target_names:
            return diff_raw.strip(), diff_raw
        return base or None, diff_raw

    rec_pid = run_entry.get("project_id")
    if isinstance(rec_pid, str) and rec_pid.strip():
        return rec_pid.strip(), None

    related = feat_data.get("related_projects")
    if isinstance(related, list):
        rel_ids = [r for r in related if isinstance(r, str) and r.strip()]
        if len(rel_ids) == 1:
            return rel_ids[0], None
    return None, None


def gather_project_runs(
    cfab_dir: Path,
    project_id: str,
    *,
    also: list[str] | None = None,
    renames: list[tuple[str, str]] | None = None,
    unlocked: bool = False,
) -> dict[str, Any]:
    """Scan all active and archived recorded runs for *project_id* and group eligible findings."""
    bl.require_safe_project_id(project_id)
    if not bl.project_exists_for_read(cfab_dir, project_id):
        raise PreconditionError(
            f"Unknown project '{project_id}'",
            details={"reason": "unknown_project", "project_id": project_id},
        )

    projects = pp.registered_projects(cfab_dir)
    target_names = {project_id, *(a.strip() for a in (also or []) if a.strip())}
    rename_pairs = list(renames or [])

    loaded = bl.read_backlog_unlocked(cfab_dir, project_id) if unlocked else bl.load_backlog(cfab_dir, project_id)
    existing_pairs = _existing_sighting_pairs(loaded)

    epics_dir = cfab_dir / "planning" / "epics"
    discovered: list[tuple[str, str, str, str, Path, dict[str, Any], dict[str, Any]]] = []
    if epics_dir.is_dir():
        for epic_dir in sorted(p for p in epics_dir.iterdir() if p.is_dir() and not p.is_symlink()):
            feats_dir = epic_dir / "features"
            if not feats_dir.is_dir():
                continue
            for feat_dir in sorted(p for p in feats_dir.iterdir() if p.is_dir() and not p.is_symlink()):
                feat_data = _read_json_optional_dict(feat_dir / "feature.json") or {}
                runs_index = {
                    r.get("run_id"): r
                    for r in (feat_data.get("factory_runs") or [])
                    if isinstance(r, dict) and isinstance(r.get("run_id"), str)
                }
                runs_dir = feat_dir / "factory-runs"
                if not runs_dir.is_dir():
                    continue
                for rdir in sorted(p for p in runs_dir.iterdir() if p.is_dir() and not p.is_symlink()):
                    rid = rdir.name
                    rentry = runs_index.get(rid) or {}
                    rec_at = str(
                        rentry.get("completed_at")
                        or rentry.get("started_at")
                        or rentry.get("recorded_at")
                        or ""
                    )
                    discovered.append((rec_at, rid, epic_dir.name, feat_dir.name, rdir, feat_data, rentry))

    discovered.sort(key=lambda row: (row[0], row[1]))

    left_out: list[dict[str, Any]] = []
    already_there = 0
    collected_members: list[dict[str, Any]] = []

    for rec_at, run_id, epic_slug, feat_slug, rdir, feat_data, rentry in discovered:
        findings_path = rdir / "findings.json"
        resolved_pid, foreign_root = _resolve_historical_run_project(rdir, feat_data, rentry, projects, target_names)
        if resolved_pid is None:
            # Not known, but the feature may still say that it cannot be this project.
            related = {each for each in feat_data.get("related_projects") or [] if isinstance(each, str)}
            is_other = bool(related) and not related & target_names
        else:
            is_other = resolved_pid not in target_names
        if is_other:
            continue
        if not findings_path.is_file():
            left_out.append({"run_id": run_id, "epic": epic_slug, "feature": feat_slug, "reason": "no_findings"})
            continue
        doc = _read_json_optional_dict(findings_path)
        sver = doc.get("schema_version") if isinstance(doc, dict) else None
        if doc is None or not isinstance(doc.get("items"), list) or isinstance(sver, bool) or sver not in SUPPORTED_FINDINGS_VERSIONS:
            left_out.append({"run_id": run_id, "epic": epic_slug, "feature": feat_slug, "reason": "unreadable"})
            continue

        if resolved_pid is None:
            left_out.append({"run_id": run_id, "epic": epic_slug, "feature": feat_slug, "reason": "no_project"})
            continue

        written_at = str(doc.get("written_at") or rec_at or "")
        effective_ts = rec_at or written_at
        for item in doc["items"]:
            if not isinstance(item, dict):
                continue
            known_obj = item.get("known") if isinstance(item.get("known"), dict) else None
            chk = item.get("check") if isinstance(item.get("check"), dict) else None
            if known_obj is not None:
                impact = known_obj.get("impact")
                if impact not in ("critical", "high", "medium"):
                    continue
                raw_ev = known_obj.get("evidence") if isinstance(known_obj.get("evidence"), list) else []
                cons = ""
                raw_type = None
            elif chk is not None:
                if chk.get("verdict") != "real" or chk.get("origin") != "pre-existing":
                    continue
                impact = chk.get("impact")
                if impact not in ("critical", "high", "medium"):
                    continue
                raw_ev = chk.get("evidence") if isinstance(chk.get("evidence"), list) else []
                cons = str(chk.get("consequence") or "").strip()
                raw_type = chk.get("type")
            else:
                continue

            fid = str(item.get("id") or item.get("key") or "")
            if not fid:
                continue
            if (run_id, fid) in existing_pairs:
                already_there += 1
                continue

            loc = item.get("location") if isinstance(item.get("location"), dict) else {}
            norm_path = _strip_foreign_and_rename(
                loc.get("path"),
                foreign_root=foreign_root,
                projects=projects,
                target_project_id=project_id,
                renames=rename_pairs,
            )
            if norm_path is not None:
                line = loc.get("line") if isinstance(loc.get("line"), int) and not isinstance(loc.get("line"), bool) and loc.get("line") >= 1 else None
                symbol = loc.get("symbol") if isinstance(loc.get("symbol"), str) and loc["symbol"].strip() else None
            else:
                line = None
                symbol = None
                # Fall back to evidence refs when location.path is missing, traversal, or scratch.
                for ev in raw_ev:
                    if not isinstance(ev, dict) or not isinstance(ev.get("ref"), str):
                        continue
                    ref_str = ev["ref"].strip()
                    ev_line: int | None = None
                    m_line = re.search(r":(\d+)(?:-\d+)?$", ref_str)
                    if m_line:
                        parsed_ln = int(m_line.group(1))
                        if parsed_ln >= 1:
                            ev_line = parsed_ln
                        ref_str = ref_str[:m_line.start()]
                    cand_path = _strip_foreign_and_rename(
                        ref_str,
                        foreign_root=foreign_root,
                        projects=projects,
                        target_project_id=project_id,
                        renames=rename_pairs,
                    )
                    if cand_path is not None:
                        norm_path = cand_path
                        line = ev_line
                        break

            fr_prefix = foreign_root.rstrip("/") + "/" if foreign_root and foreign_root.rstrip("/") else ""
            title = str(item.get("title") or "").strip()
            if fr_prefix:
                title = _replace_path_prefix(title, fr_prefix, "")
            desc = str(item.get("description") or "").strip()
            if fr_prefix:
                desc = _replace_path_prefix(desc, fr_prefix, "")
            kind = item.get("kind")
            check_name = None
            m_chk = _CHECK_TITLE_RE.match(title)
            if m_chk:
                check_name = m_chk.group(1).lower()
            if raw_type in bl.TYPES:
                item_type = raw_type
            elif kind == "check_failure" or check_name is not None:
                item_type = "fix"
            else:
                item_type = "bug"

            outcome = item.get("outcome") if isinstance(item.get("outcome"), dict) else None
            outcome_val = outcome.get("value") if outcome else None
            outcome_note = outcome.get("note") if (outcome and isinstance(outcome.get("note"), str) and outcome["note"].strip()) else None

            cleaned_ev: list[dict[str, Any]] = []
            for ev in raw_ev:
                if not isinstance(ev, dict):
                    continue
                ev_copy = dict(ev)
                if isinstance(ev_copy.get("ref"), str) and fr_prefix:
                    ev_copy["ref"] = _replace_path_prefix(ev_copy["ref"], fr_prefix, "")
                cleaned_ev.append(ev_copy)

            collected_members.append({
                "run_id": run_id,
                "epic": epic_slug,
                "feature": feat_slug,
                "finding": fid,
                "recorded_at": effective_ts,
                "title": title,
                "description": desc,
                "consequence": cons,
                "type": item_type,
                "impact": impact,
                "check": check_name,
                "place": {"path": norm_path, "line": line, "symbol": symbol, "commit": None},
                "evidence": cleaned_ev,
                "outcome": outcome_val,
                "review_note": outcome_note,
            })

    # Ensure chronological ordering across runs (using completed_at/started_at/recorded_at/written_at).
    collected_members.sort(key=lambda m: (m["recorded_at"], m["run_id"], m["finding"]))

    # Group collected members in run order whenever likeness returns "same".
    raw_groups: list[list[dict[str, Any]]] = []
    group_sigs: list[list[tuple[str, lk.Signature]]] = []
    for member in collected_members:
        sig = lk.extract_signature(member)
        best_idx: int | None = None
        best_score = (-1.0, -1, -1)
        for g_idx, g_sigs in enumerate(group_sigs):
            for other_run, other_sig in g_sigs:
                if other_run == member["run_id"]:
                    continue
                cmp = lk.compare_signatures(sig, other_sig)
                if cmp.verdict == "same":
                    score = (cmp.overlap, cmp.common_marks, cmp.common_words)
                    if score > best_score:
                        best_score = score
                        best_idx = g_idx
        if best_idx is not None:
            raw_groups[best_idx].append(member)
            group_sigs[best_idx].append((member["run_id"], sig))
        else:
            raw_groups.append([member])
            group_sigs.append([(member["run_id"], sig)])

    # Compute inter-group "maybe" links and existing backlog matches.
    group_keys = [f"G-{i}" for i in range(1, len(raw_groups) + 1)]
    maybe_map: dict[int, set[str]] = {i: set() for i in range(len(raw_groups))}
    for i in range(len(raw_groups)):
        for j in range(i + 1, len(raw_groups)):
            linked = False
            for r_i, s_i in group_sigs[i]:
                for r_j, s_j in group_sigs[j]:
                    if r_i == r_j:
                        continue
                    cmp = lk.compare_signatures(s_i, s_j)
                    if cmp.verdict in ("same", "maybe"):
                        linked = True
                        break
                if linked:
                    break
            if linked:
                maybe_map[i].add(group_keys[j])
                maybe_map[j].add(group_keys[i])

    groups_out: list[dict[str, Any]] = []
    for idx, members in enumerate(raw_groups):
        newest = members[-1]
        dismissed_count = sum(1 for m in members if m.get("outcome") == "dismissed")
        filed_count = len(members) - dismissed_count
        notes = [m["review_note"] for m in members if m.get("review_note")]

        backlog_matches: set[str] = set()
        if loaded.items:
            for m in members:
                probe = {**m, "source": {"kind": "run", "run_id": m["run_id"], "finding": m["finding"]}}
                dec = lk.match_against_items(project_id, probe, loaded.items)
                if dec.target_number is not None:
                    backlog_matches.add(bl.item_name(project_id, dec.target_number))
                for mn in dec.maybe_numbers:
                    backlog_matches.add(bl.item_name(project_id, mn))

        groups_out.append({
            "group": group_keys[idx],
            "proposed": {
                "title": newest["title"],
                "description": newest["description"],
                "consequence": newest["consequence"],
                "type": newest["type"],
                "impact": newest["impact"],
                "check": newest["check"],
                "place": copy.deepcopy(newest["place"]),
            },
            "reviews": {
                "filed": filed_count,
                "dismissed": dismissed_count,
                "notes": notes,
            },
            "suggested_decision": "dismissed" if (dismissed_count == len(members) and members) else "open",
            "maybe": sorted(maybe_map[idx]),
            "backlog_matches": sorted(backlog_matches),
            "members": members,
        })

    return {
        "schema_version": 1,
        "project_id": project_id,
        "already_there": already_there,
        "left_out": left_out,
        "groups": groups_out,
    }


def _extract_fill_decisions(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [d for d in raw if isinstance(d, dict)]
    if isinstance(raw, dict):
        for key in ("groups", "decisions"):
            if isinstance(raw.get(key), list):
                return [d for d in raw[key] if isinstance(d, dict)]
    raise ValidationError(
        "backlog fill: --input must be a JSON list of group decisions (or an object with 'groups'/'decisions')",
        details={"reason": "bad_input"},
    )


def execute_fill(
    cfab_dir: Path,
    project_id: str,
    *,
    gathered: Mapping[str, Any],
    raw_decisions: Any,
    preview: bool = False,
    by: str = "user",
    now: str | None = None,
    stage: Callable[[Transaction, dict[int, dict[str, Any]]], list[str]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate and atomically apply first-fill decisions for *project_id*.

    *stage* adds the caller's own writes to the transaction, once the items are as they will be written.
    """
    bl.require_safe_project_id(project_id)
    if not bl.project_exists_for_add(cfab_dir, project_id):
        raise PreconditionError(
            f"Unknown project '{project_id}'",
            details={"reason": "unknown_project", "project_id": project_id},
        )

    projects = pp.registered_projects(cfab_dir)
    proj_entry = next((p for p in projects if p.project_id == project_id), None)
    project_root = proj_entry.root if proj_entry is not None else None
    toplevel = pp.git_toplevel(project_root) if (project_root is not None and project_root.is_dir()) else None
    if project_root is None or not project_root.is_dir() or toplevel is None:
        raise PreconditionError(
            f"Project '{project_id}' has no local Git repository on this computer",
            details={"reason": "no_repository", "project_id": project_id},
        )
    sub_prefix = pp.subproject_prefix(project_root, toplevel)

    groups_list = gathered.get("groups")
    if not isinstance(groups_list, list):
        raise ValidationError("backlog fill: --gathered file has no 'groups' list", details={"reason": "bad_input"})
    groups_by_key = {g["group"]: g for g in groups_list if isinstance(g, dict) and isinstance(g.get("group"), str)}

    decisions_list = _extract_fill_decisions(raw_decisions)
    dec_by_key: dict[str, dict[str, Any]] = {}
    for dec in decisions_list:
        gkey = dec.get("group")
        if isinstance(gkey, str) and gkey:
            dec_by_key[gkey] = dec

    missing_groups = [k for k in groups_by_key if k not in dec_by_key]
    if missing_groups:
        raise ValidationError(
            f"backlog fill: missing decision for group(s): {', '.join(missing_groups)}",
            details={"reason": "group_missing", "missing": missing_groups},
        )

    commit_cache: dict[str, bool] = {}
    line_cache: dict[tuple[str, str], int | None] = {}
    hist_cache: dict[tuple[str, str], bool] = {}

    # Validate same_as links first so group-to-group duplicates fold into their root group.
    same_as_group: dict[str, str] = {}
    same_as_item: dict[str, int] = {}
    loaded_ro = bl.load_backlog(cfab_dir, project_id)
    for gkey in groups_by_key:
        dec = dec_by_key[gkey]
        raw_sa = dec.get("same_as")
        if raw_sa is None:
            continue
        if not isinstance(raw_sa, str) or not raw_sa.strip():
            raise ValidationError(
                f"backlog fill: invalid same_as {raw_sa!r} for {gkey}",
                details={"reason": "bad_same_as", "group": gkey},
            )
        sa = raw_sa.strip()
        if sa in groups_by_key:
            if sa == gkey:
                raise ValidationError(
                    f"backlog fill: {gkey} cannot set same_as to itself",
                    details={"reason": "bad_same_as", "group": gkey},
                )
            same_as_group[gkey] = sa
        else:
            parsed_ref = bl.parse_item_ref(sa)
            if parsed_ref is None or parsed_ref[0] != project_id or parsed_ref[1] not in loaded_ro.items:
                raise ValidationError(
                    f"backlog fill: {gkey} same_as {sa!r} is neither a gathered group nor an existing {project_id} item",
                    details={"reason": "bad_same_as", "group": gkey},
                )
            same_as_item[gkey] = parsed_ref[1]

    # Resolve chains for group-to-group same_as and reject cycles or leave_out targets.
    resolved_same_as_group: dict[str, str] = {}
    for gkey in same_as_group:
        cur = same_as_group[gkey]
        seen_chain = {gkey}
        while cur in same_as_group:
            if cur in seen_chain:
                raise ValidationError(
                    f"backlog fill: cycle in same_as involving {gkey}",
                    details={"reason": "bad_same_as", "group": gkey},
                )
            seen_chain.add(cur)
            cur = same_as_group[cur]
        if dec_by_key[cur].get("decision") == "leave_out":
            raise ValidationError(
                f"backlog fill: {gkey} same_as target {cur} has decision 'leave_out'",
                details={"reason": "bad_same_as", "group": gkey},
            )
        resolved_same_as_group[gkey] = cur

    folded_members: dict[str, list[dict[str, Any]]] = {
        gkey: list(grp.get("members") or []) for gkey, grp in groups_by_key.items()
    }
    for gkey, root_key in resolved_same_as_group.items():
        if dec_by_key[gkey].get("decision") != "leave_out":
            folded_members[root_key].extend(groups_by_key[gkey].get("members") or [])

    def _validate_dec_place(gkey: str, raw_place: Any) -> dict[str, Any] | None:
        if raw_place is None:
            return None
        if not isinstance(raw_place, dict):
            raise ValidationError(
                f"backlog fill: {gkey} place must be a JSON object or null",
                details={"reason": "bad_place", "group": gkey},
            )
        p_path = bl.validate_place_path(raw_place.get("path"))
        p_line = raw_place.get("line")
        if p_line is not None and (isinstance(p_line, bool) or not isinstance(p_line, int) or p_line < 1):
            raise ValidationError(
                f"backlog fill: {gkey} invalid place.line {p_line!r}",
                details={"reason": "bad_place", "group": gkey},
            )
        p_sym = raw_place.get("symbol")
        if p_sym is not None and not isinstance(p_sym, str):
            raise ValidationError(
                f"backlog fill: {gkey} invalid place.symbol {p_sym!r}",
                details={"reason": "bad_place", "group": gkey},
            )
        p_commit = raw_place.get("commit")
        if p_commit is not None and (not isinstance(p_commit, str) or not bl.HEX_SHA_RE.fullmatch(p_commit)):
            raise ValidationError(
                f"backlog fill: {gkey} invalid place.commit {p_commit!r}",
                details={"reason": "bad_place", "group": gkey},
            )
        return {
            "path": p_path,
            "line": p_line if p_path is not None else None,
            "symbol": p_sym if p_path is not None else None,
            "commit": p_commit,
        }

    def _resolve_dismiss_reason(grp: dict[str, Any], dec: dict[str, Any]) -> str:
        raw_reason = dec.get("reason")
        if isinstance(raw_reason, str) and raw_reason.strip():
            return raw_reason.strip()
        notes = (grp.get("reviews") or {}).get("notes") or []
        return "; ".join(str(n).strip() for n in notes if isinstance(n, str) and n.strip())

    validated: list[tuple[str, dict[str, Any], dict[str, Any], dict[str, Any] | None, str | None, str, dict[str, Any] | None]] = []

    for gkey, grp in groups_by_key.items():
        dec = dec_by_key[gkey]
        decision = dec.get("decision")
        if decision not in ("open", "fixed", "dismissed", "leave_out"):
            raise ValidationError(
                f"backlog fill: invalid decision {decision!r} for {gkey}",
                details={"reason": "bad_decision", "group": gkey},
            )
        if decision == "leave_out" or gkey in resolved_same_as_group:
            validated.append((gkey, grp, dec, None, None, "", None))
            continue

        proposed = grp.get("proposed") if isinstance(grp.get("proposed"), dict) else {}

        raw_dec_title = dec.get("title")
        if raw_dec_title is not None:
            if not isinstance(raw_dec_title, str) or not raw_dec_title.strip():
                raise ValidationError(
                    f"backlog fill: {gkey} title cannot be empty",
                    details={"reason": "empty_title", "group": gkey},
                )
            resolved_title = raw_dec_title.strip()
        else:
            raw_prop_title = proposed.get("title")
            if not isinstance(raw_prop_title, str) or not raw_prop_title.strip():
                raise ValidationError(
                    f"backlog fill: {gkey} title cannot be empty",
                    details={"reason": "empty_title", "group": gkey},
                )
            resolved_title = raw_prop_title.strip()

        validated_place = _validate_dec_place(gkey, dec.get("place"))
        validated_proposed_place = _validate_dec_place(gkey, proposed.get("place"))
        for m in folded_members.get(gkey, []):
            if isinstance(m, dict) and m.get("place") is not None:
                _validate_dec_place(gkey, m.get("place"))

        check_rec_raw = dec.get("check") if isinstance(dec.get("check"), dict) else None
        raw_dec_type = dec.get("type")
        if raw_dec_type is not None and raw_dec_type not in bl.TYPES:
            raise ValidationError(
                f"backlog fill: invalid type {raw_dec_type!r} for {gkey}",
                details={"reason": "bad_type", "group": gkey},
            )
        raw_chk_type = check_rec_raw.get("type") if check_rec_raw else None
        if raw_chk_type is not None and raw_chk_type not in bl.TYPES:
            raise ValidationError(
                f"backlog fill: invalid check.type {raw_chk_type!r} for {gkey}",
                details={"reason": "bad_type", "group": gkey},
            )
        item_type = raw_dec_type or raw_chk_type or proposed.get("type")
        if item_type not in bl.TYPES:
            raise ValidationError(
                f"backlog fill: invalid type {item_type!r} for {gkey}",
                details={"reason": "bad_type", "group": gkey},
            )
        impact = dec.get("impact") or proposed.get("impact")
        if impact not in bl.IMPACTS:
            raise ValidationError(
                f"backlog fill: invalid impact {impact!r} for {gkey}",
                details={"reason": "bad_impact", "group": gkey},
            )

        dismiss_reason: str | None = None
        if decision in ("open", "fixed"):
            check_rec = dec.get("check")
            if not isinstance(check_rec, dict):
                raise ValidationError(
                    f"backlog fill: {gkey} ({decision}) requires a check record",
                    details={"reason": "not_checked", "group": gkey},
                )
            commit = check_rec.get("commit")
            if not isinstance(commit, str) or not bl.HEX_SHA_RE.fullmatch(commit) or not pp.commit_exists(toplevel, commit):
                raise ValidationError(
                    f"backlog fill: {gkey} check commit {commit!r} is missing or not in repository",
                    details={"reason": "not_checked", "group": gkey},
                )
            check_to_validate = dict(check_rec)
            if decision == "fixed":
                check_to_validate["result"] = "gone"
            else:
                if check_to_validate.get("result") == "gone":
                    raise ValidationError(
                        f"backlog fill: {gkey} decision 'open' cannot use check result 'gone'",
                        details={"reason": "bad_check", "group": gkey},
                    )
                if not check_to_validate.get("result"):
                    check_to_validate["result"] = "still_there"
            prop_place = validated_place or validated_proposed_place or {}
            faults = bl.validate_check_record_standalone(
                check_to_validate,
                item_label=gkey,
                current_impact=impact,
                current_place_path=prop_place.get("path"),
                repo_toplevel=toplevel,
                sub_prefix=sub_prefix,
                line_cache=line_cache,
                commit_cache=commit_cache,
                history_cache=hist_cache,
            )
            if faults:
                reason = "no_evidence" if decision == "fixed" and any(f.get("field") == "evidence" for f in faults) else "not_checked"
                raise ValidationError(
                    f"backlog fill: {gkey} check validation failed: {faults[0]['message']}",
                    details={"reason": reason, "group": gkey, "faults": faults},
                )
        elif decision == "dismissed":
            dismiss_reason = _resolve_dismiss_reason(grp, dec)
            if not dismiss_reason:
                raise ValidationError(
                    f"backlog fill: {gkey} (dismissed) requires a non-empty reason",
                    details={"reason": "reason_missing", "group": gkey},
                )
        validated.append((gkey, grp, dec, validated_place, dismiss_reason, resolved_title, validated_proposed_place))

    counts = {"open": 0, "fixed": 0, "dismissed": 0, "leave_out": 0}
    for gkey, _grp, dec, _vp, _dr, _rt, _vpp in validated:
        if gkey in resolved_same_as_group and dec["decision"] != "leave_out":
            continue
        counts[dec["decision"]] += 1

    if preview:
        existing_pairs = _existing_sighting_pairs(loaded_ro)
        already = 0
        for gkey, grp, dec, _vp, _dr, _rt, _vpp in validated:
            if dec["decision"] == "leave_out" or gkey in resolved_same_as_group:
                continue
            for m in folded_members.get(gkey, []):
                if (str(m.get("run_id")), str(m.get("finding"))) in existing_pairs:
                    already += 1
        return {"preview": True, "counts": counts, "already_there": already, "backlog": bl.empty_backlog_summary()}, []

    active_entries = [
        row for row in validated if row[2]["decision"] != "leave_out" and row[0] not in resolved_same_as_group
    ]
    if not active_entries:
        if stage is not None:
            with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
                own = stage(txn, bl.load_backlog(cfab_dir, project_id).items)
            return {"preview": False, "counts": counts, "already_there": 0, "backlog": bl.empty_backlog_summary()}, own
        return {"preview": False, "counts": counts, "already_there": 0, "backlog": bl.empty_backlog_summary()}, []

    # Pre-gather Git rename maps and fix-commit ancestry outside any lock.
    new_commits: set[str] = set()
    for _gkey, grp, dec, vp, _dr, _rt, _vpp in active_entries:
        chk = dec.get("check") if isinstance(dec.get("check"), dict) else None
        if chk and isinstance(chk.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(chk["commit"]):
            new_commits.add(chk["commit"])
        if vp and isinstance(vp.get("commit"), str) and bl.HEX_SHA_RE.fullmatch(vp["commit"]):
            new_commits.add(vp["commit"])

    ren_cache: dict[tuple[str, str], dict[str, str]] = {}
    anc_cache: dict[tuple[str, str], bool | None] = {}
    gather_git_facts_for_commits(project_root, loaded_ro, new_commits, ren_cache, anc_cache)

    stamp = now or now_utc()
    summary = bl.empty_backlog_summary()
    touched: list[str] = []

    for attempt in range(MAX_LOCK_RETRIES + 1):
        attempt_summary = bl.empty_backlog_summary()
        attempt_touched: list[str] = []
        try:
            with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, project_id)]) as txn:
                loaded = bl.load_backlog(cfab_dir, project_id)
                if attempt < MAX_LOCK_RETRIES and missing_git_facts_for_commits(
                    project_root, loaded, new_commits, ren_cache, anc_cache
                ):
                    raise RetryWithFreshFacts(project_id)

                existing_pairs = _existing_sighting_pairs(loaded)
                next_num = bl.allocate_next_number(loaded.meta, loaded.items)
                meta = loaded.meta or bl.default_meta(project_id, next_num, stamp)
                dirty: dict[int, dict[str, Any]] = {}
                created_run_ids: dict[int, set[str]] = {}

                for gkey, grp, dec, validated_place, dismiss_reason, title, validated_proposed_place in active_entries:
                    decision = dec["decision"]
                    all_members = folded_members.get(gkey, [])
                    remaining = [
                        m for m in all_members
                        if (str(m.get("run_id")), str(m.get("finding"))) not in existing_pairs
                    ]
                    skipped_count = len(all_members) - len(remaining)
                    attempt_summary["already_there"] += skipped_count
                    if not remaining:
                        continue

                    proposed = grp.get("proposed") if isinstance(grp.get("proposed"), dict) else {}
                    description = str(dec.get("description") if dec.get("description") is not None else proposed.get("description") or "")
                    consequence = str(dec.get("consequence") if dec.get("consequence") is not None else proposed.get("consequence") or "")
                    check_rec = dec.get("check") if isinstance(dec.get("check"), dict) else None
                    eff_check_type = dec.get("type") or (check_rec.get("type") if check_rec else None)
                    item_type = eff_check_type or proposed.get("type") or "bug"
                    impact = dec.get("impact") or proposed.get("impact") or "medium"
                    place = copy.deepcopy(validated_place or validated_proposed_place or {"path": None, "line": None, "symbol": None, "commit": None})
                    if check_rec and check_rec.get("commit"):
                        place["commit"] = check_rec["commit"]
                    # Incorporate check.place into the matching probe so post-move paths match renamed items.
                    match_place = copy.deepcopy(place)
                    if (
                        validated_place is None
                        and check_rec is not None
                        and decision == "open"
                        and (check_rec.get("result") or "still_there") in ("moved", "still_there", "impact_changed")
                        and isinstance(check_rec.get("place"), dict)
                    ):
                        chk_p = check_rec["place"]
                        if "path" in chk_p:
                            new_p = chk_p["path"].strip() if isinstance(chk_p["path"], str) and chk_p["path"].strip() else None
                            path_changed = check_rec.get("result") == "moved" or new_p != match_place.get("path")
                            match_place["path"] = new_p
                            if path_changed:
                                match_place["line"] = chk_p.get("line") if new_p is not None else None
                                match_place["symbol"] = chk_p.get("symbol") if new_p is not None else None
                        if "line" in chk_p and match_place.get("path") is not None:
                            match_place["line"] = chk_p["line"]
                        if "symbol" in chk_p and match_place.get("path") is not None:
                            match_place["symbol"] = chk_p["symbol"]

                    new_c = match_place.get("commit")
                    renames_by_commit: dict[str, dict[str, str]] = {}
                    if isinstance(new_c, str) and new_c:
                        for (old_c, nc), rmap in ren_cache.items():
                            if nc == new_c:
                                renames_by_commit[old_c] = rmap

                    member_run_ids = {str(m["run_id"]) for m in remaining if m.get("run_id")}
                    explicit_target = same_as_item.get(gkey)
                    if explicit_target is not None:
                        if explicit_target not in loaded.items:
                            raise PreconditionError(
                                f"Unknown backlog item: {bl.item_name(project_id, explicit_target)}",
                                details={"reason": "unknown_item", "group": gkey},
                            )
                        match_dec = lk.MatchDecision("same", explicit_target, 1.0, [], "known")
                    else:
                        # Exclude items created in this fill pass that share a run_id with this distinct group.
                        eligible_items = {
                            num: it for num, it in loaded.items.items()
                            if not (created_run_ids.get(num, set()) & member_run_ids)
                        }
                        newest_m = remaining[-1]
                        probe = {
                            "title": title,
                            "check": proposed.get("check"),
                            "place": match_place,
                            "evidence": copy.deepcopy(newest_m.get("evidence") or []),
                            "run_id": newest_m.get("run_id"),
                            "source": {"kind": "run", "run_id": newest_m.get("run_id"), "finding": newest_m.get("finding")},
                        }
                        match_dec = lk.match_against_items(
                            project_id, probe, eligible_items, renames_by_commit=renames_by_commit
                        )

                    if match_dec.outcome == "same" and match_dec.target_number is not None:
                        standing_num = bl.standing_number(loaded.items, match_dec.target_number)
                        target = loaded.items[standing_num]
                        fix_contained: bool | None = None
                        if decision == "open" and target.get("state") == "fixed" and isinstance(new_c, str) and new_c:
                            res = target.get("resolution")
                            fix_c = res.get("commit") if isinstance(res, dict) else None
                            if isinstance(fix_c, str) and fix_c:
                                fix_contained = anc_cache.get((fix_c, new_c))

                        for m in remaining:
                            src_obj = {
                                "kind": "run",
                                "run_id": m["run_id"],
                                "finding": m["finding"],
                                "epic": m.get("epic"),
                                "feature": m.get("feature"),
                            }
                            prob_obj = {
                                "title": m.get("title") or title,
                                "description": m.get("description") or "",
                                "impact": m.get("impact") or impact,
                                "check": m.get("check"),
                                "place": bl.normalize_place(copy.deepcopy(m.get("place") or place)),
                                "evidence": copy.deepcopy(m.get("evidence") or []),
                            }
                            bl.record_sighting_on_item(
                                project_id,
                                target,
                                prob_obj,
                                how=match_dec.how,
                                source=src_obj,
                                by=by,
                                now=stamp,
                                summary=attempt_summary,
                                fix_contained=fix_contained,
                                allow_reopen=(decision == "open"),
                            )
                            existing_pairs.add((str(m["run_id"]), str(m["finding"])))

                        # Apply the user's validated fill decision and check record to the matched item.
                        if decision == "open" and check_rec is not None:
                            rec_to_apply = {
                                **check_rec,
                                "result": check_rec.get("result") or "still_there",
                                "type": eff_check_type,
                            }
                            bl.apply_check_record(target, rec_to_apply, by=by, now=stamp)
                        elif decision == "fixed" and check_rec is not None:
                            if target.get("state") != "fixed":
                                rec_to_apply = {**check_rec, "result": "gone", "type": eff_check_type}
                                bl.apply_check_record(target, rec_to_apply, by=by, now=stamp)
                            else:
                                if eff_check_type in bl.TYPES:
                                    target["type"] = eff_check_type
                                    target["type_sure"] = True
                                note_val = check_rec.get("note")
                                target["last_check"] = {
                                    "at": stamp,
                                    "commit": check_rec["commit"],
                                    "by": by,
                                    "result": "gone",
                                    "note": str(note_val).strip() if isinstance(note_val, str) and note_val.strip() else None,
                                    "evidence": copy.deepcopy([e for e in (check_rec.get("evidence") or []) if isinstance(e, dict)]),
                                }
                                target["updated_at"] = stamp
                        elif decision == "dismissed":
                            if eff_check_type in bl.TYPES:
                                target["type"] = eff_check_type
                                target["type_sure"] = True
                            if target.get("state") in ("open", "planned") and dismiss_reason:
                                bl.dismiss_item(target, reason=dismiss_reason, by=by, now=stamp)
                            elif target.get("state") == "dismissed":
                                target_name = bl.item_name(project_id, standing_num)
                                if target_name not in attempt_summary["still_dismissed"]:
                                    attempt_summary["still_dismissed"].append(target_name)

                        dirty[standing_num] = target
                        continue

                    # Create new item with all remaining members as sightings.
                    sightings = []
                    for m in remaining:
                        sightings.append({
                            "at": stamp,
                            "source": {
                                "kind": "run",
                                "run_id": m["run_id"],
                                "finding": m["finding"],
                                "epic": m.get("epic"),
                                "feature": m.get("feature"),
                            },
                            "how": "filed",
                            "check": m.get("check"),
                            "title": m.get("title") or title,
                            "description": m.get("description") or "",
                            "impact": m.get("impact") or impact,
                            "place": bl.normalize_place(copy.deepcopy(m.get("place") or place)),
                            "evidence": copy.deepcopy(m.get("evidence") or []),
                        })
                        existing_pairs.add((str(m["run_id"]), str(m["finding"])))

                    new_item = bl.make_item(
                        number=next_num,
                        title=title,
                        item_type=item_type,
                        type_sure=bool(eff_check_type in bl.TYPES),
                        impact=impact,
                        description=description,
                        consequence=consequence,
                        place=place,
                        sightings=sightings,
                        maybe_same_as=list(match_dec.maybe_numbers),
                        by=by,
                        now=stamp,
                    )
                    if decision == "open" and check_rec is not None:
                        rec_to_apply = {
                            **check_rec,
                            "result": check_rec.get("result") or "still_there",
                            "type": eff_check_type,
                        }
                        bl.apply_check_record(new_item, rec_to_apply, by=by, now=stamp)
                    elif decision == "fixed" and check_rec is not None:
                        rec_to_apply = {**check_rec, "result": "gone", "type": eff_check_type}
                        bl.apply_check_record(new_item, rec_to_apply, by=by, now=stamp)
                    elif decision == "dismissed" and dismiss_reason:
                        bl.dismiss_item(new_item, reason=dismiss_reason, by=by, now=stamp)

                    loaded.items[next_num] = new_item
                    created_run_ids[next_num] = member_run_ids
                    dirty[next_num] = new_item
                    name = bl.item_name(project_id, next_num)
                    attempt_summary["filed"].append(name)
                    for mn in match_dec.maybe_numbers:
                        attempt_summary["maybe"].append({"item": name, "same_as": bl.item_name(project_id, mn)})
                    next_num += 1

                if dirty:
                    meta["next_number"] = next_num
                    meta["updated_at"] = stamp
                    attempt_touched = bl.stage_backlog_writes(
                        txn,
                        cfab_dir,
                        project_id,
                        meta,
                        dirty,
                        all_numbers=set(loaded.items.keys()),
                        now=stamp,
                    )
                if stage is not None:
                    attempt_touched = [*attempt_touched, *stage(txn, loaded.items)]
            summary = attempt_summary
            touched = attempt_touched
            break
        except RetryWithFreshFacts:
            fresh_ro = bl.load_backlog(cfab_dir, project_id)
            gather_git_facts_for_commits(project_root, fresh_ro, new_commits, ren_cache, anc_cache)

    return {"preview": False, "counts": counts, "already_there": summary["already_there"], "backlog": summary}, touched
