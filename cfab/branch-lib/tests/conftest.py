"""Shared fixtures for the branch-lib co-located test harness.

``cfab_branch`` resolves its paths from ``Path.home()`` at MODULE
IMPORT time (``BRANCHES_ROOT``, ``CFAB_SYMLINK``, ``METADATA_FILE``,
``LOCK_FILE`` in ``config.py``, re-imported into ``operations.py`` /
``registry.py`` / ``lock.py``). To exercise the package against a temp
directory without touching the real ``~/.cfab-branches``, tests
monkeypatch ``$HOME`` and force a fresh import of every ``cfab_branch``
submodule so the module-level path constants are recomputed against the
temp home.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _install_account_fence():
    from importlib import util

    name = "cfab_account_fence"
    module = sys.modules.get(name)
    if module is None:
        path = Path(__file__).resolve().parent / "account_fence.py"
        spec = util.spec_from_file_location(name, str(path))
        module = util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module, module.install()


_FENCE_MODULE, ACCOUNT_FENCE = _install_account_fence()
pytest_runtest_call = _FENCE_MODULE.pytest_runtest_call


@pytest.fixture(autouse=True)
def _account_fence_check(monkeypatch: pytest.MonkeyPatch):
    """Keep the overrides unset in every test and fail one that reached a protected path."""
    for key in _FENCE_MODULE.SCRUBBED_VARS:
        monkeypatch.delenv(key, raising=False)
    yield
    ACCOUNT_FENCE.teardown_check()


@pytest.fixture
def branch_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A fresh, isolated branch-lib environment under a temp $HOME.

    Seeds a minimal ``metadata.json`` with two branches ("main",
    "other") and repoints a fake ``~/.cfab`` symlink at "main" —
    mirroring the end state of a set-up layout without needing a
    pre-existing real ``~/.cfab`` directory.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CFAB_DIR", raising=False)

    for name in list(sys.modules):
        if name.startswith("cfab_branch"):
            del sys.modules[name]

    import cfab_branch.config as config
    import cfab_branch.registry as registry
    import cfab_branch.operations as operations

    branches_root = config.BRANCHES_ROOT
    branches_root.mkdir(parents=True, exist_ok=True)

    main_dir = branches_root / "main"
    main_dir.mkdir(parents=True, exist_ok=True)
    other_dir = branches_root / "other"
    other_dir.mkdir(parents=True, exist_ok=True)

    metadata = {
        "version": 1,
        "active_branch": "main",
        "branches": [
            {"name": "main", "created_at": "2026-01-01T00:00:00+00:00", "description": None},
            {"name": "other", "created_at": "2026-01-01T00:00:00+00:00", "description": None},
        ],
    }
    config.METADATA_FILE.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    config.CFAB_SYMLINK.symlink_to(main_dir)

    return SimpleNamespace(
        tmp_path=tmp_path,
        config=config,
        registry=registry,
        operations=operations,
        branches_root=branches_root,
        main_dir=main_dir,
        other_dir=other_dir,
    )


def make_git_worktree(source: Path, worktree: Path) -> tuple[Path, Path]:
    """Create a real git repo at ``source`` with an initial commit, plus
    a real linked worktree at ``worktree`` (which may live under a
    different parent directory, e.g. a branch's ``trees/``)."""
    source.mkdir(parents=True, exist_ok=True)
    for cmd in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "t@example.com"],
        ["git", "config", "user.name", "Test"],
        ["git", "config", "commit.gpgsign", "false"],
    ):
        subprocess.run(cmd, cwd=source, check=True, capture_output=True)
    (source / "a.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=source, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "init"], cwd=source, check=True, capture_output=True
    )
    worktree.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "worktree", "add", "-B", "dev", str(worktree)],
        cwd=source, check=True, capture_output=True,
    )
    return source, worktree
