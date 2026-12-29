"""Resolve project, relative path, line carry-back, commit, and renames for backlog items."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .. import local_config, project_resolver
from ..index_engine import repo as git_repo
from ..validation.errors import PreconditionError

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
_CITATION_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*):(.+)$")
_REF_LINE_RE = re.compile(r":(\d+)(?:-\d+)?$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_SCRATCH_PREFIXES = ("/tmp/", "/var/tmp/", "/var/folders/")


def _is_safe_git_ref(ref: Any) -> bool:
    """Reject leading dashes, empty strings, control chars, or whitespace in Git refs."""
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        return False
    return not any(ch.isspace() or ch == "\x00" for ch in ref)


@dataclass(frozen=True)
class ProjectEntry:
    project_id: str
    root: Path | None
    name: str


@dataclass(frozen=True)
class PlaceResult:
    project_id: str | None
    place: dict[str, Any]
    skipped_reason: str | None = None


def registered_projects(cfab_dir: Path, cfg: local_config.LocalConfig | None = None) -> list[ProjectEntry]:
    """Return every registered project with its resolved local path (if any) in registry order."""
    entries = project_resolver.read_project_entries(cfab_dir / "knowledge")
    if not entries:
        return []
    loaded_cfg = cfg if cfg is not None else local_config.load()
    result: list[ProjectEntry] = []
    for entry in entries:
        pid = entry.get("id")
        if not isinstance(pid, str) or not pid:
            continue
        resolved = project_resolver.resolve(pid, entry, loaded_cfg)
        raw_path = resolved.get("path")
        root = Path(os.path.abspath(raw_path)) if raw_path else None
        result.append(ProjectEntry(project_id=pid, root=root, name=str(entry.get("name") or pid)))
    return result


def _norm_abs(path: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def strip_prefix_component(raw_path: str, prefix: str) -> str | None:
    """Strip *prefix* from *raw_path* only on whole path-component boundaries."""
    clean_prefix = prefix.rstrip("/")
    if not clean_prefix:
        return None
    if raw_path == clean_prefix:
        return ""
    if raw_path.startswith(clean_prefix + "/"):
        return raw_path[len(clean_prefix) + 1:]
    return None


def resolve_run_project(
    projects: list[ProjectEntry],
    project_root: str | Path | None,
    project_name: str | None = None,
) -> str | None:
    """Find the registered project for *project_root* using deepest ancestor, project_name, then order."""
    by_id = {p.project_id: p for p in projects}
    if project_root is not None:
        target = _norm_abs(project_root)
        matches: list[tuple[int, int, str]] = []
        for idx, p in enumerate(projects):
            if p.root is not None and _is_under(target, p.root):
                matches.append((len(p.root.parts), -idx, p.project_id))
        if matches:
            max_depth = max(m[0] for m in matches)
            deepest = [m[2] for m in matches if m[0] == max_depth]
            if len(deepest) == 1:
                return deepest[0]
            if project_name and project_name in deepest:
                return project_name
            return deepest[0]

    if project_name and project_name in by_id:
        return project_name
    return None


def git_toplevel(repo_dir: Path) -> Path | None:
    """Return the Git repository toplevel for *repo_dir*, or None if not in a Git work tree."""
    if not repo_dir.is_dir():
        return None
    try:
        completed = git_repo.run_git(repo_dir, ["rev-parse", "--show-toplevel"], ok_codes=(0, 128))
    except PreconditionError:
        return None
    if completed.returncode != 0:
        return None
    out = completed.stdout
    text = (out.decode("utf-8", errors="replace") if isinstance(out, bytes) else out).strip()
    return _norm_abs(text) if text else None


def merge_base(repo_dir: Path, base_branch: str, dev_branch: str) -> str | None:
    """Compute the merge base commit between *base_branch* and *dev_branch*, or None on failure."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(base_branch) or not _is_safe_git_ref(dev_branch):
        return None
    try:
        completed = git_repo.run_git(
            repo_dir, ["merge-base", "--end-of-options", base_branch, dev_branch], ok_codes=(0, 1, 128)
        )
    except PreconditionError:
        return None
    if completed.returncode != 0:
        return None
    out = completed.stdout
    sha = (out.decode("utf-8", errors="replace") if isinstance(out, bytes) else out).strip()
    return sha or None


