"""Repository access, exclusion patterns and the plan of the index engine."""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.index_engine_support import commit_files, make_repo, snapshot_bytes, write_files
from tests.paths_support import git

STARTER = [
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ie() -> types.SimpleNamespace:
    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            del sys.modules[name]
    from cfab_cli.index_engine import exclusions, plan, repo

    return types.SimpleNamespace(repo=repo, exclusions=exclusions, plan=plan)


def files(*paths: str) -> list[tuple[str, str]]:
    return [("100644", p) for p in paths]


def dirs(p) -> list[str]:
    return list(p.directories)


def test_R1_T1_regular_executable_and_symlink_entries_are_files(ie):
    p = ie.plan.build_plan(
        [("100644", "src/a.py"), ("100755", "src/run.sh"), ("120000", "src/link")], "c", []
    )
    assert dirs(p) == [".", "src"]
    assert list(p.directories["src"].files) == ["a.py", "link", "run.sh"]


def test_R1_T2_submodule_entry_is_dropped(ie):
    p = ie.plan.build_plan([("100644", "src/a.py"), ("160000", "src/sub")], "c", [])
    assert list(p.directories["src"].files) == ["a.py"]
    assert "src/sub" not in p


def test_R1_T3_ls_tree_parser_keeps_spaces_and_non_ascii_and_skips_invalid_utf8(ie):
    sha = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    raw = b"".join(
        f"100644 blob {sha}\t".encode() + path + b"\0"
        for path in ("docs/my file.md".encode(), "docs/café.md".encode("utf-8"), b"docs/\xff.md")
    )
    parsed = ie.repo.parse_ls_tree(raw)
    assert parsed == [("100644", "docs/my file.md"), ("100644", "docs/café.md")]


def test_R1_T3_ls_tree_parser_keeps_paths_under_a_directory_with_a_backslash(ie):
    sha = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    raw = b"".join(
        f"100644 blob {sha}\t{path}\0".encode()
        for path in ("we\\ird/x.js", "src/we\\ird/y.js", "src/a\\b.py", "README.md")
    )
    parsed = ie.repo.parse_ls_tree(raw)
    assert parsed == [
        ("100644", "we\\ird/x.js"),
        ("100644", "src/we\\ird/y.js"),
        ("100644", "src/a\\b.py"),
        ("100644", "README.md"),
    ]


def test_R1_T4_directory_with_only_a_submodule_is_not_planned(ie):
    p = ie.plan.build_plan([("100644", "README.md"), ("160000", "libs/ext")], "c", [])
    assert dirs(p) == ["."]


def test_R1_T5_symlink_to_a_directory_does_not_plan_the_target(ie):
    p = ie.plan.build_plan([("100644", "src/a.py"), ("120000", "src/lib-link")], "c", [])
    assert list(p.directories["src"].files) == ["a.py", "lib-link"]
    assert "lib" not in p


def _vendored_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    make_repo(repo, {
        "src/main.py": "x\n",
        "vendor/lib/x.js": "x\n",
        ".gitignore": "ignored-stuff/\n",
    })
    write_files(repo, {"ignored-stuff/a.txt": "x\n", "loose/b.txt": "x\n"})
    return repo


def test_R1_T6_ignored_untracked_and_vendored_trees_are_out(ie, tmp_path):
    repo = _vendored_repo(tmp_path)
    head = ie.repo.head_commit(repo)
    p = ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, STARTER)
    assert dirs(p) == [".", "src"]


def test_R1_T7_empty_list_brings_back_vendored_but_not_ignored_or_untracked(ie, tmp_path):
    repo = _vendored_repo(tmp_path)
    head = ie.repo.head_commit(repo)
    p = ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, [])
    assert dirs(p) == [".", "src", "vendor", "vendor/lib"]
    assert "ignored-stuff" not in p and "loose" not in p


def test_R1_T8_every_ancestor_is_planned_with_empty_files(ie):
    p = ie.plan.build_plan(files("a/b/c/f.txt"), "c", [])
    assert dirs(p) == [".", "a", "a/b", "a/b/c"]
    for d in (".", "a", "a/b"):
        assert p.directories[d].files == ()
    assert list(p.directories["a"].children) == ["a/b"]


