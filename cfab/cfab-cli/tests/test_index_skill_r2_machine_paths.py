"""index write-node and index finalize refuse a body or document that holds a machine path."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import search_hits, set_lock_timeout
from tests.index_engine_support import (
    Held,
    build_complete,
    make_repo,
    node_file,
    ok,
    orient,
    register,
    registry_entry,
    run_cli,
    run_state_file,
    write_run_state,
)
from tests.paths_support import git

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'
TREE = {"README.md": "x\n", "src/main.py": "x\n"}


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


@pytest.fixture
def repo(cfab_dir, tmp_path) -> Path:
    # Outside the test's home, so a path under the project's directory is its own case.
    root = tmp_path / "work" / "demo"
    make_repo(root, TREE)
    register(cfab_dir, root)
    run_cli(cfab_dir, "store", "status")
    return root


@pytest.fixture
def running(cfab_dir, repo) -> Path:
    orient(cfab_dir, "demo")
    return repo


def write(cfab_dir, body, directory="src", project="demo"):
    return run_cli(cfab_dir, "index", "write-node", project, directory, "--body-file", "-", input=body)


def assert_machine_path(code, env, tokens=None):
    assert code == 1, env
    assert env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "machine_path"
    if tokens is not None:
        assert env["error"]["details"]["tokens"] == tokens


def test_R2_T14_write_node_refuses_a_tilde_path_and_writes_nothing(cfab_dir, running):
    body = "# src\nReads ~/.config/sample/settings.json for zephyrword settings."
    code, env = write(cfab_dir, body)
    assert_machine_path(code, env, ["~/.config/sample/settings.json"])
    assert "node body" in env["error"]["message"]


def test_R2_T15_refused_body_leaves_no_node_registry_run_state_or_search_row(cfab_dir, running):
    registry = (cfab_dir / "knowledge" / "projects.json").read_bytes()
    state = run_state_file(cfab_dir, "demo").read_bytes()
    assert_machine_path(*write(cfab_dir, "# src\nReads ~/.config/sample/settings.json for zephyrword settings."))
    assert not node_file(cfab_dir, "demo", "src").exists()
    assert (cfab_dir / "knowledge" / "projects.json").read_bytes() == registry
    assert run_state_file(cfab_dir, "demo").read_bytes() == state
    assert registry_entry(cfab_dir, "demo")["status"] == "pending"
    assert search_hits(cfab_dir, "zephyrword") == []


def test_R2_T16_write_node_refuses_a_path_under_the_home_prefix(cfab_dir, running):
    assert_machine_path(*write(cfab_dir, "# src\n\nSee /home/someone/x for more.\n"), ["/home/someone/x"])


def test_R2_T17_write_node_refuses_a_path_under_the_test_home(cfab_dir, running):
    token = f"{Path.home()}/notes/plan.txt"
    assert_machine_path(*write(cfab_dir, f"# src\n\nNotes live in {token} today.\n"), [token])


def test_R2_T18_write_node_refuses_a_path_under_the_project_directory(cfab_dir, running):
    token = f"{running.resolve()}/src/main.py"
    assert_machine_path(*write(cfab_dir, f"# src\n\nThe entry is {token} here.\n"), [token])


def test_R2_T19_every_token_is_listed_in_order(cfab_dir, running):
    body = "# src\n\nFirst /home/someone/b, then ~/a and last ~/c here.\n"
    assert_machine_path(*write(cfab_dir, body), ["/home/someone/b", "~/a", "~/c"])


@pytest.mark.parametrize("held", ["`~/x`", "\"~/x\"", "(~/x)", "path=~/x"])
def test_R2_T20_token_after_backtick_quote_paren_or_equals_is_refused(cfab_dir, running, held):
    code, env = write(cfab_dir, f"# src\n\nSet {held} first.\n")
    assert_machine_path(code, env)
    assert "~/x" in env["error"]["details"]["tokens"]


def test_R2_T21_portable_spellings_are_stored_byte_for_byte(cfab_dir, running):
    body = (
        "# src\n\nDefaults in $HOME/.config/sample/settings.json; see demo:src/api/routes.py,\n"
        "src/home/index.ts, https://example.com/home/page and /etc/sample.conf.\n"
    )
    code, env = write(cfab_dir, body)
    assert code == 0, env
    assert node_file(cfab_dir, "demo", "src").read_bytes() == body.encode("utf-8")


def test_R2_T22_refused_replacement_keeps_the_node_on_disk_and_in_search(cfab_dir, running):
    ok(cfab_dir, "index", "write-node", "demo", "src", "--body-file", "-", input="# src\n\nquillword here\n")
    earlier = node_file(cfab_dir, "demo", "src").read_bytes()
    assert_machine_path(*write(cfab_dir, "# src\n\nzephyrword in ~/x\n"))
    assert node_file(cfab_dir, "demo", "src").read_bytes() == earlier
    assert search_hits(cfab_dir, "quillword")
    assert search_hits(cfab_dir, "zephyrword") == []


def test_R2_T23_refusal_does_not_wait_for_the_project_lock(cfab_dir, running, monkeypatch):
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        code, env = write(cfab_dir, "# src\n\nSee ~/x\n")
    finally:
        held.release()
    assert_machine_path(code, env)


def test_R2_T24_earlier_refusals_keep_their_order(cfab_dir, running):
    code, env = write(cfab_dir, "   \n\t\n")
    assert env["error"]["details"]["reason"] == "empty_body", env
    code, env = write(cfab_dir, "# x\n\nSee ~/x\n", project="nobody")
    assert env["error"]["details"]["reason"] == "project_not_registered", env
    code, env = write(cfab_dir, "# x\n\nSee ~/x\n", directory="../x")
    assert env["error"]["details"]["reason"] == "invalid_path", env


@pytest.fixture
def finalizing(cfab_dir, running) -> Path:
    for directory in ("src", "."):
        ok(cfab_dir, "index", "write-node", "demo", directory, "--body-file", "-",
           input=f"# {directory}\n\nnode body\n")
    assert ok(cfab_dir, "index", "next", "demo", "--summary")["data"]["state"] == "finalize"
    return running


def finalize(cfab_dir, tmp_path, overview, stack):
    o, t = tmp_path / "overview-in.md", tmp_path / "stack-in.md"
    o.write_text(overview, encoding="utf-8")
    t.write_text(stack, encoding="utf-8")
    return run_cli(cfab_dir, "index", "finalize", "demo", "--overview-file", o, "--tech-stack-file", t,
                   "--description", "Demo service", "--components-json", COMPONENTS)


CLEAN = "# Overview\n\nA clean document.\n"
DIRTY = "# Overview\n\nSettings in ~/x today.\n"


def test_R2_T25_finalize_refuses_a_machine_path_naming_the_document(cfab_dir, finalizing, tmp_path):
    messages = []
    for overview, stack in ((DIRTY, CLEAN), (CLEAN, DIRTY), (DIRTY, DIRTY)):
        code, env = finalize(cfab_dir, tmp_path, overview, stack)
        assert_machine_path(code, env)
        assert "~/x" in env["error"]["details"]["tokens"]
        messages.append(env["error"]["message"])
    assert "overview document" in messages[0]
    assert "tech-stack document" in messages[1]
    assert "overview document" in messages[2] or "tech-stack document" in messages[2]


def test_R2_T26_refused_finalize_writes_nothing_and_keeps_the_run(cfab_dir, finalizing, tmp_path):
    knowledge = cfab_dir / "knowledge" / "projects" / "demo"
    state = run_state_file(cfab_dir, "demo").read_bytes()
    for overview, stack in ((DIRTY, CLEAN), (CLEAN, DIRTY), (DIRTY, DIRTY)):
        assert_machine_path(*finalize(cfab_dir, tmp_path, overview, stack))
        for name in ("overview.md", "tech-stack.md", "index.json"):
            assert not (knowledge / name).exists()
        assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"
        assert run_state_file(cfab_dir, "demo").read_bytes() == state
    code, env = finalize(cfab_dir, tmp_path, CLEAN, CLEAN)
    assert code == 0, env
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"


def test_R2_T27_finalize_accepts_home_variable_byte_for_byte(cfab_dir, finalizing, tmp_path):
    overview = "# Overview\n\nSettings default to $HOME/.config/sample/settings.json.\n"
    stack = "# Tech stack\n\nReads $HOME/.config/sample/settings.json at start.\n"
    code, env = finalize(cfab_dir, tmp_path, overview, stack)
    assert code == 0, env
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"
    knowledge = cfab_dir / "knowledge" / "projects" / "demo"
    assert (knowledge / "overview.md").read_bytes() == overview.encode("utf-8")
    assert (knowledge / "tech-stack.md").read_bytes() == stack.encode("utf-8")


def test_R2_T28_cleanup_finalize_on_a_complete_project_still_succeeds(cfab_dir, repo):
    build_complete(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    code, env = run_cli(cfab_dir, "index", "finalize", "demo")
    assert code == 0, env
    assert not run_state_file(cfab_dir, "demo").exists()
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"


@pytest.mark.parametrize("verb", ["update-codemap", "refine-codemap"])
def test_R2_T29_older_verbs_still_store_a_machine_path(cfab_dir, repo, verb):
    build_complete(cfab_dir, "demo", repo)
    body = "# src\n\nSee ~/x for the settings.\n"
    code, env = run_cli(cfab_dir, "index", verb, "demo", "src", "--index-md-file", "-", input=body)
    assert code == 0, env
    assert node_file(cfab_dir, "demo", "src").read_bytes() == body.encode("utf-8")