def branch_tip(repo_dir: Path, branch: str) -> str | None:
    """Resolve a branch or ref to its full commit SHA, or None on failure."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(branch):
        return None
    try:
        completed = git_repo.run_git(
            repo_dir, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{branch}^{{commit}}"], ok_codes=(0, 1, 128)
        )
    except PreconditionError:
        return None
    if completed.returncode != 0:
        return None
    out = completed.stdout
    sha = (out.decode("utf-8", errors="replace") if isinstance(out, bytes) else out).strip()
    return sha or None


def _parse_diff_hunks(diff_text: str) -> list[tuple[int, int, int, int]]:
    hunks: list[tuple[int, int, int, int]] = []
    for match in _HUNK_RE.finditer(diff_text):
        old_start = int(match.group(1))
        old_count = int(match.group(2)) if match.group(2) is not None else 1
        new_start = int(match.group(3))
        new_count = int(match.group(4)) if match.group(4) is not None else 1
        hunks.append((old_start, old_count, new_start, new_count))
    return hunks


def diff_hunks(
    repo_dir: Path,
    old_ref: str,
    new_ref: str | None,
    repo_rel_path: str,
    *,
    old_repo_rel_path: str | None = None,
) -> list[tuple[int, int, int, int]] | None:
    """Read unified-0 diff hunks for *repo_rel_path* between two commits (or working tree if *new_ref* is None)."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(old_ref) or not repo_rel_path:
        return None
    if new_ref is not None and not _is_safe_git_ref(new_ref):
        return None
    args = [
        "-c", "diff.noprefix=false",
        "-c", "color.diff=never",
        "-c", "core.quotepath=false",
        "diff", "-U0", "--no-ext-diff", "--no-color",
        "--src-prefix=a/", "--dst-prefix=b/",
        "--end-of-options",
    ]
    if old_repo_rel_path is not None and old_repo_rel_path != repo_rel_path and new_ref is not None:
        # Compare old and new blobs directly so renamed files diff against their prior content.
        args.extend([f"{old_ref}:{old_repo_rel_path}", f"{new_ref}:{repo_rel_path}"])
    else:
        args.append(old_ref)
        if new_ref is not None:
            args.append(new_ref)
        args.extend(["--", repo_rel_path])
    try:
        completed = git_repo.run_git(repo_dir, args, ok_codes=(0, 1))
    except PreconditionError:
        return None
    out = completed.stdout
    text = out.decode("utf-8", errors="replace") if isinstance(out, bytes) else (out or "")
    return _parse_diff_hunks(text)


def carry_line_back(
    repo_dir: Path,
    base_commit: str,
    dev_ref: str,
    repo_rel_path: str,
    line: int,
) -> int:
    """Carry a line number back from *dev_ref* to *base_commit*; unchanged on Git errors."""
    hunks = diff_hunks(repo_dir, base_commit, dev_ref, repo_rel_path)
    if hunks is None:
        return line
    delta = 0
    for old_start, old_count, new_start, new_count in hunks:
        if new_count == 0:
            if line > new_start:
                delta += old_count
            else:
                break
        else:
            if line < new_start:
                break
            if new_start <= line < new_start + new_count:
                return max(1, old_start)
            delta += old_count - new_count
    return max(1, line + delta)


def carry_line_forward(
    repo_dir: Path,
    old_commit: str,
    new_ref: str | None,
    repo_rel_path: str,
    line: int,
    *,
    old_repo_rel_path: str | None = None,
) -> int | None:
    """Carry a line number forward from *old_commit* to *new_ref*; returns None if that line was modified."""
    hunks = diff_hunks(repo_dir, old_commit, new_ref, repo_rel_path, old_repo_rel_path=old_repo_rel_path)
    if hunks is None:
        return line
    delta = 0
    for old_start, old_count, new_start, new_count in hunks:
        if old_count == 0:
            if line > old_start:
                delta += new_count
            else:
                break
        else:
            if line < old_start:
                break
            if old_start <= line < old_start + old_count:
                return None
            delta += new_count - old_count
    return max(1, line + delta)


