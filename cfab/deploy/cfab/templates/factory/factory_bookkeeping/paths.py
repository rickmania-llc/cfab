"""paths.py — Path resolution helpers for the bookkeeping package.

All factory artifacts live beneath ``~/.cfab/``. The helpers here are
pure functions over ``$HOME`` (or an injected ``cfab_dir`` override)
so the bookkeeping package can be exercised in tests without polluting
the real factory tree.

Layout::

    ~/.cfab/
    ├── factory/
    │   └── runs/{run_id}/
    │       ├── run-state.json
    │       ├── DIFF.md
    │       ├── diff.html
    │       ├── project.json
    │       ├── progress.md
    │       ├── qc-report.md
    │       ├── triage-report.md
    │       ├── triage-state.md
    │       ├── e2e.md
    │       ├── test-contract.md       # stub author's contract, read-only once locked
    │       ├── e2e-results.json       # testing-phase results, bookkeeping is the only writer
    │       ├── test-report.md
    │       ├── evidence/{case}/       # screenshots and observations, listed in evidence/index.json
    │       └── run-metrics.json       # durable measurement record, written at finalize
    ├── planning/epics/{epic}/features/{feature}/
    │   ├── feature.json                  # NOT written by this package —
    │   └── factory-runs/{run_id}/        # the planning-store crossing is
    │       └── (report mirrors)          # owned by `cfab record-factory-run`
    └── trees/{project}-{run_id_short}/
        (source code only — no .factory/ subdirectory)

Scratch files the testing phase writes outside the run dir go under
``/tmp/factory-{run_id}/``, built only by ``get_factory_tmp_dir``.

The feature-dir helpers below define the shared path convention only;
they are retained for cfab-ui's factory_service (the UI-launched-run
writer) and perform no writes here.
"""

from __future__ import annotations

import os
from pathlib import Path

TEST_CONTRACT_FILENAME = "test-contract.md"
E2E_FILENAME = "e2e.md"
TRACKS_LOCK_FILENAME = ".tracks.lock"
RUN_METRICS_FILENAME = "run-metrics.json"
EVIDENCE_DIRNAME = "evidence"
FACTORY_TMP_ROOT = Path("/tmp")
FACTORY_TMP_ROOT_ENV = "CFAB_FACTORY_TMP_ROOT"


