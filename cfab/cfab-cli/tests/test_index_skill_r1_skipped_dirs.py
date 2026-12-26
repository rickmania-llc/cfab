"""The plan leaves out a directory that can never get a node, and index progress reports it."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from tests.index_engine_support import (
    make_repo,
    next_data,
    node_file,
    ok,
    orient,
    progress_data,
    read_index_json,
    register,
    registry_entry,
    run_cli,
    run_state_file,
)
from tests.paths_support import git

SHA = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def ie() -> types.SimpleNamespace:
    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            del sys.modules[name]
    from cfab_cli.index_engine import plan, progress, repo, units

    return types.SimpleNamespace(plan=plan, progress=progress, repo=repo, units=units)


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def files(*paths: str) -> list[tuple[str, str]]:
    return [("100644", p) for p in paths]


def raw_ls_tree(*paths: bytes) -> bytes:
    return b"".join(f"100644 blob {SHA}\t".encode() + p + b"\0" for p in paths)


def skipped_of(plan, reason: str):
    (entry,) = [e for e in plan.skipped if e.reason == reason]
    return entry


MIXED = (
    "src/main.py", "index.md/a.py", "docs/index.md/b.py", "docs/index.md/deep/c.py",
    "src/we\\ird/d.py", "src/we\\ird/x/e.py",
)
REPO_FILES = {
    "README.md": "x\n",
    "src/main.py": "x\n",
    "index.md/a.md": "x\n",
    "src/we\\ird/b.py": "x\n",
    "vendor/c.js": "x\n",
}


def test_R1_T1_top_level_index_md_directory_is_out_with_its_subtree(ie):
    p = ie.plan.build_plan(files("README.md", "index.md/a.py", "index.md/sub/b.py"), "c", [])
    assert list(p.directories) == ["."]
    assert list(p.directories["."].files) == ["README.md"]
    assert "index.md" not in p and "index.md/sub" not in p


def test_R1_T2_nested_index_md_directory_is_skipped_and_its_parent_stays(ie):
    p = ie.plan.build_plan(files("docs/guide.md", "docs/index.md/x.md", "docs/index.md/deep/y.md"), "c", [])
    assert list(p.directories) == [".", "docs"]
    assert list(p.directories["docs"].files) == ["guide.md"]
    assert "docs/index.md" not in p and "docs/index.md/deep" not in p


def test_R1_T3_file_named_index_md_is_an_ordinary_file(ie):
    p = ie.plan.build_plan(files("src/index.md", "src/a.py"), "c", [])
    assert list(p.directories["src"].files) == ["a.py", "index.md"]
    assert p.skipped == ()


def test_R1_T4_directory_named_Index_md_is_planned(ie):
    p = ie.plan.build_plan(files("Index.md/a.py"), "c", [])
    assert list(p.directories["Index.md"].files) == ["a.py"]
    assert p.skipped == ()


def test_R1_T5_top_level_backslash_directory_is_skipped_with_its_subtree(ie):
    p = ie.plan.build_plan(files("ok.py", "we\\ird/a.py", "we\\ird/sub/b.py"), "c", [])
    assert list(p.directories) == ["."]
    assert list(p.directories["."].files) == ["ok.py"]
    assert "we\\ird" not in p and "we\\ird/sub" not in p


def test_R1_T6_nested_backslash_directory_is_skipped_and_its_parent_stays(ie):
    p = ie.plan.build_plan(files("src/main.py", "src/we\\ird/a.py"), "c", [])
    assert list(p.directories) == [".", "src"]
    assert "src/we\\ird" not in p


def test_R1_T7_file_with_a_backslash_in_its_name_stays_a_file(ie):
    p = ie.plan.build_plan(files("src/main.py", "src/we\\ird.py"), "c", [])
    assert list(p.directories["src"].files) == ["main.py", "we\\ird.py"]
    assert p.skipped == ()


def test_R1_T8_parser_keeps_paths_under_a_backslash_directory_in_order(ie):
    raw = raw_ls_tree(b"src/we\\ird/a.py", b"README.md", b"src/we\\ird/b.py", b"src/main.py")
    assert ie.repo.parse_ls_tree(raw) == [
        ("100644", "src/we\\ird/a.py"),
        ("100644", "README.md"),
        ("100644", "src/we\\ird/b.py"),
        ("100644", "src/main.py"),
    ]


def test_R1_T9_parser_still_drops_a_path_that_is_not_utf8(ie):
    raw = raw_ls_tree(b"README.md", b"bad\xff/x.py", b"src/main.py")
    assert ie.repo.parse_ls_tree(raw) == [("100644", "README.md"), ("100644", "src/main.py")]


def test_R1_T10_skipped_record_holds_both_reasons_in_order(ie):
    p = ie.plan.build_plan(files(*MIXED), "c", [])
    assert [e.reason for e in p.skipped] == ["named_index_md", "backslash_in_name"]
    named = skipped_of(p, "named_index_md")
    assert (named.directories, named.files, list(named.top)) == (3, 3, ["docs/index.md", "index.md"])
    slash = skipped_of(p, "backslash_in_name")
    assert (slash.directories, slash.files, list(slash.top)) == (2, 2, ["src/we\\ird"])


def test_R1_T11_reason_that_skipped_nothing_has_no_entry(ie):
    p = ie.plan.build_plan(files("README.md", "index.md/a.py"), "c", [])
    assert [e.reason for e in p.skipped] == ["named_index_md"]


def test_R1_T12_skipped_is_empty_and_defaults_to_empty(ie):
    p = ie.plan.build_plan(files("README.md", "src/a.py"), "c", [])
    assert p.skipped == ()
    bare = ie.plan.Plan(commit="c", exclude=(), directories={}, excluded=())
    assert bare.skipped == ()


def test_R1_T13_directory_holding_only_a_skipped_subtree_is_not_planned(ie):
    p = ie.plan.build_plan(files("README.md", "pkg/index.md/a.py"), "c", [])
    assert "pkg" not in p
    assert list(p.directories) == ["."]


def test_R1_T14_why_not_in_plan_names_the_skip_also_below_it(ie):
    p = ie.plan.build_plan(files("docs/guide.md", "docs/index.md/x.md", "docs/index.md/deep/y.md"), "c", [])
    expected = {"cause": "skipped", "skip_reason": "named_index_md", "skipped_at": "docs/index.md"}
    assert ie.plan.why_not_in_plan(p, "docs/index.md") == expected
    assert ie.plan.why_not_in_plan(p, "docs/index.md/deep") == expected
    q = ie.plan.build_plan(files("src/main.py", "src/we\\ird/a.py"), "c", [])
    assert ie.plan.why_not_in_plan(q, "src/we\\ird") == {
        "cause": "skipped", "skip_reason": "backslash_in_name", "skipped_at": "src/we\\ird",
    }


def test_R1_T15_directory_whose_content_is_all_skipped_answers_with_the_skip(ie):
    p = ie.plan.build_plan(files("README.md", "pkg/index.md/a.py"), "c", [])
    assert ie.plan.why_not_in_plan(p, "pkg") == {
        "cause": "skipped", "skip_reason": "named_index_md", "skipped_at": "pkg/index.md",
    }


def test_R1_T16_shallowest_descendant_decides_between_excluded_and_skipped(ie):
    p = ie.plan.build_plan(files("README.md", "lib/index.md/a.py", "lib/deep/vendor/b.py"), "c", ["vendor"])
    assert ie.plan.why_not_in_plan(p, "lib") == {
        "cause": "skipped", "skip_reason": "named_index_md", "skipped_at": "lib/index.md",
    }


def test_R1_T17_first_by_path_decides_among_equal_depths(ie):
    p = ie.plan.build_plan(files("README.md", "lib/vendor/a.py", "lib/we\\ird/b.py"), "c", ["vendor"])
    assert ie.plan.why_not_in_plan(p, "lib") == {"cause": "excluded", "rule": p.reasons["lib/vendor"]}
    assert p.reasons["lib/vendor"] == "name:vendor"


def test_R1_T18_index_md_below_an_excluded_directory_counts_under_the_pattern(ie):
    p = ie.plan.build_plan(files("README.md", "vendor/index.md/a.py"), "c", ["vendor"])
    assert [(e.pattern, e.directories, e.files) for e in p.excluded] == [("vendor", 2, 1)]
    assert p.skipped == ()


def test_R1_T19_list_naming_index_md_puts_it_under_excluded(ie):
    p = ie.plan.build_plan(files("README.md", "docs/index.md/a.py"), "c", ["index.md"])
    assert [(e.pattern, e.directories, e.files) for e in p.excluded] == [("index.md", 1, 1)]
    assert p.skipped == ()


def test_R1_T20_starter_named_directory_below_a_skipped_one_is_skipped_only(ie):
    p = ie.plan.build_plan(files("README.md", "index.md/vendor/a.py"), "c", ["vendor"])
    assert len(p.skipped) == 1
    named = skipped_of(p, "named_index_md")
    assert (named.directories, named.files, list(named.top)) == (2, 1, ["index.md"])
    assert p.excluded == ()


def test_R1_T21_totals_and_units_never_include_a_skipped_directory(ie):
    p = ie.plan.build_plan(files(*MIXED), "c", [])
    assert len(p) == 2 and p.files_total == 1
    units = ie.units.form_units(p, ie.units.DEFAULT_UNIT_MAX_DIRS, ie.units.DEFAULT_UNIT_MAX_FILES)
    members = [m for u in units for m in u.members]
    for gone in ("index.md", "docs", "docs/index.md", "docs/index.md/deep", "src/we\\ird", "src/we\\ird/x"):
        assert gone not in members
    assert sorted(members) == [".", "src"]


def test_R1_T26_top_holds_twenty_and_top_count_the_full_number(ie):
    p = ie.plan.build_plan(files(*[f"d{i:02d}/index.md/a.py" for i in range(21)]), "c", [])
    (entry,) = ie.progress.skipped_report(p)
    assert entry["reason"] == "named_index_md"
    assert entry["top_count"] == 21
    assert entry["top"] == [f"d{i:02d}/index.md" for i in range(20)]


@pytest.fixture
def demo(cfab_dir, home) -> Path:
    repo = home / "demo"
    make_repo(repo, REPO_FILES)
    register(cfab_dir, repo)
    return repo


def test_R1_T22_progress_leaves_skipped_out_of_the_totals_and_reports_them(cfab_dir, demo):
    data = progress_data(cfab_dir)
    assert data["directories"]["total"] == 2
    assert data["files_total"] == 2
    assert data["skipped"] == [
        {"reason": "named_index_md", "directories": 1, "files": 1, "top_count": 1, "top": ["index.md"]},
        {"reason": "backslash_in_name", "directories": 1, "files": 1, "top_count": 1, "top": ["src/we\\ird"]},
    ]
    keys = list(data)
    assert keys[keys.index("excluded") + 1] == "skipped"


def test_R1_T23_progress_lists_no_skipped_directory_as_excluded_or_missing(cfab_dir, demo):
    data = progress_data(cfab_dir)
    assert any(e["pattern"] == "vendor" for e in data["excluded"])
    for entry in data["excluded"]:
        assert "index.md" not in entry["top"] and "src/we\\ird" not in entry["top"]
    (missing,) = [p for p in data["problems"] if p["code"] == "missing_nodes"]
    assert missing["count"] == 2
    assert missing["paths"] == [".", "src"]


def test_R1_T24_skipped_is_an_empty_list_with_nothing_to_skip(cfab_dir, home):
    repo = home / "demo"
    make_repo(repo, {"README.md": "x\n", "src/main.py": "x\n"})
    register(cfab_dir, repo)
    assert progress_data(cfab_dir)["skipped"] == []


def test_R1_T25_skipped_is_null_when_the_plan_is_unavailable(cfab_dir, home):
    repo = home / "demo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    register(cfab_dir, repo)
    env = ok(cfab_dir, "index", "progress", "demo")
    assert env["data"]["plan"]["available"] is False
    assert env["data"]["excluded"] is None
    assert env["data"]["skipped"] is None


def test_R1_T27_index_next_has_no_skipped_key_and_the_same_total(cfab_dir, demo):
    data = next_data(cfab_dir, "demo", "--summary")
    assert "skipped" not in data
    assert data["directories"]["total"] == 2
    assert progress_data(cfab_dir)["directories"]["total"] == 2


def test_R1_T28_write_node_to_a_skipped_directory_is_refused_with_the_skip(cfab_dir, home):
    repo = home / "demo"
    make_repo(repo, {**REPO_FILES, "index.md/sub/z.md": "x\n"})
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    for directory in ("index.md", "index.md/sub"):
        code, env = run_cli(cfab_dir, "index", "write-node", "demo", directory, "--body-file", "-",
                            input=f"# {directory}\n\nbody\n")
        assert code == 1, env
        assert env["error"]["code"] == "PRECONDITION_ERROR"
        details = env["error"]["details"]
        assert details["reason"] == "not_indexable"
        assert details["cause"] == "skipped"
        assert details["skip_reason"] == "named_index_md"
        assert details["skipped_at"] == "index.md"
    assert not (cfab_dir / "knowledge" / "projects" / "demo" / "code-map" / "index.md").is_dir()


def test_R1_T29_write_node_to_a_backslash_path_is_still_invalid_path(cfab_dir, demo):
    orient(cfab_dir, "demo")
    code, env = run_cli(cfab_dir, "index", "write-node", "demo", "src/we\\ird", "--body-file", "-",
                        input="# weird\n\nbody\n")
    assert code == 1, env
    assert env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "invalid_path"
    assert not node_file(cfab_dir, "demo", "src/we\\ird").exists()


def test_R1_T30_whole_run_over_the_rest_finishes_whole(cfab_dir, demo, tmp_path):
    total = progress_data(cfab_dir)["directories"]["total"]
    orient(cfab_dir, "demo")
    for _ in range(50):
        data = next_data(cfab_dir, "demo", "--batch", "4")
        if data["state"] == "finalize":
            break
        assert data["state"] == "units", data
        for unit in data["units"]:
            for entry in unit["directories"]:
                ok(cfab_dir, "index", "write-node", "demo", entry["path"], "--body-file", "-",
                   input=f"# {entry['path']}\n\nnode body\n")
    overview, stack = tmp_path / "overview.md", tmp_path / "stack.md"
    overview.write_text("# Overview\n\nOverview body\n")
    stack.write_text("# Stack\n\nStack body\n")
    ok(cfab_dir, "index", "finalize", "demo", "--overview-file", overview, "--tech-stack-file", stack,
       "--description", "Demo service", "--components-json", COMPONENTS)
    final = progress_data(cfab_dir)
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"
    assert final["whole"] is True
    code_map = cfab_dir / "knowledge" / "projects" / "demo" / "code-map"
    assert len(list(code_map.rglob("index.md"))) == total == 2
    for listed in read_index_json(cfab_dir, "demo")["files"]:
        assert not listed.startswith("code-map/index.md/")
        assert not listed.startswith("code-map/src/we\\ird/")


def test_R1_T31_orient_refuses_when_everything_is_skipped(cfab_dir, home):
    repo = home / "demo"
    make_repo(repo, {"index.md/a.md": "x\n", "we\\ird/b.py": "x\n"})
    register(cfab_dir, repo)
    code, env = run_cli(cfab_dir, "index", "orient", "demo", "--body-file", "-", input="Orientation text")
    assert code == 1, env
    assert env["error"]["details"]["reason"] == "nothing_to_index"
    assert not run_state_file(cfab_dir, "demo").exists()


def test_R1_T32_node_left_for_a_skipped_directory_counts_as_extra(cfab_dir, demo):
    path = node_file(cfab_dir, "demo", "src/we\\ird")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# weird\n\nleft behind\n", encoding="utf-8")
    data = progress_data(cfab_dir)
    assert data["directories"]["extra_nodes"] == 1
    assert data["directories"]["documented"] == 0