def diff_name_status(repo_dir: Path, old_commit: str, new_ref: str | None = None) -> dict[str, tuple[str, str | None]] | None:
    """Run one `git diff --name-status -M -z` and return {old_path: (status_letter, new_path_or_None)}."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(old_commit):
        return None
    if new_ref is not None and not _is_safe_git_ref(new_ref):
        return None
    args = [
        "-c", "core.quotepath=false",
        "diff", "--no-ext-diff", "--no-color", "--name-status", "-M", "-z",
        "--end-of-options",
        old_commit,
    ]
    if new_ref is not None:
        args.append(new_ref)
    try:
        completed = git_repo.run_git(repo_dir, args, ok_codes=(0,))
    except PreconditionError:
        return None
    raw = completed.stdout
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    tokens = [t for t in (raw or b"").split(b"\0") if t]
    result: dict[str, tuple[str, str | None]] = {}
    i = 0
    while i < len(tokens):
        try:
            status = tokens[i].decode("ascii")
        except UnicodeDecodeError:
            i += 1
            continue
        letter = status[:1]
        if letter in ("R", "C"):
            if i + 2 >= len(tokens):
                break
            try:
                old_p = tokens[i + 1].decode("utf-8")
                new_p = tokens[i + 2].decode("utf-8")
                result[old_p] = (letter, new_p)
            except UnicodeDecodeError:
                pass
            i += 3
        else:
            if i + 1 >= len(tokens):
                break
            try:
                path_str = tokens[i + 1].decode("utf-8")
                result[path_str] = (letter, None)
            except UnicodeDecodeError:
                pass
            i += 2
    return result


def renames_between(repo_dir: Path, old_commit: str, new_commit: str) -> dict[str, str]:
    """Return {old_path: new_path} for renamed files between *old_commit* and *new_commit*."""
    entries = diff_name_status(repo_dir, old_commit, new_commit)
    if not entries:
        return {}
    return {old_p: new_p for old_p, (letter, new_p) in entries.items() if letter == "R" and new_p is not None}


def is_scratch_or_traversal(raw: str) -> bool:
    """True when *raw* points into scratch/non-relative paths or uses '..' path traversal."""
    cleaned = raw.strip()
    if not cleaned:
        return True
    if any(cleaned.startswith(p) for p in _SCRATCH_PREFIXES):
        return True
    if cleaned.startswith(("~", "\\")) or "://" in cleaned or _DRIVE_PREFIX_RE.match(cleaned):
        return True
    if ".." in cleaned.replace("\\", "/").split("/"):
        return True
    return False


def _deepest_project_containing(projects: list[ProjectEntry], abs_file: Path) -> tuple[str, str] | None:
    best: tuple[int, int, str, str] | None = None
    for idx, p in enumerate(projects):
        if p.root is None:
            continue
        if _is_under(abs_file, p.root):
            rel = abs_file.relative_to(p.root).as_posix()
            if rel in ("", "."):
                continue
            cand = (len(p.root.parts), -idx, p.project_id, rel)
            if best is None or cand > best:
                best = cand
    return (best[2], best[3]) if best is not None else None


def _try_place_candidate(
    raw_candidate: str,
    *,
    projects: list[ProjectEntry],
    run_project_id: str | None,
    worktree_prefixes: list[str],
    project_root: Path | None,
    toplevel: Path | None,
) -> tuple[str | None, str | None, str | None]:
    """Try to turn one candidate path string into (project_id, project_rel_path, repo_rel_path)."""
    cleaned = raw_candidate.strip()
    if not cleaned:
        return None, None, None

    by_id = {p.project_id: p for p in projects}

    # Explicit '<project_id>:<path>' citation
    m_cit = _CITATION_RE.match(cleaned)
    if m_cit and m_cit.group(1) in by_id:
        cit_proj = m_cit.group(1)
        cit_rel = m_cit.group(2).lstrip("/")
        if is_scratch_or_traversal(cit_rel):
            return None, None, None
        return cit_proj, cit_rel, None

    # Strip worktree or neighbour prefixes (whole components only) before scratch check
    stripped_wt: str | None = None
    for pref in worktree_prefixes:
        stripped = strip_prefix_component(cleaned, pref)
        if stripped is not None:
            stripped_wt = stripped
            break

    if stripped_wt is not None:
        if is_scratch_or_traversal(stripped_wt):
            return None, None, None
        base_dir = toplevel or project_root
        if base_dir is not None:
            abs_file = base_dir / stripped_wt
            contained = _deepest_project_containing(projects, abs_file)
            if contained is not None:
                return contained[0], contained[1], stripped_wt
        if run_project_id is not None:
            return run_project_id, stripped_wt, stripped_wt
        return None, None, None

    # Absolute path: check registered projects and project_root before scratch prefixes
    # because test repositories often live under /tmp/.
    if os.path.isabs(cleaned):
        if ".." in Path(cleaned).parts:
            return None, None, None
        abs_file = _norm_abs(cleaned)
        contained = _deepest_project_containing(projects, abs_file)
        if contained is not None:
            repo_rel = abs_file.relative_to(toplevel).as_posix() if (toplevel is not None and _is_under(abs_file, toplevel)) else None
            return contained[0], contained[1], repo_rel
        if project_root is not None and _is_under(abs_file, project_root):
            rel = abs_file.relative_to(project_root).as_posix()
            if run_project_id is not None and not is_scratch_or_traversal(rel):
                repo_rel = abs_file.relative_to(toplevel).as_posix() if (toplevel is not None and _is_under(abs_file, toplevel)) else rel
                return run_project_id, rel, repo_rel
        return None, None, None

    # Relative path
    if is_scratch_or_traversal(cleaned):
        return None, None, None
    rel_clean = cleaned
    while rel_clean.startswith("./"):
        rel_clean = rel_clean[2:]
    if not rel_clean:
        return None, None, None
    base_dir = toplevel or project_root
    if base_dir is not None:
        # Check if relative path resolves against project_root first, then toplevel
        for anchor in ([project_root, toplevel] if project_root and toplevel and project_root != toplevel else [base_dir]):
            if anchor is None:
                continue
            abs_file = anchor / rel_clean
            contained = _deepest_project_containing(projects, abs_file)
            if contained is not None:
                repo_rel = abs_file.relative_to(toplevel).as_posix() if (toplevel is not None and _is_under(abs_file, toplevel)) else rel_clean
                return contained[0], contained[1], repo_rel
    if run_project_id is not None:
        return run_project_id, rel_clean, rel_clean
    return None, None, None


def _evidence_candidates(evidence: list[Any] | None) -> list[tuple[str, int | None]]:
    out: list[tuple[str, int | None]] = []
    for ev in evidence or []:
        if not isinstance(ev, Mapping):
            continue
        ref = ev.get("ref")
        if not isinstance(ref, str) or not ref.strip():
            continue
        ref_str = ref.strip()
        line_val: int | None = None
        m = _REF_LINE_RE.search(ref_str)
        if m:
            line_val = int(m.group(1))
            ref_str = ref_str[:m.start()]
        if ref_str:
            out.append((ref_str, line_val))
    return out


def resolve_finding_place(
    projects: list[ProjectEntry],
    *,
    raw_path: str | None,
    line: int | None,
    symbol: str | None,
    evidence: list[Any] | None,
    run_state: Mapping[str, Any] | None,
    fallback_project: str | None = None,
    deferred_new: bool = False,
) -> PlaceResult:
    """Resolve project, relative path, line, symbol, and commit for one finding."""
    project_root_str = run_state.get("project_root") if isinstance(run_state, Mapping) else None
    project_root = _norm_abs(project_root_str) if isinstance(project_root_str, str) and project_root_str else None
    project_name = run_state.get("project_name") if isinstance(run_state, Mapping) else None
    worktree_str = run_state.get("worktree_path") if isinstance(run_state, Mapping) else None

    # Longest neighbour prefixes first so '-base'/'-review' match before bare worktree_path
    worktree_prefixes: list[str] = []
    if isinstance(worktree_str, str) and worktree_str.strip():
        wt = worktree_str.rstrip("/")
        worktree_prefixes = [f"{wt}-review", f"{wt}-base", wt]

    run_project_id = resolve_run_project(projects, project_root, project_name if isinstance(project_name, str) else None)
    if run_project_id is None and fallback_project:
        by_id = {p.project_id for p in projects}
        if fallback_project in by_id:
            run_project_id = fallback_project

    toplevel = git_toplevel(project_root) if project_root is not None else None

    resolved_proj: str | None = None
    resolved_rel: str | None = None
    repo_rel: str | None = None
    resolved_line: int | None = line
    resolved_symbol: str | None = symbol

    if isinstance(raw_path, str) and raw_path.strip():
        resolved_proj, resolved_rel, repo_rel = _try_place_candidate(
            raw_path,
            projects=projects,
            run_project_id=run_project_id,
            worktree_prefixes=worktree_prefixes,
            project_root=project_root,
            toplevel=toplevel,
        )

    if resolved_rel is None:
        for ev_path, ev_line in _evidence_candidates(evidence):
            cand_proj, cand_rel, cand_repo_rel = _try_place_candidate(
                ev_path,
                projects=projects,
                run_project_id=run_project_id,
                worktree_prefixes=worktree_prefixes,
                project_root=project_root,
                toplevel=toplevel,
            )
            if cand_rel is not None and cand_proj is not None:
                resolved_proj, resolved_rel, repo_rel = cand_proj, cand_rel, cand_repo_rel
                if resolved_line is None:
                    resolved_line = ev_line
                break

    if resolved_proj is None:
        resolved_proj = run_project_id
    if resolved_proj is None:
        return PlaceResult(project_id=None, place={"path": None, "line": None, "symbol": None, "commit": None}, skipped_reason="no_project")

    if resolved_rel is None:
        resolved_line = None
        resolved_symbol = None

    commit: str | None = None
    if isinstance(run_state, Mapping) and project_root is not None and project_root.is_dir():
        same_repo = resolved_proj == run_project_id
        resolved_entry = next((p for p in projects if p.project_id == resolved_proj), None)
        if not same_repo and toplevel is not None and resolved_entry is not None and resolved_entry.root is not None:
            resolved_top = git_toplevel(resolved_entry.root) if resolved_entry.root.is_dir() else None
            if resolved_top is not None and resolved_top == toplevel:
                same_repo = True
                if repo_rel is None and resolved_rel is not None:
                    repo_rel = to_git_path(resolved_rel, subproject_prefix(resolved_entry.root, toplevel))
        if same_repo:
            base_branch = run_state.get("base_branch")
            dev_branch = run_state.get("dev_branch")
            git_dir = toplevel or project_root
            if deferred_new:
                if isinstance(dev_branch, str) and dev_branch:
                    commit = branch_tip(git_dir, dev_branch)
            else:
                if isinstance(base_branch, str) and isinstance(dev_branch, str) and base_branch and dev_branch:
                    mb = merge_base(git_dir, base_branch, dev_branch)
                    if mb is not None:
                        commit = mb
                        if resolved_line is not None and repo_rel is not None:
                            resolved_line = carry_line_back(git_dir, mb, dev_branch, repo_rel, resolved_line)

    return PlaceResult(
        project_id=resolved_proj,
        place={
            "path": resolved_rel,
            "line": resolved_line,
            "symbol": resolved_symbol,
            "commit": commit,
        },
        skipped_reason=None,
    )


def current_branch(repo_dir: Path) -> str | None:
    """Return the checked-out branch name in *repo_dir* (or 'HEAD' when detached)."""
    if not repo_dir.is_dir():
        return None
    try:
        completed = git_repo.run_git(repo_dir, ["rev-parse", "--abbrev-ref", "HEAD"], ok_codes=(0,))
    except PreconditionError:
        return None
    text = completed.stdout.decode("utf-8", errors="replace").strip() if isinstance(completed.stdout, bytes) else (completed.stdout or "").strip()
    return text or None


def commit_exists(repo_dir: Path, sha: str) -> bool:
    """True when *sha* is a valid commit object in *repo_dir*."""
    if not repo_dir.is_dir() or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{4,40}", sha):
        return False
    try:
        git_repo.run_git(repo_dir, ["cat-file", "-e", f"{sha}^{{commit}}"], ok_codes=(0,))
        return True
    except PreconditionError:
        return False


def commit_file_lines(repo_dir: Path, commit: str, git_path: str) -> int | None:
    """Return the 1-based line count of *git_path* at *commit*, or None when absent in that snapshot."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(commit) or not git_path or "\x00" in git_path:
        return None
    try:
        completed = git_repo.run_git(repo_dir, ["show", "--end-of-options", f"{commit}:{git_path}"], ok_codes=(0,))
    except PreconditionError:
        return None
    raw = completed.stdout if isinstance(completed.stdout, bytes) else (completed.stdout or "").encode("utf-8")
    if not raw:
        return 0
    return len(raw.splitlines())


