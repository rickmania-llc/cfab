"""Requirement 10 tests: cfab backlog changes (R10-T1, R10-T3..R10-T7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_R10_T1_changes_classifies_every_status_and_reports_branch_and_head(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c0 = init_git_repo(
        repo,
        {
            "src/unchanged.py": "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n",
            "src/shifted.py": "line1 = 1\nline2 = 2\nline3 = 3\nline4 = 4\n",
            "src/edited.py": "l1 = 1\nl2 = 2\nl3 = 3\nl4 = 4\nl5 = 5\nl6 = 6\n",
            "src/old.py": "def helper():\n    return 42\n",
            "src/deleted.py": "def doomed():\n    return 0\n",
        },
        branch="main",
    )
    # Apply C1 changes
    (repo / "src" / "shifted.py").write_text("\n\n\nline1 = 1\nline2 = 2\nline3 = 3\nline4 = 4\n", encoding="utf-8")
    (repo / "src" / "edited.py").write_text("l1 = 1\nl2 = 2\nl3 = 3\nl4 = 4\nl5 = 555\nl6 = 6\n", encoding="utf-8")
    (repo / "src" / "io").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "old.py").rename(repo / "src" / "io" / "old.py")
    (repo / "src" / "deleted.py").unlink()
    c1 = commit_changes(repo, "apply changes")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Unchanged item", "type": "bug", "impact": "medium", "place": {"path": "src/unchanged.py", "line": 4, "symbol": None, "commit": c0}},
            {"title": "Shifted item", "type": "bug", "impact": "medium", "place": {"path": "src/shifted.py", "line": 3, "symbol": None, "commit": c0}},
            {"title": "Edited item", "type": "bug", "impact": "medium", "place": {"path": "src/edited.py", "line": 5, "symbol": None, "commit": c0}},
            {"title": "Moved item", "type": "bug", "impact": "medium", "place": {"path": "src/old.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Deleted item", "type": "bug", "impact": "medium", "place": {"path": "src/deleted.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Unknown commit item", "type": "bug", "impact": "medium", "place": {"path": "src/unchanged.py", "line": 1, "symbol": None, "commit": None}},
            {"title": "No file item", "type": "bug", "impact": "medium", "place": {"path": None, "line": None, "symbol": None, "commit": c0}},
            {"title": "Fixed item excluded", "type": "bug", "impact": "medium", "place": {"path": "src/unchanged.py", "line": 2, "symbol": None, "commit": c0}},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.close_item(loaded.items[8], commit=c1, feature=None, by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {8: loaded.items[8]})

    code, env = invoke(cfab_dir, ["backlog", "changes", "inventory-service"])
    assert code == 0, env
    data = env["data"]
    assert data["checkable"] is True
    assert data["branch"] == "main"
    assert data["commit"] == c1

    by_item = {row["item"]: row for row in data["items"]}
    assert "inventory-service-8" not in by_item
    assert by_item["inventory-service-1"]["status"] == "unchanged" and by_item["inventory-service-1"]["new_line"] == 4
    assert by_item["inventory-service-2"]["status"] == "changed" and by_item["inventory-service-2"]["new_line"] == 6
    assert by_item["inventory-service-3"]["status"] == "changed" and by_item["inventory-service-3"]["new_line"] is None
    assert by_item["inventory-service-4"]["status"] == "moved" and by_item["inventory-service-4"]["new_path"] == "src/io/old.py"
    assert by_item["inventory-service-5"]["status"] == "gone"
    assert by_item["inventory-service-6"]["status"] == "unknown"
    assert by_item["inventory-service-7"]["status"] == "no_file"

    # Fixed item is included when explicitly named
    code2, env2 = invoke(cfab_dir, ["backlog", "changes", "inventory-service", "inventory-service-8"])
    assert code2 == 0, env2
    assert [row["item"] for row in env2["data"]["items"]] == ["inventory-service-8"]


def test_R10_T3_changes_and_record_check_registered_in_unlinked_and_skill() -> None:
    from cfab_cli.sessionlib import work

    assert "backlog changes" in work.UNLINKED
    assert "backlog record-check" in work.UNLINKED
    skill = (REPO_ROOT / "cfab" / "deploy" / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    assert "backlog changes" in skill
    assert "backlog record-check" in skill


def test_R10_T4_changes_executes_one_git_diff_per_distinct_commit(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.index_engine import repo as git_repo

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c0 = init_git_repo(repo, {f"src/f{i}.py": f"x = {i}\n" for i in range(1, 6)}, branch="main")
    (repo / "src" / "f1.py").write_text("x = 100\n", encoding="utf-8")
    commit_changes(repo, "touch f1")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": f"Item {i}", "type": "bug", "impact": "medium", "place": {"path": f"src/f{i}.py", "line": 1, "symbol": None, "commit": c0}} for i in range(1, 6)],
        by="factory",
    )

    real_run_git = git_repo.run_git
    diff_calls: list[list[str]] = []

    def counting_run_git(repo_dir, args, **kwargs):
        if "--name-status" in args and "-M" in args:
            diff_calls.append(list(args))
        return real_run_git(repo_dir, args, **kwargs)

    monkeypatch.setattr(git_repo, "run_git", counting_run_git)
    code, env = invoke(cfab_dir, ["backlog", "changes", "inventory-service"])
    assert code == 0, env
    assert len(env["data"]["items"]) == 5
    c0_diffs = [a for a in diff_calls if c0 in a]
    assert len(c0_diffs) == 1, f"expected 1 git diff for {c0}, got {len(c0_diffs)}: {c0_diffs}"


def test_R10_T5_changes_detects_uncommitted_working_tree_modifications(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/import_rows.py": "def read():\n    return 1\n"}, branch="main")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Dirty file bug", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 2, "symbol": "read", "commit": c1}}],
        by="factory",
    )
    (repo / "src" / "import_rows.py").write_text("def read():\n    return 2\n", encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "changes", "inventory-service"])
    assert code == 0, env
    row = env["data"]["items"][0]
    assert row["status"] == "changed"
    assert row["uncommitted"] is True


def test_R10_T6_changes_translates_subproject_paths_and_marks_moves_outside_as_gone(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    mono = tmp_path / "mono"
    c0 = init_git_repo(
        mono,
        {
            "api/orders.py": "def get_orders():\n    return []\n",
            "api/shared.py": "def shared_fn():\n    return 1\n",
        },
        branch="main",
    )
    (mono / "api" / "v2").mkdir(parents=True)
    (mono / "web").mkdir(parents=True)
    (mono / "api" / "orders.py").rename(mono / "api" / "v2" / "orders.py")
    (mono / "api" / "shared.py").rename(mono / "web" / "shared.py")
    commit_changes(mono, "move api files")

    register_project_entry(cfab_dir, "shop-api", mono / "api")
    bl.write_new_items(
        cfab_dir,
        "shop-api",
        [
            {"title": "Orders bug", "type": "bug", "impact": "medium", "place": {"path": "orders.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Shared bug", "type": "bug", "impact": "medium", "place": {"path": "shared.py", "line": 1, "symbol": None, "commit": c0}},
        ],
        by="factory",
    )

    code, env = invoke(cfab_dir, ["backlog", "changes", "shop-api"])
    assert code == 0, env
    by_item = {row["item"]: row for row in env["data"]["items"]}
    assert by_item["shop-api-1"]["status"] == "moved" and by_item["shop-api-1"]["new_path"] == "v2/orders.py"
    assert by_item["shop-api-2"]["status"] == "gone"


def test_R10_T7_changes_on_missing_local_repo_returns_exit_0_checkable_false(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service", tmp_path / "does-not-exist")
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Bug 1", "type": "bug", "impact": "medium"},
            {"title": "Bug 2", "type": "bug", "impact": "low"},
        ],
        by="factory",
    )

    code, env = invoke(cfab_dir, ["backlog", "changes", "inventory-service"])
    assert code == 0, env
    data = env["data"]
    assert data["checkable"] is False
    assert data["reason"]
    assert data["items"] == []
