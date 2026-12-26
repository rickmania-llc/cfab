"""index progress: the size of the job, the wholeness report and what the exclusion list took out."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    FIXTURE_PLAN,
    Held,
    build_complete,
    edit_entry,
    fixture_repo,
    make_repo,
    next_data,
    node_file,
    orient,
    progress_data,
    read_index_json,
    register,
    run_cli,
    set_status,
    snapshot_bytes,
    write_index_json,
    write_legacy_entry,
    write_machine_config,
    write_node,
    write_run_state,
)
from tests.paths_support import git

STARTER = [
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
]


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
def complete(cfab_dir, demo) -> Path:
    build_complete(cfab_dir, "demo", demo)
    return demo


def codes(data) -> list[str]:
    return [p["code"] for p in data["problems"]]


def problem(data, code) -> dict:
    (found,) = [p for p in data["problems"] if p["code"] == code]
    return found


def knowledge(cfab_dir) -> Path:
    return cfab_dir / "knowledge" / "projects" / "demo"


def unresolve(cfab_dir, home, tmp_path) -> None:
    (home / "demo").rename(tmp_path / "moved-away")


def test_R8_T1_fresh_registration_reports_the_head_preview(cfab_dir, demo):
    data = progress_data(cfab_dir)
    assert data["status"] == "pending"
    assert data["directories"]["total"] == 6
    assert (data["directories"]["documented"], data["directories"]["remaining"]) == (0, 6)
    assert data["files_total"] == 8
    assert data["plan"]["source"] == "head"
    assert data["units"]["total"] >= 1
    assert data["whole"] is False
    assert "not_complete" in codes(data)


def test_R8_T2_total_before_any_write_equals_the_final_node_count(cfab_dir, demo):
    total = progress_data(cfab_dir)["directories"]["total"]
    orient(cfab_dir, "demo")
    for d in FIXTURE_PLAN:
        write_node(cfab_dir, "demo", d)
    assert len(list((knowledge(cfab_dir) / "code-map").rglob("index.md"))) == total


def test_R8_T3_counts_move_after_each_node(cfab_dir, demo):
    orient(cfab_dir, "demo")
    seen = [progress_data(cfab_dir)["directories"]]
    for d in ("src/api/handlers", "src/api/schemas"):
        write_node(cfab_dir, "demo", d)
        seen.append(progress_data(cfab_dir)["directories"])
    assert [s["documented"] for s in seen] == [0, 1, 2]
    assert [s["remaining"] for s in seen] == [6, 5, 4]


def test_R8_T4_complete_project_is_whole(cfab_dir, complete):
    data = progress_data(cfab_dir)
    assert data["whole"] is True
    assert data["problems"] == []
    assert data["finalize"] == {"done": True, "overview_md": True, "tech_stack_md": True, "index_json": True}
    assert data["run"]["present"] is False
    assert data["plan"]["source"] == "indexed"


def test_R8_T5_missing_node_is_missing_nodes(cfab_dir, complete):
    node_file(cfab_dir, "demo", "docs").unlink()
    data = progress_data(cfab_dir)
    found = problem(data, "missing_nodes")
    assert (found["count"], found["paths"]) == (1, ["docs"])
    assert data["whole"] is False


def test_R8_T6_node_missing_from_index_files(cfab_dir, complete):
    index = read_index_json(cfab_dir, "demo")
    index["files"].remove("code-map/docs/index.md")
    write_index_json(cfab_dir, "demo", index)
    found = problem(progress_data(cfab_dir), "files_mismatch")
    assert "code-map/docs/index.md" in found["missing_from_index"]


def test_R8_T7_index_files_naming_a_node_not_on_disk(cfab_dir, complete):
    index = read_index_json(cfab_dir, "demo")
    index["files"].append("code-map/ghost/index.md")
    write_index_json(cfab_dir, "demo", index)
    found = problem(progress_data(cfab_dir), "files_mismatch")
    assert "code-map/ghost/index.md" in found["not_on_disk"]


def test_R8_T8_run_state_on_complete_project_names_index_finalize(cfab_dir, complete):
    write_run_state(cfab_dir, "demo", git(complete, "rev-parse", "HEAD"))
    data = progress_data(cfab_dir)
    assert "index finalize demo" in problem(data, "run_state_present")["message"]
    assert data["whole"] is False
    assert data["run"]["present"] is True


def test_R8_T9_missing_overview_is_missing_artifact(cfab_dir, complete):
    (knowledge(cfab_dir) / "overview.md").unlink()
    data = progress_data(cfab_dir)
    assert problem(data, "missing_artifact")["files"] == ["overview.md"]
    assert data["finalize"]["overview_md"] is False


def test_R8_T10_node_outside_the_plan_is_extra_and_harmless(cfab_dir, complete):
    write_node(cfab_dir, "demo", "loose")
    index = read_index_json(cfab_dir, "demo")
    index["files"].append("code-map/loose/index.md")
    write_index_json(cfab_dir, "demo", index)
    data = progress_data(cfab_dir)
    assert data["directories"]["extra_nodes"] == 1
    assert data["whole"] is True


def test_R8_T11_unresolved_complete_project_is_plan_unavailable(cfab_dir, complete, home, tmp_path):
    unresolve(cfab_dir, home, tmp_path)
    data = progress_data(cfab_dir)
    assert codes(data) == ["plan_unavailable"]
    assert data["plan"]["available"] is False
    assert data["whole"] is None
    assert (data["directories"]["total"], data["directories"]["remaining"]) == (None, None)
    assert (data["files_total"], data["units"], data["excluded"]) == (None, None, None)


def test_R8_T12_recorded_commit_not_in_repository_is_plan_unavailable(cfab_dir, complete):
    set_status(cfab_dir, "demo", "complete", git_commit="0123456789abcdef0123456789abcdef01234567")
    data = progress_data(cfab_dir)
    assert problem(data, "plan_unavailable")["cause"]
    assert data["plan"]["available"] is False
    assert data["whole"] is None


def test_R8_T13_store_only_checks_still_made_without_a_plan(cfab_dir, complete, home, tmp_path):
    head = git(complete, "rev-parse", "HEAD")
    unresolve(cfab_dir, home, tmp_path)
    (knowledge(cfab_dir) / "overview.md").unlink()
    write_run_state(cfab_dir, "demo", head)
    data = progress_data(cfab_dir)
    assert {"plan_unavailable", "missing_artifact", "run_state_present"} <= set(codes(data))
    assert data["whole"] is False


def test_R8_T14_state_agrees_with_index_next(cfab_dir, home):
    expected = {}
    for name, state in [("p-orient", "needs_orientation"), ("p-units", "units"), ("p-final", "finalize"),
                        ("p-done", "complete"), ("p-reset", "needs_reset")]:
        repo = home / name
        fixture_repo(repo)
        register(cfab_dir, repo)
        if state in ("units", "finalize"):
            orient(cfab_dir, name)
        if state == "finalize":
            for d in FIXTURE_PLAN:
                write_node(cfab_dir, name, d)
        if state == "complete":
            build_complete(cfab_dir, name, repo)
        if state == "needs_reset":
            write_node(cfab_dir, name, ".")
        expected[name] = state
    for name, state in expected.items():
        assert progress_data(cfab_dir, name)["state"] == next_data(cfab_dir, name)["state"] == state


def test_R8_T15_needs_reset_is_a_problem(cfab_dir, demo):
    write_node(cfab_dir, "demo", ".")
    data = progress_data(cfab_dir)
    assert data["state"] == "needs_reset"
    assert "nodes_without_run_state" in codes(data)


def test_R8_T16_config_shows_the_effective_values(cfab_dir, demo):
    edit_entry(cfab_dir, "demo", lambda e: e.update(index_config={"exclude": ["gen-out"], "unit_max_dirs": 5}))
    assert progress_data(cfab_dir)["config"] == {"exclude": ["gen-out"], "unit_max_dirs": 5, "unit_max_files": 80}


def test_R8_T17_stored_list_is_shown_as_project(cfab_dir, home, tmp_path):
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    data = progress_data(cfab_dir)
    assert data["config"]["exclude"] == ["scratch-notes"]
    assert data["plan"]["exclude_source"] == "project"


def test_R8_T18_entry_without_a_list_shows_the_machine_list(cfab_dir, home, tmp_path):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_machine_config(tmp_path, index_excludes=["docs"])
    data = progress_data(cfab_dir)
    assert data["config"]["exclude"] == ["docs"]
    assert data["plan"]["exclude_source"] == "machine"


def with_list(cfab_dir, home, files, exclude) -> Path:
    repo = home / "demo"
    make_repo(repo, files)
    register(cfab_dir, repo)
    edit_entry(cfab_dir, "demo", lambda e: e.update(index_config={"exclude": exclude}))
    return repo


def test_R8_T19_excluded_reports_each_removing_pattern(cfab_dir, home):
    with_list(cfab_dir, home, {"src/a.py": "x", "gen-out/x/1.txt": "x", "gen-out/2.txt": "x",
                                 "web/node_modules/m.js": "x"}, ["unused-name", "gen-out", "node_modules"])
    assert progress_data(cfab_dir)["excluded"] == [
        {"pattern": "gen-out", "directories": 2, "files": 2, "top_count": 1, "top": ["gen-out"]},
        {"pattern": "node_modules", "directories": 1, "files": 1, "top_count": 1, "top": ["web/node_modules"]},
    ]


def test_R8_T20_top_is_capped_at_20_sorted(cfab_dir, home):
    files = {f"p{i:02d}/gen-out/f": "x" for i in range(1, 26)}
    with_list(cfab_dir, home, {**files, "src/a.py": "x"}, ["gen-out"])
    (entry,) = progress_data(cfab_dir)["excluded"]
    assert (entry["top_count"], entry["directories"], entry["files"]) == (25, 25, 25)
    assert entry["top"] == [f"p{i:02d}/gen-out" for i in range(1, 21)]


def test_R8_T21_empty_list_gives_empty_excluded(cfab_dir, demo):
    edit_entry(cfab_dir, "demo", lambda e: e.update(index_config={"exclude": []}))
    data = progress_data(cfab_dir)
    assert data["excluded"] == []
    assert data["directories"]["total"] == 8


def test_R8_T22_excluded_is_null_without_a_plan(cfab_dir, complete, home, tmp_path):
    unresolve(cfab_dir, home, tmp_path)
    assert progress_data(cfab_dir)["excluded"] is None


def test_R8_T23_warnings_empty_normally(cfab_dir, demo):
    assert progress_data(cfab_dir)["warnings"] == []


def test_R8_T24_config_with_warnings_uses_the_starter_and_carries_the_warning(cfab_dir, home, tmp_path):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_machine_config(tmp_path, project_roots=5)
    data = progress_data(cfab_dir)
    assert len(data["warnings"]) == 1
    assert data["plan"]["exclude_source"] == "starter"
    assert data["config"]["exclude"] == STARTER


def test_R8_T25_view_leaves_store_and_repository_byte_identical(cfab_dir, demo):
    orient(cfab_dir, "demo")
    run_cli(cfab_dir, "store", "status")
    store_before, repo_before = tree_without_locks(cfab_dir), snapshot_bytes(demo)
    progress_data(cfab_dir)
    assert tree_without_locks(cfab_dir) == store_before
    assert snapshot_bytes(demo) == repo_before


def test_R8_T26_unregistered_project_is_refused(cfab_dir, demo):
    code, env = run_cli(cfab_dir, "index", "progress", "ghost")
    assert code == 1
    assert env["verb"] == "index progress"
    assert env["error"]["details"]["reason"] == "project_not_registered"


def legacy_with_run_state(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    return repo


def test_R8_T27_exclude_list_missing_is_a_problem(cfab_dir, home):
    legacy_with_run_state(cfab_dir, home)
    code, env = run_cli(cfab_dir, "index", "progress", "demo")
    assert code == 0 and env["ok"] is True
    data = env["data"]
    assert "index reset" in problem(data, "exclude_list_missing")["message"]
    assert "plan_unavailable" not in codes(data)


def test_R8_T28_no_plan_beside_exclude_list_missing(cfab_dir, home, tmp_path):
    legacy_with_run_state(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes=["docs"])
    data = progress_data(cfab_dir)
    assert data["plan"]["available"] is False
    assert data["plan"]["exclude_source"] is None
    assert data["config"]["exclude"] is None
    assert data["state"] is None
    assert (data["directories"]["total"], data["directories"]["remaining"]) == (None, None)
    assert (data["files_total"], data["units"], data["excluded"]) == (None, None, None)


def test_R8_T29_machine_list_change_after_the_start_changes_nothing(cfab_dir, demo, tmp_path):
    orient(cfab_dir, "demo")
    before = progress_data(cfab_dir)
    write_machine_config(tmp_path, index_excludes=["src"])
    assert progress_data(cfab_dir) == before


def test_R8_T30_view_takes_neither_engine_lock(cfab_dir, demo, monkeypatch):
    orient(cfab_dir, "demo")
    run_cli(cfab_dir, "store", "status")
    set_lock_timeout(monkeypatch, 0.2)
    project = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    registry = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        code, env = run_cli(cfab_dir, "index", "progress", "demo")
    finally:
        project.release()
        registry.release()
    assert code == 0 and env["ok"] is True, env


def test_R8_T28_limits_are_still_shown_beside_exclude_list_missing(cfab_dir, home):
    legacy_with_run_state(cfab_dir, home)
    edit_entry(cfab_dir, "demo", lambda e: e.update(index_config={"unit_max_dirs": 5}))
    data = progress_data(cfab_dir)
    assert data["config"] == {"exclude": None, "unit_max_dirs": 5, "unit_max_files": 80}


@pytest.mark.parametrize("text", ["", '{"files": ', "[]", '"code-map"'])
def test_R8_T7_unreadable_index_json_on_a_complete_project_is_not_whole(cfab_dir, complete, text):
    (knowledge(cfab_dir) / "index.json").write_text(text)
    data = progress_data(cfab_dir)
    assert data["whole"] is False
    assert problem(data, "files_mismatch")["not_on_disk"] == []


@pytest.mark.parametrize("files", [None, 5, "code-map/index.md"])
def test_R8_T6_files_that_are_not_a_list_count_as_none(cfab_dir, complete, files):
    data = read_index_json(cfab_dir, "demo")
    data["files"] = files
    write_index_json(cfab_dir, "demo", data)
    code, env = run_cli(cfab_dir, "index", "progress", "demo")
    assert code == 0, env
    assert env["data"]["whole"] is False and "files_mismatch" in codes(env["data"])


def test_R8_T11_complete_project_whose_directory_is_no_longer_a_repository(cfab_dir, complete):
    import shutil

    shutil.rmtree(complete / ".git")
    code, env = run_cli(cfab_dir, "index", "progress", "demo")
    assert code == 0, env
    data = env["data"]
    assert data["whole"] is None and data["plan"]["available"] is False
    assert problem(data, "plan_unavailable")["cause"] == "git_failed"
    assert next_data(cfab_dir)["state"] == "complete"


def test_R8_T11_run_whose_directory_is_no_longer_a_repository_keeps_next_refusing(cfab_dir, demo):
    import shutil

    orient(cfab_dir, "demo")
    shutil.rmtree(demo / ".git")
    assert problem(progress_data(cfab_dir), "plan_unavailable")["cause"] == "git_failed"
    code, env = run_cli(cfab_dir, "index", "next", "demo")
    assert code == 1 and env["error"]["details"]["reason"] == "git_failed"


def test_R8_T15_run_state_moved_aside_for_an_instant_still_reads_as_a_run(cfab_dir, demo, monkeypatch):
    from cfab_cli.index_engine import progress

    orient(cfab_dir, "demo")
    real = Path.read_text
    misses = {"left": 1}

    def flaky(self, *args, **kwargs):
        if self.name == "index-run.json" and misses["left"]:
            misses["left"] -= 1
            raise FileNotFoundError(self)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky)
    write_node(cfab_dir, "demo", "src")
    result = progress.survey(cfab_dir, "demo")
    assert result.run_state is not None and result.state != "needs_reset"


def test_R8_T15_finalize_between_the_reads_gives_the_completed_view(cfab_dir, complete, monkeypatch):
    from cfab_cli.index_engine import progress, store

    entry = store.require_entry(cfab_dir, "demo")
    stale = {**entry, "status": "in_progress"}
    reads = iter([stale])
    real = store.require_entry
    monkeypatch.setattr(store, "require_entry", lambda d, p: next(reads, None) or real(d, p))
    result = progress.survey(cfab_dir, "demo")
    assert result.status == "complete" and result.state == "complete"


def test_R8_T15_orient_between_the_reads_pairs_the_run_state_with_the_later_registry_read(
    cfab_dir, demo, monkeypatch
):
    from cfab_cli.index_engine import progress, store

    orient(cfab_dir, "demo")
    entry = store.require_entry(cfab_dir, "demo")
    assert store.has_stored_list(entry)
    # The registry as it was before orient's commit renamed it in: same status, no stored list yet.
    before_commit = {**entry, "index_config": {}}
    reads = iter([before_commit])
    real = store.require_entry
    monkeypatch.setattr(store, "require_entry", lambda d, p: next(reads, None) or real(d, p))
    result = progress.survey(cfab_dir, "demo")
    assert result.exclude_missing is False and result.state != "needs_reset"


def test_R8_T15_index_json_moved_aside_for_an_instant_is_not_a_files_mismatch(cfab_dir, complete, monkeypatch):
    real = Path.read_text
    misses = {"left": 1}

    def moved_aside(self, *args, **kwargs):
        if self.name == "index.json" and misses["left"]:
            misses["left"] -= 1
            raise FileNotFoundError(self)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", moved_aside)
    data = progress_data(cfab_dir)
    assert misses["left"] == 0
    assert "files_mismatch" not in codes(data)
