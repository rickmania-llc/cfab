"""index write-node: one directory's node, bottom-up, under the project lock."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    Held,
    commit_files,
    fixture_repo,
    make_repo,
    node_file,
    ok,
    orient,
    register,
    registry_entry,
    run_cli,
    set_status,
    write_legacy_entry,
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
    orient(cfab_dir, "demo")
    return demo


def write(cfab_dir, path, body="# Node\n\nbody\n", project="demo"):
    return run_cli(cfab_dir, "index", "write-node", project, path, "--body-file", "-", input=body)


def written(cfab_dir, path, body="# Node\n\nbody\n", project="demo") -> dict:
    code, env = write(cfab_dir, path, body, project)
    assert code == 0 and env["ok"] is True, env
    return env


def refused(code, env, reason, error_code="PRECONDITION_ERROR"):
    assert code == 1, env
    assert env["verb"] == "index write-node"
    assert env["error"]["code"] == error_code
    assert env["error"]["details"]["reason"] == reason
    return env["error"]


def hits(cfab_dir, token):
    code, env = run_cli(cfab_dir, "search", token, "--project", "demo")
    assert code == 0, env
    return env["results"]


def node_files(cfab_dir) -> list[str]:
    root = cfab_dir / "knowledge" / "projects" / "demo" / "code-map"
    return sorted(str(p.relative_to(root)) for p in root.rglob("index.md"))


BODY = b"# Handlers\r\n\r\ntok-wn-1 caf\xc3\xa9\n"


def test_R10_T1_node_holds_the_body_byte_for_byte(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers", BODY)
    assert node_file(cfab_dir, "demo", "src/api/handlers").read_bytes() == BODY


def test_R10_T2_first_write_sets_in_progress_only(cfab_dir, oriented):
    env = written(cfab_dir, "src/api/handlers", BODY)
    entry = registry_entry(cfab_dir, "demo")
    assert entry["status"] == "in_progress"
    assert (entry["indexed_at"], entry["git_commit"]) == (None, None)
    assert env["post_cascade"]["statuses"] == {"demo": "in_progress"}
    touched = env["post_cascade"]["files_touched"]
    assert str(node_file(cfab_dir, "demo", "src/api/handlers")) in touched
    assert any(t.endswith("projects.json") for t in touched)


def test_R10_T3_node_write_creates_no_index_json(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers", BODY)
    assert not (cfab_dir / "knowledge" / "projects" / "demo" / "index.json").exists()


def test_R10_T4_node_is_searchable_at_once(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers", BODY)
    results = hits(cfab_dir, "tok-wn-1")
    assert [r["source_path"] for r in results] == ["src/api/handlers"]


def test_R10_T5_second_write_leaves_the_registry_untouched(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers")
    registry = cfab_dir / "knowledge" / "projects.json"
    before = (registry.read_bytes(), registry.stat().st_mtime_ns)
    env = written(cfab_dir, "src/api/schemas")
    assert (registry.read_bytes(), registry.stat().st_mtime_ns) == before
    assert not any(t.endswith("projects.json") for t in env["post_cascade"]["files_touched"])


@pytest.mark.parametrize("spelling", [".", "", "/"])
def test_R10_T6_every_spelling_of_the_root_writes_the_root_node(cfab_dir, home, spelling):
    repo = home / "demo"
    make_repo(repo, {"README.md": "x"})
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    env = written(cfab_dir, spelling)
    assert env["post_cascade"]["source_path"] == "."
    assert node_file(cfab_dir, "demo", ".").is_file()


def test_R10_T7_spellings_of_one_directory_write_the_same_node(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers")
    written(cfab_dir, "src/api/schemas")
    for spelling, body in (("src/api/", "A1"), ("/src/api", "A2"), ("src/api", "A3")):
        assert written(cfab_dir, spelling, body)["post_cascade"]["source_path"] == "src/api"
    assert node_file(cfab_dir, "demo", "src/api").read_text() == "A3"
    assert node_files(cfab_dir) == ["src/api/handlers/index.md", "src/api/index.md", "src/api/schemas/index.md"]


def test_R10_T8_second_write_replaces_and_keeps_one_search_row(cfab_dir, oriented):
    # Keyword search ORs the parts of a hyphenated token, so the two bodies need tokens that share no part.
    written(cfab_dir, "src/api/handlers", "Old tokold9")
    written(cfab_dir, "src/api/handlers", "New toknew9")
    assert node_file(cfab_dir, "demo", "src/api/handlers").read_text() == "New toknew9"
    assert hits(cfab_dir, "tokold9") == []
    assert len(hits(cfab_dir, "toknew9")) == 1


def test_R10_T9_parent_before_child_is_children_undocumented(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers")
    error = refused(*write(cfab_dir, "src/api"), "children_undocumented")
    assert error["details"]["missing_children"] == ["src/api/schemas"]
    assert not node_file(cfab_dir, "demo", "src/api").exists()
    written(cfab_dir, "src/api/schemas")
    written(cfab_dir, "src/api")


def test_R10_T10_git_ignored_directory_is_not_in_repository(cfab_dir, oriented):
    error = refused(*write(cfab_dir, "ignored-stuff"), "not_indexable")
    assert error["details"]["cause"] == "not_in_repository"
    assert not node_file(cfab_dir, "demo", "ignored-stuff").exists()


def test_R10_T11_untracked_directory_is_not_in_repository(cfab_dir, oriented):
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    error = refused(*write(cfab_dir, "loose"), "not_indexable")
    assert error["details"]["cause"] == "not_in_repository"
    assert tree_without_locks(cfab_dir) == before


def test_R10_T12_name_pattern_is_excluded_with_its_rule(cfab_dir, oriented):
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    error = refused(*write(cfab_dir, "node_modules/pkg"), "not_indexable")
    assert (error["details"]["cause"], error["details"]["rule"]) == ("excluded", "name:node_modules")
    assert tree_without_locks(cfab_dir) == before


def test_R10_T13_path_pattern_is_excluded_with_its_rule(cfab_dir, demo):
    ok(cfab_dir, "index", "configure", "demo", "--add-exclude", "src/api/schemas")
    orient(cfab_dir, "demo")
    error = refused(*write(cfab_dir, "src/api/schemas"), "not_indexable")
    assert (error["details"]["cause"], error["details"]["rule"]) == ("excluded", "path:src/api/schemas")
    assert not node_file(cfab_dir, "demo", "src/api/schemas").exists()


def test_R10_T14_missing_path_is_not_in_repository(cfab_dir, oriented):
    error = refused(*write(cfab_dir, "no/such/dir"), "not_indexable")
    assert error["details"]["cause"] == "not_in_repository"


def test_R10_T15_name_taken_off_one_project_list_only(cfab_dir, home):
    for name in ("demo", "sample-lib"):
        repo = home / name
        make_repo(repo, {"src/a.py": "x", "vendor/lib/x.js": "x"})
        register(cfab_dir, repo)
    ok(cfab_dir, "index", "configure", "demo", "--remove-exclude", "vendor")
    orient(cfab_dir, "demo")
    orient(cfab_dir, "sample-lib")
    written(cfab_dir, "vendor/lib")
    error = refused(*write(cfab_dir, "vendor/lib", project="sample-lib"), "not_indexable")
    assert (error["details"]["cause"], error["details"]["rule"]) == ("excluded", "name:vendor")


@pytest.mark.parametrize("body", ["", "   \n"])
def test_R10_T16_empty_body(cfab_dir, oriented, body):
    refused(*write(cfab_dir, "docs", body), "empty_body", "VALIDATION_ERROR")
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R10_T17_no_run_state_names_index_orient(cfab_dir, demo):
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    code, env = write(cfab_dir, "docs")
    refused(code, env, "no_run_state")
    assert "index orient" in env["error"]["message"]
    assert tree_without_locks(cfab_dir) == before


def test_R10_T18_nodes_without_run_state(cfab_dir, demo):
    write_node(cfab_dir, "demo", "src/api/handlers")
    refused(*write(cfab_dir, "docs"), "nodes_without_run_state")
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R10_T19_complete_project_points_to_the_maintenance_verbs(cfab_dir, demo):
    set_status(cfab_dir, "demo", "complete")
    code, env = write(cfab_dir, "docs")
    refused(code, env, "already_complete")
    for verb in ("index update-codemap", "index refine-codemap", "index reset"):
        assert verb in env["error"]["message"]


def test_R10_T20_run_state_on_entry_without_a_list_is_exclude_list_missing(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    refused(*write(cfab_dir, "docs"), "exclude_list_missing")
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R10_T21_failed_project_goes_back_to_in_progress(cfab_dir, oriented):
    set_status(cfab_dir, "demo", "failed")
    written(cfab_dir, "docs")
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R10_T22_new_commit_on_the_line_is_accepted(cfab_dir, oriented):
    commit_files(oriented, {"src/later.py": "x"})
    written(cfab_dir, "docs")


def test_R10_T23_reset_to_the_parent_is_repository_off_baseline(cfab_dir, demo):
    c1 = git(demo, "rev-parse", "HEAD")
    c2 = commit_files(demo, {"src/more.py": "x"})
    orient(cfab_dir, "demo")
    git(demo, "reset", "-q", "--hard", c1)
    error = refused(*write(cfab_dir, "docs"), "repository_off_baseline")
    assert {c1, c2} <= set(str(v) for v in error["details"].values())
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R10_T24_unrelated_history_then_back_on_the_line(cfab_dir, oriented):
    git(oriented, "checkout", "-q", "--orphan", "other")
    commit_files(oriented, {"orphan.txt": "x"}, "orphan")
    refused(*write(cfab_dir, "docs"), "repository_off_baseline")
    assert not node_file(cfab_dir, "demo", "docs").exists()
    git(oriented, "checkout", "-q", "-f", "main")
    written(cfab_dir, "docs")


def test_R10_T25_unknown_baseline_is_baseline_unavailable(cfab_dir, oriented):
    write_run_state(cfab_dir, "demo", "0123456789abcdef0123456789abcdef01234567")
    refused(*write(cfab_dir, "docs"), "baseline_unavailable")
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R10_T26_unregistered_project_creates_no_directory(cfab_dir, oriented):
    refused(*write(cfab_dir, "docs", project="ghost"), "project_not_registered")
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()


def test_R10_T27_project_lock_held_is_lock_timeout_then_success(cfab_dir, oriented, monkeypatch):
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        code, env = write(cfab_dir, "docs")
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert not node_file(cfab_dir, "demo", "docs").exists()
    written(cfab_dir, "docs")


@pytest.fixture
def failing_derive(monkeypatch):
    from cfab_cli.search import write_through

    real = write_through.derive_from_disk
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*args, **kwargs)

    monkeypatch.setattr(write_through, "derive_from_disk", flaky)
    return calls


def test_R10_T28_locked_database_is_lock_timeout_with_the_node_committed(cfab_dir, oriented, failing_derive):
    from cfab_cli.search import journal

    code, env = write(cfab_dir, "docs", "D tok-derive-5")
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert node_file(cfab_dir, "demo", "docs").read_text() == "D tok-derive-5"
    assert len(journal.list_pending(cfab_dir)) == 1


def test_R10_T29_next_cli_call_makes_the_node_searchable(cfab_dir, oriented, failing_derive):
    from cfab_cli.search import journal

    write(cfab_dir, "docs", "D tok-derive-5")
    run_cli(cfab_dir, "store", "status")
    assert [r["source_path"] for r in hits(cfab_dir, "tok-derive-5")] == ["docs"]
    assert journal.list_pending(cfab_dir) == []


def test_R10_T30_show_code_map_returns_the_node_without_index_json(cfab_dir, oriented):
    written(cfab_dir, "src/api/handlers", BODY)
    code, env = run_cli(cfab_dir, "show", "code-map", "demo", "src/api/handlers")
    assert code == 0, env
    assert "tok-wn-1" in str(env["data"])


def test_R10_T31_post_cascade_carries_path_and_totals(cfab_dir, oriented):
    env = written(cfab_dir, "src/api/handlers")
    assert env["post_cascade"]["source_path"] == "src/api/handlers"
    assert env["post_cascade"]["directories"] == {"total": 6, "documented": 1, "remaining": 5}


def test_R10_T32_node_writes_never_touch_index_json_or_commit_fields(cfab_dir, demo, tmp_path):
    body = tmp_path / "sys.md"
    body.write_text("# Auth\n\nSystem doc.\n")
    ok(cfab_dir, "system", "add", "demo", "auth", "--body-file", body)
    orient(cfab_dir, "demo")
    index = cfab_dir / "knowledge" / "projects" / "demo" / "index.json"
    before = index.read_bytes()
    written(cfab_dir, "src/api/handlers")
    written(cfab_dir, "src/api/schemas")
    assert index.read_bytes() == before
    entry = registry_entry(cfab_dir, "demo")
    assert (entry["indexed_at"], entry["git_commit"]) == (None, None)


def test_R10_T16_missing_body_file_is_refused(cfab_dir, oriented, tmp_path):
    code, env = run_cli(cfab_dir, "index", "write-node", "demo", "docs", "--body-file", tmp_path / "nope.md")
    refused(code, env, "body_file_not_found", "VALIDATION_ERROR")


def test_R10_T16_body_that_is_not_utf8_is_refused(cfab_dir, oriented):
    refused(*write(cfab_dir, "docs", b"\xff\xfe broken"), "invalid_body", "VALIDATION_ERROR")