def test_R1_T9_directory_holding_only_an_excluded_subtree_is_not_planned(ie):
    p = ie.plan.build_plan(files("main.py", "pkg/node_modules/x.js"), "c", STARTER)
    assert dirs(p) == ["."]


def test_R1_T10_top_level_files_belong_to_the_root(ie):
    p = ie.plan.build_plan(files("setup.py", "README.md"), "c", STARTER)
    assert dirs(p) == ["."]
    assert list(p.directories["."].files) == ["README.md", "setup.py"]
    assert p.directories["."].children == ()


def test_R1_T11_empty_tree_gives_empty_plan(ie):
    p = ie.plan.build_plan([], "c", STARTER)
    assert len(p) == 0
    assert list(p.excluded) == []


def test_R1_T12_everything_excluded_gives_empty_plan(ie):
    p = ie.plan.build_plan(files("node_modules/a.js", "dist/b.js"), "c", STARTER)
    assert len(p) == 0
    assert "." not in p


def test_R1_T13_names_and_children_sorted_by_code_point(ie):
    p = ie.plan.build_plan(
        files("src/b.py", "src/B.py", "src/a.py", "src/_x.py", "src/alpha/f", "src/Zeta/f"), "c", []
    )
    assert list(p.directories["src"].files) == ["B.py", "_x.py", "a.py", "b.py"]
    assert list(p.directories["src"].children) == ["src/Zeta", "src/alpha"]


def test_R1_T14_starter_is_exactly_the_22_names_in_order(ie):
    assert list(ie.exclusions.STARTER_EXCLUDED_NAMES) == STARTER
    assert len(STARTER) == 22


def test_R1_T15_name_pattern_matches_at_any_depth(ie):
    p = ie.plan.build_plan(files("gen-out/a", "src/gen-out/b", "src/c"), "c", ["gen-out"])
    assert dirs(p) == [".", "src"]


def test_R1_T16_path_pattern_matches_only_that_directory(ie):
    p = ie.plan.build_plan(files("gen-out/a", "src/gen-out/b", "src/c"), "c", ["src/gen-out"])
    assert "gen-out" in p
    assert "src/gen-out" not in p


def test_R1_T17_excluded_directory_takes_its_subtree(ie):
    p = ie.plan.build_plan(files("keep.txt", "gen-out/x/y/z.txt"), "c", ["gen-out"])
    for d in ("gen-out", "gen-out/x", "gen-out/x/y"):
        assert d not in p


def test_R1_T18_empty_list_excludes_nothing(ie):
    p = ie.plan.build_plan(files("node_modules/a.js", "dist/b.js", "src/c.py"), "c", [])
    assert dirs(p) == [".", "dist", "node_modules", "src"]
    assert list(p.excluded) == []


def test_R1_T19_root_planned_even_when_its_folder_is_on_the_list(ie, tmp_path):
    repo = tmp_path / "build"
    head = make_repo(repo, {"main.py": "x\n", "lib/x.py": "x\n"})
    p = ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, STARTER)
    assert "." in p
    assert list(p.directories["."].files) == ["main.py"]
    assert "lib" in p


def test_R1_T20_git_segment_never_planned_with_empty_list(ie):
    p = ie.plan.build_plan(files("src/a.py", "sub/.git/config"), "c", [])
    assert "sub" not in p and "sub/.git" not in p
    assert ie.exclusions.exclusion_reason("sub/.git", []) == "git_dir"


def test_R1_T21_git_rule_applies_with_a_list_not_naming_git(ie):
    p = ie.plan.build_plan(files("src/a.py", "sub/.git/config"), "c", ["gen-out"])
    assert "sub/.git" not in p
    assert ie.exclusions.exclusion_reason("sub/.git", ["gen-out"]) == "git_dir"
    assert list(p.excluded) == []


def test_R1_T22_git_rule_wins_over_a_list_naming_git(ie):
    p = ie.plan.build_plan(files("src/a.py", "sub/.git/config"), "c", [".git"])
    assert ie.exclusions.exclusion_reason("sub/.git", [".git"]) == "git_dir"
    assert ie.plan.why_not_in_plan(p, "sub/.git") == {"cause": "excluded", "rule": "git_dir"}
    assert [e.pattern for e in p.excluded] == []


