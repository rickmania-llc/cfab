"""The older code-map verbs normalise their source path and refuse `..` and a backslash."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from tests.bundle_support import tree_without_locks
from tests.index_engine_support import (
    build_complete,
    make_repo,
    node_file,
    read_index_json,
    register,
    run_cli,
    write_node,
)

DOTDOT = ["../x", "a/../../x", ".."]
TREE = {"README.md": "x\n", "src/main.py": "x\n", "src/api/app.py": "x\n", "docs/guide.md": "x\n"}


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def complete_project(cfab_dir, home, project_id="demo", files=None) -> Path:
    repo = home / project_id
    make_repo(repo, files or TREE)
    register(cfab_dir, repo, "--id", project_id)
    build_complete(cfab_dir, project_id, repo)
    return repo


@pytest.fixture
def demo(cfab_dir, home) -> Path:
    repo = complete_project(cfab_dir, home)
    run_cli(cfab_dir, "store", "status")
    return repo


def update(cfab_dir, path, body="# Body\n", project="demo"):
    return run_cli(cfab_dir, "index", "update-codemap", project, path, "--index-md-file", "-", input=body)


def refine(cfab_dir, path, body="# Body\n", project="demo"):
    return run_cli(cfab_dir, "index", "refine-codemap", project, path, "--index-md-file", "-", input=body)


def prune(cfab_dir, path, project="demo"):
    return run_cli(cfab_dir, "index", "prune-codemap", project, path)


def assert_invalid_path(code, env, given):
    assert code == 1, env
    assert env["ok"] is False
    assert env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "invalid_path"
    assert env["error"]["details"]["source_path"] == given


def outside_store(tmp_path: Path, cfab_dir: Path) -> set[str]:
    return {
        str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")
        if cfab_dir not in p.parents and p != cfab_dir and not p.name.endswith(".lock")
    }


@pytest.mark.parametrize("path", DOTDOT)
def test_R2_T1_update_codemap_refuses_dotdot(cfab_dir, demo, path):
    assert_invalid_path(*update(cfab_dir, path), path)


@pytest.mark.parametrize("path", DOTDOT)
def test_R2_T2_refine_codemap_refuses_dotdot(cfab_dir, demo, path):
    assert_invalid_path(*refine(cfab_dir, path), path)


@pytest.mark.parametrize("path", DOTDOT)
def test_R2_T3_prune_codemap_refuses_dotdot(cfab_dir, demo, path):
    assert_invalid_path(*prune(cfab_dir, path), path)


def test_R2_T4_refused_dotdot_leaves_the_store_and_its_surroundings_unchanged(cfab_dir, demo, tmp_path):
    for call in (update, refine, prune):
        for path in DOTDOT:
            before, around = tree_without_locks(cfab_dir), outside_store(tmp_path, cfab_dir)
            assert_invalid_path(*call(cfab_dir, path), path)
            assert tree_without_locks(cfab_dir) == before
            assert outside_store(tmp_path, cfab_dir) == around


def test_R2_T5_update_aimed_at_another_project_leaves_it_untouched(cfab_dir, home):
    complete_project(cfab_dir, home, "demo")
    complete_project(cfab_dir, home, "sample-lib")
    target = write_node(cfab_dir, "sample-lib", "src", "# src\n\nknown bytes\n")
    known = target.read_bytes()
    index_before = (cfab_dir / "knowledge" / "projects" / "sample-lib" / "index.json").read_bytes()
    path = "../../sample-lib/code-map/src"
    assert_invalid_path(*update(cfab_dir, path, "# Overwritten"), path)
    assert target.read_bytes() == known
    assert (cfab_dir / "knowledge" / "projects" / "sample-lib" / "index.json").read_bytes() == index_before


def test_R2_T6_prune_aimed_at_another_project_leaves_its_node(cfab_dir, home):
    complete_project(cfab_dir, home, "demo")
    complete_project(cfab_dir, home, "sample-lib")
    leaf = node_file(cfab_dir, "sample-lib", "docs")
    known = leaf.read_bytes()
    path = "../../sample-lib/code-map/docs"
    assert_invalid_path(*prune(cfab_dir, path), path)
    assert leaf.read_bytes() == known


class Tripwire(io.BytesIO):
    """A standard input that records any attempt to read from it."""

    touched = False

    def read(self, size=-1):
        if size != 0:
            Tripwire.touched = True
        return super().read(size)

    def read1(self, size=-1):
        if size != 0:
            Tripwire.touched = True
        return super().read1(size)

    def readinto(self, buffer):
        Tripwire.touched = True
        return super().readinto(buffer)

    def readline(self, size=-1):
        Tripwire.touched = True
        return super().readline(size)


@pytest.mark.parametrize("verb", ["update-codemap", "refine-codemap"])
def test_R2_T7_path_refusal_comes_before_the_body_is_read(cfab_dir, demo, verb):
    Tripwire.touched = False
    code, env = run_cli(cfab_dir, "index", verb, "demo", "../x", input=Tripwire(b"# never read\n"))
    assert_invalid_path(code, env, "../x")
    assert Tripwire.touched is False


def test_R2_T8_backslash_gets_the_same_refusal_for_each_verb(cfab_dir, demo):
    before = tree_without_locks(cfab_dir)
    for call in (update, refine, prune):
        assert_invalid_path(*call(cfab_dir, "src\\api"), "src\\api")
    assert tree_without_locks(cfab_dir) == before


@pytest.mark.parametrize("call", [update, refine])
def test_R2_T9_todays_spellings_name_the_same_node(cfab_dir, demo, call):
    touched = []
    for spelling in ("src/api", "/src/api", "src/api/", "./src/api"):
        body = f"# api via {spelling}\n"
        code, env = call(cfab_dir, spelling, body)
        assert code == 0, env
        assert node_file(cfab_dir, "demo", "src/api").read_text() == body
        touched.append(env["post_cascade"]["files_touched"])
    assert all(t == touched[0] for t in touched)


@pytest.mark.parametrize("call", [update, refine])
def test_R2_T10_root_spellings_write_the_root_node(cfab_dir, demo, call):
    code_map = cfab_dir / "knowledge" / "projects" / "demo" / "code-map"
    for spelling in (".", "/", ""):
        body = f"# root via {spelling!r}\n"
        code, env = call(cfab_dir, spelling, body)
        assert code == 0, env
        assert (code_map / "index.md").read_text() == body
    assert sorted(p.name for p in code_map.iterdir() if p.is_file()) == ["index.md"]


@pytest.mark.parametrize("spelling", ["", "/", ".", "./"])
def test_R2_T11_prune_refuses_the_root_in_every_spelling(cfab_dir, home, spelling):
    complete_project(cfab_dir, home, files={"README.md": "x\n"})
    root = node_file(cfab_dir, "demo", ".")
    known = root.read_bytes()
    code, env = prune(cfab_dir, spelling)
    assert code == 1, env
    assert env["error"]["code"] == "VALIDATION_ERROR"
    assert "cannot prune the code-map root" in env["error"]["message"]
    assert env["error"]["details"]["source_path"] == spelling
    assert root.read_bytes() == known


def test_R2_T12_prune_with_dot_slash_uses_the_normalised_path(cfab_dir, demo):
    write_node(cfab_dir, "demo", ".", "# demo\n\n| Directory | Purpose |\n|---|---|\n"
               "| docs | Guides → [index](docs/index.md) |\n| src | Code → [index](src/index.md) |\n")
    assert any(f.startswith("code-map/docs/") for f in read_index_json(cfab_dir, "demo")["files"])
    code, env = prune(cfab_dir, "./docs/")
    assert code == 0, env
    assert not node_file(cfab_dir, "demo", "docs").exists()
    assert "docs/index.md" not in node_file(cfab_dir, "demo", ".").read_text()
    assert not any(f.startswith("code-map/docs/") for f in read_index_json(cfab_dir, "demo")["files"])
    statuses = env["post_cascade"]["statuses"]
    assert "docs" in statuses and "./docs/" not in statuses


def test_R2_T13_path_check_comes_before_the_not_indexed_guard(cfab_dir, home):
    repo = home / "demo"
    make_repo(repo, TREE)
    register(cfab_dir, repo)
    code, env = update(cfab_dir, "../x")
    assert code == 1 and env["error"]["details"]["reason"] == "invalid_path", env
    code, env = update(cfab_dir, "src")
    assert code == 1 and env["error"]["details"]["reason"] == "not_indexed", env
