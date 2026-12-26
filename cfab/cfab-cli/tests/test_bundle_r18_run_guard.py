"""A planning replace is refused while any factory run is running."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, envelope, export_bundle, post_cascade, project_dir, read_zip, seed_epics, seed_store,
    tree_bytes, write_run,
)


@pytest.fixture
def bundle_path(cfab_dir: Path, tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z", "overview": "new alpha\n"}})
    seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active"}])
    seed_store(cfab_dir, {"alpha": {"indexed_at": "2026-05-01T00:00:00Z", "overview": "old alpha\n"}})
    seed_epics(cfab_dir, [{"slug": "mine", "name": "Mine", "status": "active"}])
    return export_bundle(source, tmp_path / "b.zip", ["alpha"], planning=True)


def _refused(result, *run_ids):
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR"
    for run_id in run_ids:
        assert run_id in error["details"]["run_ids"]
    return error


def test_R21_T1_fr18_running_run_blocks_planning_replace_by_decisions(cfab_dir, bundle_path):
    write_run(cfab_dir, "run-aaa", "running")
    before = tree_bytes(cfab_dir)
    error = _refused(apply(cfab_dir, bundle_path, "--decisions", '{"planning": "replace"}'), "run-aaa")
    assert error["details"]["run_ids"] == ["run-aaa"]
    assert "cfab run cancel run-aaa" in error["message"]
    assert tree_bytes(cfab_dir) == before


def test_R21_T2_fr18_running_run_blocks_replace_all_before_any_project(cfab_dir, bundle_path):
    write_run(cfab_dir, "run-aaa", "running")
    before = tree_bytes(cfab_dir)
    _refused(apply(cfab_dir, bundle_path, "--replace-all"), "run-aaa")
    assert tree_bytes(cfab_dir) == before


@pytest.mark.parametrize("flags", [["--decisions", '{"planning": "skip"}'], ["--replace-newer"]])
def test_R21_T3_fr18_same_import_with_planning_skipped_proceeds(cfab_dir, bundle_path, flags):
    write_run(cfab_dir, "run-aaa", "running")
    cascade = post_cascade(apply(cfab_dir, bundle_path, *flags))
    assert cascade["statuses"]["alpha"] == "replaced" and cascade["planning"] == "skipped"


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
def test_R21_T4_fr18_finished_runs_never_block(cfab_dir, bundle_path, status):
    write_run(cfab_dir, "run-old", status)
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["planning"] == "replaced"


def test_R21_T5_fr18_every_running_run_is_listed(cfab_dir, bundle_path):
    write_run(cfab_dir, "run-aaa", "running")
    write_run(cfab_dir, "run-bbb", "running")
    _refused(apply(cfab_dir, bundle_path, "--replace-all"), "run-aaa", "run-bbb")


@pytest.mark.parametrize("layout", ["empty_run_dir", "no_runs_dir"])
def test_R21_T6_fr18_run_dir_without_state_does_not_block(cfab_dir, bundle_path, layout):
    if layout == "empty_run_dir":
        (cfab_dir / "factory" / "runs" / "run-ccc").mkdir(parents=True)
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["planning"] == "replaced"


def test_R21_T7_fr18_run_turning_running_mid_apply_blocks_only_planning(cfab_dir, bundle_path, monkeypatch):
    from cfab_cli.engine import tree_swap

    planning_before = tree_bytes(cfab_dir / "planning")
    seen = []

    def late_run(name):
        if name == "record-cleared" and not seen:
            seen.append(name)
            write_run(cfab_dir, "run-late", "running")

    monkeypatch.setattr(tree_swap, "_checkpoint", late_run)
    result = apply(cfab_dir, bundle_path, "--replace-all")
    error = _refused(result, "run-late")
    details = error["details"]
    assert details["committed"]["projects"] == ["alpha"]
    assert details["failed"]["kind"] == "planning"
    assert details["not_applied"]["planning"] is True
    prefix = "projects/alpha/knowledge/"
    expected = {n[len(prefix):]: d for n, d in read_zip(bundle_path).items() if n.startswith(prefix)}
    assert tree_bytes(project_dir(cfab_dir, "alpha")) == expected
    assert tree_bytes(cfab_dir / "planning") == planning_before
