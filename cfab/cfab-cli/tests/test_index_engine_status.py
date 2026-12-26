"""Status transitions of the index engine, and index fail."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.index_engine_support import (
    FIXTURE_PLAN,
    edit_entry,
    fixture_repo,
    make_repo,
    next_data,
    node_file,
    ok,
    orient,
    register,
    registry_entry,
    run_cli,
    run_state_file,
    write_node,
)

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def fail(cfab_dir, project="demo"):
    return run_cli(cfab_dir, "index", "fail", project)


def write(cfab_dir, path, project="demo"):
    return ok(cfab_dir, "index", "write-node", project, path, "--body-file", "-", input=f"# {path}\n\nbody\n")


def finalize(cfab_dir, tmp_path, project="demo"):
    o, t = tmp_path / "o.md", tmp_path / "t.md"
    o.write_text("Overview")
    t.write_text("Stack")
    return run_cli(cfab_dir, "index", "finalize", project, "--overview-file", o, "--tech-stack-file", t,
                   "--description", "Demo", "--components-json", COMPONENTS)


def write_all(cfab_dir, project="demo", paths=FIXTURE_PLAN):
    depth = lambda p: 0 if p == "." else p.count("/") + 1  # noqa: E731
    for path in sorted(paths, key=lambda p: (-depth(p), p)):
        write(cfab_dir, path, project)


@pytest.fixture
def fixture_demo(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    return repo


def test_R13_T1_fail_moves_pending_to_failed(cfab_dir, fixture_demo):
    code, env = fail(cfab_dir)
    assert code == 0 and env["ok"] is True, env
    assert env["verb"] == "index fail"
    assert env["post_cascade"]["statuses"] == {"demo": "failed"}
    assert registry_entry(cfab_dir, "demo")["status"] == "failed"


def test_R13_T2_fail_moves_in_progress_to_failed(cfab_dir, fixture_demo):
    orient(cfab_dir, "demo")
    write(cfab_dir, "src/api/handlers")
    assert fail(cfab_dir)[0] == 0
    assert registry_entry(cfab_dir, "demo")["status"] == "failed"


def test_R13_T3_fail_on_failed_changes_only_updated_at(cfab_dir, fixture_demo):
    assert fail(cfab_dir)[0] == 0
    edit_entry(cfab_dir, "demo", lambda e: e.update(updated_at="2026-01-01T00:00:00Z"))
    before = registry_entry(cfab_dir, "demo")
    assert fail(cfab_dir)[0] == 0
    after = registry_entry(cfab_dir, "demo")
    assert after["updated_at"] > before["updated_at"]
    assert {k: v for k, v in after.items() if k != "updated_at"} == {
        k: v for k, v in before.items() if k != "updated_at"}


def test_R13_T4_fail_on_complete_is_already_complete(cfab_dir, fixture_demo, tmp_path):
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    assert finalize(cfab_dir, tmp_path)[0] == 0
    registry = cfab_dir / "knowledge" / "projects.json"
    before = registry.read_bytes()
    code, env = fail(cfab_dir)
    assert code == 1 and env["error"]["details"]["reason"] == "already_complete"
    assert registry.read_bytes() == before


def test_R13_T5_fail_on_unregistered_project(cfab_dir, fixture_demo):
    code, env = fail(cfab_dir, "ghost")
    assert env["error"]["details"]["reason"] == "project_not_registered"
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()


@pytest.fixture
def failed_mid_run(cfab_dir, fixture_demo) -> dict:
    orient(cfab_dir, "demo")
    write(cfab_dir, "src/api/handlers")
    write(cfab_dir, "src/api/schemas")
    paths = [node_file(cfab_dir, "demo", d) for d in ("src/api/handlers", "src/api/schemas")]
    snapshot = {p: p.read_bytes() for p in paths + [run_state_file(cfab_dir, "demo")]}
    assert fail(cfab_dir)[0] == 0
    return snapshot


def test_R13_T6_failed_keeps_nodes_and_run_state(cfab_dir, failed_mid_run):
    for path, data in failed_mid_run.items():
        assert path.read_bytes() == data


def test_R13_T7_failed_project_still_gets_the_remaining_work(cfab_dir, failed_mid_run):
    data = next_data(cfab_dir, "demo", "--batch", "10")
    assert (data["status"], data["state"]) == ("failed", "units")
    listed = {d["path"] for u in data["units"] for d in u["directories"]}
    assert listed and not listed & {"src/api/handlers", "src/api/schemas"}


def test_R13_T8_node_write_returns_failed_to_in_progress(cfab_dir, failed_mid_run):
    (unit,) = next_data(cfab_dir, "demo", "--batch", "1")["units"]
    write(cfab_dir, unit["directories"][0]["path"])
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R13_T9_finalize_from_failed_gives_complete(cfab_dir, fixture_demo, tmp_path):
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    assert fail(cfab_dir)[0] == 0
    assert finalize(cfab_dir, tmp_path)[0] == 0
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"


def test_R13_T10_not_complete_statuses_have_no_commit_and_are_not_indexed(cfab_dir, home):
    for name in ("p-pending", "p-progress", "p-failed"):
        repo = home / name
        fixture_repo(repo)
        register(cfab_dir, repo)
    orient(cfab_dir, "p-progress")
    write(cfab_dir, "src/api/handlers", "p-progress")
    assert fail(cfab_dir, "p-failed")[0] == 0
    code, env = run_cli(cfab_dir, "context", "status")
    freshness = {p["project_id"]: p["status"] for p in env["data"]["knowledge"]["projects"]}
    for name, status in (("p-pending", "pending"), ("p-progress", "in_progress"), ("p-failed", "failed")):
        entry = registry_entry(cfab_dir, name)
        assert (entry["status"], entry["indexed_at"], entry["git_commit"]) == (status, None, None)
        assert freshness[name] == "not-indexed"


def test_R13_T11_fail_leaves_other_entries_unchanged(cfab_dir, fixture_demo, home):
    other = home / "sample-lib"
    make_repo(other, {"a.txt": "x"})
    register(cfab_dir, other)
    before = registry_entry(cfab_dir, "sample-lib")
    assert fail(cfab_dir)[0] == 0
    assert registry_entry(cfab_dir, "sample-lib") == before


class Lab:
    """One-directory projects brought to a status through the verbs only."""

    def __init__(self, cfab_dir: Path, home: Path, tmp_path: Path) -> None:
        self.cfab_dir, self.home, self.tmp_path = cfab_dir, home, tmp_path
        self.count = 0

    def new(self) -> str:
        self.count += 1
        name = f"p{self.count:02d}"
        make_repo(self.home / name, {"README.md": "x\n"})
        register(self.cfab_dir, self.home / name)
        return name

    def at(self, status: str, run: bool = False) -> str:
        name = self.new()
        if status == "in_progress":
            orient(self.cfab_dir, name)
            write(self.cfab_dir, ".", name)
        elif status == "failed":
            if run:
                orient(self.cfab_dir, name)
            assert fail(self.cfab_dir, name)[0] == 0
        elif status == "complete":
            orient(self.cfab_dir, name)
            write(self.cfab_dir, ".", name)
            assert finalize(self.cfab_dir, self.tmp_path, name)[0] == 0
        elif run:
            orient(self.cfab_dir, name)
        return name

    def status(self, name: str) -> str:
        return registry_entry(self.cfab_dir, name)["status"]


def transitions(cfab_dir, home, tmp_path) -> list[tuple[str, str, str]]:
    """(verb, from, to) for every verb run from every status it accepts."""
    lab = Lab(cfab_dir, home, tmp_path)
    seen = []
    name = lab.new()
    seen.append(("register-project", "new", lab.status(name)))
    for start in ("pending", "in_progress", "failed"):
        name = lab.at(start, run=True)
        ok(cfab_dir, "index", "orient", name, "--body-file", "-", input="again")
        seen.append(("index orient", start, lab.status(name)))
    for start in ("pending", "in_progress", "failed", "complete"):
        name = lab.at(start)
        ok(cfab_dir, "index", "configure", name, "--max-dirs", "3")
        seen.append(("index configure", start, lab.status(name)))
    for start in ("pending", "failed"):
        name = lab.at(start, run=True)
        write(cfab_dir, ".", name)
        seen.append(("index write-node", start, lab.status(name)))
    for start in ("pending", "in_progress", "failed"):
        name = lab.at(start)
        assert fail(cfab_dir, name)[0] == 0
        seen.append(("index fail", start, lab.status(name)))
    for start in ("pending", "in_progress", "failed"):
        name = lab.at(start, run=True)
        if start != "in_progress":
            # A pending or failed project with every node on disk is reachable only by hand.
            write_node(cfab_dir, name, ".")
        code, env = finalize(cfab_dir, tmp_path, name)
        assert code == 0, env
        seen.append(("index finalize", start, lab.status(name)))
    for start in ("pending", "in_progress", "failed", "complete"):
        name = lab.at(start)
        ok(cfab_dir, "index", "reset", name, "--confirm")
        seen.append(("index reset", start, lab.status(name)))
    return seen


EXPECTED = {
    "register-project": lambda start: "pending",
    "index orient": lambda start: start,
    "index configure": lambda start: start,
    "index write-node": lambda start: "in_progress",
    "index fail": lambda start: "failed",
    "index finalize": lambda start: "complete",
    "index reset": lambda start: "pending",
}


def test_R13_T12_each_verb_gives_the_status_of_the_table(cfab_dir, home, tmp_path):
    for verb, start, end in transitions(cfab_dir, home, tmp_path):
        assert end == EXPECTED[verb](start), (verb, start, end)


def test_R13_T13_only_finalize_produces_complete(cfab_dir, home, tmp_path):
    for verb, start, end in transitions(cfab_dir, home, tmp_path):
        if end == "complete":
            assert verb == "index finalize" or start == "complete", (verb, start)
