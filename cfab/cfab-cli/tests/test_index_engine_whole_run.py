"""A whole initial index driven through the CLI alone, on real throwaway repositories."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.index_engine_support import (
    make_repo,
    ok,
    read_index_json,
    registry_entry,
    run_cli,
    snapshot_bytes,
    write_legacy_entry,
)
from tests.paths_support import git

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def rich_fixture(root: Path, extra: dict | None = None) -> Path:
    """Tracked code, a vendored tree, a submodule gitlink and a symbolic link; ignored and untracked beside."""
    make_repo(root, {"src/main.py": "x\n", "src/api/app.py": "x\n", "docs/guide.md": "x\n",
                     "vendor/lib/x.js": "x\n", **(extra or {})})
    os.symlink("../docs", root / "src" / "link")
    git(root, "add", "src/link")
    sub_sha = git(root, "rev-parse", "HEAD")
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{sub_sha},ext/sub")
    git(root, "commit", "-q", "-m", "link and submodule")
    with open(root / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
        fh.write("ignored-stuff/\n")
    for rel in ("ignored-stuff/a.txt", "loose/b.txt"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x\n")
    return root


def token(path: str) -> str:
    return "tok" + "".join(c for c in path if c.isalnum()) + "node"


class Loop:
    """Drives one project's run with the CLI verbs only and records what it saw."""

    def __init__(self, cfab_dir: Path, tmp_path: Path, project: str = "demo") -> None:
        self.cfab_dir, self.tmp_path, self.project = cfab_dir, tmp_path, project
        self.rounds: list[dict] = []
        self.written: list[str] = []
        self.run_states: list[str] = []

    def progress(self) -> dict:
        return ok(self.cfab_dir, "index", "progress", self.project)["data"]

    def orient(self) -> None:
        ok(self.cfab_dir, "index", "orient", self.project, "--body-file", "-", input="Orientation for the run")
        state = self.cfab_dir / "knowledge" / "projects" / self.project / "index-run.json"
        self.run_states.append(state.read_text())

    def next(self) -> dict:
        return ok(self.cfab_dir, "index", "next", self.project, "--batch", "4")["data"]

    def write(self, directory: str) -> None:
        ok(self.cfab_dir, "index", "write-node", self.project, directory, "--body-file", "-",
           input=f"# {directory}\n\n{token(directory)}\n")
        self.written.append(directory)

    def work(self, twice: bool = False, stop_after: int | None = None) -> None:
        """Ask for units and document them until the state is finalize, or stop part way."""
        for _ in range(500):
            data = self.next()
            if twice:
                assert self.next() == data
            self.rounds.append(data)
            if data["state"] == "finalize":
                return
            assert data["state"] == "units", data
            for unit in data["units"]:
                for entry in unit["directories"]:
                    if stop_after is not None and len(self.written) >= stop_after:
                        return
                    self.write(entry["path"])
        raise AssertionError("the run did not reach finalize")

    def finalize(self) -> dict:
        o, t = self.tmp_path / "overview.md", self.tmp_path / "tech.md"
        o.write_text("# Overview\n\nOverview tokoverview\n")
        t.write_text("# Stack\n\nStack tokstack\n")
        return ok(self.cfab_dir, "index", "finalize", self.project, "--overview-file", o,
                  "--tech-stack-file", t, "--description", "Demo service", "--components-json", COMPONENTS)

    def full(self, twice: bool = False) -> dict:
        self.orient()
        self.work(twice=twice)
        self.finalize()
        return self.progress()


def assert_no_temporary_path(cfab_dir: Path, tmp_path: Path, loop: "Loop") -> None:
    texts = [(cfab_dir / "knowledge" / "projects.json").read_text()] + list(loop.run_states)
    texts += [p.read_text() for p in (cfab_dir / "knowledge" / "projects").rglob("index.json")]
    for text in texts:
        assert str(tmp_path) not in text


