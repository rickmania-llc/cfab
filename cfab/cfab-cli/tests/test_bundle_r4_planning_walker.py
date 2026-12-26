"""The verbatim planning walker."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env, seed_walker_planning  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")


def _walk(path):
    from cfab_cli.engine import bundle

    return bundle.walk_planning(path)


def _reasons(skipped):
    return {item["path"]: item["reason"] for item in skipped}


def test_R6_T1_fr4_every_regular_planning_file_is_yielded(tmp_path: Path):
    files, _ = _walk(seed_walker_planning(tmp_path))
    assert set(files) == {
        "epics.json", "epics/e1/epic.json", "epics/e1/features/f1/feature.json",
        "epics/e1/features/f1/factory-runs/run1/qc-report.md", "epics/e1/features/f1/notes.bin",
        "epics/old/epic.json",
    }


def test_R6_T2_fr4_lock_and_tmp_are_runtime_artifacts(tmp_path: Path):
    reasons = _reasons(_walk(seed_walker_planning(tmp_path))[1])
    assert reasons["epics/e1/features/f1/feature.json.lock"] == "runtime_artifact"
    assert reasons["epics/e1/x.tmp"] == "runtime_artifact"


def test_R6_T3_fr4_bak_sidecar_is_skipped(tmp_path: Path):
    files, skipped = _walk(seed_walker_planning(tmp_path))
    assert _reasons(skipped)["epics/e1/epic.json.bak"] == "runtime_artifact"
    assert "epics/e1/epic.json.bak" not in files


def test_R6_T4_fr4_symlinks_are_skipped_and_never_followed(tmp_path: Path):
    files, skipped = _walk(seed_walker_planning(tmp_path))
    reasons = _reasons(skipped)
    assert reasons["epics/e1/link.md"] == "symlink"
    assert reasons["epics/linkdir"] == "symlink"
    assert not [rel for rel in files if rel.startswith("epics/linkdir/")]


def test_R6_T5_fr4_nothing_outside_planning_is_yielded(tmp_path: Path):
    planning = seed_walker_planning(tmp_path)
    files, _ = _walk(planning)
    for rel in files:
        assert (planning / rel).resolve().is_relative_to(planning.resolve())
    assert not [rel for rel in files if rel.endswith("projects.json")]


def test_R6_T6_fr4_empty_or_missing_planning_yields_nothing(tmp_path: Path):
    empty = tmp_path / "planning"
    empty.mkdir()
    assert _walk(empty) == ([], [])
    assert _walk(tmp_path / "missing") == ([], [])
