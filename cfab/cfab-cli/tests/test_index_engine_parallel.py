"""Safe under parallel callers: locks, read-under-lock, and the three existing registry writers."""

from __future__ import annotations

import fcntl
import json
import os
import types
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    Held,
    build_complete,
    cli_process,
    edit_entry,
    fixture_repo,
    make_repo,
    node_file,
    ok,
    orient,
    read_index_json,
    read_registry,
    register,
    registry_entry,
    run_cli,
    run_workers,
    set_status,
    write_index_json,
    write_legacy_entry,
    write_node,
)
from tests.paths_support import git

LEAVES = [f"l{i:02d}" for i in range(1, 13)]
COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def leafy(cfab_dir, home, name) -> Path:
    repo = home / name
    make_repo(repo, {"root.txt": "x", **{f"{leaf}/f.txt": "x" for leaf in LEAVES}})
    register(cfab_dir, repo)
    return repo


def body_of(project, leaf) -> str:
    return f"# {leaf}\n\ntok{project.replace('-', '')}{leaf}\n"


def write_six(project, leaves):
    def job():
        return [
            cli_process("index", "write-node", project, leaf, "--body-file", "-", input=body_of(project, leaf))
            for leaf in leaves
        ]
    return job


@pytest.fixture
def parallel_run(cfab_dir, home):
    for name in ("demo", "sample-lib"):
        leafy(cfab_dir, home, name)
        orient(cfab_dir, name)
    untouched = home / "untouched"
    make_repo(untouched, {"a.txt": "x"})
    register(cfab_dir, untouched)
    run_cli(cfab_dir, "store", "status")
    before = registry_entry(cfab_dir, "untouched")
    results = run_workers([
        write_six("demo", LEAVES[:6]), write_six("demo", LEAVES[6:]),
        write_six("sample-lib", LEAVES[:6]), write_six("sample-lib", LEAVES[6:]),
    ])
    return types.SimpleNamespace(results=[r for batch in results for r in batch], untouched=before)


def test_R14_T1_four_processes_write_24_nodes(cfab_dir, parallel_run):
    assert len(parallel_run.results) == 24
    assert all(code == 0 and env.get("ok") is True for code, env in parallel_run.results), parallel_run.results
    for project in ("demo", "sample-lib"):
        for leaf in LEAVES:
            assert node_file(cfab_dir, project, leaf).read_text() == body_of(project, leaf)


def test_R14_T2_every_node_is_searchable_and_both_projects_in_progress(cfab_dir, parallel_run):
    for project in ("demo", "sample-lib"):
        for leaf in LEAVES:
            token = f"tok{project.replace('-', '')}{leaf}"
            results = run_cli(cfab_dir, "search", token, "--project", project)[1]["results"]
            assert [r["source_path"] for r in results] == [leaf], (project, leaf)
        assert registry_entry(cfab_dir, project)["status"] == "in_progress"


def test_R14_T3_untouched_entry_equal_and_store_clean(cfab_dir, parallel_run):
    from cfab_cli.search import journal

    run_cli(cfab_dir, "store", "status")
    assert registry_entry(cfab_dir, "untouched") == parallel_run.untouched
    json.loads((cfab_dir / "knowledge" / "projects.json").read_text())
    manifest = cfab_dir / "manifest.json"
    if manifest.exists():
        json.loads(manifest.read_text())
    assert not [p for p in cfab_dir.rglob("*") if p.name.endswith((".tmp", ".bak"))]
    assert journal.list_pending(cfab_dir) == []


def lock_probe(cfab_dir, monkeypatch):
    from cfab_cli.index_engine import store

    real = store._read_registry_text
    attempts: list[bool] = []

    def probing(path):
        with open(cfab_dir / "knowledge" / "projects.json.lock", "w") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                attempts.append(False)
            except OSError:
                attempts.append(True)
        return real(path)

    monkeypatch.setattr(store, "_read_registry_text", probing)
    return attempts