def node_dirs(cfab_dir: Path, project: str = "demo") -> set[str]:
    root = cfab_dir / "knowledge" / "projects" / project / "code-map"
    found = set()
    for node in root.rglob("index.md"):
        rel = node.parent.relative_to(root).as_posix()
        found.add("." if rel in ("", ".") else rel)
    return found


@pytest.fixture
def whole_run(cfab_dir, home, tmp_path):
    repo = rich_fixture(home / "demo")
    status_before = git(repo, "status", "--porcelain")
    git_before = snapshot_bytes(repo / ".git")
    ok(cfab_dir, "register-project", repo)
    loop = Loop(cfab_dir, tmp_path)
    total = loop.progress()["directories"]["total"]
    final = loop.full()
    return types_ns(repo=repo, loop=loop, total=total, final=final, status_before=status_before,
                    git_before=git_before)


def types_ns(**kwargs):
    import types

    return types.SimpleNamespace(**kwargs)


def test_R17_T1_loop_ends_complete_and_whole(cfab_dir, whole_run):
    assert whole_run.final["status"] == "complete"
    assert whole_run.final["whole"] is True
    assert len(node_dirs(cfab_dir)) == whole_run.total
    assert read_index_json(cfab_dir, "demo")["systems"] == []


def test_R17_T2_no_excluded_untracked_ignored_or_submodule_node(cfab_dir, whole_run):
    assert not node_dirs(cfab_dir) & {"vendor", "vendor/lib", "ignored-stuff", "loose", "ext/sub", "ext"}
    assert node_dirs(cfab_dir) == {".", "docs", "src", "src/api"}


def test_R17_T3_repository_unchanged_and_validate_clean(cfab_dir, whole_run):
    assert git(whole_run.repo, "status", "--porcelain") == whole_run.status_before
    code, env = run_cli(cfab_dir, "validate")
    assert code == 0 and env["result"]["clean"] is True, env


def test_R17_T3_git_directory_is_byte_identical_without_a_status_call(cfab_dir, whole_run):
    assert snapshot_bytes(whole_run.repo / ".git") == whole_run.git_before


def test_R17_T4_only_git_is_started(cfab_dir, home, tmp_path, monkeypatch):
    repo = rich_fixture(home / "demo")
    started: list = []
    real = subprocess.Popen

    class Spy(real):
        def __init__(self, args, *a, **kw):
            started.append(args[0] if isinstance(args, (list, tuple)) else args)
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    ok(cfab_dir, "register-project", repo)
    Loop(cfab_dir, tmp_path).full()
    assert started
    assert {os.path.basename(str(exe)) for exe in started} == {"git"}


def test_R17_T5_max_dirs_one_keeps_one_directory_per_unit(cfab_dir, home, tmp_path):
    repo = rich_fixture(home / "demo")
    ok(cfab_dir, "register-project", repo)
    ok(cfab_dir, "index", "configure", "demo", "--max-dirs", "1")
    loop = Loop(cfab_dir, tmp_path)
    total = loop.progress()["directories"]["total"]
    final = loop.full()
    for data in loop.rounds:
        for unit in data["units"]:
            assert unit["directories_total"] == 1
    assert (final["status"], final["whole"]) == ("complete", True)
    assert len(node_dirs(cfab_dir)) == total


def test_R17_T6_made_up_machine_name_stays_out_then_comes_back(cfab_dir, home, tmp_path):
    ok(cfab_dir, "config", "index-excludes", "add", "scratch-notes")
    repo = rich_fixture(home / "demo", {"scratch-notes/n1.txt": "x\n", "scratch-notes/deep/n2.txt": "x\n"})
    ok(cfab_dir, "register-project", repo)
    loop = Loop(cfab_dir, tmp_path)
    before = loop.progress()
    assert "scratch-notes" in [e["pattern"] for e in before["excluded"]]
    loop.full()
    assert not [d for d in node_dirs(cfab_dir) if d.startswith("scratch-notes")]
    ok(cfab_dir, "index", "reset", "demo", "--confirm")
    ok(cfab_dir, "index", "configure", "demo", "--remove-exclude", "scratch-notes")
    final = Loop(cfab_dir, tmp_path).full()
    assert {"scratch-notes", "scratch-notes/deep"} <= node_dirs(cfab_dir)
    assert (final["status"], final["whole"]) == ("complete", True)
    assert_no_temporary_path(cfab_dir, tmp_path, loop)