def file_existed_before_commit(repo_dir: Path, commit: str, git_path: str) -> bool:
    """True when *git_path* existed in *commit* or any ancestor commit."""
    if not repo_dir.is_dir() or not _is_safe_git_ref(commit) or not git_path:
        return False
    try:
        completed = git_repo.run_git(
            repo_dir,
            ["log", "-n", "1", "--format=%H", "--end-of-options", commit, "--", git_path],
            ok_codes=(0,),
        )
    except PreconditionError:
        return False
    text = completed.stdout.decode("utf-8", errors="replace").strip() if isinstance(completed.stdout, bytes) else (completed.stdout or "").strip()
    return bool(text)


def working_tree_dirty_status(repo_dir: Path) -> dict[str, str]:
    """Return {git_path: porcelain_xy} for modified/deleted/untracked paths in *repo_dir*."""
    if not repo_dir.is_dir():
        return {}
    try:
        completed = git_repo.run_git(repo_dir, ["-c", "core.quotepath=false", "status", "--porcelain", "-z"], ok_codes=(0,))
    except PreconditionError:
        return {}
    raw = completed.stdout if isinstance(completed.stdout, bytes) else (completed.stdout or "").encode("utf-8")
    tokens = raw.split(b"\0")
    dirty: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if len(tok) < 4:
            i += 1
            continue
        try:
            decoded = tok.decode("utf-8")
        except UnicodeDecodeError:
            i += 1
            continue
        xy = decoded[:2]
        path = decoded[3:]
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            if i + 1 < len(tokens):
                try:
                    old_p = tokens[i + 1].decode("utf-8")
                    dirty[old_p] = xy
                except UnicodeDecodeError:
                    pass
                i += 2
            else:
                i += 1
            dirty[path] = xy
        else:
            dirty[path] = xy
            i += 1
    return dirty


