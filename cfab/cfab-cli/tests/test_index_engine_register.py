"""register-project: a repository becomes a pending registry entry with its own exclusion list."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    Held,
    machine_config_file,
    make_repo,
    read_registry,
    register,
    registry_entry,
    write_machine_config,
    write_registry,
)
from tests.paths_support import envelope, git, invoke

STARTER = [
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
]


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def demo_repo(home: Path, name: str = "demo", **kwargs) -> Path:
    repo = home / name
    make_repo(repo, {"src/a.py": "x\n"}, **kwargs)
    return repo


def test_R4_T1_registers_a_pending_entry_with_no_commit(cfab_dir, home):
    repo = demo_repo(home)
    result = invoke(cfab_dir, ["register-project", str(repo)])
    env = envelope(result)
    assert result.exit_code == 0, result.output
    assert env["ok"] is True
    assert env["post_cascade"]["statuses"] == {"demo": "pending"}
    entry = registry_entry(cfab_dir, "demo")
    assert entry["status"] == "pending"
    assert entry["path"] == "demo"
    assert entry["branch"] == "main"
    assert entry["git_commit"] is None
    assert entry["indexed_at"] is None


def test_R4_T2_creates_the_knowledge_directory_and_code_map(cfab_dir, home):
    register(cfab_dir, demo_repo(home))
    assert (cfab_dir / "knowledge" / "projects" / "demo").is_dir()
    assert (cfab_dir / "knowledge" / "projects" / "demo" / "code-map").is_dir()


def test_R4_T3_repository_under_a_root_resolves_without_override(cfab_dir, home, tmp_path):
    repo = demo_repo(home)
    env = register(cfab_dir, repo)
    path = envelope(invoke(cfab_dir, ["project", "path", "demo"]))["data"]
    assert path["path"] == str(repo)
    assert path["exists"] is True
    config = machine_config_file(tmp_path)
    assert not config.exists() or "demo" not in json.loads(config.read_text()).get("overrides", {})
    assert env["post_cascade"]["resolves_via"].startswith("root:")


def test_R4_T4_repository_outside_every_root_gets_an_override(cfab_dir, tmp_path):
    repo = tmp_path / "elsewhere" / "deep" / "demo"
    make_repo(repo, {"a.txt": "x\n"})
    env = register(cfab_dir, repo)
    config = machine_config_file(tmp_path)
    assert json.loads(config.read_text())["overrides"] == {"demo": str(repo)}
    assert env["post_cascade"]["resolves_via"] == "override"
    assert str(config) in env["post_cascade"]["files_touched"]
    assert envelope(invoke(cfab_dir, ["project", "path", "demo"]))["data"]["path"] == str(repo)


def test_R4_T5_remote_credentials_are_stripped(cfab_dir, home):
    repo = demo_repo(home, origin="https://user:s3cret-tok@example.com/acme/demo.git")
    result = invoke(cfab_dir, ["register-project", str(repo)])
    assert registry_entry(cfab_dir, "demo")["git_remote"] == "https://example.com/acme/demo.git"
    registry_text = (cfab_dir / "knowledge" / "projects.json").read_text()
    for text in (registry_text, result.stdout):
        assert "s3cret-tok" not in text
        assert "user:" not in text


def test_R4_T6_repository_without_origin_has_no_git_remote(cfab_dir, home):
    register(cfab_dir, demo_repo(home))
    assert "git_remote" not in registry_entry(cfab_dir, "demo")


def test_R4_T7_id_and_name_are_used_as_given(cfab_dir, home):
    register(cfab_dir, demo_repo(home), "--id", "sample-lib", "--name", "Sample Lib")
    entry = registry_entry(cfab_dir, "sample-lib")
    assert (entry["id"], entry["display_name"], entry["path"]) == ("sample-lib", "Sample Lib", "demo")


def test_R4_T8_id_is_derived_from_the_folder_name(cfab_dir, home):
    register(cfab_dir, demo_repo(home, "Demo Repo"))
    entry = registry_entry(cfab_dir, "demo-repo")
    assert entry["display_name"] == "Demo Repo"


def refused(cfab_dir, args, code="VALIDATION_ERROR", reason=None):
    before = tree_without_locks(cfab_dir)
    result = invoke(cfab_dir, args)
    env = envelope(result)
    assert result.exit_code == 1, result.output
    assert env["ok"] is False
    assert env["error"]["code"] == code
    if reason is not None:
        assert env["error"]["details"]["reason"] == reason
    return env, before


def test_R4_T9_invalid_derived_id_asks_for_id(cfab_dir, home):
    repo = demo_repo(home, ".hidden-demo")
    before = tree_without_locks(cfab_dir)
    env, _ = refused(cfab_dir, ["register-project", str(repo)], reason="invalid_id")
    assert "--id" in env["error"]["message"]
    assert tree_without_locks(cfab_dir) == before


@pytest.mark.parametrize("bad", ["a/b", "a..b", ".demo"])
def test_R4_T10_invalid_explicit_id_is_refused(cfab_dir, home, bad):
    repo = demo_repo(home)
    _, before = refused(cfab_dir, ["register-project", str(repo), "--id", bad], reason="invalid_id")
    assert tree_without_locks(cfab_dir) == before


def test_R4_T11_same_id_is_id_taken(cfab_dir, home):
    register(cfab_dir, demo_repo(home))
    other = demo_repo(home, "other")
    registry = (cfab_dir / "knowledge" / "projects.json").read_bytes()
    refused(cfab_dir, ["register-project", str(other), "--id", "demo"], "PRECONDITION_ERROR", "id_taken")
    assert (cfab_dir / "knowledge" / "projects.json").read_bytes() == registry


def test_R4_T12_archived_id_is_still_taken(cfab_dir, home):
    register(cfab_dir, demo_repo(home))
    assert invoke(cfab_dir, ["archive-project", "demo"]).exit_code == 0
    registry = (cfab_dir / "knowledge" / "projects.json").read_bytes()
    other = demo_repo(home, "other")
    refused(cfab_dir, ["register-project", str(other), "--id", "demo"], "PRECONDITION_ERROR", "id_taken")
    assert (cfab_dir / "knowledge" / "projects.json").read_bytes() == registry


def test_R4_T13_same_directory_under_another_id_is_already_registered(cfab_dir, home):
    repo = demo_repo(home)
    register(cfab_dir, repo)
    env, _ = refused(
        cfab_dir, ["register-project", str(repo), "--id", "sample-lib"], "PRECONDITION_ERROR", "already_registered"
    )
    assert env["error"]["details"]["registered_as"] == "demo"


def test_R4_T14_missing_path_is_refused(cfab_dir, tmp_path):
    _, before = refused(cfab_dir, ["register-project", str(tmp_path / "nowhere")])
    assert tree_without_locks(cfab_dir) == before


def test_R4_T15_file_is_refused(cfab_dir, tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("x")
    _, before = refused(cfab_dir, ["register-project", str(target)])
    assert tree_without_locks(cfab_dir) == before


def test_R4_T16_plain_directory_is_not_a_git_work_tree(cfab_dir, home):
    plain = home / "plain"
    plain.mkdir()
    _, before = refused(cfab_dir, ["register-project", str(plain)], reason="not_a_git_work_tree")
    assert tree_without_locks(cfab_dir) == before


def test_R4_T17_subdirectory_is_accepted_and_plans_only_itself(cfab_dir, home):
    from cfab_cli.index_engine import plan, repo as repo_mod, store

    mono = home / "mono"
    head = make_repo(mono, {"pkg/a.py": "x\n", "pkg/sub/b.py": "x\n", "other/c.py": "x\n"})
    register(cfab_dir, mono / "pkg", "--id", "pkg")
    entry = registry_entry(cfab_dir, "pkg")
    assert "git_remote" not in entry
    config = store.effective_config(entry, None)
    built = plan.build_plan(repo_mod.ls_tree(mono / "pkg", head), head, config.exclude)
    assert list(built.directories) == [".", "sub"]


def test_R4_T18_repository_without_a_commit_registers_with_branch_head(cfab_dir, home):
    from cfab_cli.index_engine import repo as repo_mod

    empty = home / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    register(cfab_dir, empty)
    assert registry_entry(cfab_dir, "empty")["branch"] == "HEAD"
    assert repo_mod.head_commit(empty) is None


def test_R4_T19_relative_path_is_taken_from_the_working_directory(cfab_dir, home, monkeypatch):
    repo = demo_repo(home)
    monkeypatch.chdir(home)
    register(cfab_dir, Path("demo"))
    assert envelope(invoke(cfab_dir, ["project", "path", "demo"]))["data"]["path"] == str(repo)


def test_R4_T20_machine_config_with_warnings_is_refused(cfab_dir, home, tmp_path):
    repo = demo_repo(home)
    write_machine_config(tmp_path, project_roots=5)
    refused(cfab_dir, ["register-project", str(repo)])
    registry = cfab_dir / "knowledge" / "projects.json"
    assert not registry.exists() or registry_entry(cfab_dir, "demo") is None


def test_R4_T21_existing_knowledge_directory_keeps_its_contents(cfab_dir, home):
    keep = cfab_dir / "knowledge" / "projects" / "demo" / "systems" / "keep.md"
    keep.parent.mkdir(parents=True)
    keep.write_text("keep-tok")
    register(cfab_dir, demo_repo(home))
    assert keep.read_text() == "keep-tok"


def test_R4_T22_no_machine_list_copies_the_starter(cfab_dir, home):
    env = register(cfab_dir, demo_repo(home))
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == STARTER
    assert env["post_cascade"]["exclude_copied_from"] == "starter"
    assert env["post_cascade"]["exclude_count"] == 22


def test_R4_T23_machine_list_is_copied_in_its_order(cfab_dir, home, tmp_path):
    write_machine_config(tmp_path, index_excludes=["scratch-notes", "node_modules"])
    env = register(cfab_dir, demo_repo(home))
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == ["scratch-notes", "node_modules"]
    assert env["post_cascade"]["exclude_copied_from"] == "machine"
    assert env["post_cascade"]["exclude_count"] == 2


def test_R4_T24_empty_machine_list_gives_empty_project_list(cfab_dir, home, tmp_path):
    write_machine_config(tmp_path, index_excludes=[])
    env = register(cfab_dir, demo_repo(home))
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == []
    assert env["post_cascade"]["exclude_copied_from"] == "machine"
    assert env["post_cascade"]["exclude_count"] == 0


def test_R4_T25_later_machine_list_change_does_not_reach_the_project(cfab_dir, home, tmp_path):
    from cfab_cli.index_engine import plan, repo as repo_mod, store

    repo = home / "demo"
    head = make_repo(repo, {"scratch-notes/n.txt": "x\n", "src/a.py": "x\n"})
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    register(cfab_dir, repo)
    write_machine_config(tmp_path, index_excludes=[])
    entry = registry_entry(cfab_dir, "demo")
    assert entry["index_config"]["exclude"] == ["scratch-notes"]
    machine_list, _ = store.machine_list_for_view()
    config = store.effective_config(entry, machine_list)
    built = plan.build_plan(repo_mod.ls_tree(repo, head), head, config.exclude)
    assert "scratch-notes" not in built


def test_R4_T26_other_entries_are_unchanged(cfab_dir, home):
    other = {"id": "sample-lib", "path": "sample-lib", "status": "complete", "x_custom": 1}
    write_registry(cfab_dir, [other])
    register(cfab_dir, demo_repo(home))
    assert registry_entry(cfab_dir, "sample-lib") == other


def test_R4_T27_entry_holds_no_machine_path_and_stdout_is_one_object(cfab_dir, tmp_path, home):
    repo = tmp_path / "elsewhere" / "deep" / "demo"
    make_repo(repo, {"a.txt": "x\n"})
    result = invoke(cfab_dir, ["register-project", str(repo)])
    text = json.dumps(registry_entry(cfab_dir, "demo"))
    assert str(tmp_path) not in text
    assert str(home) not in text
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(result.stdout)
    assert isinstance(obj, dict)
    assert result.stdout[end:].strip() == ""


def test_R4_T28_registry_lock_held_is_lock_timeout_then_retry_succeeds(cfab_dir, home, monkeypatch):
    register(cfab_dir, demo_repo(home, "other"))
    invoke(cfab_dir, ["store", "status"])
    repo = demo_repo(home)
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        result = invoke(cfab_dir, ["register-project", str(repo)])
    finally:
        held.release()
    env = envelope(result)
    assert result.exit_code == 4, result.output
    assert env["error"]["code"] == "LOCK_TIMEOUT"
    assert registry_entry(cfab_dir, "demo") is None
    assert not (cfab_dir / "knowledge" / "projects" / "demo").exists()
    assert envelope(invoke(cfab_dir, ["register-project", str(repo)]))["ok"] is True


def test_R4_T29_missing_store_is_the_no_store_refusal(home, tmp_path):
    missing = tmp_path / "no-store"
    result = invoke(missing, ["register-project", str(demo_repo(home))])
    env = envelope(result)
    assert result.exit_code == 1
    assert env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["remedy"] == "cfab setup"
    assert not missing.exists()


def test_R4_T30_failed_override_write_is_io_error_naming_the_fix(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli import local_config

    repo = tmp_path / "elsewhere" / "demo"
    make_repo(repo, {"a.txt": "x\n"})

    def broken(mutate):
        raise OSError("disk full")

    monkeypatch.setattr(local_config, "update", broken)
    result = invoke(cfab_dir, ["register-project", str(repo)])
    env = envelope(result)
    assert result.exit_code == 2, result.output
    assert env["error"]["code"] == "IO_ERROR"
    assert "registered" in env["error"]["message"]
    assert "cfab config override set demo" in env["error"]["message"]