def test_R1_T23_bracket_pattern_matches_only_the_literal_directory(ie):
    p = ie.plan.build_plan(files("app/[id]/page.tsx", "app/[slug]/page.tsx"), "c", ["[id]"])
    assert "app/[id]" not in p
    assert "app/[slug]" in p


def test_R1_T24_star_is_not_a_wildcard(ie):
    p = ie.plan.build_plan(files("app/one/f", "lit/*/f"), "c", ["*"])
    assert "app" in p and "app/one" in p
    assert "lit/*" not in p
    assert ie.exclusions.exclusion_reason("lit/*", ["*"]) == "name:*"


def test_R1_T25_normalisation_strips_and_dedupes(ie):
    result = ie.exclusions.normalize_patterns(
        [" /gen-out/ ", "gen-out", "src/tools/", "scratch-notes", "src/tools"]
    )
    assert result == ["gen-out", "src/tools", "scratch-notes"]


@pytest.mark.parametrize("pattern", ["", "   ", "./src", "src/./x", "..", "src/../x", "src\\x"])
def test_R1_T26_normalisation_refuses_bad_patterns(ie, pattern):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        ie.exclusions.normalize_patterns([pattern])
    assert info.value.code == "VALIDATION_ERROR"


def test_R1_T27_reason_is_first_matching_pattern_in_list_order(ie):
    assert ie.exclusions.exclusion_reason("src/gen-out", ["src/gen-out", "gen-out"]) == "path:src/gen-out"
    assert ie.exclusions.exclusion_reason("src/gen-out", ["gen-out", "src/gen-out"]) == "name:gen-out"


def test_R1_T28_directory_judged_from_top_level_ancestor_down(ie):
    assert ie.exclusions.exclusion_reason("outer/inner", ["inner", "outer"]) == "name:outer"
    p = ie.plan.build_plan(files("outer/inner/f", "k"), "c", ["inner", "outer"])
    assert ie.plan.why_not_in_plan(p, "outer/inner") == {"cause": "excluded", "rule": "name:outer"}


def test_R1_T29_starter_plus_twelve_made_up_names_plans_what_the_name_rule_leaves(ie):
    made_up = [f"fixture-skip-{i:02d}" for i in range(1, 13)]
    names = STARTER + made_up
    paths = [
        "keep/a.py", "keep/deep/b.py", "keep/deep/deeper/c.py",
        "fixture-skip-01/x", "keep/fixture-skip-02/y", "keep/deep/fixture-skip-03/z",
        "keep/deep/node_modules/q.js", "dist/out.js", "src/fixture-skip-12/inner/w",
        "src/ok/v.py", "docs/guide/build/w.md", "docs/guide/r.md", "top.txt",
    ]
    p = ie.plan.build_plan(files(*paths), "c", names)

    expected = {"."}
    for path in paths:
        segments = path.split("/")[:-1]
        for depth in range(1, len(segments) + 1):
            prefix = segments[:depth]
            if not any(s in names for s in prefix):
                expected.add("/".join(prefix))
    assert set(p.directories) == expected


def test_R1_T30_stored_list_gives_project(ie):
    entry = {"id": "demo", "index_config": {"exclude": ["gen-out"]}}
    assert ie.exclusions.choose_exclude_list(entry, ["scratch-notes"]) == (["gen-out"], "project")


def test_R1_T31_empty_stored_list_still_gives_project(ie):
    entry = {"id": "demo", "index_config": {"exclude": []}}
    assert ie.exclusions.choose_exclude_list(entry, ["scratch-notes"]) == ([], "project")


def test_R1_T32_no_stored_list_gives_machine_list(ie):
    assert ie.exclusions.choose_exclude_list({"id": "demo"}, ["scratch-notes"]) == (["scratch-notes"], "machine")


def test_R1_T33_no_stored_list_and_no_machine_list_gives_starter(ie):
    assert ie.exclusions.choose_exclude_list({"id": "demo"}, None) == (STARTER, "starter")