def subproject_prefix(project_root: Path | None, toplevel: Path | None) -> str:
    """Return POSIX subproject prefix relative to *toplevel*, or empty string."""
    if project_root is None or toplevel is None or project_root == toplevel:
        return ""
    try:
        return project_root.relative_to(toplevel).as_posix().rstrip("/")
    except ValueError:
        return ""


def to_git_path(rel_path: str, sub_prefix: str) -> str:
    """Translate a project-relative path into a repository-relative Git path."""
    clean = rel_path.lstrip("/")
    return f"{sub_prefix}/{clean}" if sub_prefix else clean


def from_git_path(git_path: str, sub_prefix: str) -> str | None:
    """Translate a repository-relative Git path into a project-relative path, or None if outside."""
    if not sub_prefix:
        return git_path
    prefix = sub_prefix + "/"
    if git_path.startswith(prefix):
        return git_path[len(prefix):]
    return None


def compute_backlog_changes(
    cfab_dir: Path,
    project_id: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify code changes since each item's check/place commit using one git diff per base commit."""
    from . import backlog as bl

    projects = registered_projects(cfab_dir)
    entry = next((p for p in projects if p.project_id == project_id), None)
    project_root = entry.root if entry is not None else None
    toplevel = git_toplevel(project_root) if (project_root is not None and project_root.is_dir()) else None

    if project_root is None or not project_root.is_dir() or toplevel is None:
        return {
            "project_id": project_id,
            "checkable": False,
            "reason": "project repository is not available on this computer",
            "branch": None,
            "commit": None,
            "items": [],
        }

    head_sha = branch_tip(toplevel, "HEAD")
    branch = current_branch(toplevel)
    if not head_sha:
        return {
            "project_id": project_id,
            "checkable": False,
            "reason": "repository has no HEAD commit",
            "branch": branch,
            "commit": None,
            "items": [],
        }

    sub_prefix = subproject_prefix(project_root, toplevel)
    dirty_map = working_tree_dirty_status(toplevel)

    commit_exists_cache: dict[str, bool] = {}
    diff_cache: dict[str, dict[str, tuple[str, str | None]] | None] = {}

    def has_commit(sha: str) -> bool:
        if sha not in commit_exists_cache:
            commit_exists_cache[sha] = commit_exists(toplevel, sha)
        return commit_exists_cache[sha]

    def diff_from(sha: str) -> dict[str, tuple[str, str | None]]:
        if sha not in diff_cache:
            diff_cache[sha] = diff_name_status(toplevel, sha, head_sha) or {}
        return diff_cache[sha] or {}

    rows: list[dict[str, Any]] = []
    for item in items:
        num = item["number"]
        name = bl.item_name(project_id, num)
        place = item.get("place") if isinstance(item.get("place"), dict) else {}
        rel_path = place.get("path") if isinstance(place.get("path"), str) and place.get("path").strip() else None
        old_line = place.get("line") if isinstance(place.get("line"), int) and not isinstance(place.get("line"), bool) else None
        last_check = item.get("last_check") if isinstance(item.get("last_check"), dict) else {}
        base_commit = last_check.get("commit") or place.get("commit")

        row: dict[str, Any] = {
            "item": name,
            "number": num,
            "state": item.get("state"),
            "path": rel_path,
            "line": old_line,
            "commit": base_commit,
            "status": "unknown",
            "new_path": None,
            "new_line": None,
            "uncommitted": False,
        }

        if rel_path is None:
            row["status"] = "no_file"
            rows.append(row)
            continue

        if not isinstance(base_commit, str) or not base_commit or not has_commit(base_commit):
            row["status"] = "unknown"
            rows.append(row)
            continue

        git_path = to_git_path(rel_path, sub_prefix)
        if base_commit == head_sha:
            entry_diff = None
        else:
            entry_diff = diff_from(base_commit).get(git_path)

        if entry_diff is not None:
            letter, new_git_path = entry_diff
            if letter == "D":
                row["status"] = "gone"
            elif letter == "R" and new_git_path is not None:
                mapped = from_git_path(new_git_path, sub_prefix)
                if mapped is None:
                    row["status"] = "gone"
                else:
                    row["status"] = "moved"
                    row["new_path"] = mapped
                    if old_line is not None:
                        row["new_line"] = carry_line_forward(
                            toplevel, base_commit, head_sha, new_git_path, old_line, old_repo_rel_path=git_path
                        )
            else:
                row["status"] = "changed"
                if old_line is not None:
                    row["new_line"] = carry_line_forward(toplevel, base_commit, head_sha, git_path, old_line)
        else:
            # File unchanged between base_commit and HEAD; inspect working tree.
            xy = dirty_map.get(git_path)
            if xy:
                if "D" in xy:
                    row["status"] = "gone"
                    row["uncommitted"] = True
                else:
                    row["status"] = "changed"
                    row["uncommitted"] = True
                    if old_line is not None:
                        row["new_line"] = carry_line_forward(toplevel, base_commit, None, git_path, old_line)
            else:
                row["status"] = "unchanged"
                row["new_line"] = old_line

        rows.append(row)

    return {
        "project_id": project_id,
        "checkable": True,
        "reason": None,
        "branch": branch,
        "commit": head_sha,
        "items": rows,
    }
