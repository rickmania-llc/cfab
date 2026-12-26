"""import --preview: classification against the recipient store, writing nothing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    add_integration_to_bundle, bad_bundle_variants, clean_bundle_env, envelope, export_bundle, invoke,
    make_bundle, preview, project_dir, put_text, seed_epics, seed_integration, seed_store, set_lock_timeout,
    tree_bytes, write_local_config, write_run,
)

T1, T2 = "2026-05-01T10:00:00Z", "2026-05-02T10:00:00Z"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    return root


def _bundle(source: Path, tmp_path: Path, projects, planning=False, name="b.zip") -> Path:
    return export_bundle(source, tmp_path / name, projects, planning=planning)


def _data(cfab_dir: Path, bundle_path: Path, flag: str = "--preview") -> dict:
    result = preview(cfab_dir, bundle_path, flag)
    assert result.exit_code == 0, result.stdout
    return envelope(result)["data"]


def _row(data: dict, item_id: str, kind: str = "projects") -> dict:
    return next(r for r in data[kind] if r["id"] == item_id)


def _pair(source, cfab_dir, tmp_path, incoming: dict, local: dict):
    seed_store(source, {"alpha": {"overview": "incoming\n", **incoming}})
    seed_store(cfab_dir, {"alpha": {"overview": "local\n", **local}})
    return _row(_data(cfab_dir, _bundle(source, tmp_path, ["alpha"])), "alpha")


def test_R16_T1_fr13_preview_writes_nothing(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}, "beta": {}})
    seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active", "updated_at": T1}])
    seed_store(cfab_dir, {"alpha": {}})
    bundle_path = _bundle(source, tmp_path, ["alpha", "beta"], planning=True)
    before = tree_bytes(cfab_dir)
    assert preview(cfab_dir, bundle_path).exit_code == 0
    assert tree_bytes(cfab_dir) == before


def test_R16_T2_fr13_absent_project_is_new(source, cfab_dir, tmp_path):
    seed_store(source, {"gamma": {}})
    seed_store(cfab_dir, {"alpha": {}})
    row = _row(_data(cfab_dir, _bundle(source, tmp_path, ["gamma"])), "gamma")
    assert row["class"] == "new" and row["default_action"] == "replace" and row["local"] is None


def test_R16_T3_fr13_later_incoming_is_newer(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": T2}, {"indexed_at": T1})
    assert row["class"] == "newer" and row["default_action"] == "replace"


def test_R16_T4_fr13_earlier_incoming_is_older(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": "2026-04-01T10:00:00Z"}, {"indexed_at": T1})
    assert row["class"] == "older" and row["default_action"] == "skip"


def test_R16_T5_fr13_equal_hashes_are_identical(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"overview": "same\n", "indexed_at": "2026-05-02T00:00:00Z"}})
    seed_store(cfab_dir, {"alpha": {"overview": "same\n", "indexed_at": "2026-05-01T00:00:00Z"}})
    row = _row(_data(cfab_dir, _bundle(source, tmp_path, ["alpha"])), "alpha")
    assert row["class"] == "identical" and row["default_action"] == "skip"


def test_R16_T6_fr13_equal_indexed_at_with_differing_hashes_is_diverged(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": T1}, {"indexed_at": T1})
    assert row["class"] == "diverged" and row["default_action"] == "skip"


@pytest.mark.parametrize("incoming", [{}, {"indexed_at": "yesterday"}])
def test_R16_T7_fr13_missing_or_unparsable_indexed_at_is_diverged(source, cfab_dir, tmp_path, incoming):
    row = _pair(source, cfab_dir, tmp_path, incoming, {"indexed_at": T1})
    assert row["class"] == "diverged" and row["default_action"] == "skip"


def test_R16_T8_fr13_indexed_at_compared_as_parsed_timestamps(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": "2026-05-01T12:00:00+02:00"},
                {"indexed_at": "2026-05-01T11:00:00Z"})
    assert row["class"] == "older"


def test_R16_T9_fr13_differing_remotes_force_skip(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": T2, "git_remote": "git@example.com:a/x.git"},
                {"indexed_at": T1, "git_remote": "git@example.com:b/x.git"})
    assert "remote_mismatch" in row["warnings"] and row["default_action"] == "skip"


def test_R16_T10_fr13_remote_on_one_side_adds_no_mismatch(source, cfab_dir, tmp_path):
    row = _pair(source, cfab_dir, tmp_path, {"indexed_at": T2, "git_remote": "git@example.com:a/x.git"},
                {"indexed_at": T1})
    assert "remote_mismatch" not in row["warnings"] and row["default_action"] == "replace"


def test_R16_T11_fr13_local_resolution_finds_folder_under_root(source, cfab_dir, tmp_path):
    roots = tmp_path / "roots"
    (roots / "alpha-repo").mkdir(parents=True)
    write_local_config(tmp_path, [str(roots)])
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    row = _row(_data(cfab_dir, _bundle(source, tmp_path, ["alpha"])), "alpha")
    assert row["local_resolution"] == {"exists": True, "path": str(roots / "alpha-repo")}


def test_R16_T12_fr13_local_resolution_reports_missing_folder(source, cfab_dir, tmp_path):
    write_local_config(tmp_path, [str(tmp_path / "empty-roots")])
    seed_store(source, {"gamma": {}})
    seed_store(cfab_dir, {})
    assert _row(_data(cfab_dir, _bundle(source, tmp_path, ["gamma"])), "gamma")["local_resolution"]["exists"] is False


def test_R16_T13_fr13_incoming_block_carries_five_fields(source, cfab_dir, tmp_path):
    remote = "git@example.com:o/alpha.git"
    seed_store(source, {"alpha": {"display_name": "Alpha", "indexed_at": T1, "git_commit": "abc123",
                                  "branch": "main", "git_remote": remote}})
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    from tests.bundle_support import zip_manifest

    manifest_hash = zip_manifest(bundle_path)["projects"][0]["content_hash"]
    row = _row(_data(cfab_dir, bundle_path), "alpha")
    assert row["name"] == "Alpha"
    assert row["incoming"] == {"indexed_at": T1, "git_commit": "abc123", "branch": "main", "git_remote": remote,
                               "content_hash": manifest_hash}


def _integration_pair(source, cfab_dir, tmp_path, incoming: dict, local: dict | None):
    seed_store(source, {"alpha": {}, "beta": {}})
    seed_integration(source, "alpha-beta", ["alpha", "beta"], doc="# incoming\n", **incoming)
    seed_store(cfab_dir, {"alpha": {}, "beta": {}})
    if local is not None:
        seed_integration(cfab_dir, "alpha-beta", ["alpha", "beta"], doc="# local\n", **local)
    return _row(_data(cfab_dir, _bundle(source, tmp_path, ["alpha", "beta"])), "alpha-beta", "integrations")


def test_R16_T14_fr13_integrations_classified_by_updated_at(source, cfab_dir, tmp_path):
    row = _integration_pair(source, cfab_dir, tmp_path, {"updated_at": "2026-06-02T00:00:00Z"},
                            {"updated_at": "2026-06-01T00:00:00Z"})
    assert row["class"] == "newer" and row["default_action"] == "replace"
    assert row["projects"] == ["alpha", "beta"]
    assert row["incoming"] == {"updated_at": "2026-06-02T00:00:00Z", "documented_at": "2026-04-01T00:00:00Z"}


def test_R16_T15_fr13_integrations_fall_back_to_documented_at(source, cfab_dir, tmp_path):
    row = _integration_pair(source, cfab_dir, tmp_path, {"updated_at": None, "documented_at": "2026-04-01T00:00:00Z"},
                            {"updated_at": None, "documented_at": "2026-05-01T00:00:00Z"})
    assert row["class"] == "older" and row["default_action"] == "skip"


def test_R16_T16_fr13_absent_integration_is_new(source, cfab_dir, tmp_path):
    row = _integration_pair(source, cfab_dir, tmp_path, {}, None)
    assert row["class"] == "new" and row["default_action"] == "replace" and row["local"] is None


def test_R16_T17_fr13_participant_imported_by_default_does_not_block(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}, "beta": {}})
    seed_integration(source, "alpha-beta", ["alpha", "beta"])
    seed_store(cfab_dir, {"alpha": {}})
    data = _data(cfab_dir, _bundle(source, tmp_path, ["alpha", "beta"]))
    assert _row(data, "beta")["default_action"] == "replace"
    assert _row(data, "alpha-beta", "integrations")["blocked_by"] == []


def test_R16_T18_fr13_absent_participant_not_imported_is_blocking(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {"alpha": {}})
    bundle_path = add_integration_to_bundle(_bundle(source, tmp_path, ["alpha"]), tmp_path / "z.zip",
                                            "alpha-zeta", ["alpha", "zeta"])
    assert _row(_data(cfab_dir, bundle_path), "alpha-zeta", "integrations")["blocked_by"] == ["zeta"]


def _planning_fixture(source, cfab_dir):
    seed_store(source, {"alpha": {}})
    seed_epics(source, [
        {"slug": "e1", "name": "E1", "status": "active", "updated_at": "2026-01-01T00:00:00Z"},
        {"slug": "e2", "name": "E2", "status": "active", "updated_at": "2026-03-01T00:00:00Z"},
        {"slug": "e3", "name": "E3", "status": "active", "updated_at": "2026-02-01T00:00:00Z"},
    ])
    seed_store(cfab_dir, {"alpha": {}})
    seed_epics(cfab_dir, [
        {"slug": "e1", "name": "E1", "status": "active", "updated_at": "2026-01-01T00:00:00Z"},
        {"slug": "local-only", "name": "Local Only", "status": "active", "updated_at": "2026-04-01T00:00:00Z"},
    ])


def test_R16_T19_fr13_planning_block_reports_both_sides(source, cfab_dir, tmp_path):
    _planning_fixture(source, cfab_dir)
    data = _data(cfab_dir, _bundle(source, tmp_path, ["alpha"], planning=True))
    assert data["planning"] == {
        "incoming_epics": 3, "local_epics": 2,
        "local_only_epics": [{"slug": "local-only", "name": "Local Only", "status": "active"}],
        "incoming_latest_updated_at": "2026-03-01T00:00:00Z", "local_latest_updated_at": "2026-04-01T00:00:00Z",
        "default_action": "skip", "blocked_by_runs": [],
    }


def test_R16_T20_fr13_blocked_by_runs_lists_running_runs_only(source, cfab_dir, tmp_path):
    _planning_fixture(source, cfab_dir)
    write_run(cfab_dir, "run-aaa", "running")
    write_run(cfab_dir, "run-bbb", "completed")
    data = _data(cfab_dir, _bundle(source, tmp_path, ["alpha"], planning=True))
    assert data["planning"]["blocked_by_runs"] == ["run-aaa"]


def test_R16_T21_fr13_planning_is_null_for_knowledge_only_bundle(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    assert _data(cfab_dir, _bundle(source, tmp_path, ["alpha"]))["planning"] is None


def test_R16_T22_fr13_recipient_without_planning_reports_zero(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active", "updated_at": T1}])
    seed_store(cfab_dir, {})
    planning = _data(cfab_dir, _bundle(source, tmp_path, ["alpha"], planning=True))["planning"]
    assert planning["local_epics"] == 0 and planning["local_latest_updated_at"] is None
    assert planning["local_only_epics"] == []


def test_R16_T23_fr13_preview_envelope_is_data_in_preview_mode(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    result = preview(cfab_dir, _bundle(source, tmp_path, ["alpha"]))
    env = json.loads(result.stdout)
    assert env["ok"] is True and env["verb"] == "import" and "data" in env and "post_cascade" not in env
    assert env["data"]["mode"] == "preview" and env["data"]["encrypted"] is False


def test_R16_T24_fr13_dry_run_equals_preview(source, cfab_dir, tmp_path):
    _planning_fixture(source, cfab_dir)
    bundle_path = _bundle(source, tmp_path, ["alpha"], planning=True)
    assert _data(cfab_dir, bundle_path, "--preview") == _data(cfab_dir, bundle_path, "--dry-run")


@pytest.mark.parametrize("variant", sorted(bad_bundle_variants()))
def test_R16_T25_fr13_every_validation_fixture_is_rejected_without_writing(cfab_dir, tmp_path, variant):
    source = tmp_path / "source"
    source.mkdir()
    valid = make_bundle(source, tmp_path / "valid.zip")
    bad = bad_bundle_variants()[variant](valid, tmp_path / "bad.zip")
    seed_store(cfab_dir, {"alpha": {}})
    before = tree_bytes(cfab_dir)
    result = preview(cfab_dir, bad)
    assert result.exit_code == 1, result.stdout
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    assert tree_bytes(cfab_dir) == before


def test_R16_T26_fr13_missing_bundle_path_is_validation_error(cfab_dir, tmp_path):
    seed_store(cfab_dir, {"alpha": {}})
    before = tree_bytes(cfab_dir)
    result = preview(cfab_dir, tmp_path / "missing.zip")
    assert result.exit_code == 1 and envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    assert tree_bytes(cfab_dir) == before


def test_R16_T27_fr13_no_mode_flag_is_validation_error(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    before = tree_bytes(cfab_dir)
    result = invoke(cfab_dir, ["import", str(bundle_path)])
    assert result.exit_code == 1 and envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    assert tree_bytes(cfab_dir) == before


def test_R16_T28_fr13_preview_times_out_behind_exclusive_holder(source, cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import store_gate

    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    set_lock_timeout(monkeypatch, 0.3)
    holder = store_gate.acquire_exclusive(cfab_dir)
    try:
        result = preview(cfab_dir, bundle_path)
    finally:
        holder.release()
    assert result.exit_code == 4 and envelope(result)["error"]["code"] == "LOCK_TIMEOUT"


def test_R16_T29_fr13_gate_released_after_preview(source, cfab_dir, tmp_path):
    from cfab_cli.engine import store_gate

    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    assert preview(cfab_dir, _bundle(source, tmp_path, ["alpha"])).exit_code == 0
    store_gate.acquire_exclusive(cfab_dir, blocking=False).release()