def test_R1_T34_excluded_has_one_entry_per_removing_pattern_in_order(ie):
    p = ie.plan.build_plan(
        files("gen-out/a", "web/node_modules/b.js", "src/c.py"), "c",
        ["unused-name", "gen-out", "node_modules"],
    )
    assert [e.pattern for e in p.excluded] == ["gen-out", "node_modules"]


def test_R1_T35_excluded_counts_subtree_and_lists_top_most_matches(ie):
    p = ie.plan.build_plan(
        files("web/node_modules/a/b.js", "web/node_modules/c.js", "tools/node_modules/d.js", "src/e.py"),
        "c", ["node_modules"],
    )
    (entry,) = p.excluded
    assert entry.pattern == "node_modules"
    assert (entry.directories, entry.files) == (3, 3)
    assert list(entry.matched) == ["tools/node_modules", "web/node_modules"]


def test_R1_T36_directory_matched_by_two_patterns_counted_once_under_the_first(ie):
    p = ie.plan.build_plan(files("src/gen-out/f", "src/k"), "c", ["gen-out", "src/gen-out"])
    assert [(e.pattern, e.directories, e.files) for e in p.excluded] == [("gen-out", 1, 1)]


def test_R1_T37_untracked_directory_adds_nothing_to_excluded(ie, tmp_path):
    repo = tmp_path / "repo"
    head = make_repo(repo, {"src/a.py": "x\n"})
    write_files(repo, {"gen-out/x.txt": "x\n"})
    p = ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, ["gen-out"])
    assert list(p.excluded) == []


@pytest.mark.parametrize("raw", ["", "/", ".", "./"])
def test_R1_T38_every_spelling_of_the_root_is_dot(ie, raw):
    assert ie.plan.normalize_source_path(raw) == "."


@pytest.mark.parametrize("raw", ["/src/api/", "src/./api"])
def test_R1_T39_normalize_source_path_strips_slashes_and_dot_segments(ie, raw):
    assert ie.plan.normalize_source_path(raw) == "src/api"


@pytest.mark.parametrize("raw", ["..", "src/../x", "src\\api"])
def test_R1_T40_normalize_source_path_refuses_dot_dot_and_backslash(ie, raw):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        ie.plan.normalize_source_path(raw)
    assert info.value.code == "VALIDATION_ERROR"
    assert info.value.details["reason"] == "invalid_path"


def test_R1_T41_node_paths(ie):
    assert ie.plan.node_path(".") == "code-map/index.md"
    assert ie.plan.node_path("src/api") == "code-map/src/api/index.md"


def test_R1_T42_why_a_path_is_not_in_the_plan(ie):
    p = ie.plan.build_plan(files("src/a.py", "gen-out/b"), "c", ["gen-out"])
    assert ie.plan.why_not_in_plan(p, "gen-out") == {"cause": "excluded", "rule": "name:gen-out"}
    assert ie.plan.why_not_in_plan(p, "loose") == {"cause": "not_in_repository"}
    assert ie.plan.why_not_in_plan(p, "no/such/dir") == {"cause": "not_in_repository"}
    assert ie.plan.why_not_in_plan(p, "src") is None


def test_R1_T42_directory_holding_only_an_excluded_subtree_is_excluded_by_that_rule(ie):
    p = ie.plan.build_plan(files("main.py", "docs/node_modules/x.js", "lib/a/build/y.js"), "c", STARTER)
    assert ie.plan.why_not_in_plan(p, "docs") == {"cause": "excluded", "rule": "name:node_modules"}
    assert ie.plan.why_not_in_plan(p, "lib") == {"cause": "excluded", "rule": "name:build"}
    assert ie.plan.why_not_in_plan(p, "lib/a") == {"cause": "excluded", "rule": "name:build"}


def test_R1_T43_subdirectory_plan_holds_only_that_subdirectory(ie, tmp_path):
    repo = tmp_path / "repo"
    head = make_repo(repo, {"pkg/a.py": "x\n", "pkg/sub/b.py": "x\n", "other/c.py": "x\n"})
    p = ie.plan.build_plan(ie.repo.ls_tree(repo / "pkg", head), head, [])
    assert dirs(p) == [".", "sub"]
    assert list(p.directories["."].files) == ["a.py"]
    assert not any(d.startswith("pkg/") for d in p.directories)
    assert "other" not in p


