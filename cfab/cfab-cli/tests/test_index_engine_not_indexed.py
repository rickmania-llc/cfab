"""A registered project is not an indexed project: freshness, index-status and update-codemap."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import tree_without_locks
from tests.conftest import write_json
from tests.index_engine_support import commit_files, make_repo, registry_entry, run_cli, write_registry

NOT_INDEXED = ["pending", "in_progress", "failed"]


@pytest.fixture
def fresh(cfab_dir):
    from cfab_cli.views import freshness

    return freshness


def call(fresh, repo: Path | None, indexed, **kwargs):
    return fresh.compute_freshness(
        project_id="demo",
        path=str(repo) if repo is not None else None,
        branch="main",
        exists=repo is not None and repo.is_dir(),
        indexed_commit=indexed,
        **kwargs,
    )


@pytest.mark.parametrize("status", NOT_INDEXED)
def test_R5_T1_not_complete_statuses_are_not_indexed(fresh, tmp_path, status):
    repo = tmp_path / "demo"
    c1 = make_repo(repo, {"a.txt": "x\n"})
    result = call(fresh, repo, c1, status=status)
    assert result.status == "not-indexed"
    assert (result.indexed_commit, result.current_commit, result.commits_behind) == (None, None, None)


def test_R5_T2_not_indexed_makes_no_git_call(fresh, tmp_path):
    repo = tmp_path / "demo"
    c1 = make_repo(repo, {"a.txt": "x\n"})

    def runner(path, commit):
        raise AssertionError("git must not run")

    assert call(fresh, repo, c1, status="pending", git_runner=runner).status == "not-indexed"


def test_R5_T3_not_indexed_comes_before_missing_repo(fresh, tmp_path):
    assert call(fresh, tmp_path / "gone", "abc", status="in_progress").status == "not-indexed"


@pytest.mark.parametrize("status", [{"status": "complete"}, {"status": "weird"}, {}])
def test_R5_T4_other_statuses_give_todays_results(fresh, tmp_path, status):
    repo = tmp_path / "demo"
    c1 = make_repo(repo, {"a.txt": "1\n"})
    c2 = commit_files(repo, {"a.txt": "2\n"})
    behind = call(fresh, repo, c1, **status)
    assert (behind.status, behind.commits_behind) == ("behind", 1)
    assert call(fresh, repo, c2, **status).status == "up-to-date"
    assert call(fresh, repo, None, **status).status == "no-commit"
    assert call(fresh, tmp_path / "gone", c1, **status).status == "missing-repo"


def pending_with_commit(cfab_dir, tmp_path) -> None:
    repo = tmp_path / "account-home" / "demo"
    head = make_repo(repo, {"a.txt": "x\n"})
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "branch": "main", "status": "pending", "git_commit": head}])


def test_R5_T5_context_status_shows_not_indexed(cfab_dir, tmp_path):
    pending_with_commit(cfab_dir, tmp_path)
    code, env = run_cli(cfab_dir, "context", "status")
    assert code == 0, env
    (project,) = [p for p in env["data"]["knowledge"]["projects"] if p["project_id"] == "demo"]
    assert project["status"] == "not-indexed"


def test_R5_T6_context_overview_shows_not_indexed(cfab_dir, tmp_path):
    pending_with_commit(cfab_dir, tmp_path)
    code, env = run_cli(cfab_dir, "context", "overview")
    assert code == 0, env
    (project,) = [p for p in env["data"]["projects"] if p["id"] == "demo"]
    assert project["freshness"]["status"] == "not-indexed"


def test_R5_T7_index_status_answers_for_a_project_without_index_json(cfab_dir):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": "pending", "indexed_at": None}])
    (cfab_dir / "knowledge" / "projects" / "demo" / "code-map").mkdir(parents=True)
    code, env = run_cli(cfab_dir, "show", "index-status", "demo")
    assert code == 0, env
    data = env["data"]
    assert (data["status"], data["indexed_at"]) == ("pending", None)
    assert data["partition_summary"] == {"systems": 0, "components": 0}


def test_R5_T8_index_status_answers_without_a_knowledge_directory(cfab_dir):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": "in_progress"}])
    code, env = run_cli(cfab_dir, "show", "index-status", "demo")
    assert code == 0, env
    assert env["data"]["status"] == "in_progress"
    assert env["data"]["partition_summary"] == {"systems": 0, "components": 0}


def test_R5_T9_unknown_everywhere_is_still_not_found(cfab_dir):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": "pending"}])
    code, env = run_cli(cfab_dir, "show", "index-status", "ghost")
    assert code != 0
    assert env["ok"] is False
    assert env["error"]["details"]["available_projects"] == ["demo"]


def test_R5_T10_index_json_without_registry_entry_is_answered_as_today(cfab_dir):
    write_registry(cfab_dir, [])
    write_json(cfab_dir / "knowledge" / "projects" / "legacy" / "index.json",
               {"id": "legacy", "description": "Legacy desc", "systems": [], "components": []})
    code, env = run_cli(cfab_dir, "show", "index-status", "legacy")
    assert code == 0, env
    assert env["data"]["project_id"] == "legacy"
    assert env["data"]["status"] is None
    from cfab_cli.views.knowledge_reader import KnowledgeReader

    assert KnowledgeReader(cfab_dir / "knowledge").get_project("legacy").description == "Legacy desc"


def body(tmp_path: Path, text: str = "# Node\n\ncodemap-tok\n") -> Path:
    path = tmp_path / "body.md"
    path.write_text(text)
    return path


@pytest.mark.parametrize("status", NOT_INDEXED)
def test_R5_T11_update_codemap_refuses_not_indexed_projects(cfab_dir, tmp_path, status):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": status}])
    code, env = run_cli(cfab_dir, "index", "update-codemap", "demo", ".", "--index-md-file", body(tmp_path))
    assert code == 1, env
    assert env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "not_indexed"
    assert "index write-node" in env["error"]["message"]
    assert "index finalize" in env["error"]["message"]


def test_R5_T12_not_indexed_refusal_writes_nothing(cfab_dir, tmp_path):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": "pending"}])
    run_cli(cfab_dir, "store", "status")
    before = tree_without_locks(cfab_dir)
    run_cli(cfab_dir, "index", "update-codemap", "demo", ".", "--index-md-file", body(tmp_path),
            "--diff-content", "diff-tok")
    assert tree_without_locks(cfab_dir) == before
    assert not (cfab_dir / "knowledge" / "projects" / "demo" / "DIFF.md").exists()


def test_R5_T13_complete_and_unregistered_projects_behave_as_today(cfab_dir, tmp_path):
    write_registry(cfab_dir, [{"id": "demo", "path": "demo", "status": "complete"}])
    write_json(cfab_dir / "knowledge" / "projects" / "loose" / "index.json", {"files": []})
    for project in ("demo", "loose"):
        code, env = run_cli(cfab_dir, "index", "update-codemap", project, ".", "--index-md-file", body(tmp_path))
        assert code == 0, env
        assert (cfab_dir / "knowledge" / "projects" / project / "code-map" / "index.md").is_file()
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"


def test_R5_T14_view_modules_import_nothing_from_engine_or_search_as_text():
    views = Path(__file__).resolve().parents[1] / "cfab_cli" / "views"
    forbidden = ["cfab_cli.engine", "from ..engine", "from ...engine",
                 "cfab_cli.search", "from ..search", "from ...search"]
    for name in ("freshness.py", "knowledge_reader.py"):
        text = (views / name).read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in text, (name, needle)
    assert ".read_text(" not in (views / "freshness.py").read_text(encoding="utf-8")
