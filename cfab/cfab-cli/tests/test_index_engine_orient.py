"""index orient: storing the orientation and starting a run."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import search_hits, tree_without_locks
from tests.index_engine_support import (
    commit_files,
    make_repo,
    orient,
    read_run_state,
    register,
    registry_entry,
    run_cli,
    run_state_file,
    set_status,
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


def registered(cfab_dir, home, files=None, name="demo", *args) -> tuple[Path, str]:
    repo = home / name
    head = make_repo(repo, files or {"README.md": "x\n", "src/a.py": "x\n"})
    register(cfab_dir, repo, *args)
    return repo, head


def legacy(cfab_dir, home, files=None) -> tuple[Path, str]:
    repo = home / "demo"
    head = make_repo(repo, files or {"README.md": "x\n", "src/a.py": "x\n"})
    write_legacy_entry(cfab_dir, "demo", repo)
    return repo, head


def orient_raw(cfab_dir, project="demo", text="Orientation text"):
    return run_cli(cfab_dir, "index", "orient", project, "--body-file", "-", input=text)


def registry_bytes(cfab_dir) -> bytes:
    return (cfab_dir / "knowledge" / "projects.json").read_bytes()


def assert_refused(code, env, reason, error_code=None):
    assert code == 1, env
    assert env["ok"] is False
    assert env["verb"] == "index orient"
    assert env["error"]["details"]["reason"] == reason
    if error_code:
        assert env["error"]["code"] == error_code


def test_R6_T1_first_call_starts_the_run_at_head(cfab_dir, home):
    _, head = registered(cfab_dir, home)
    env = orient(cfab_dir, "demo", "Orientation tok-or-1")
    state = read_run_state(cfab_dir, "demo")
    assert state["baseline_commit"] == head and len(head) == 40
    assert state["orientation"] == "Orientation tok-or-1"
    assert env["post_cascade"]["created"] is True
    assert env["post_cascade"]["baseline_commit"] == head
    assert registry_entry(cfab_dir, "demo")["status"] == "pending"


def test_R6_T2_directories_total_is_the_plan_size(cfab_dir, home):
    registered(cfab_dir, home, {"README.md": "x", "src/a.py": "x", "src/api/b.py": "x", "node_modules/x.js": "x"})
    assert orient(cfab_dir, "demo")["post_cascade"]["directories_total"] == 3


def test_R6_T3_entry_with_a_list_keeps_it(cfab_dir, home, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    registered(cfab_dir, home)
    env = orient(cfab_dir, "demo")
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == ["gen-out"]
    assert env["post_cascade"]["exclude_copied_from"] is None
    touched = env["post_cascade"]["files_touched"]
    assert str(run_state_file(cfab_dir, "demo")) in touched
    assert not any(t.endswith("projects.json") for t in touched)


def test_R6_T4_entry_without_a_list_gets_the_machine_list(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    env = orient(cfab_dir, "demo")
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == ["scratch-notes"]
    assert env["post_cascade"]["exclude_copied_from"] == "machine"
    touched = env["post_cascade"]["files_touched"]
    assert any(t.endswith("projects.json") for t in touched)
    assert str(run_state_file(cfab_dir, "demo")) in touched


def test_R6_T5_entry_without_a_list_and_no_machine_list_gets_the_starter(cfab_dir, home):
    legacy(cfab_dir, home)
    env = orient(cfab_dir, "demo")
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == STARTER
    assert env["post_cascade"]["exclude_copied_from"] == "starter"


def test_R6_T6_the_plan_is_made_with_the_copy(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home, {"scratch-notes/n.txt": "x", "src/a.py": "x"})
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    assert orient(cfab_dir, "demo")["post_cascade"]["directories_total"] == 2


def test_R6_T7_config_with_warnings_writes_no_copy(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home)
    write_machine_config(tmp_path, project_roots=5)
    before = registry_bytes(cfab_dir)
    code, env = orient_raw(cfab_dir)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert not run_state_file(cfab_dir, "demo").exists()
    assert registry_bytes(cfab_dir) == before


def test_R6_T8_node_on_disk_writes_no_copy(cfab_dir, home):
    legacy(cfab_dir, home)
    write_node(cfab_dir, "demo", ".")
    run_cli(cfab_dir, "store", "status")
    before = registry_bytes(cfab_dir)
    assert_refused(*orient_raw(cfab_dir), "nodes_without_run_state")
    assert not run_state_file(cfab_dir, "demo").exists()
    assert registry_bytes(cfab_dir) == before


def test_R6_T9_empty_plan_writes_no_copy(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home, {"scratch-notes/n.txt": "x"})
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    run_cli(cfab_dir, "store", "status")
    before = registry_bytes(cfab_dir)
    assert_refused(*orient_raw(cfab_dir), "nothing_to_index")
    assert not run_state_file(cfab_dir, "demo").exists()
    assert registry_bytes(cfab_dir) == before


def test_R6_T10_run_state_on_entry_without_a_list_is_exclude_list_missing(cfab_dir, home):
    _, head = legacy(cfab_dir, home)
    state_file = write_run_state(cfab_dir, "demo", head)
    run_cli(cfab_dir, "store", "status")
    state_before, registry_before = state_file.read_bytes(), registry_bytes(cfab_dir)
    assert_refused(*orient_raw(cfab_dir), "exclude_list_missing", "PRECONDITION_ERROR")
    assert state_file.read_bytes() == state_before
    assert registry_bytes(cfab_dir) == registry_before


def test_R6_T11_second_call_replaces_only_the_text(cfab_dir, home):
    registered(cfab_dir, home)
    orient(cfab_dir, "demo", "First tok-or-1")
    first = read_run_state(cfab_dir, "demo")
    env = orient(cfab_dir, "demo", "Second tok-or-2")
    second = read_run_state(cfab_dir, "demo")
    assert second["orientation"] == "Second tok-or-2"
    assert second["orientation_set_at"] >= first["orientation_set_at"]
    assert (second["baseline_commit"], second["started_at"]) == (first["baseline_commit"], first["started_at"])
    assert env["post_cascade"]["created"] is False


def test_R6_T12_new_commit_keeps_the_first_baseline(cfab_dir, home):
    repo, c1 = registered(cfab_dir, home)
    orient(cfab_dir, "demo")
    commit_files(repo, {"src/new.py": "x"})
    orient(cfab_dir, "demo", "again")
    assert read_run_state(cfab_dir, "demo")["baseline_commit"] == c1


@pytest.mark.parametrize("text", ["", "  \n\t "])
def test_R6_T13_empty_body_is_refused(cfab_dir, home, text):
    registered(cfab_dir, home)
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    assert_refused(*orient_raw(cfab_dir, text=text), "empty_body", "VALIDATION_ERROR")
    assert tree_without_locks(cfab_dir) == before


def test_R6_T14_8001_characters_refused_and_8000_accepted(cfab_dir, home):
    registered(cfab_dir, home)
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    assert_refused(*orient_raw(cfab_dir, text="x" * 8001), "orientation_too_long", "VALIDATION_ERROR")
    assert tree_without_locks(cfab_dir) == before
    orient(cfab_dir, "demo", "x" * 8000)


def test_R6_T15_project_directory_in_the_body_is_machine_path(cfab_dir, home):
    repo, _ = registered(cfab_dir, home)
    token = f"{repo}/src/a.py"
    code, env = orient_raw(cfab_dir, text=f"See {token} for entry")
    assert_refused(code, env, "machine_path", "VALIDATION_ERROR")
    assert token in env["error"]["details"]["tokens"]
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R6_T16_home_path_in_the_body_is_machine_path(cfab_dir, home):
    registered(cfab_dir, home)
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    assert_refused(*orient_raw(cfab_dir, text=f"Read {home}/notes/plan.md first"), "machine_path")
    assert tree_without_locks(cfab_dir) == before


def test_R6_T17_stdin_and_file_bodies_give_the_same_result(cfab_dir, home, tmp_path):
    registered(cfab_dir, home)
    registered(cfab_dir, home, name="sample-lib")
    orient(cfab_dir, "demo", "Same tok-or-3")
    body = tmp_path / "orientation.md"
    body.write_text("Same tok-or-3")
    code, env = run_cli(cfab_dir, "index", "orient", "sample-lib", "--body-file", body)
    assert code == 0, env
    assert read_run_state(cfab_dir, "demo")["orientation"] == "Same tok-or-3"
    assert read_run_state(cfab_dir, "sample-lib")["orientation"] == "Same tok-or-3"


def no_commit_repo(cfab_dir, home) -> Path:
    repo = home / "demo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    register(cfab_dir, repo)
    return repo


def test_R6_T18_repository_without_a_commit_is_no_commit(cfab_dir, home):
    no_commit_repo(cfab_dir, home)
    assert_refused(*orient_raw(cfab_dir), "no_commit", "PRECONDITION_ERROR")
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R6_T19_everything_excluded_is_nothing_to_index(cfab_dir, home):
    registered(cfab_dir, home, {"node_modules/a.js": "x"})
    assert_refused(*orient_raw(cfab_dir), "nothing_to_index")
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R6_T20_node_without_run_state_names_index_reset(cfab_dir, home):
    registered(cfab_dir, home)
    write_node(cfab_dir, "demo", "src")
    code, env = orient_raw(cfab_dir)
    assert_refused(code, env, "nodes_without_run_state")
    assert "index reset" in env["error"]["message"]
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R6_T21_complete_project_is_already_complete(cfab_dir, home):
    registered(cfab_dir, home)
    set_status(cfab_dir, "demo", "complete")
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    assert_refused(*orient_raw(cfab_dir), "already_complete")
    assert tree_without_locks(cfab_dir) == before


def test_R6_T22_failed_project_with_a_run_state_is_accepted(cfab_dir, home):
    registered(cfab_dir, home)
    orient(cfab_dir, "demo")
    set_status(cfab_dir, "demo", "failed")
    orient(cfab_dir, "demo", "New body")
    assert registry_entry(cfab_dir, "demo")["status"] == "failed"
    assert read_run_state(cfab_dir, "demo")["orientation"] == "New body"


def test_R6_T23_unregistered_project_is_refused_without_a_directory(cfab_dir, home):
    registered(cfab_dir, home)
    assert_refused(*orient_raw(cfab_dir, "ghost"), "project_not_registered")
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()


def test_R6_T24_unresolved_project_is_project_unresolved(cfab_dir, tmp_path):
    repo = tmp_path / "elsewhere" / "demo"
    make_repo(repo, {"a.txt": "x"})
    register(cfab_dir, repo)
    assert run_cli(cfab_dir, "config", "override", "remove", "demo")[0] == 0
    assert_refused(*orient_raw(cfab_dir), "project_unresolved")
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R6_T25_orientation_is_never_found_by_search(cfab_dir, home):
    registered(cfab_dir, home)
    orient(cfab_dir, "demo", "Orientation tok-or-unique-77")
    assert search_hits(cfab_dir, "tok-or-unique-77") == []
    assert run_cli(cfab_dir, "rebuild", "--fts-only")[0] == 0
    assert search_hits(cfab_dir, "tok-or-unique-77") == []


def test_R6_T26_run_state_holds_no_machine_path(cfab_dir, home, tmp_path):
    registered(cfab_dir, home)
    orient(cfab_dir, "demo")
    text = run_state_file(cfab_dir, "demo").read_text()
    assert str(tmp_path) not in text
    assert str(home) not in text


def test_R6_T27_status_never_changes(cfab_dir, home):
    registered(cfab_dir, home)
    for _ in range(2):
        env = orient(cfab_dir, "demo")
        assert registry_entry(cfab_dir, "demo")["status"] == "pending"
        assert env["post_cascade"]["statuses"] == {"demo": "pending"}


def test_R6_T28_no_commit_repository_is_orientable_after_its_first_commit(cfab_dir, home):
    repo = no_commit_repo(cfab_dir, home)
    assert_refused(*orient_raw(cfab_dir), "no_commit")
    c1 = commit_files(repo, {"src/a.py": "x"}, "first")
    assert orient(cfab_dir, "demo")["post_cascade"]["baseline_commit"] == c1
