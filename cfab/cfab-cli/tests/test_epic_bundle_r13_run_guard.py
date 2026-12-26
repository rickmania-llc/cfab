"""The per-feature run guard: only running runs on a bundled feature block an epic import."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, make_epic_bundle, ok, preview, seed_epic_source, write_json_file, write_run,
)


def _run_feature(state):
    from cfab_cli.verbs.run import run_feature

    return run_feature(state)


def _guard(store: Path, epic: str = "E", slugs=("f",)) -> list:
    from cfab_cli.verbs import epic_import

    return epic_import.bundled_feature_runs(store, epic, list(slugs))


def test_R5_T1_fr13_run_feature_prefers_the_slug_pair(cfab_dir):
    state = {"epic_slug": "E", "feature_slug": "f", "plan_path": "/x/planning/epics/X/features/g/plans/1.md"}
    assert _run_feature(state) == ("E", "f")


def test_R5_T2_fr13_run_feature_falls_back_to_the_plan_path(cfab_dir):
    assert _run_feature({"plan_path": "/x/planning/epics/E/features/f/plans/1-f-plan.md"}) == ("E", "f")


def test_R5_T3_fr13_run_feature_uses_the_plan_path_when_one_slug_is_missing(cfab_dir):
    assert _run_feature({"epic_slug": "E", "plan_path": "/x/epics/E/features/f/plans/1.md"}) == ("E", "f")


@pytest.mark.parametrize("state", [{}, {"plan_path": "/tmp/plan.md"}, {"plan_path": 42},
                                   {"epic_slug": None, "feature_slug": None}],
                         ids=["empty", "no_shape", "not_a_string", "null_slugs"])
def test_R5_T4_fr13_run_feature_returns_none_when_nothing_maps(cfab_dir, state):
    assert _run_feature(state) is None


@pytest.mark.parametrize("state", [{"epic_slug": "../E", "feature_slug": "f"},
                                   {"plan_path": "/x/epics/../features/f/plans/1.md"}], ids=["slugs", "plan_path"])
def test_R5_T5_fr13_run_feature_rejects_unsafe_slugs(cfab_dir, state):
    assert _run_feature(state) is None


def test_R5_T6_fr13_unsafe_slug_pair_falls_back_to_a_valid_plan_path(cfab_dir):
    state = {"epic_slug": "E", "feature_slug": "../f", "plan_path": "/x/epics/E/features/g/plans/1.md"}
    assert _run_feature(state) == ("E", "g")


def test_R5_T7_fr13_find_run_entry_keeps_its_scan(cfab_dir: Path):
    from cfab_cli.verbs.run import find_run_entry

    feature = cfab_dir / "planning" / "epics" / "E" / "features" / "f" / "feature.json"
    write_json_file(feature, {"slug": "f", "factory_runs": [{"run_id": "r1", "status": "completed"}]})
    assert find_run_entry(cfab_dir, "r1", {}) == {"run_id": "r1", "status": "completed"}


def test_R5_T8_fr13_running_run_named_by_slugs_is_listed(cfab_dir: Path):
    write_run(cfab_dir, "r1", "running", epic_slug="E", feature_slug="f")
    assert _guard(cfab_dir) == [{"feature": "f", "run_id": "r1"}]


def test_R5_T9_fr13_running_run_named_only_by_plan_path_is_listed(cfab_dir: Path):
    write_run(cfab_dir, "r2", "running",
              plan_path=str(cfab_dir / "planning" / "epics" / "E" / "features" / "f" / "plans" / "1-f-plan.md"))
    assert _guard(cfab_dir) == [{"feature": "f", "run_id": "r2"}]


def test_R5_T10_fr13_run_on_a_feature_the_recipient_lacks_is_listed(cfab_dir: Path):
    assert not (cfab_dir / "planning" / "epics" / "E").exists()
    write_run(cfab_dir, "r3", "running", epic_slug="E", feature_slug="f")
    assert _guard(cfab_dir) == [{"feature": "f", "run_id": "r3"}]


def test_R5_T11_fr13_run_on_another_feature_of_the_epic_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r4", "running", epic_slug="E", feature_slug="g")
    assert _guard(cfab_dir) == []


def test_R5_T12_fr13_run_on_the_same_slug_in_another_epic_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r5", "running", epic_slug="X", feature_slug="f")
    assert _guard(cfab_dir) == []


def test_R5_T13_fr13_run_with_no_slugs_and_no_plan_path_shape_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r6", "running", plan_path="/tmp/some/plan.md")
    assert _guard(cfab_dir) == []


def test_R5_T14_fr13_completed_run_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r7", "completed", epic_slug="E", feature_slug="f")
    assert _guard(cfab_dir) == []


def test_R5_T15_fr13_failed_run_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r8", "failed", epic_slug="E", feature_slug="f")
    assert _guard(cfab_dir) == []


def test_R5_T16_fr13_cancelled_run_is_not_listed(cfab_dir: Path):
    write_run(cfab_dir, "r9", "cancelled", epic_slug="E", feature_slug="f")
    assert _guard(cfab_dir) == []


def test_R5_T17_fr13_run_id_get_run_refuses_falls_back_to_the_summary(cfab_dir: Path):
    # The dot makes get_run refuse the id, while list_runs still lists the run under its directory name.
    write_json_file(cfab_dir / "factory" / "runs" / "r.1" / "run-state.json", {
        "status": "running",
        "plan_path": str(cfab_dir / "planning" / "epics" / "E" / "features" / "f" / "plans" / "1.md"),
    })
    assert _guard(cfab_dir) == [{"feature": "f", "run_id": "r.1"}]


def test_R5_T18_fr13_no_runs_directory_gives_nothing(cfab_dir: Path):
    assert not (cfab_dir / "factory").exists()
    assert _guard(cfab_dir) == []


def test_R5_T19_fr13_runs_on_two_bundled_features_are_both_listed(cfab_dir: Path):
    write_run(cfab_dir, "ra", "running", epic_slug="E", feature_slug="f")
    write_run(cfab_dir, "rb", "running", epic_slug="E", feature_slug="g")
    write_run(cfab_dir, "rc", "running", epic_slug="E", feature_slug="h")
    assert _guard(cfab_dir, slugs=("f", "g")) == [{"feature": "f", "run_id": "ra"},
                                                    {"feature": "g", "run_id": "rb"}]


def test_R5_T20_fr13_refusal_names_features_runs_and_the_cancel_remedy(cfab_dir: Path):
    from cfab_cli.validation.errors import PreconditionError
    from cfab_cli.verbs import epic_import

    with pytest.raises(PreconditionError) as info:
        epic_import.refuse_bundled_runs([{"feature": "f", "run_id": "r1"}])
    error = info.value
    assert error.code == "PRECONDITION_ERROR"
    assert "f" in error.message and "r1" in error.message and "cfab run cancel r1" in error.message
    assert error.details["run_ids"] == ["r1"]
    assert error.details["blocked_by_runs"] == [{"feature": "f", "run_id": "r1"}]


def test_R5_T21_fr13_empty_guard_result_raises_nothing(cfab_dir: Path):
    from cfab_cli.verbs import epic_import

    write_run(cfab_dir, "r1", "completed", epic_slug="E", feature_slug="f")
    epic_import.check_bundled_feature_runs(cfab_dir, "E", ["f"])


@pytest.fixture
def bundle_v(cfab_dir: Path, tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_epic_source(source)
    return make_epic_bundle(source, tmp_path / "V.zip")


def _preview_data(recipient: Path, bundle_path: Path) -> dict:
    return ok(preview(recipient, bundle_path))["data"]


def _row(rows: list, slug: str) -> dict:
    return next(r for r in rows if r["slug"] == slug)


def test_R6_T15_fr13_running_run_on_a_bundled_feature_is_listed_twice(cfab_dir: Path, bundle_v: Path):
    write_run(cfab_dir, "r1", "running", epic_slug="E", feature_slug="f")
    data = _preview_data(cfab_dir, bundle_v)
    assert _row(data["features"], "f")["blocked_by_runs"] == ["r1"]
    assert data["blocked_by_runs"] == [{"feature": "f", "run_id": "r1"}]


def test_R6_T16_fr13_running_run_outside_the_bundle_is_not_listed(cfab_dir: Path, bundle_v: Path):
    write_run(cfab_dir, "r2", "running", epic_slug="E", feature_slug="h")
    data = _preview_data(cfab_dir, bundle_v)
    assert data["blocked_by_runs"] == []
    assert _row(data["features"], "f")["blocked_by_runs"] == []


def _apply_refused(store: Path, bundle_path: Path, *run_ids: str) -> dict:
    from tests.bundle_support import apply, envelope

    result = apply(store, bundle_path, "--replace-all")
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR"
    for run_id in run_ids:
        assert run_id in error["message"]
    return error


def _local_epic(store: Path) -> None:
    from tests.bundle_support import create_feature, invoke

    ok(invoke(store, ["create-epic", "E", "Local E"]))
    create_feature(store, "E", "f")


def test_R7_T34_fr13_running_run_named_by_slugs_refuses_the_import(cfab_dir: Path, bundle_v: Path):
    from tests.bundle_support import tree_bytes

    _local_epic(cfab_dir)
    write_run(cfab_dir, "r1", "running", epic_slug="E", feature_slug="f")
    before = tree_bytes(cfab_dir)
    error = _apply_refused(cfab_dir, bundle_v, "r1")
    assert "cfab run cancel r1" in error["message"]
    assert error["details"]["blocked_by_runs"] == [{"feature": "f", "run_id": "r1"}]
    assert tree_bytes(cfab_dir) == before


def test_R7_T35_fr13_running_run_named_by_plan_path_refuses_the_import(cfab_dir: Path, bundle_v: Path):
    from tests.bundle_support import tree_bytes

    write_run(cfab_dir, "r2", "running",
              plan_path=str(cfab_dir / "planning" / "epics" / "E" / "features" / "f" / "plans" / "1.md"))
    before = tree_bytes(cfab_dir)
    _apply_refused(cfab_dir, bundle_v, "r2")
    assert tree_bytes(cfab_dir) == before


def test_R7_T36_fr13_runs_outside_the_bundle_or_not_running_never_block(cfab_dir: Path, bundle_v: Path):
    from tests.bundle_support import apply, post_cascade, read_zip, tree_without_locks

    write_run(cfab_dir, "ra", "running", epic_slug="E", feature_slug="h")
    write_run(cfab_dir, "rb", "running", epic_slug="X", feature_slug="f")
    write_run(cfab_dir, "rc", "running", plan_path="/tmp/plan.md")
    for run_id, status in (("rd", "completed"), ("re", "failed"), ("rf", "cancelled")):
        write_run(cfab_dir, run_id, status, epic_slug="E", feature_slug="f")
    post_cascade(apply(cfab_dir, bundle_v, "--replace-all"))
    prefix = "epic/features/f/"
    expected = {n[len(prefix):]: d for n, d in read_zip(bundle_v).items() if n.startswith(prefix)}
    assert tree_without_locks(cfab_dir / "planning" / "epics" / "E" / "features" / "f") == expected


def test_R7_T37_fr13_run_starting_after_the_first_check_is_caught_by_the_precheck(cfab_dir: Path, bundle_v: Path,
                                                                                 monkeypatch):
    from cfab_cli.engine import tree_swap
    from tests.bundle_support import tree_bytes

    _local_epic(cfab_dir)
    planning = cfab_dir / "planning"
    before = {rel: data for rel, data in tree_bytes(planning).items() if not rel.endswith(".lock")}

    def late_run(name):
        if name == "staged":
            write_run(cfab_dir, "late", "running", epic_slug="E", feature_slug="f")

    monkeypatch.setattr(tree_swap, "_checkpoint", late_run)
    _apply_refused(cfab_dir, bundle_v, "late")
    assert {rel: data for rel, data in tree_bytes(planning).items() if not rel.endswith(".lock")} == before
    staging = cfab_dir / ".import-staging"
    assert not staging.exists() or list(staging.iterdir()) == []


def test_R7_T38_fr13_planning_replace_guard_is_unchanged(cfab_dir: Path, tmp_path: Path):
    from tests.bundle_support import apply, envelope, export_bundle, seed_epics, seed_store

    other = tmp_path / "k-source"
    other.mkdir()
    seed_store(other, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    seed_epics(other, [{"slug": "e1", "name": "E1", "status": "active"}])
    knowledge = export_bundle(other, tmp_path / "k.zip", ["alpha"], planning=True)
    write_run(cfab_dir, "r1", "running", epic_slug="E", feature_slug="f")
    result = apply(cfab_dir, knowledge, "--replace-all")
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR"
    assert error["message"].startswith("Planning cannot be replaced while a factory run is running")
    assert error["details"]["run_ids"] == ["r1"]


def test_R7_T41_fr13_planning_replace_never_checks_its_guard_after_staging(cfab_dir: Path, tmp_path: Path,
                                                                          monkeypatch):
    from cfab_cli.engine import tree_swap
    from cfab_cli.verbs import bundle_import
    from tests.bundle_support import apply, export_bundle, seed_epics, seed_store

    other = tmp_path / "k-source"
    other.mkdir()
    seed_store(other, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    seed_epics(other, [{"slug": "e1", "name": "E1", "status": "active"}])
    knowledge = export_bundle(other, tmp_path / "k.zip", ["alpha"], planning=True)
    events = []
    real = bundle_import.check_no_running_runs
    monkeypatch.setattr(bundle_import, "check_no_running_runs", lambda store: events.append("guard") or real(store))
    monkeypatch.setattr(tree_swap, "_checkpoint", events.append)
    ok(apply(cfab_dir, knowledge, "--replace-all"))
    assert events.count("guard") == 2 and "staged" in events
    assert ("staged", "guard") not in zip(events, events[1:])
