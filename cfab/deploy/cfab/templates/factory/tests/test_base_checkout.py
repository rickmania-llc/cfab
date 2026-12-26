"""base_checkout: a detached checkout at the merge-base, outside the run's worktree, for QC's base rerun."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.git_helpers import commit_file, git, make_repo

RUN_ID = "abcdef12-0000-0000-0000-000000000001"


def _seed_run(mods, repo: Path, worktree: Path, *, base_branch: str = "main", run_id: str = RUN_ID) -> None:
    mods.state.write_run_state(
        run_id, status="running", phase="qc", project_name="inventory", project_root=str(repo),
        worktree_path=str(worktree), plan_path="/work/plan.md", base_branch=base_branch,
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )


@pytest.fixture
def project(bookkeeping_modules, fake_cfab, tmp_path):
    repo = make_repo(tmp_path / "repo")
    base_sha = git(repo, "rev-parse", "HEAD")
    worktree = fake_cfab / "trees" / "inventory-abcdef12"
    git(repo, "worktree", "add", "-q", "-b", "dev-batch-import", str(worktree), "main")
    commit_file(worktree, "d1.txt", "1\n", "D1")
    commit_file(worktree, "d2.txt", "2\n", "D2")
    _seed_run(bookkeeping_modules, repo, worktree)
    return {"repo": repo, "worktree": worktree, "base": base_sha, "base_path": fake_cfab / "trees" / "inventory-abcdef12-base"}


def _run(mods, capsys, *extra: str, run_id: str = RUN_ID) -> tuple[int, dict]:
    rc = mods.main.main(["base_checkout", "--run-id", run_id, *extra])
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


class TestCreate:
    def test_R11_T1_fr28_creates_a_detached_checkout_at_the_merge_base(self, bookkeeping_modules, project, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys)

        assert rc == 0 and payload["ok"] is True
        assert payload["path"] == str(project["base_path"])
        assert payload["commit"] == project["base"]
        assert project["base_path"].is_dir()
        assert git(project["base_path"], "rev-parse", "HEAD") == project["base"]
        assert git(project["base_path"], "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"

    def test_R11_T2_fr28_uses_the_merge_base_after_the_base_moved_on(self, bookkeeping_modules, project, capsys) -> None:
        moved = commit_file(project["repo"], "b.txt", "b\n", "B")

        _, payload = _run(bookkeeping_modules, capsys)

        assert payload["commit"] == project["base"] != moved

    def test_R11_T3_fr28_leaves_the_run_worktree_untouched(self, bookkeeping_modules, project, capsys) -> None:
        worktree = project["worktree"]
        (worktree / "notes.txt").write_text("draft\n", encoding="utf-8")
        (worktree / "b.py").write_text("x = 1\n", encoding="utf-8")
        git(worktree, "add", "b.py")
        before = (git(worktree, "rev-parse", "HEAD"), git(worktree, "status", "--porcelain"), git(worktree, "diff", "--cached"))

        _run(bookkeeping_modules, capsys)
        _run(bookkeeping_modules, capsys, "--remove")

        after = (git(worktree, "rev-parse", "HEAD"), git(worktree, "status", "--porcelain"), git(worktree, "diff", "--cached"))
        assert after == before

    def test_R11_T4_fr28_creates_no_branch_and_moves_no_ref(self, bookkeeping_modules, project, capsys) -> None:
        repo = project["repo"]
        before = (git(repo, "branch", "--list"), git(repo, "rev-parse", "main"), git(repo, "rev-parse", "dev-batch-import"))

        _run(bookkeeping_modules, capsys)

        assert (git(repo, "branch", "--list"), git(repo, "rev-parse", "main"),
                git(repo, "rev-parse", "dev-batch-import")) == before

    def test_R11_T8_fr28_a_second_create_returns_the_same_checkout(self, bookkeeping_modules, project, capsys) -> None:
        _, first = _run(bookkeeping_modules, capsys)

        rc, second = _run(bookkeeping_modules, capsys)

        assert rc == 0 and second["ok"] is True
        assert (second["path"], second["commit"]) == (first["path"], project["base"])
        assert git(project["base_path"], "rev-parse", "HEAD") == project["base"]

    def test_fr28_an_existing_checkout_at_another_commit_is_moved_to_the_merge_base(self, bookkeeping_modules, project, capsys) -> None:
        _run(bookkeeping_modules, capsys)
        dev_head = git(project["worktree"], "rev-parse", "HEAD")
        git(project["base_path"], "checkout", "-q", "--detach", dev_head)

        _, payload = _run(bookkeeping_modules, capsys)

        assert payload["ok"] is True
        assert git(project["base_path"], "rev-parse", "HEAD") == project["base"]

    def test_fr28_a_stale_registration_at_the_path_is_overridden(self, bookkeeping_modules, project, capsys) -> None:
        _run(bookkeeping_modules, capsys)
        shutil.rmtree(project["base_path"])

        _, payload = _run(bookkeeping_modules, capsys)

        assert payload["ok"] is True and project["base_path"].is_dir()


class TestRemove:
    def test_R11_T5_fr28_remove_deletes_the_checkout_and_its_registration(self, bookkeeping_modules, project, capsys) -> None:
        _run(bookkeeping_modules, capsys)

        rc, payload = _run(bookkeeping_modules, capsys, "--remove")

        assert rc == 0 and payload["ok"] is True
        assert not project["base_path"].exists()
        assert str(project["base_path"]) not in git(project["repo"], "worktree", "list", "--porcelain")

    def test_R11_T6_fr28_a_second_remove_succeeds(self, bookkeeping_modules, project, capsys) -> None:
        _run(bookkeeping_modules, capsys)
        _run(bookkeeping_modules, capsys, "--remove")

        rc, payload = _run(bookkeeping_modules, capsys, "--remove")

        assert rc == 0 and payload["ok"] is True

    def test_R11_T7_fr28_removal_never_prunes_another_registration(self, bookkeeping_modules, project, capsys, tmp_path) -> None:
        other = tmp_path / "other"
        git(project["repo"], "worktree", "add", "-q", "--detach", str(other), "main")
        shutil.rmtree(other)
        _run(bookkeeping_modules, capsys)

        _run(bookkeeping_modules, capsys, "--remove")

        assert str(other) in git(project["repo"], "worktree", "list", "--porcelain")

    def test_fr28_remove_reports_a_failed_removal(self, bookkeeping_modules, project, capsys, monkeypatch) -> None:
        _run(bookkeeping_modules, capsys)
        monkeypatch.setattr(bookkeeping_modules.main, "_remove_worktree", lambda *a, **k: (False, "still there"))

        _, payload = _run(bookkeeping_modules, capsys, "--remove")

        assert payload["ok"] is False and payload["error"] == "still there"


class TestFailures:
    def _no_base_dirs(self, fake_cfab: Path) -> bool:
        trees = fake_cfab / "trees"
        return not trees.exists() or not any(path.name.endswith("-base") for path in trees.iterdir())

    def test_R11_T9_fr28_missing_run_gives_ok_false(self, bookkeeping_modules, fake_cfab, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, run_id="run-missing")

        assert rc == 0 and payload["ok"] is False
        assert self._no_base_dirs(fake_cfab)

    def test_fr28_missing_run_remove_gives_ok_false(self, bookkeeping_modules, fake_cfab, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "--remove", run_id="run-missing")

        assert rc == 0 and payload["ok"] is False

    def test_R11_T10_fr28_missing_base_branch_gives_ok_false(self, bookkeeping_modules, project, capsys) -> None:
        _seed_run(bookkeeping_modules, project["repo"], project["worktree"], base_branch="release-9")

        rc, payload = _run(bookkeeping_modules, capsys)

        assert rc == 0 and payload["ok"] is False
        assert not project["base_path"].exists()

    def test_R11_T11_fr28_git_failure_gives_ok_false(self, bookkeeping_modules, project, capsys, tmp_path) -> None:
        plain = tmp_path / "plain"
        plain.mkdir()
        _seed_run(bookkeeping_modules, plain, project["worktree"])

        rc, payload = _run(bookkeeping_modules, capsys)

        assert rc == 0 and payload["ok"] is False
        assert not project["base_path"].exists()

    def test_fr28_missing_worktree_gives_ok_false(self, bookkeeping_modules, project, capsys, tmp_path) -> None:
        _seed_run(bookkeeping_modules, project["repo"], tmp_path / "gone")

        _, payload = _run(bookkeeping_modules, capsys)

        assert payload["ok"] is False and not project["base_path"].exists()

    def test_fr28_failed_worktree_add_leaves_no_directory(self, bookkeeping_modules, project, capsys, monkeypatch) -> None:
        main = bookkeeping_modules.main
        real = main._git

        def failing(cwd, *args):
            if args[:2] == ("worktree", "add"):
                project["base_path"].mkdir(parents=True)
                raise main.GitError("synthetic add failure")
            return real(cwd, *args)

        monkeypatch.setattr(main, "_git", failing)

        _, payload = _run(bookkeeping_modules, capsys)

        assert payload["ok"] is False and "synthetic" in payload["error"]
        assert not project["base_path"].exists()


def test_fr28_git_that_cannot_start_is_a_git_error(bookkeeping_modules, monkeypatch) -> None:
    main = bookkeeping_modules.main

    def boom(*_a, **_k):
        raise OSError("no git binary")

    monkeypatch.setattr(main.subprocess, "run", boom)
    with pytest.raises(main.GitError, match="no git binary"):
        main._git(Path("."), "status")
