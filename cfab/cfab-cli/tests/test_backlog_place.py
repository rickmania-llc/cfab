"""Requirement 4 tests: PC-6 project, path, line carry-back, commit, and rename resolution."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.backlog_support import commit_changes, init_git_repo, register_project_entry, seed_store


def test_R4_T1_resolves_run_project_with_ancestor_and_tie_breakers(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    mono = tmp_path / "repos" / "mono"
    api = mono / "api"
    shared = tmp_path / "repos" / "shared"
    for d in (mono, api, shared):
        d.mkdir(parents=True, exist_ok=True)
    register_project_entry(cfab_dir, "mono-root", mono)
    register_project_entry(cfab_dir, "shop-api", api)
    register_project_entry(cfab_dir, "dup-a", shared)
    register_project_entry(cfab_dir, "dup-b", shared)

    projects = pp.registered_projects(cfab_dir)
    assert pp.resolve_run_project(projects, api / "sub") == "shop-api"
    assert pp.resolve_run_project(projects, shared, project_name="dup-b") == "dup-b"
    assert pp.resolve_run_project(projects, shared, project_name="other") == "dup-a"


def test_R4_T2_strips_worktree_neighbours_routes_subprojects_and_citations(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    shop = tmp_path / "repos" / "shop"
    init_git_repo(shop, {"api/orders.py": "x = 1\n", "api/auth.py": "y = 2\n", "web/cart.js": "z = 3\n"})
    billing = tmp_path / "repos" / "billing"
    init_git_repo(billing, {"src/invoice.py": "a = 1\n", "src/tax.py": "b = 2\n"})
    register_project_entry(cfab_dir, "shop-api", shop / "api")
    register_project_entry(cfab_dir, "shop-web", shop / "web")
    register_project_entry(cfab_dir, "billing", billing)

    projects = pp.registered_projects(cfab_dir)
    run_state = {"project_root": str(shop), "worktree_path": "/tmp/wt", "project_name": "shop-api"}

    cases = [
        ("/tmp/wt/api/orders.py", "shop-api", "orders.py"),
        ("/tmp/wt-base/web/cart.js", "shop-web", "cart.js"),
        ("/tmp/wt-review/api/auth.py", "shop-api", "auth.py"),
        ("billing:src/invoice.py", "billing", "src/invoice.py"),
        (f"{billing}/src/tax.py", "billing", "src/tax.py"),
    ]
    for raw_path, expected_proj, expected_rel in cases:
        res = pp.resolve_finding_place(
            projects,
            raw_path=raw_path,
            line=1,
            symbol=None,
            evidence=[],
            run_state=run_state,
        )
        assert res.skipped_reason is None
        assert res.project_id == expected_proj, (raw_path, res)
        assert res.place["path"] == expected_rel, (raw_path, res)


def test_R4_T3_computes_merge_base_line_carry_back_and_renames(tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    repo = tmp_path / "repo"
    lines_base = [f"line_{i}\n" for i in range(1, 21)]
    c0 = init_git_repo(repo, {"src/import_rows.py": "".join(lines_base), "src/old.py": "old = 1\n"}, branch="main")

    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "dev-a"], check=True)
    lines_dev = lines_base[:3] + ["ins_1\n", "ins_2\n", "ins_3\n"] + lines_base[3:]
    # Original line 10 is now at 0-based index 12 (1-based line 13)
    lines_dev[12] = "line_10_modified\n"
    (repo / "src" / "import_rows.py").write_text("".join(lines_dev), encoding="utf-8")
    (repo / "src" / "old.py").rename(repo / "src" / "new.py")
    c_dev = commit_changes(repo, "dev changes")

    mb = pp.merge_base(repo, "main", "dev-a")
    assert mb == c0

    assert pp.carry_line_back(repo, mb, "dev-a", "src/import_rows.py", 2) == 2
    assert pp.carry_line_back(repo, mb, "dev-a", "src/import_rows.py", 13) == 10
    assert pp.carry_line_back(repo, mb, "dev-a", "src/import_rows.py", 18) == 15

    renames = pp.renames_between(repo, c0, c_dev)
    assert renames.get("src/old.py") == "src/new.py"


def test_R4_T4_deferred_new_resolves_to_dev_tip_and_keeps_dev_line(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    repo = tmp_path / "inv"
    lines_base = [f"line_{i}\n" for i in range(1, 21)]
    init_git_repo(repo, {"src/import_rows.py": "".join(lines_base)}, branch="main")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "dev-a"], check=True)
    lines_dev = ["a\n", "b\n", "c\n"] + lines_base
    (repo / "src" / "import_rows.py").write_text("".join(lines_dev), encoding="utf-8")
    c2 = commit_changes(repo, "shift lines")
    register_project_entry(cfab_dir, "inventory-service", repo)

    projects = pp.registered_projects(cfab_dir)
    res = pp.resolve_finding_place(
        projects,
        raw_path="src/import_rows.py",
        line=18,
        symbol="fn",
        evidence=[],
        run_state={"project_root": str(repo), "base_branch": "main", "dev_branch": "dev-a", "project_name": "inventory-service"},
        deferred_new=True,
    )
    assert res.project_id == "inventory-service"
    assert res.place["commit"] == c2
    assert res.place["line"] == 18


def test_R4_T5_project_root_below_repo_toplevel_and_without_git(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    mono = tmp_path / "monorepo"
    svc = mono / "services" / "svc-a"
    init_git_repo(mono, {"services/svc-a/src/app.py": "x = 1\n"})
    register_project_entry(cfab_dir, "svc-a", svc)

    projects = pp.registered_projects(cfab_dir)
    res = pp.resolve_finding_place(
        projects,
        raw_path="/tmp/wt/services/svc-a/src/app.py",
        line=1,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(svc), "worktree_path": "/tmp/wt", "project_name": "svc-a"},
    )
    assert res.project_id == "svc-a"
    assert res.place["path"] == "src/app.py"

    # Without a .git directory
    plain = tmp_path / "plain-svc"
    plain.mkdir()
    register_project_entry(cfab_dir, "plain-svc", plain)
    projects2 = pp.registered_projects(cfab_dir)
    res2 = pp.resolve_finding_place(
        projects2,
        raw_path="src/app.py",
        line=1,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(plain), "worktree_path": "/tmp/wt2", "project_name": "plain-svc"},
    )
    assert res2.project_id == "plain-svc"
    assert res2.place["path"] == "src/app.py"


def test_R4_T6_worktree_prefix_stripping_matches_whole_components_only(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    repo.mkdir()
    register_project_entry(cfab_dir, "inventory-service", repo)
    projects = pp.registered_projects(cfab_dir)
    run_state = {"project_root": str(repo), "worktree_path": "/tmp/wt", "project_name": "inventory-service"}

    r1 = pp.resolve_finding_place(projects, raw_path="/tmp/wt-base/src/a.py", line=1, symbol=None, evidence=[], run_state=run_state)
    assert r1.place["path"] == "src/a.py"

    r2 = pp.resolve_finding_place(projects, raw_path="/tmp/wt2/src/a.py", line=1, symbol=None, evidence=[], run_state=run_state)
    # /tmp/wt2 is not /tmp/wt; treated as scratch/external path, NOT stripped to "2/src/a.py"
    assert r2.place["path"] is None


def test_R4_T7_missing_traversal_or_scratch_paths_fall_back_to_evidence_or_empty(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    repo.mkdir()
    register_project_entry(cfab_dir, "inventory-service", repo)
    projects = pp.registered_projects(cfab_dir)
    run_state = {"project_root": str(repo), "project_name": "inventory-service"}

    r1 = pp.resolve_finding_place(
        projects,
        raw_path=None,
        line=None,
        symbol=None,
        evidence=[{"ref": "/tmp/qc-run/scratch.txt:1", "note": "x"}, {"ref": "src/import_rows.py:5", "note": "y"}],
        run_state=run_state,
    )
    assert r1.project_id == "inventory-service"
    assert r1.place["path"] == "src/import_rows.py"

    r2 = pp.resolve_finding_place(
        projects,
        raw_path="../outside.py",
        line=10,
        symbol="fn",
        evidence=[{"ref": "/tmp/scratch.log", "note": "z"}],
        run_state=run_state,
    )
    assert r2.project_id == "inventory-service"
    assert r2.place["path"] is None
    assert r2.place["line"] is None
    assert r2.place["symbol"] is None


def test_R4_T8_run_without_run_state_uses_supplied_project_and_null_commit(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service", tmp_path / "inv")
    projects = pp.registered_projects(cfab_dir)

    res = pp.resolve_finding_place(
        projects,
        raw_path="src/import_rows.py",
        line=5,
        symbol="read_rows",
        evidence=[],
        run_state=None,
        fallback_project="inventory-service",
    )
    assert res.project_id == "inventory-service"
    assert res.place == {"path": "src/import_rows.py", "line": 5, "symbol": "read_rows", "commit": None}


def test_R4_T9_git_diff_and_renames_immune_to_user_config_and_spaces(tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    repo = tmp_path / "repo"
    c0 = init_git_repo(repo, {"src/old parser.py": "a\nb\nc\nd\n"}, branch="main")
    subprocess.run(["git", "-C", str(repo), "config", "diff.noprefix", "true"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "color.diff", "always"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "core.quotepath", "true"], check=True)

    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "dev-a"], check=True)
    (repo / "src" / "old parser.py").unlink()
    (repo / "src" / "row parser.py").write_text("x\ny\na\nb\nc\nd\n", encoding="utf-8")
    c1 = commit_changes(repo, "rename with spaces and shift")

    renames = pp.renames_between(repo, c0, c1)
    assert renames.get("src/old parser.py") == "src/row parser.py"
    # Carry line back on a non-renamed modified file under the same hostile config
    (repo / "src" / "row parser.py").write_text("p\nq\nx\ny\na\nb\nc\nd\n", encoding="utf-8")
    c2 = commit_changes(repo, "shift")
    assert pp.carry_line_back(repo, c1, c2, "src/row parser.py", 5) == 3


def test_R4_T10_finding_matching_no_registered_project_is_skipped_no_project(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service", tmp_path / "inventory-service")
    projects = pp.registered_projects(cfab_dir)

    res = pp.resolve_finding_place(
        projects,
        raw_path=str(tmp_path / "unregistered" / "a.py"),
        line=1,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(tmp_path / "unregistered")},
    )
    assert res.project_id is None
    assert res.skipped_reason == "no_project"


def test_R4_T11_deleted_branch_missing_repo_or_git_failure_degrades_cleanly(cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.engine import problem_place as pp
    from cfab_cli.index_engine import repo as git_repo
    from cfab_cli.validation.errors import PreconditionError

    seed_store(cfab_dir)
    repo = tmp_path / "inv"
    init_git_repo(repo, {"src/a.py": "a\n"}, branch="main")
    register_project_entry(cfab_dir, "inventory-service", repo)
    projects = pp.registered_projects(cfab_dir)

    # Deleted branch
    r1 = pp.resolve_finding_place(
        projects,
        raw_path="src/a.py",
        line=12,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(repo), "base_branch": "main", "dev_branch": "deleted-branch", "project_name": "inventory-service"},
    )
    assert r1.place["commit"] is None and r1.place["line"] == 12
    assert pp.renames_between(repo, "deadbeef", "HEAD") == {}

    # Missing repo
    missing = tmp_path / "no-such-repo"
    assert pp.merge_base(missing, "main", "dev") is None
    assert pp.carry_line_back(missing, "abc", "def", "src/a.py", 12) == 12
    assert pp.renames_between(missing, "abc", "def") == {}

    # Simulated Git timeout
    def boom(*args, **kwargs):
        raise PreconditionError("git timed out", details={"reason": "git_failed"})

    monkeypatch.setattr(git_repo, "run_git", boom)
    assert pp.merge_base(repo, "main", "HEAD") is None
    assert pp.carry_line_back(repo, "abc", "def", "src/a.py", 12) == 12
    assert pp.renames_between(repo, "abc", "def") == {}


def test_R4_T12_traversal_and_scratch_paths_never_stored_in_place_path(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import problem_place as pp

    seed_store(cfab_dir)
    repo = tmp_path / "inv"
    repo.mkdir()
    register_project_entry(cfab_dir, "inventory-service", repo)
    projects = pp.registered_projects(cfab_dir)
    run_state = {"project_root": str(repo), "project_name": "inventory-service"}

    for bad in ("../../etc/passwd", "src/../../../secret", "/tmp/qc-1111/out.txt"):
        res = pp.resolve_finding_place(projects, raw_path=bad, line=5, symbol="fn", evidence=[], run_state=run_state)
        assert res.place["path"] is None
        assert res.place["line"] is None
        assert res.place["symbol"] is None
