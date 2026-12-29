"""Regression tests for backlog triage fixes across storage, filing, git, markdown, and bundles."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli
from cfab_cli.engine import backlog as bl
from cfab_cli.engine import backlog_markdown as bmd
from cfab_cli.engine import bundle
from cfab_cli.engine import likeness as lk
from cfab_cli.engine import private_text as pt
from cfab_cli.engine import problem_filing as pf
from cfab_cli.engine import problem_place as pp
from cfab_cli.engine import tree_swap
from cfab_cli.index_engine import repo as git_repo
from cfab_cli.validation.errors import PreconditionError, ValidationError


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return res.stdout.strip()


def _init_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "a.py").write_text("line1\nline2\nline3\nline4\nline5\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _seed_store(tmp_path: Path, project_id: str = "app", repo_root: Path | None = None) -> Path:
    store = tmp_path / "cfab"
    (store / "knowledge").mkdir(parents=True, exist_ok=True)
    (store / "planning").mkdir(parents=True, exist_ok=True)
    (store / "planning" / "epics.json").write_text(json.dumps({"version": "1.0", "epics": []}), encoding="utf-8")
    entry: dict = {"id": project_id, "name": project_id}
    if repo_root is not None:
        entry["path"] = str(repo_root)
    (store / "knowledge" / "projects.json").write_text(json.dumps({"projects": [entry]}), encoding="utf-8")
    return store


def test_tree_swap_settle_keeps_committed_empty_backlogs(tmp_path: Path, monkeypatch):
    store = _seed_store(tmp_path)
    old_dir = store / "backlogs"
    (old_dir / "app").mkdir(parents=True)
    (old_dir / "app" / "backlog.json").write_text("{}", encoding="utf-8")

    # Simulate crash after new-moved when staged was an empty backlogs/ tree.
    def _boom_after_new_moved(stage: str) -> None:
        if stage == "new-moved":
            raise RuntimeError("injected crash")

    monkeypatch.setattr(tree_swap, "_checkpoint", _boom_after_new_moved)
    with pytest.raises(tree_swap.CommittedError):
        tree_swap.replace_tree(
            store,
            tree_swap.KIND_BACKLOGS,
            "backlogs",
            lambda _staged: None,
        )

    assert old_dir.is_dir()
    assert list(old_dir.iterdir()) == []


def test_git_option_injection_blocked(tmp_path: Path):
    repo = tmp_path / "repo"
    sha = _init_repo(repo)
    probe = tmp_path / "pwned.txt"
    assert pp.renames_between(repo, f"--output={probe}", sha) == {}
    assert pp.diff_hunks(repo, f"--output={probe}", sha, "a.py") is None
    assert pp.merge_base(repo, f"--output={probe}", sha) is None
    assert git_repo.is_ancestor(repo, f"--output={probe}", sha) is False
    assert not probe.exists()


def test_renamed_file_and_working_tree_carry_line_forward(tmp_path: Path):
    repo = tmp_path / "repo"
    c1 = _init_repo(repo)
    _git(repo, "mv", "a.py", "b.py")
    _git(repo, "commit", "-m", "rename")
    c2 = _git(repo, "rev-parse", "HEAD")

    store = _seed_store(tmp_path, "app", repo)
    item_renamed = bl.make_item(
        number=1, title="Bug in a", item_type="bug", impact="medium",
        place={"path": "a.py", "line": 3, "symbol": None, "commit": c1},
    )
    res = pp.compute_backlog_changes(store, "app", [item_renamed])
    assert res["items"][0]["status"] == "moved"
    assert res["items"][0]["new_path"] == "b.py"
    assert res["items"][0]["new_line"] == 3

    # Working-tree edit on b.py shifts line 3 -> 5
    (repo / "b.py").write_text("x1\nx2\nline1\nline2\nline3\nline4\nline5\n", encoding="utf-8")
    item_wt = bl.make_item(
        number=2, title="Bug in b", item_type="bug", impact="medium",
        place={"path": "b.py", "line": 3, "symbol": None, "commit": c2},
    )
    res2 = pp.compute_backlog_changes(store, "app", [item_wt])
    assert res2["items"][0]["status"] == "changed"
    assert res2["items"][0]["uncommitted"] is True
    assert res2["items"][0]["new_line"] == 5


def test_dotfile_paths_not_corrupted_by_leading_dot_slash(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    store = _seed_store(tmp_path, "app", repo)
    projects = pp.registered_projects(store)
    pr = pp.resolve_finding_place(
        projects,
        raw_path="./.github/workflows/ci.yml",
        line=10,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(repo)},
    )
    assert pr.place["path"] == ".github/workflows/ci.yml"
    assert pf._strip_foreign_and_rename("./.env.local", foreign_root=None, projects=projects, target_project_id="app", renames=[]) == ".env.local"


def test_booleans_and_unicode_digits_and_paths_rejected(tmp_path: Path):
    store = _seed_store(tmp_path)
    with pytest.raises(ValidationError):
        bl.item_path(store, "app", True)  # type: ignore[arg-type]
    assert bl.parse_item_ref("app-²") is None
    assert bl.parse_item_ref("app-٣") is None
    for bad in ("~/secret", "file:///etc/passwd", "C:foo.py", r"foo\..\bar.py", 123):
        with pytest.raises(ValidationError):
            bl.validate_place_path(bad)  # type: ignore[arg-type]

    # Unicode filename in items/ fails load_backlog with PreconditionError, not ValueError
    idir = bl.items_dir(store, "app")
    idir.mkdir(parents=True)
    (idir / "².json").write_text("{}", encoding="utf-8")
    with pytest.raises(PreconditionError):
        bl.load_backlog(store, "app")


def test_validate_backlogs_nested_enums_and_close_idempotency(tmp_path: Path):
    store = _seed_store(tmp_path)
    item = bl.make_item(number=1, title="Test", item_type="bug", impact="high")
    bl.plan_item(item, "ep", "feat")
    assert bl.close_item(item, commit="deadbeef", feature=None) is True
    assert item["resolution"]["feature"] == {"epic": "ep", "feature": "feat"}
    # Repeating close without --feature is an idempotent no-op
    assert bl.close_item(item, commit="deadbeef", feature=None) is False

    # Bad nested enums detected by validate_backlogs
    item["last_check"] = {"at": "2026-01-01T00:00:00Z", "commit": "deadbeef", "by": "u", "result": "bogus", "note": None, "evidence": []}
    item["history"].append({"at": "2026-01-01T00:00:00Z", "by": "u", "action": "bogus_act", "from": None, "to": None, "note": None})
    item["sightings"].append({"at": "2026-01-01T00:00:00Z", "source": {"kind": "bogus_src"}, "how": "bogus_how", "check": "bogus_chk"})
    idir = bl.items_dir(store, "app")
    idir.mkdir(parents=True)
    (idir / "1.json").write_text(json.dumps(item), encoding="utf-8")
    issues = bl.validate_backlogs(store)
    joined = "\n".join(issues)
    assert "last_check.result" in joined
    assert "history[3].action" in joined
    assert "sightings[0].how" in joined
    assert "sightings[0].check" in joined
    assert "sightings[0].source.kind" in joined


def test_apply_check_record_reopens_and_preserves_plan():
    # impact_changed on fixed reopens with prior_resolution and found-again flag
    item = bl.make_item(number=1, title="Bug", item_type="bug", impact="medium")
    bl.close_item(item, commit="1111111", feature=None)
    bl.apply_check_record(item, {"result": "impact_changed", "impact": "high", "commit": "2222222"})
    assert item["state"] == "open"
    assert bl.is_reopened(item) is True
    assert item["history"][-1].get("prior_resolution") is not None

    # gone on planned preserves prior plan
    planned = bl.make_item(number=2, title="Planned bug", item_type="bug", impact="medium")
    bl.plan_item(planned, "ep", "feat")
    bl.apply_check_record(planned, {"result": "gone", "commit": "2222222", "evidence": [{"ref": "a.py:1", "note": "ok"}]})
    assert planned["state"] == "fixed"
    assert planned["plan"] is None
    assert planned["resolution"]["feature"] == {"epic": "ep", "feature": "feat"}
    assert planned["history"][-1].get("plan") == {"epic": "ep", "feature": "feat"}

    # moved without line/symbol does not inherit stale line/symbol
    moved = bl.make_item(
        number=3, title="Moved", item_type="bug", impact="medium",
        place={"path": "old.py", "line": 99, "symbol": "old_fn", "commit": "1111111"},
    )
    bl.apply_check_record(moved, {"result": "moved", "commit": "2222222", "place": {"path": "new.py"}})
    assert moved["place"] == {"path": "new.py", "line": None, "symbol": None, "commit": "2222222"}


def test_markdown_fences_place_and_private_text():
    ctx = pt.PrivateTextContext(
        project_id="app",
        project_root="/workspace/myproj",
        store_root="/real/store",
        extra_store_roots=["/link/cfab"],
    )
    # Package versions preserved; bare project root, C:/ path, and symlink store scrubbed
    text = "Upgrade react@18.2.0 and actions/checkout@v4.1.0 in /workspace/myproj, C:/code/x.py, /link/cfab/x and alice@corp.example"
    cleaned, _ = pt.scrub_text(text, ctx)
    assert "react@18.2.0" in cleaned
    assert "actions/checkout@v4.1.0" in cleaned
    assert "/workspace/myproj" not in cleaned
    assert "C:/code/x.py" not in cleaned
    assert "/link/cfab" not in cleaned
    assert "alice@corp.example" not in cleaned

    # First-line fence, backtick in info string, 4-space closing fence, and symbol scrubbing/newline flattening
    items = [
        bl.make_item(
            number=1,
            title="Fence item",
            item_type="bug",
            impact="high",
            description="```py\n    ```\n<script>x</script>",
            consequence="```bad`info\n@admin <img src=x>",
            place={"path": "src/a.py", "line": 1, "symbol": "fn (/link/cfab/x)\n## injected", "commit": "deadbeef1234"},
        )
    ]
    md, warns = bmd.render_backlog_markdown(
        project_id="app", project_name="App", items=items, utc_date="2026-01-01", head_commit="deadbeef", private_ctx=ctx
    )
    assert "  - Problem:\n    ```py" in md
    assert md.count("    ```") >= 2
    assert r"\@admin" in md
    assert "## injected" not in md.splitlines()
    assert "/link/cfab" not in md
    assert any(w["field"] == "place" for w in warns)


def test_likeness_contractions_and_clean_text_paths_boundary(tmp_path: Path):
    sig = lk.extract_signature({"title": "couldn't load 'acme/no-raw-sql' from user's config"})
    assert "acme/no-raw-sql" in sig.non_code_marks
    assert not any("load" in m for m in sig.non_code_marks)

    projects = [pp.ProjectEntry(project_id="app", root=Path("/app"), name="app")]
    out = pf.clean_text_paths(
        "See https://example.com/app/x and /opt/app/y and /app/src/z.py",
        worktree_prefixes=[],
        project_root=Path("/app"),
        toplevel=None,
        projects=projects,
        target_project_id="app",
    )
    assert "https://example.com/app/x" in out
    assert "/opt/app/y" in out
    assert "src/z.py" in out


def test_foreign_repo_finding_does_not_get_run_commit(tmp_path: Path):
    repo_a = tmp_path / "repo-a"
    repo_b = tmp_path / "repo-b"
    _init_repo(repo_a)
    _init_repo(repo_b)
    store = _seed_store(tmp_path, "proj-a", repo_a)
    reg = json.loads((store / "knowledge" / "projects.json").read_text())
    reg["projects"].append({"id": "proj-b", "name": "proj-b", "path": str(repo_b)})
    (store / "knowledge" / "projects.json").write_text(json.dumps(reg), encoding="utf-8")

    projects = pp.registered_projects(store)
    res = pp.resolve_finding_place(
        projects,
        raw_path="proj-b:a.py",
        line=2,
        symbol=None,
        evidence=[],
        run_state={"project_root": str(repo_a), "base_branch": "main", "dev_branch": "main"},
    )
    assert res.project_id == "proj-b"
    assert res.place["commit"] is None


def test_cli_list_run_known_traversal_and_bundle_validation(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    _init_repo(repo)
    store = _seed_store(tmp_path, "app", repo)
    runner = CliRunner()
    env_vars = {"CFAB_DIR": str(store)}

    # backlog list --run <id> works without <project> or --all-projects
    obj = {"human": False, "cfab_dir": store}
    r = runner.invoke(cli, ["backlog", "list", "--run", "11111111-1111-1111-1111-111111111111"], env=env_vars, obj=obj)
    assert r.exit_code == 0, r.output

    # backlog known rejects traversal run_id
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"findings": []}), encoding="utf-8")
    r2 = runner.invoke(cli, ["backlog", "known", "--run-id", "../../etc", "--input", str(inp)], env=env_vars, obj=obj)
    assert r2.exit_code == 1

    # bundle.validate_backlog_entry rejects traversal plan.epic, number: true, non-bool type_sure
    bad_item = bl.make_item(number=1, title="X", item_type="bug", impact="high")
    bad_item["number"] = True
    with pytest.raises(ValidationError):
        bundle.validate_backlog_entry("backlogs/app/items/1.json", json.dumps(bad_item).encode())

    bad_item["number"] = 1
    bad_item["plan"] = {"epic": "../escape", "feature": "f"}
    with pytest.raises(ValidationError):
        bundle.validate_backlog_entry("backlogs/app/items/1.json", json.dumps(bad_item).encode())

    bad_item["plan"] = None
    bad_item["type_sure"] = "false"
    with pytest.raises(ValidationError):
        bundle.validate_backlog_entry("backlogs/app/items/1.json", json.dumps(bad_item).encode())
