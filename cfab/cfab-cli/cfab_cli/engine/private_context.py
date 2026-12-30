"""What must not leave this computer: the names and places that a text for others may not hold."""

from __future__ import annotations

import getpass
import os
import socket
from pathlib import Path

from ..index_engine import repo as git_repo
from ..validation.errors import PreconditionError
from . import private_text as pt
from . import problem_place as pp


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


def private_context(cfab_dir: Path, project_id: str) -> pt.PrivateTextContext:
    """Collect the private words of this store and this computer for one project's texts."""
    projects = pp.registered_projects(cfab_dir)
    entry = next((p for p in projects if p.project_id == project_id), None)
    project_root = entry.root if entry is not None else None
    toplevel = pp.git_toplevel(project_root) if (project_root is not None and project_root.is_dir()) else None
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
    run_ids, epic_features = _collect_store_run_ids_and_plans(cfab_dir)
    store_real = str(cfab_dir.resolve())
    store_given = os.path.abspath(str(cfab_dir))
    return pt.PrivateTextContext(
        project_id=project_id,
        project_root=str(project_root) if project_root is not None else None,
        other_projects={
            p.project_id: (str(p.root) if p.root is not None else None) for p in projects if p.project_id != project_id
        },
        store_root=store_real,
        extra_store_roots=[store_given] if store_given != store_real else [],
        login_name=login_name,
        git_user_name=_read_git_config(toplevel, "user.name"),
        git_user_email=_read_git_config(toplevel, "user.email"),
        hostnames=hostnames,
        run_ids=run_ids,
        epic_features=epic_features,
    )