def test_R17_T7_legacy_entry_is_given_the_machine_list_and_completes(cfab_dir, home, tmp_path):
    repo = rich_fixture(home / "demo")
    write_legacy_entry(cfab_dir, "demo", repo)
    assert "index_config" not in registry_entry(cfab_dir, "demo")
    final = Loop(cfab_dir, tmp_path).full()
    from cfab_cli import local_config

    expected, _ = local_config.effective_index_excludes(local_config.load())
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == expected
    assert (final["status"], final["whole"], final["plan"]["exclude_source"]) == ("complete", True, "project")


def test_R17_T8_interrupted_loop_resumes_without_repeats(cfab_dir, home, tmp_path):
    repo = rich_fixture(home / "demo", {f"wide/w{i:02d}/f.txt": "x\n" for i in range(1, 9)})
    ok(cfab_dir, "register-project", repo)
    ok(cfab_dir, "index", "configure", "demo", "--max-dirs", "1")
    loop = Loop(cfab_dir, tmp_path)
    loop.orient()
    first = loop.next()
    half = max(1, sum(len(u["directories"]) for u in first["units"]) // 2)
    loop.work(stop_after=half)
    done = list(loop.written)
    root = cfab_dir / "knowledge" / "projects" / "demo" / "code-map"
    saved = {d: (root / d / "index.md").read_bytes() for d in done}
    loop.rounds.clear()
    loop.work()
    loop.finalize()
    offered = {e["path"] for data in loop.rounds for u in data["units"] for e in u["directories"]}
    assert not offered & set(done)
    assert {d: (root / d / "index.md").read_bytes() for d in done} == saved
    final = loop.progress()
    assert (final["status"], final["whole"]) == ("complete", True)


def generated_tree() -> dict[str, str]:
    files = {"README.md": "x\n"}
    for a in range(5):
        for b in range(6):
            for c in range(4):
                for i in range((a + b + c) % 3 + 1):
                    files[f"m{a}/s{b}/t{c}/f{i}.py"] = "x\n"
            files[f"m{a}/s{b}/init.py"] = "x\n"
    return files


def test_R17_T9_generated_repository_completes_within_limits(cfab_dir, home, tmp_path):
    repo = home / "demo"
    make_repo(repo, generated_tree())
    ok(cfab_dir, "register-project", repo)
    loop = Loop(cfab_dir, tmp_path)
    total = loop.progress()["directories"]["total"]
    assert 140 <= total <= 160
    final = loop.full(twice=True)
    for data in loop.rounds:
        for unit in data["units"]:
            assert unit["directories_total"] <= 12
            if unit["file_count"] > 80:
                assert unit["directories_total"] == 1
    assert (final["status"], final["whole"]) == ("complete", True)
    assert_no_temporary_path(cfab_dir, tmp_path, loop)


def test_R17_T10_no_stored_file_holds_the_temporary_path(cfab_dir, whole_run, home, tmp_path):
    assert_no_temporary_path(cfab_dir, tmp_path, whole_run.loop)
    legacy = rich_fixture(home / "legacy-lib")
    write_legacy_entry(cfab_dir, "legacy-lib", legacy)
    legacy_loop = Loop(cfab_dir, tmp_path, "legacy-lib")
    legacy_loop.full()
    assert_no_temporary_path(cfab_dir, tmp_path, legacy_loop)
