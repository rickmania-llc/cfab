"""index next: the read view that hands out ready units."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    FIXTURE_PLAN,
    Held,
    commit_files,
    edit_entry,
    fixture_repo,
    make_repo,
    next_data,
    orient,
    register,
    registry_entry,
    run_cli,
    set_status,
    snapshot_bytes,
    write_legacy_entry,
    write_machine_config,
    write_node,
    write_run_state,
)
from tests.paths_support import git


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


@pytest.fixture
def demo(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    return repo


@pytest.fixture
def oriented(cfab_dir, demo) -> Path:
    orient(cfab_dir, "demo", "Orient tok-n-1")
    return demo


def leaves(cfab_dir, home, n: int = 4) -> Path:
    repo = home / "demo"
    names = "abcdef"[:n]
    make_repo(repo, {"root.txt": "x", **{f"{c}/f.txt": "x" for c in names}})
    register(cfab_dir, repo)
    edit_entry(cfab_dir, "demo", lambda e: e["index_config"].update(unit_max_dirs=1))
    orient(cfab_dir, "demo")
    return repo


def legacy_demo(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    return repo


def refused(cfab_dir, *args):
    code, env = run_cli(cfab_dir, "index", "next", *args)
    assert env["ok"] is False, env
    assert env["verb"] == "index next"
    return code, env["error"]


def all_dirs(data) -> list[str]:
    return [d["path"] for u in data["units"] for d in u["directories"]]


def test_R7_T1_needs_orientation_with_head_preview(cfab_dir, demo):
    data = next_data(cfab_dir)
    assert (data["state"], data["units"], data["orientation_stored"]) == ("needs_orientation", [], False)
    assert data["directories"]["total"] == 6
    assert data["plan"]["source"] == "head"
    assert data["plan"]["commit"] == git(demo, "rev-parse", "HEAD")
    assert data["plan"]["exclude_source"] == "project"


def test_R7_T2_entry_without_a_list_previews_with_the_machine_list(cfab_dir, home, tmp_path):
    legacy_demo(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes=["node_modules", "docs"])
    data = next_data(cfab_dir)
    assert data["plan"]["exclude_source"] == "machine"
    assert data["directories"]["total"] == 5


def test_R7_T3_entry_without_a_list_and_no_machine_list_previews_with_the_starter(cfab_dir, home):
    legacy_demo(cfab_dir, home)
    data = next_data(cfab_dir)
    assert data["plan"]["exclude_source"] == "starter"
    assert data["directories"]["total"] == 6


def test_R7_T4_view_never_writes_a_copy(cfab_dir, home, tmp_path):
    legacy_demo(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes=["node_modules", "docs"])
    run_cli(cfab_dir, "store", "status")
    before = (cfab_dir / "knowledge" / "projects.json").read_bytes()
    next_data(cfab_dir)
    assert "index_config" not in registry_entry(cfab_dir, "demo")
    assert (cfab_dir / "knowledge" / "projects.json").read_bytes() == before


def test_R7_T5_units_carry_the_orientation(cfab_dir, oriented):
    data = next_data(cfab_dir)
    assert (data["state"], data["orientation_stored"]) == ("units", True)
    assert data["units"]
    assert all(u["orientation"] == "Orient tok-n-1" for u in data["units"])


def test_R7_T6_default_limits_deepest_first_sorted_files(cfab_dir, oriented):
    data = next_data(cfab_dir, "demo", "--batch", "10")
    for unit in data["units"]:
        assert unit["directory_count"] <= 12
        paths = [d["path"] for d in unit["directories"]]
        depth = lambda p: 0 if p == "." else p.count("/") + 1  # noqa: E731
        assert paths == sorted(paths, key=lambda p: (-depth(p), p))
        assert all(d["files"] == sorted(d["files"]) for d in unit["directories"])
    (unit,) = [u for u in data["units"] if "src/api" in [d["path"] for d in u["directories"]]]
    paths = [d["path"] for d in unit["directories"]]
    assert paths.index("src/api/handlers") < paths.index("src/api")
    handlers = [d for d in unit["directories"] if d["path"] == "src/api/handlers"][0]
    assert handlers["files"] == ["create.py", "list.py"]


def test_R7_T7_batch_one_returns_the_first_ready_unit(cfab_dir, home):
    leaves(cfab_dir, home)
    data = next_data(cfab_dir, "demo", "--batch", "1")
    assert [u["unit"] for u in data["units"]] == ["a"]
    assert data["units_ready"] == 4


def test_R7_T8_batch_two_returns_the_first_two(cfab_dir, home):
    leaves(cfab_dir, home)
    data = next_data(cfab_dir, "demo", "--batch", "2")
    assert [u["unit"] for u in data["units"]] == ["a", "b"]
    assert data["units_ready"] == 4


def test_R7_T9_large_batch_returns_every_ready_unit(cfab_dir, home):
    leaves(cfab_dir, home)
    data = next_data(cfab_dir, "demo", "--batch", "50")
    assert [u["unit"] for u in data["units"]] == ["a", "b", "c", "d"]
    assert data["units_ready"] == 4


def test_R7_T10_default_batch_is_four(cfab_dir, home):
    leaves(cfab_dir, home, n=6)
    data = next_data(cfab_dir)
    assert len(data["units"]) == 4
    assert data["units_ready"] == 6


def test_R7_T11_unit_appears_once_its_children_are_documented(cfab_dir, home):
    leaves(cfab_dir, home)
    first = next_data(cfab_dir, "demo", "--batch", "10")
    assert "." not in [u["unit"] for u in first["units"]]
    for c in "abcd":
        write_node(cfab_dir, "demo", c)
    second = next_data(cfab_dir, "demo", "--batch", "10")
    assert [u["unit"] for u in second["units"]] == ["."]


def test_R7_T12_units_of_one_call_share_no_directory(cfab_dir, demo):
    edit_entry(cfab_dir, "demo", lambda e: e["index_config"].update(unit_max_dirs=2))
    orient(cfab_dir, "demo")
    paths = all_dirs(next_data(cfab_dir, "demo", "--batch", "10"))
    assert len(paths) == len(set(paths))


def test_R7_T13_half_done_unit_returns_only_the_rest(cfab_dir, oriented):
    h = write_node(cfab_dir, "demo", "src/api/handlers", "H tok-h")
    s = write_node(cfab_dir, "demo", "src/api/schemas", "S tok-s")
    (unit,) = next_data(cfab_dir)["units"]
    assert [d["path"] for d in unit["directories"]] == ["src/api", "docs", "src", "."]
    assert unit["directories_total"] == 6
    assert unit["child_nodes"] == ["src/api/handlers", "src/api/schemas"]
    assert h.read_bytes() == b"H tok-h"
    assert s.read_bytes() == b"S tok-s"


def test_R7_T14_two_calls_agree(cfab_dir, oriented):
    write_node(cfab_dir, "demo", "src/api/handlers")
    write_node(cfab_dir, "demo", "docs")
    assert next_data(cfab_dir) == next_data(cfab_dir)


def test_R7_T15_view_leaves_store_and_repository_byte_identical(cfab_dir, oriented):
    run_cli(cfab_dir, "store", "status")
    store_before, repo_before = tree_without_locks(cfab_dir), snapshot_bytes(oriented)
    next_data(cfab_dir)
    assert tree_without_locks(cfab_dir) == store_before
    assert snapshot_bytes(oriented) == repo_before


def test_R7_T16_everything_documented_is_finalize(cfab_dir, oriented):
    for d in FIXTURE_PLAN:
        write_node(cfab_dir, "demo", d)
    data = next_data(cfab_dir)
    assert (data["state"], data["units"], data["directories"]["remaining"]) == ("finalize", [], 0)


def test_R7_T17_complete_project_runs_no_git(cfab_dir, demo, monkeypatch):
    set_status(cfab_dir, "demo", "complete")
    started: list = []
    real = subprocess.Popen

    class Spy(real):
        def __init__(self, args, *a, **kw):
            started.append(args)
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    data = next_data(cfab_dir)
    assert (data["state"], data["units"]) == ("complete", [])
    assert (data["plan"], data["repository"], data["directories"]) == (None, None, None)
    assert not [a for a in started if "git" in str(a[0] if isinstance(a, (list, tuple)) else a)]


def test_R7_T18_nodes_without_run_state_is_needs_reset(cfab_dir, demo):
    write_node(cfab_dir, "demo", ".")
    data = next_data(cfab_dir)
    assert (data["state"], data["units"], data["reason"]) == ("needs_reset", [], "nodes_without_run_state")


def test_R7_T19_failed_project_still_gets_units(cfab_dir, oriented):
    set_status(cfab_dir, "demo", "failed")
    data = next_data(cfab_dir)
    assert (data["status"], data["state"]) == ("failed", "units")
    assert data["units"]


def test_R7_T20_unit_option_returns_that_unit_in_full(cfab_dir, home):
    leaves(cfab_dir, home)
    data = next_data(cfab_dir, "demo", "--unit", "c", "--batch", "1")
    (unit,) = data["units"]
    assert unit["unit"] == "c"
    assert unit["directories"] == [{"path": "c", "files": ["f.txt"]}]
    assert unit["child_nodes"] == []
    assert unit["orientation"] == "Orientation text"


def test_R7_T21_unknown_unit(cfab_dir, home):
    leaves(cfab_dir, home)
    code, error = refused(cfab_dir, "demo", "--unit", "no/such")
    assert code == 1
    assert (error["code"], error["details"]["reason"]) == ("VALIDATION_ERROR", "unknown_unit")


def test_R7_T22_blocked_unit_is_unit_not_ready(cfab_dir, home):
    leaves(cfab_dir, home)
    code, error = refused(cfab_dir, "demo", "--unit", ".")
    assert code == 1
    assert (error["code"], error["details"]["reason"]) == ("PRECONDITION_ERROR", "unit_not_ready")
    assert error["details"]["waiting_on"] == ["a", "b", "c", "d"]


def test_R7_T23_done_unit_has_no_directories(cfab_dir, home):
    leaves(cfab_dir, home)
    write_node(cfab_dir, "demo", "a")
    (unit,) = next_data(cfab_dir, "demo", "--unit", "a")["units"]
    assert unit["unit"] == "a" and unit["directories"] == []


def test_R7_T24_summary_leaves_out_bodies_and_keeps_counts(cfab_dir, oriented):
    summary = next_data(cfab_dir, "demo", "--summary")
    full = next_data(cfab_dir)
    for unit in summary["units"]:
        assert "child_nodes" not in unit and "orientation" not in unit
        assert all("files" not in d for d in unit["directories"])
    keys = ("unit", "directory_count", "file_count", "directories_total")
    assert [tuple(u[k] for k in keys) for u in summary["units"]] == [tuple(u[k] for k in keys) for u in full["units"]]
    assert summary["units_ready"] == full["units_ready"]


def test_R7_T25_new_commit_changes_neither_totals_nor_units(cfab_dir, oriented):
    c2 = commit_files(oriented, {"extra/new.py": "x"})
    data = next_data(cfab_dir, "demo", "--batch", "50")
    assert data["directories"]["total"] == 6
    assert not [p for p in all_dirs(data) if p.startswith("extra")]
    assert data["repository"] == {"head": c2, "on_baseline": True}


def test_R7_T26_repository_off_the_baseline_line(cfab_dir, demo):
    c1 = git(demo, "rev-parse", "HEAD")
    commit_files(demo, {"src/more.py": "x"})
    orient(cfab_dir, "demo")
    git(demo, "checkout", "-q", "--detach", c1)
    assert next_data(cfab_dir)["repository"]["on_baseline"] is False


def test_R7_T27_unknown_baseline_is_baseline_unavailable(cfab_dir, oriented):
    write_run_state(cfab_dir, "demo", "0123456789abcdef0123456789abcdef01234567")
    code, error = refused(cfab_dir, "demo")
    assert code == 1
    assert (error["code"], error["details"]["reason"]) == ("PRECONDITION_ERROR", "baseline_unavailable")


def test_R7_T28_ignored_untracked_and_excluded_never_appear(cfab_dir, oriented):
    seen: set[str] = set()
    for _ in range(20):
        data = next_data(cfab_dir, "demo", "--batch", "50")
        if data["state"] != "units":
            break
        for path in all_dirs(data):
            seen.add(path)
            write_node(cfab_dir, "demo", path)
    assert seen == set(FIXTURE_PLAN)
    assert not seen & {"loose", "ignored-stuff", "node_modules", "node_modules/pkg"}


def test_R7_T29_batch_zero_is_a_usage_error(cfab_dir, oriented):
    code, _ = run_cli(cfab_dir, "index", "next", "demo", "--batch", "0")
    assert code == 5


def test_R7_T30_unregistered_project_is_refused(cfab_dir, demo):
    code, error = refused(cfab_dir, "ghost")
    assert code == 1 and error["details"]["reason"] == "project_not_registered"


def test_R7_T31_unresolved_project_with_a_run_state(cfab_dir, tmp_path):
    repo = tmp_path / "elsewhere" / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    assert run_cli(cfab_dir, "config", "override", "remove", "demo")[0] == 0
    code, error = refused(cfab_dir, "demo")
    assert code == 1 and error["details"]["reason"] == "project_unresolved"


def test_R7_T32_run_state_without_a_list_is_exclude_list_missing(cfab_dir, home):
    repo = legacy_demo(cfab_dir, home)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    code, error = refused(cfab_dir, "demo")
    assert code == 1
    assert (error["code"], error["details"]["reason"]) == ("PRECONDITION_ERROR", "exclude_list_missing")


def test_R7_T33_exclude_list_missing_before_unresolved(cfab_dir, tmp_path):
    repo = tmp_path / "elsewhere" / "demo"
    make_repo(repo, {"a.txt": "x"})
    write_legacy_entry(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    code, error = refused(cfab_dir, "demo")
    assert error["details"]["reason"] == "exclude_list_missing"


def test_R7_T34_machine_list_change_after_the_start_changes_nothing(cfab_dir, oriented, tmp_path):
    before = next_data(cfab_dir)
    write_machine_config(tmp_path, index_excludes=["src"])
    after = next_data(cfab_dir)
    assert after == before
    assert after["plan"]["exclude_source"] == "project"


def test_R7_T35_view_takes_neither_engine_lock(cfab_dir, oriented, monkeypatch):
    run_cli(cfab_dir, "store", "status")
    set_lock_timeout(monkeypatch, 0.2)
    project = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    registry = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        code, env = run_cli(cfab_dir, "index", "next", "demo")
    finally:
        project.release()
        registry.release()
    assert code == 0 and env["ok"] is True, env


def test_R7_T36_nothing_under_views_imports_the_engine_views():
    views = Path(__file__).resolve().parents[1] / "cfab_cli" / "views"
    for path in views.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "index_engine.progress" not in text and "import progress" not in text, path
        assert "index_init" not in text, path


def test_R7_T27_repository_without_a_commit_is_no_commit(cfab_dir, home):
    repo = home / "demo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    register(cfab_dir, repo)
    code, error = refused(cfab_dir, "demo")
    assert code == 1 and error["details"]["reason"] == "no_commit"
