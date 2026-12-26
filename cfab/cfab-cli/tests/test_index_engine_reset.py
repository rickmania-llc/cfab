"""index reset: a whole project back to pending for a full re-index, systems kept."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    FIXTURE_PLAN,
    Held,
    edit_entry,
    fixture_repo,
    next_data,
    ok,
    orient,
    progress_data,
    read_index_json,
    register,
    registry_entry,
    run_cli,
    run_state_file,
    write_index_json,
    write_legacy_entry,
    write_machine_config,
    write_node,
    write_run_state,
)
from tests.paths_support import git

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


def token(prefix: str, path: str) -> str:
    # Search splits a hyphenated query into OR'd parts, so each token is one unbroken word.
    return f"{prefix}{FIXTURE_PLAN.index(path)}"


def write_all(cfab_dir, prefix: str) -> None:
    depth = lambda p: 0 if p == "." else p.count("/") + 1  # noqa: E731
    for path in sorted(FIXTURE_PLAN, key=lambda p: (-depth(p), p)):
        ok(cfab_dir, "index", "write-node", "demo", path, "--body-file", "-",
           input=f"# {path}\n\n{token(prefix, path)}\n")


def finalize(cfab_dir, tmp_path, overview="Overview tokov1", stack="Stack tokts1") -> dict:
    o, t = tmp_path / "o.md", tmp_path / "t.md"
    o.write_text(overview)
    t.write_text(stack)
    return ok(cfab_dir, "index", "finalize", "demo", "--overview-file", o, "--tech-stack-file", t,
              "--description", "Demo service", "--components-json", COMPONENTS)


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


@pytest.fixture
def complete(cfab_dir, home, tmp_path) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir, "tokold")
    finalize(cfab_dir, tmp_path)
    body = tmp_path / "auth.md"
    body.write_text("# Auth\n\nSystem doc.\n")
    ok(cfab_dir, "system", "add", "demo", "auth", "--body-file", body)
    k = knowledge(cfab_dir)
    (k / "systems" / "CANDIDATES.json").write_text('{"candidates": []}\n')
    (k / "test-config.json").write_text('{"version": 1}\n')
    edit_entry(cfab_dir, "demo", lambda e: e.update(archived=False))
    return repo


def knowledge(cfab_dir) -> Path:
    return cfab_dir / "knowledge" / "projects" / "demo"


def reset(cfab_dir, project="demo", confirm=True):
    args = ["index", "reset", project] + (["--confirm"] if confirm else [])
    return run_cli(cfab_dir, *args)


def reset_ok(cfab_dir) -> dict:
    code, env = reset(cfab_dir)
    assert code == 0 and env["ok"] is True, env
    return env


def hits(cfab_dir, query):
    return run_cli(cfab_dir, "search", query, "--project", "demo")[1]["results"]


def node_paths_on_disk(cfab_dir) -> list[Path]:
    return list((knowledge(cfab_dir) / "code-map").rglob("index.md"))


def test_R12_T1_without_confirm_is_confirmation_required(cfab_dir, complete):
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    code, env = reset(cfab_dir, confirm=False)
    assert code == 1
    details = env["error"]["details"]
    assert (details["reason"], details["nodes"], details["run_state_present"]) == ("confirmation_required", 6, False)
    assert tree_without_locks(cfab_dir) == before


def test_R12_T2_every_node_and_search_row_is_gone(cfab_dir, complete):
    env = reset_ok(cfab_dir)
    assert node_paths_on_disk(cfab_dir) == []
    assert env["post_cascade"]["nodes_removed"] == 6
    for path in FIXTURE_PLAN:
        assert hits(cfab_dir, token("tokold", path)) == []


def test_R12_T3_entry_is_pending_with_null_commit_fields(cfab_dir, complete):
    env = reset_ok(cfab_dir)
    entry = registry_entry(cfab_dir, "demo")
    assert (entry["status"], entry["indexed_at"], entry["git_commit"]) == ("pending", None, None)
    assert env["post_cascade"]["statuses"] == {"demo": "pending"}


def test_R12_T4_reset_drops_only_the_code_map_files_entries(cfab_dir, complete):
    index = read_index_json(cfab_dir, "demo")
    index["files"].append("notes/extra.md")
    index["updated_at"] = "2026-01-01T00:00:00Z"
    write_index_json(cfab_dir, "demo", index)
    reset_ok(cfab_dir)
    after = read_index_json(cfab_dir, "demo")
    assert after["files"] == ["overview.md", "tech-stack.md", "notes/extra.md"]
    assert (after["systems"], after["components"]) == (index["systems"], index["components"])
    assert after["updated_at"] != index["updated_at"]


def test_R12_T5_systems_candidates_test_config_and_registration_are_kept(cfab_dir, complete):
    k = knowledge(cfab_dir)
    files = [k / "systems" / "auth.md", k / "systems" / "CANDIDATES.json", k / "test-config.json"]
    before_bytes = [f.read_bytes() for f in files]
    keys = ("display_name", "path", "branch", "git_remote", "index_config", "archived")
    before = registry_entry(cfab_dir, "demo")
    reset_ok(cfab_dir)
    after = registry_entry(cfab_dir, "demo")
    assert [f.read_bytes() for f in files] == before_bytes
    assert [after.get(k) for k in keys] == [before.get(k) for k in keys]


def test_R12_T6_overview_and_tech_stack_are_kept(cfab_dir, complete):
    k = knowledge(cfab_dir)
    before = [(k / n).read_bytes() for n in ("overview.md", "tech-stack.md")]
    reset_ok(cfab_dir)
    assert [(k / n).read_bytes() for n in ("overview.md", "tech-stack.md")] == before


def test_R12_T7_delete_rows_reach_the_dirty_ledger(cfab_dir, complete):
    reset_ok(cfab_dir)
    with sqlite3.connect(cfab_dir / "knowledge.db") as conn:
        rows = set(conn.execute("SELECT path, op FROM embeddings_dirty").fetchall())
    for path in FIXTURE_PLAN:
        rel = "projects/demo/code-map/index.md" if path == "." else f"projects/demo/code-map/{path}/index.md"
        assert (rel, "delete") in rows


def test_R12_T8_project_in_a_run_goes_back_to_needs_orientation(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    for path in ("src/api/handlers", "src/api/schemas"):
        ok(cfab_dir, "index", "write-node", "demo", path, "--body-file", "-", input="x")
    env = reset_ok(cfab_dir)
    assert env["post_cascade"]["run_state_removed"] is True
    assert node_paths_on_disk(cfab_dir) == []
    assert not run_state_file(cfab_dir, "demo").exists()
    assert next_data(cfab_dir)["state"] == "needs_orientation"


def test_R12_T9_legacy_markers_and_empty_directories_go(cfab_dir, complete):
    k = knowledge(cfab_dir) / "code-map"
    for d in ("src", "docs"):
        (k / d / "metaIndex.json").write_text("{}")
    env = reset_ok(cfab_dir)
    assert not list(k.rglob("metaIndex.json"))
    assert env["post_cascade"]["markers_removed"] == 2
    assert k.is_dir()
    assert not [p for p in k.iterdir()]


def test_R12_T10_needs_reset_goes_to_needs_orientation(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    write_node(cfab_dir, "demo", ".")
    reset_ok(cfab_dir)
    assert next_data(cfab_dir)["state"] == "needs_orientation"


def test_R12_T11_second_reset_removes_nothing(cfab_dir, complete):
    reset_ok(cfab_dir)
    env = reset_ok(cfab_dir)
    assert env["post_cascade"]["nodes_removed"] == 0
    assert env["post_cascade"]["run_state_removed"] is False


def test_R12_T12_stored_list_is_kept(cfab_dir, complete):
    edit_entry(cfab_dir, "demo", lambda e: e["index_config"].update(exclude=["gen-out", "node_modules"]))
    reset_ok(cfab_dir)
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == ["gen-out", "node_modules"]


def test_R12_T13_entry_without_a_list_still_has_none(cfab_dir, home, tmp_path):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_node(cfab_dir, "demo", ".")
    write_machine_config(tmp_path, index_excludes=["docs"])
    reset_ok(cfab_dir)
    assert "index_config" not in registry_entry(cfab_dir, "demo")
    assert progress_data(cfab_dir)["plan"]["exclude_source"] == "machine"


def test_R12_T14_reset_clears_a_run_state_without_a_list(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    reset_ok(cfab_dir)
    assert not run_state_file(cfab_dir, "demo").exists()
    data = progress_data(cfab_dir)
    assert "exclude_list_missing" not in [p["code"] for p in data["problems"]]
    assert data["plan"]["exclude_source"] == "starter"


def test_R12_T15_new_run_keeps_systems_and_replaces_the_tokens(cfab_dir, complete, tmp_path):
    systems = read_index_json(cfab_dir, "demo")["systems"]
    auth = (knowledge(cfab_dir) / "systems" / "auth.md").read_bytes()
    reset_ok(cfab_dir)
    orient(cfab_dir, "demo")
    write_all(cfab_dir, "toknew")
    finalize(cfab_dir, tmp_path, "Overview tokov2", "Stack tokts2")
    assert read_index_json(cfab_dir, "demo")["systems"] == systems
    assert (knowledge(cfab_dir) / "systems" / "auth.md").read_bytes() == auth
    for path in FIXTURE_PLAN:
        assert hits(cfab_dir, token("tokold", path)) == []
        assert len(hits(cfab_dir, token("toknew", path))) == 1
    assert len(hits(cfab_dir, "tokov2")) == 1
    assert (knowledge(cfab_dir) / "overview.md").read_text() == "Overview tokov2"


def test_R12_T16_unregistered_project(cfab_dir, complete):
    code, env = reset(cfab_dir, "ghost")
    assert env["error"]["details"]["reason"] == "project_not_registered"
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()


def test_R12_T17_project_lock_held_is_lock_timeout(cfab_dir, complete, monkeypatch):
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(knowledge(cfab_dir) / "index.json")
    try:
        code, env = reset(cfab_dir)
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert tree_without_locks(cfab_dir) == before


def test_R12_T18_registry_is_reset_before_the_nodes(cfab_dir, complete, monkeypatch):
    from cfab_cli.verbs.knowledge import index_init

    def broken(*args, **kwargs):
        raise OSError("disk went away")

    monkeypatch.setattr(index_init, "_remove_nodes", broken)
    code, env = reset(cfab_dir)
    assert code != 0
    assert registry_entry(cfab_dir, "demo")["status"] == "pending"


def test_R12_T19_reset_is_registered_and_run_and_remove_stay_unknown(cfab_dir):
    code, env = run_cli(cfab_dir, "index", "reset")
    assert code != 3 and env.get("error", {}).get("code") != "UNKNOWN_VERB"
    for sub in ("run", "remove"):
        code, env = run_cli(cfab_dir, "index", sub)
        assert code == 3 and env["error"]["code"] == "UNKNOWN_VERB"


@pytest.mark.parametrize("text", ["{oops", "[]"])
def test_R12_T18_unreadable_index_json_is_refused_before_any_step(cfab_dir, complete, text):
    (knowledge(cfab_dir) / "index.json").write_text(text)
    before = tree_without_locks(cfab_dir)
    code, env = reset(cfab_dir)
    assert code == 1 and env["error"]["details"]["reason"] == "index_json_unreadable", env
    assert tree_without_locks(cfab_dir) == before


@pytest.mark.parametrize("files", [None, 5])
def test_R12_T18_index_json_files_that_are_not_a_list_reset_to_none(cfab_dir, complete, files):
    data = read_index_json(cfab_dir, "demo")
    data["files"] = files
    write_index_json(cfab_dir, "demo", data)
    reset_ok(cfab_dir)
    assert read_index_json(cfab_dir, "demo")["files"] == []
    assert registry_entry(cfab_dir, "demo")["status"] == "pending"
    reset_ok(cfab_dir)