def test_R1_T44_work_tree_check(ie, tmp_path):
    repo = tmp_path / "repo"
    make_repo(repo, {"a.txt": "x\n"})
    plain = tmp_path / "plain"
    plain.mkdir()
    assert ie.repo.is_work_tree(repo) is True
    assert ie.repo.is_work_tree(plain) is False


def test_R1_T45_head_commit_is_none_without_a_commit(ie, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    assert ie.repo.head_commit(repo) is None


def test_R1_T46_branch_name_or_head(ie, tmp_path):
    repo = tmp_path / "repo"
    head = make_repo(repo, {"a.txt": "x\n"})
    assert ie.repo.branch_name(repo) == "main"
    git(repo, "checkout", "-q", "--detach", head)
    assert ie.repo.branch_name(repo) == "HEAD"
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    assert ie.repo.branch_name(empty) == "HEAD"


def test_R1_T47_ancestor_check(ie, tmp_path):
    repo = tmp_path / "repo"
    c1 = make_repo(repo, {"a.txt": "1\n"})
    c2 = commit_files(repo, {"a.txt": "2\n"})
    git(repo, "checkout", "-q", "--orphan", "other")
    c9 = commit_files(repo, {"b.txt": "9\n"}, "orphan")
    git(repo, "checkout", "-q", "main")
    assert ie.repo.is_ancestor(repo, c1, c1) is True
    assert ie.repo.is_ancestor(repo, c1, c2) is True
    assert ie.repo.is_ancestor(repo, c2, c1) is False
    assert ie.repo.is_ancestor(repo, c9, c2) is False


def test_R1_T48_commit_exists(ie, tmp_path):
    repo = tmp_path / "repo"
    head = make_repo(repo, {"a.txt": "x\n"})
    assert ie.repo.commit_exists(repo, head) is True
    assert ie.repo.commit_exists(repo, "0123456789abcdef0123456789abcdef01234567") is False


@pytest.fixture
def spawn_spy(ie, monkeypatch):
    calls: list[tuple[list[str], dict]] = []
    real = ie.repo._spawn

    def spy(argv, **kwargs):
        calls.append((list(argv), kwargs))
        return real(argv, **kwargs)

    monkeypatch.setattr(ie.repo, "_spawn", spy)
    return calls


def test_R1_T49_every_git_call_shape(ie, tmp_path, spawn_spy):
    repo = tmp_path / "repo"
    c1 = make_repo(repo, {"a.txt": "x\n"})
    ie.repo.is_work_tree(repo)
    ie.repo.head_commit(repo)
    ie.repo.branch_name(repo)
    ie.repo.commit_exists(repo, c1)
    ie.repo.is_ancestor(repo, c1, c1)
    ie.repo.ls_tree(repo, c1)
    assert len(spawn_spy) == 6
    for argv, kwargs in spawn_spy:
        assert argv[:3] == ["git", "-C", str(repo)]
        assert not kwargs.get("shell")
        assert kwargs["timeout"] == 30
        assert kwargs["env"]["GIT_OPTIONAL_LOCKS"] == "0"


def test_R1_T50_only_the_six_sub_commands_are_started(ie, tmp_path, spawn_spy):
    repo = tmp_path / "repo"
    c1 = make_repo(repo, {"a.txt": "x\n", "src/b.py": "x\n"})
    ie.repo.is_work_tree(repo)
    head = ie.repo.head_commit(repo)
    ie.repo.branch_name(repo)
    ie.repo.commit_exists(repo, c1)
    ie.repo.is_ancestor(repo, c1, head)
    ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, STARTER)
    allowed = {
        ("rev-parse", "--is-inside-work-tree"),
        ("rev-parse", "--verify", "--quiet", "HEAD^{commit}"),
        ("rev-parse", "--verify", "--quiet", "--end-of-options", f"{c1}^{{commit}}"),
        ("rev-parse", "--abbrev-ref", "HEAD"),
        ("merge-base", "--is-ancestor", "--end-of-options", c1, head),
        ("ls-tree", "-r", "-z", "--end-of-options", head),
    }
    for argv, _ in spawn_spy:
        sub = tuple(argv[3:])
        assert sub in allowed
        assert sub[0] not in {"status", "ls-files", "diff", "show", "cat-file"}