def test_R14_T4_registry_read_for_the_change_is_under_its_lock(cfab_dir, home, monkeypatch):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    run_cli(cfab_dir, "store", "status")
    attempts = lock_probe(cfab_dir, monkeypatch)
    ok(cfab_dir, "index", "write-node", "demo", "src/api/handlers", "--body-file", "-", input="x")
    # The registration check before the lock reads unlocked by design; the read that is written back is the last.
    assert attempts and attempts[-1] is True
    attempts.clear()
    ok(cfab_dir, "index", "fail", "demo")
    assert attempts and attempts[-1] is True


@pytest.fixture
def oriented(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    run_cli(cfab_dir, "store", "status")
    return repo


def write(cfab_dir, path, body="# n\n\nbody\n"):
    return run_cli(cfab_dir, "index", "write-node", "demo", path, "--body-file", "-", input=body)


def test_R14_T5_held_project_lock_is_lock_timeout_then_success(cfab_dir, oriented, monkeypatch):
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        code, env = write(cfab_dir, "docs")
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert not node_file(cfab_dir, "demo", "docs").exists()
    assert write(cfab_dir, "docs")[0] == 0


def test_R14_T6_held_registry_lock_on_the_first_write_changes_nothing(cfab_dir, oriented, monkeypatch):
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        code, env = write(cfab_dir, "docs")
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert not node_file(cfab_dir, "demo", "docs").exists()
    assert registry_entry(cfab_dir, "demo")["status"] == "pending"
    code, env = write(cfab_dir, "docs")
    assert code == 0 and env["post_cascade"]["statuses"] == {"demo": "in_progress"}
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R14_T7_replay_by_another_caller_then_clear_is_harmless(cfab_dir, oriented):
    from cfab_cli.search import journal, write_through

    node = write_node(cfab_dir, "demo", "docs", "# Docs\n\ntokreplay7\n")
    marker = journal.write_marker(cfab_dir, written_paths=[(node, "upsert")])
    journal.replay(cfab_dir, write_through.derive_from_disk)
    journal.clear(marker)
    results = run_cli(cfab_dir, "search", "tokreplay7", "--project", "demo")[1]["results"]
    assert [r["source_path"] for r in results] == ["docs"]
    assert journal.list_pending(cfab_dir) == []


def test_R14_T8_write_for_the_old_run_after_reset_is_no_run_state(cfab_dir, oriented):
    assert write(cfab_dir, "src/api/handlers")[0] == 0
    ok(cfab_dir, "index", "reset", "demo", "--confirm")
    code, env = write(cfab_dir, "docs")
    assert env["error"]["details"]["reason"] == "no_run_state"
    assert not node_file(cfab_dir, "demo", "docs").exists()


def test_R14_T9_reset_waits_on_the_project_lock(cfab_dir, oriented, monkeypatch):
    write(cfab_dir, "src/api/handlers")
    write(cfab_dir, "src/api/schemas")
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        code, env = run_cli(cfab_dir, "index", "reset", "demo", "--confirm")
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert node_file(cfab_dir, "demo", "src/api/handlers").exists()
    assert node_file(cfab_dir, "demo", "src/api/schemas").exists()


class FlockSpy:
    """Records store lock sidecars as they are taken and released, by file descriptor."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.LOCK_EX, self.LOCK_NB, self.LOCK_UN, self.LOCK_SH = (
            fcntl.LOCK_EX, fcntl.LOCK_NB, fcntl.LOCK_UN, fcntl.LOCK_SH)

    def flock(self, fd, op):
        path = os.readlink(f"/proc/self/fd/{fd}")
        fcntl.flock(fd, op)
        if path.endswith("projects.json.lock") or path.endswith("/index.json.lock"):
            self.events.append(("release" if op & fcntl.LOCK_UN else "take", path))

    def violations(self) -> list[str]:
        held: set[str] = set()
        bad = []
        for kind, path in self.events:
            if kind == "release":
                held.discard(path)
                continue
            if path.endswith("/index.json.lock") and any(h.endswith("projects.json.lock") for h in held):
                bad.append(path)
            held.add(path)
        return bad


@pytest.fixture
def flock_spy(cfab_dir, monkeypatch) -> FlockSpy:
    from cfab_cli.engine import transaction

    spy = FlockSpy()
    monkeypatch.setattr(transaction, "fcntl", spy)
    return spy


def test_R14_T10_no_path_takes_the_registry_lock_then_a_project_lock(cfab_dir, home, tmp_path, flock_spy):
    repo = home / "demo"
    fixture_repo(repo)
    ok(cfab_dir, "register-project", repo)
    ok(cfab_dir, "index", "configure", "demo", "--max-dirs", "6")
    ok(cfab_dir, "index", "orient", "demo", "--body-file", "-", input="orientation")
    legacy = home / "legacy-lib"
    make_repo(legacy, {"a.txt": "x"})
    write_legacy_entry(cfab_dir, "legacy-lib", legacy)
    ok(cfab_dir, "index", "orient", "legacy-lib", "--body-file", "-", input="orientation")
    for path in ("src/api/handlers", "src/api/schemas", "src/api", "src", "docs", "."):
        ok(cfab_dir, "index", "write-node", "demo", path, "--body-file", "-", input="x")
    ok(cfab_dir, "index", "fail", "legacy-lib")
    o, t = tmp_path / "o.md", tmp_path / "t.md"
    o.write_text("Overview")
    t.write_text("Stack")
    ok(cfab_dir, "index", "finalize", "demo", "--overview-file", o, "--tech-stack-file", t,
       "--description", "Demo", "--components-json", COMPONENTS)
    body = tmp_path / "b.md"
    body.write_text("# Docs\n")
    ok(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body)
    ok(cfab_dir, "archive-project", "demo")
    ok(cfab_dir, "unarchive-project", "demo")
    ok(cfab_dir, "index", "reset", "legacy-lib", "--confirm")
    assert flock_spy.events
    assert flock_spy.violations() == []


def complete_demo(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    build_complete(cfab_dir, "demo", repo)
    run_cli(cfab_dir, "store", "status")
    return repo


def test_R14_T11_update_codemap_takes_index_json_then_registry(cfab_dir, home, tmp_path, flock_spy):
    complete_demo(cfab_dir, home)
    flock_spy.events.clear()
    body = tmp_path / "b.md"
    body.write_text("# Docs\n")
    ok(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body)
    taken = [path for kind, path in flock_spy.events if kind == "take"]
    assert len(taken) >= 2
    assert taken[0].endswith("/projects/demo/index.json.lock")
    assert taken[1].endswith("/projects.json.lock")


def wrap_transaction(monkeypatch, module, side_effect):
    real = module.Transaction

    def wrapped(*args, **kwargs):
        side_effect()
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "Transaction", wrapped)


def two_projects(cfab_dir, home) -> None:
    for name in ("demo", "sample-lib"):
        repo = home / name
        make_repo(repo, {"a.txt": "x"})
        register(cfab_dir, repo)
    run_cli(cfab_dir, "store", "status")


def test_R14_T12_archive_keeps_another_writers_change(cfab_dir, home, monkeypatch):
    from cfab_cli.verbs.knowledge import project

    two_projects(cfab_dir, home)
    wrap_transaction(monkeypatch, project, lambda: edit_entry(
        cfab_dir, "sample-lib", lambda e: e.update(display_name="Changed")))
    ok(cfab_dir, "archive-project", "demo")
    assert registry_entry(cfab_dir, "sample-lib")["display_name"] == "Changed"
    assert registry_entry(cfab_dir, "demo")["archived"] is True


def test_R14_T13_unarchive_keeps_another_writers_change(cfab_dir, home, monkeypatch):
    from cfab_cli.verbs.knowledge import project

    two_projects(cfab_dir, home)
    ok(cfab_dir, "archive-project", "demo")
    wrap_transaction(monkeypatch, project, lambda: edit_entry(
        cfab_dir, "sample-lib", lambda e: e.update(display_name="Changed")))
    ok(cfab_dir, "unarchive-project", "demo")
    assert registry_entry(cfab_dir, "sample-lib")["display_name"] == "Changed"
    assert registry_entry(cfab_dir, "demo")["archived"] is False


def test_R14_T14_update_codemap_keeps_another_writers_registry_change(cfab_dir, home, tmp_path, monkeypatch):
    from cfab_cli.verbs.knowledge import index

    repo = complete_demo(cfab_dir, home)
    other = home / "sample-lib"
    make_repo(other, {"a.txt": "x"})
    register(cfab_dir, other)
    head = git(repo, "rev-parse", "HEAD")
    wrap_transaction(monkeypatch, index, lambda: set_status(cfab_dir, "sample-lib", "failed"))
    body = tmp_path / "b.md"
    body.write_text("# Docs\n")
    ok(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body, "--git-commit", head)
    assert registry_entry(cfab_dir, "sample-lib")["status"] == "failed"
    demo = registry_entry(cfab_dir, "demo")
    assert (demo["status"], demo["git_commit"]) == ("complete", head)


def test_R14_T15_update_codemap_keeps_another_writers_index_json_change(cfab_dir, home, tmp_path, monkeypatch):
    from cfab_cli.verbs.knowledge import index

    complete_demo(cfab_dir, home)

    def late_system():
        data = read_index_json(cfab_dir, "demo")
        data["systems"] = [{"slug": "late-sys"}]
        write_index_json(cfab_dir, "demo", data)

    wrap_transaction(monkeypatch, index, late_system)
    body = tmp_path / "b.md"
    body.write_text("# Docs\n")
    ok(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body,
       "--files-json", '["code-map/docs/index.md"]')
    data = read_index_json(cfab_dir, "demo")
    assert data["systems"] == [{"slug": "late-sys"}]
    assert data["files"] == ["code-map/docs/index.md"]


def test_R14_T16_update_codemap_guard_sees_the_entry_read_under_the_lock(cfab_dir, home, tmp_path, monkeypatch):
    from cfab_cli.verbs.knowledge import index

    complete_demo(cfab_dir, home)
    knowledge = cfab_dir / "knowledge" / "projects" / "demo"
    index_before = (knowledge / "index.json").read_bytes()
    node_before = node_file(cfab_dir, "demo", "docs").read_bytes()
    wrap_transaction(monkeypatch, index, lambda: set_status(cfab_dir, "demo", "in_progress"))
    body = tmp_path / "b.md"
    body.write_text("# Docs\n\nnew\n")
    code, env = run_cli(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body)
    assert code == 1 and env["error"]["details"]["reason"] == "not_indexed"
    assert (knowledge / "index.json").read_bytes() == index_before
    assert node_file(cfab_dir, "demo", "docs").read_bytes() == node_before
    assert not (knowledge / "DIFF.md").exists()
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R14_T17_archive_and_unarchive_with_the_registry_lock_held(cfab_dir, home, monkeypatch):
    two_projects(cfab_dir, home)
    registry = cfab_dir / "knowledge" / "projects.json"
    set_lock_timeout(monkeypatch, 0.2)
    for verb in ("archive-project", "unarchive-project"):
        if verb == "unarchive-project":
            edit_entry(cfab_dir, "demo", lambda e: e.update(archived=True))
        before = registry.read_bytes()
        held = Held(registry)
        try:
            code, env = run_cli(cfab_dir, verb, "demo")
        finally:
            held.release()
        assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT", env
        assert registry.read_bytes() == before


def test_R14_T18_update_codemap_with_the_registry_lock_held_is_io_error(cfab_dir, home, tmp_path, monkeypatch):
    complete_demo(cfab_dir, home)
    knowledge = cfab_dir / "knowledge" / "projects" / "demo"
    files = [knowledge / "index.json", cfab_dir / "knowledge" / "projects.json", node_file(cfab_dir, "demo", "docs")]
    before = [f.read_bytes() for f in files]
    body = tmp_path / "b.md"
    body.write_text("# Docs\n\nnew\n")
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        code, env = run_cli(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body)
    finally:
        held.release()
    assert code == 2 and env["error"]["code"] == "IO_ERROR", env
    assert [f.read_bytes() for f in files] == before


def test_R14_T19_refusals_inside_the_block_keep_todays_envelopes(cfab_dir, home):
    two_projects(cfab_dir, home)
    before = tree_without_locks(cfab_dir)
    code, env = run_cli(cfab_dir, "archive-project", "ghost")
    assert (code, env["error"]["code"], env["error"]["message"]) == (
        1, "PRECONDITION_ERROR", "archive-project: project 'ghost' not found")
    assert env["error"]["details"] == {"project_id": "ghost", "available_projects": ["demo", "sample-lib"]}
    code, env = run_cli(cfab_dir, "unarchive-project", "demo")
    assert (code, env["error"]["message"], env["error"]["details"]) == (
        1, "unarchive-project: project 'demo' is not archived", {"project_id": "demo", "archived": False})
    assert tree_without_locks(cfab_dir) == before
    ok(cfab_dir, "archive-project", "demo")
    before = tree_without_locks(cfab_dir)
    code, env = run_cli(cfab_dir, "archive-project", "demo")
    assert (code, env["error"]["message"], env["error"]["details"]) == (
        1, "archive-project: project 'demo' is already archived", {"project_id": "demo", "archived": True})
    assert tree_without_locks(cfab_dir) == before


def test_R14_T20_mixed_writers_end_consistently(cfab_dir, home, tmp_path):
    leafy(cfab_dir, home, "proj-a")
    orient(cfab_dir, "proj-a")
    b = home / "proj-b"
    fixture_repo(b)
    register(cfab_dir, b)
    build_complete(cfab_dir, "proj-b", b)
    c = home / "proj-c"
    make_repo(c, {"a.txt": "x"})
    register(cfab_dir, c)
    set_status(cfab_dir, "proj-c", "complete")
    untouched = home / "untouched"
    make_repo(untouched, {"a.txt": "x"})
    register(cfab_dir, untouched)
    run_cli(cfab_dir, "store", "status")
    before = registry_entry(cfab_dir, "untouched")
    head_b = git(b, "rev-parse", "HEAD")
    bodies = []
    for i in range(1, 7):
        path = tmp_path / f"b{i}.md"
        path.write_text(f"B-{i}")
        bodies.append(path)

    def codemap_job():
        return [cli_process("index", "update-codemap", "proj-b", "docs", "--index-md-file", p,
                            "--git-commit", head_b) for p in bodies]

    def archive_job():
        return [cli_process("archive-project" if i % 2 == 0 else "unarchive-project", "proj-c") for i in range(6)]

    results = run_workers([
        write_six("proj-a", LEAVES[:6]), write_six("proj-a", LEAVES[6:]), codemap_job, archive_job,
    ])
    flat = [r for batch in results for r in batch]
    assert all(code == 0 and env.get("ok") is True for code, env in flat), flat
    assert registry_entry(cfab_dir, "proj-a")["status"] == "in_progress"
    for leaf in LEAVES:
        token = f"tokproja{leaf}"
        found = run_cli(cfab_dir, "search", token, "--project", "proj-a")[1]["results"]
        assert [r["source_path"] for r in found] == [leaf]
    entry_b = registry_entry(cfab_dir, "proj-b")
    assert (entry_b["status"], entry_b["git_commit"]) == ("complete", head_b)
    assert node_file(cfab_dir, "proj-b", "docs").read_text() == "B-6"
    assert registry_entry(cfab_dir, "proj-c")["archived"] is False
    assert registry_entry(cfab_dir, "untouched") == before
    read_registry(cfab_dir)