def get_cfab_dir(cfab_dir: Path | str | None = None) -> Path:
    """Return the root of the cfab tree.

    Args:
        cfab_dir: Optional override. When None, falls back to the
            ``CFAB_DIR`` env var, then ``~/.cfab``.
    """
    if cfab_dir is not None:
        return Path(cfab_dir).expanduser()
    env = os.environ.get("CFAB_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cfab"


def get_runs_dir(cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/``."""
    return get_cfab_dir(cfab_dir) / "factory" / "runs"


def get_tracks_lock_path(cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/.tracks.lock``; run-dir scanners skip it because it is a file, not a run dir."""
    return get_runs_dir(cfab_dir) / TRACKS_LOCK_FILENAME


def get_run_dir(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/``."""
    return get_runs_dir(cfab_dir) / run_id


def get_run_state_path(
    run_id: str, cfab_dir: Path | str | None = None
) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/run-state.json``."""
    return get_run_dir(run_id, cfab_dir) / "run-state.json"


def get_worktree_path(
    project_name: str,
    run_id: str,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Return the canonical worktree path for a CLI run.

    Mirrors ``FactoryManager.create_run`` so CLI-launched and UI-launched
    runs use the same naming scheme::

        ~/.cfab/trees/{project_name}-{run_id_short}/

    Args:
        project_name: Project slug (e.g. ``cfab``, ``cfab-ui``).
        run_id: Full UUID string. Only the first 8 chars are used.
    """
    run_id_short = run_id[:8]
    return (
        get_cfab_dir(cfab_dir)
        / "trees"
        / f"{project_name}-{run_id_short}"
    )


def get_base_worktree_path(
    project_name: str,
    run_id: str,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Return ``~/.cfab/trees/{project_name}-{run_id_short}-base/``, QC's base-rerun checkout."""
    worktree = get_worktree_path(project_name, run_id, cfab_dir)
    return worktree.with_name(f"{worktree.name}-base")


def get_review_worktree_path(
    project_name: str,
    run_id: str,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Return ``~/.cfab/trees/{project_name}-{run_id_short}-review/``, the detached checkout review reruns use."""
    worktree = get_worktree_path(project_name, run_id, cfab_dir)
    return worktree.with_name(f"{worktree.name}-review")


def get_evidence_dir(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/evidence/``."""
    return get_run_dir(run_id, cfab_dir) / EVIDENCE_DIRNAME


def get_factory_tmp_dir(run_id: str) -> Path:
    """Return ``/tmp/factory-{run_id}/``; the environment override lets tests and subprocesses redirect it."""
    root = os.environ.get(FACTORY_TMP_ROOT_ENV)
    return (Path(root).expanduser() if root else FACTORY_TMP_ROOT) / f"factory-{run_id}"


def make_private_factory_tmp_dir(run_id: str) -> Path:
    """Create the run's scratch folder, or narrow an existing one, to its owner: test output in it can hold logins."""
    folder = get_factory_tmp_dir(run_id)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    return folder


def get_feature_dir(
    plan_path: Path | str,
) -> Path:
    """Resolve the ``feature/`` directory from a plan path.

    Plans live at::

        {epic}/features/{feature}/plans/{plan-slug}-plan.md

    so the feature directory is ``plan_path.parent.parent``.

    Args:
        plan_path: Absolute path to the implementation plan ``.md`` file.

    Returns:
        Absolute ``Path`` to the feature directory.
    """
    plan_path = Path(plan_path).expanduser().resolve()
    return plan_path.parent.parent


def get_feature_json_path(plan_path: Path | str) -> Path:
    """Return the ``feature.json`` path for the given plan."""
    return get_feature_dir(plan_path) / "feature.json"


def get_feature_run_dir(plan_path: Path | str, run_id: str) -> Path:
    """Return ``{feature}/factory-runs/{run_id}/``.

    This is where QC / Triage / e2e reports are mirrored after a CLI run
    completes so the Feature detail page in cfab-ui can render them in
    the Quality Reports card. The directory name matches what the UI's
    own factory_service writes for UI-launched runs (see
    ``cfab-ui/backend/.../factory_service.py``), so feature.json
    ``factory_runs[]`` entries are byte-compatible between the two
    writers.
    """
    return get_feature_dir(plan_path) / "factory-runs" / run_id


def get_factory_dir(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/`` — the run directory.

    This is the single source of truth for the per-run metadata location.
    All factory artifacts (project.json, progress.md, qc-report.md,
    triage-report.md, triage-state.md, e2e.md) live here as direct
    children, alongside the already-resident run-state.json, DIFF.md,
    and diff.html.

    Args:
        run_id: Full UUID for the factory run.
        cfab_dir: Optional override of ``~/.cfab`` (e.g. for tests).

    Raises:
        ValueError: If ``run_id`` is empty.
    """
    if not run_id:
        raise ValueError("run_id must be a non-empty string")
    return get_run_dir(run_id, cfab_dir)


def get_project_json_path(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/project.json``.

    Args:
        run_id: Full UUID for the factory run.
        cfab_dir: Optional override of ``~/.cfab`` (for tests).
    """
    return get_factory_dir(run_id, cfab_dir) / "project.json"


def get_test_contract_path(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/test-contract.md``."""
    return get_run_dir(run_id, cfab_dir) / TEST_CONTRACT_FILENAME


def get_e2e_path(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/e2e.md``."""
    return get_run_dir(run_id, cfab_dir) / E2E_FILENAME


def get_run_metrics_path(run_id: str, cfab_dir: Path | str | None = None) -> Path:
    """Return ``~/.cfab/factory/runs/{run_id}/run-metrics.json``."""
    return get_run_dir(run_id, cfab_dir) / RUN_METRICS_FILENAME


def get_deploy_json_path() -> Path:
    """Return ``DEPLOY.json`` beside this package: ``templates/factory/DEPLOY.json`` in a deployed install."""
    return Path(__file__).resolve().parent.parent / "DEPLOY.json"