def test_R1_T51_missing_git_is_git_failed(ie, tmp_path, monkeypatch):
    from cfab_cli.validation.errors import PreconditionError

    def boom(argv, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(ie.repo, "_spawn", boom)
    with pytest.raises(PreconditionError) as info:
        ie.repo.head_commit(tmp_path)
    assert info.value.code == "PRECONDITION_ERROR"
    assert info.value.details["reason"] == "git_failed"


def test_R1_T52_git_timeout_is_git_failed(ie, tmp_path, monkeypatch):
    from cfab_cli.validation.errors import PreconditionError

    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 30)

    monkeypatch.setattr(ie.repo, "_spawn", slow)
    with pytest.raises(PreconditionError) as info:
        ie.repo.ls_tree(tmp_path, "abc")
    assert info.value.details["reason"] == "git_failed"


def test_R1_T53_git_failed_carries_first_500_chars_of_stderr(ie, tmp_path, monkeypatch):
    from cfab_cli.validation.errors import PreconditionError

    def failing(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 128, stdout=b"", stderr=b"e" * 800)

    monkeypatch.setattr(ie.repo, "_spawn", failing)
    with pytest.raises(PreconditionError) as info:
        ie.repo.run_git(tmp_path, ["ls-tree", "-r", "-z", "HEAD"])
    assert info.value.details["reason"] == "git_failed"
    assert info.value.details["stderr"] == "e" * 500


def test_R1_T54_git_directory_byte_identical_after_planning(ie, tmp_path):
    repo = tmp_path / "repo"
    c1 = make_repo(repo, {"a.txt": "1\n", "src/b.py": "x\n"})
    c2 = commit_files(repo, {"a.txt": "2\n"})
    before = snapshot_bytes(repo / ".git")
    ie.repo.is_work_tree(repo)
    head = ie.repo.head_commit(repo)
    ie.repo.branch_name(repo)
    ie.repo.is_ancestor(repo, c1, c2)
    ie.plan.build_plan(ie.repo.ls_tree(repo, head), head, STARTER)
    assert snapshot_bytes(repo / ".git") == before


def test_R1_T55_run_state_and_not_complete_plans_at_baseline(ie):
    result = ie.plan.choose_plan_commit("in_progress", {"baseline_commit": "C1"}, None, lambda: "C2")
    assert result == ("C1", "baseline")


def test_R1_T56_complete_project_plans_at_recorded_commit_without_git(ie):
    def head():
        raise AssertionError("HEAD must not be looked up")

    assert ie.plan.choose_plan_commit("complete", None, "C1", head) == ("C1", "indexed")


def test_R1_T57_complete_with_leftover_run_state_plans_at_recorded_commit(ie):
    result = ie.plan.choose_plan_commit("complete", {"baseline_commit": "C0"}, "C1", lambda: "C2")
    assert result == ("C1", "indexed")


def test_R1_T58_no_run_state_and_not_complete_plans_at_head(ie):
    assert ie.plan.choose_plan_commit("pending", None, None, lambda: "C2") == ("C2", "head")


def test_R1_T59_pure_modules_import_nothing_heavy():
    code = (
        "import sys\n"
        "import cfab_cli.index_engine.repo, cfab_cli.index_engine.exclusions, cfab_cli.index_engine.plan\n"
        "bad = [m for m in ('click', 'cfab_cli.engine', 'cfab_cli.search', 'cfab_cli.local_config',"
        " 'cfab_cli.project_resolver') if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=str(PACKAGE_ROOT), capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == ""
    init_text = (PACKAGE_ROOT / "cfab_cli" / "index_engine" / "__init__.py").read_text(encoding="utf-8")
    assert not any(
        line.strip().startswith(("import ", "from ")) for line in init_text.splitlines()
    )


def test_R1_T26_pattern_that_is_not_a_string_is_refused(ie):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        ie.exclusions.normalize_patterns([7])
    assert info.value.details["reason"] == "invalid_pattern"


def test_R1_T38_missing_source_path_is_the_root(ie):
    assert ie.plan.normalize_source_path(None) == "."
