"""The payload and the branch library travel inside the CLI package."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.conftest import build_small_payload

CLI_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = CLI_ROOT / "cfab_cli"
REPO_ROOT = CLI_ROOT.parents[1]
DEPLOY = CLI_ROOT.parent / "deploy"
LINKS = {
    "cfab_cli/payload/claude-agents": "../../../deploy/claude-agents",
    "cfab_cli/payload/claude-skills": "../../../deploy/claude-skills",
    "cfab_cli/payload/cfab": "../../../deploy/cfab",
    "cfab_cli/payload/codex": "../../../deploy/codex",
    "cfab_cli/payload/sessions": "../../../deploy/sessions",
    "cfab_cli/branchlib": "../../branch-lib/cfab_branch",
    "cfab_cli/sessionlib": "../../deploy/sessions/cfab_sessions",
}
SIBLING_DEPENDENCIES = [
    "click>=8.0",
    "rich>=13.0",
    "pydantic>=2.0",
    "pyzipper>=0.4.0",
    "onnxruntime>=1.19",
    "tokenizers>=0.15,<1",
    "numpy>=1.21.6",
]

T14_TREE = {
    "claude-agents/a.md": "a", "claude-agents/b.md": "b", "claude-agents/README.md": "r",
    "claude-skills/README.md": "r", "claude-skills/s1/SKILL.md": "s", "claude-skills/s1/ref/x.md": "x",
    "claude-skills/s2/notes.md": "n",
    "cfab/templates/t.md": "t", "cfab/guides/g.md": "g", "cfab/scripts/run.sh": "r",
    "cfab/CLAUDE.md": "c", "cfab/knowledge/projects.json": "{}", "cfab/planning/epics.json": "{}",
    "codex/deploy.py": "d",
}


def _payload():
    from cfab_cli.setup import payload

    return payload


def _in_git_tree() -> bool:
    return shutil.which("git") is not None and (REPO_ROOT / ".git").exists()


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _git_repo(root: Path) -> None:
    _git("init", "-q", cwd=root)
    _git("add", "-A", cwd=root)
    _git("-c", "user.email=t@example.com", "-c", "user.name=Test", "-c", "commit.gpgsign=false",
         "commit", "-q", "-m", "init", cwd=root)


def _rels(root: Path, files) -> list[str]:
    return [f.payload_path for f in files]


def _snapshot(root: Path) -> dict:
    return {str(p): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


def test_R5_T1_payload_entries_are_relative_links(tmp_path):
    for rel, text in list(LINKS.items())[:5]:
        path = CLI_ROOT / rel
        assert path.is_symlink(), rel
        assert os.readlink(path) == text


def test_R5_T2_branch_library_link(tmp_path):
    path = CLI_ROOT / "cfab_cli/branchlib"
    assert path.is_symlink()
    assert os.readlink(path) == "../../branch-lib/cfab_branch"


@pytest.mark.skipif(not _in_git_tree(), reason="not inside a git work tree")
def test_R5_T3_git_records_the_links_as_links():
    out = _git("ls-files", "-s", "--", *[f"cfab/cfab-cli/{r}" for r in LINKS], cwd=REPO_ROOT)
    modes = {line.split("\t")[1]: line.split()[0] for line in out.splitlines()}
    for rel in LINKS:
        assert modes.get(f"cfab/cfab-cli/{rel}") == "120000", rel


def test_R5_T4_payload_folder_is_not_a_package():
    assert not (PACKAGE / "payload" / "__init__.py").exists()
    assert not os.path.lexists(PACKAGE / "payload" / "__init__.py")


def test_R5_T5_locate_none_is_the_package_payload(tmp_path, monkeypatch):
    import cfab_cli

    monkeypatch.chdir(tmp_path)
    root = _payload().locate(None)
    assert root.resolve() == (Path(cfab_cli.__file__).parent / "payload").resolve()
    for name in ("claude-agents", "claude-skills", "cfab", "codex"):
        assert (root / name).resolve() == (DEPLOY / name).resolve()


def test_R5_T6_locate_explicit_never_looks_at_the_package(tmp_path, monkeypatch, small_payload):
    payload = _payload()
    monkeypatch.setattr(payload, "package_root", lambda: tmp_path / "does-not-exist")
    assert payload.locate(small_payload) == small_payload


def test_R5_T7_validate_accepts_the_small_payload(small_payload):
    _payload().validate(small_payload, explicit=True)


def test_R5_T8_validate_rejects_no_agent(small_payload):
    payload = _payload()
    for p in (small_payload / "claude-agents").glob("*.md"):
        if p.name != "README.md":
            p.unlink()
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(small_payload, explicit=True)
    assert failed.value.code == "VALIDATION_ERROR"
    assert "agent" in failed.value.message


def test_R5_T9_validate_rejects_no_skill_md(small_payload):
    payload = _payload()
    for p in (small_payload / "claude-skills").rglob("SKILL.md"):
        p.with_name("notes.md").write_text("n")
        p.unlink()
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(small_payload, explicit=True)
    assert failed.value.code == "VALIDATION_ERROR"
    assert "SKILL.md" in failed.value.message


@pytest.mark.parametrize("entry", ["templates", "guides", "scripts", "CLAUDE.md"])
def test_R5_T10_validate_rejects_a_missing_shared_entry(small_payload, entry):
    payload = _payload()
    target = small_payload / "cfab" / entry
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(small_payload, explicit=True)
    assert failed.value.code == "VALIDATION_ERROR"
    assert f"cfab/{entry}" in failed.value.message


def test_R5_T11_validate_rejects_missing_bookkeeping(small_payload):
    payload = _payload()
    (small_payload / "cfab/templates/factory/factory_bookkeeping/__main__.py").unlink()
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(small_payload, explicit=True)
    assert failed.value.code == "VALIDATION_ERROR"
    assert "factory_bookkeeping" in failed.value.message


def test_R5_T12_invalid_package_payload_is_an_integrity_error(small_payload, monkeypatch):
    payload = _payload()
    for p in (small_payload / "claude-agents").glob("*.md"):
        p.unlink()
    monkeypatch.setattr(payload, "locate", lambda explicit: small_payload)
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(payload.locate(None), explicit=False)
    assert failed.value.code == "INTEGRITY_ERROR"


def test_R5_T13_failed_validate_writes_nothing(small_payload):
    payload = _payload()
    (small_payload / "cfab/CLAUDE.md").unlink()
    home = Path(os.environ["HOME"])
    before = _snapshot(home), _snapshot(small_payload)
    with pytest.raises(payload.PayloadError):
        payload.validate(small_payload, explicit=True)
    assert (_snapshot(home), _snapshot(small_payload)) == before


def test_R5_T14_enumerate_yields_exactly_the_expected_files(tmp_path):
    root = build_small_payload(tmp_path / "p", T14_TREE)
    files = list(_payload().enumerate_files(root))
    assert [f.dest for f in files if f.kind == "agent"] == ["a.md", "b.md"]
    assert [f.dest for f in files if f.kind == "skill"] == ["s1/SKILL.md", "s1/ref/x.md"]
    assert [f.dest for f in files if f.kind == "shared"] == ["CLAUDE.md", "guides/g.md", "scripts/run.sh",
                                                             "templates/t.md"]
    assert len(files) == 8


def test_R5_T15_enumerate_skips_readmes_scaffold_data_codex_and_skill_less_dirs(tmp_path):
    root = build_small_payload(tmp_path / "p", T14_TREE)
    rels = _rels(root, _payload().enumerate_files(root))
    assert "claude-agents/README.md" not in rels and "claude-skills/README.md" not in rels
    for prefix in ("cfab/knowledge", "cfab/planning", "codex", "claude-skills/s2"):
        assert not any(r.startswith(prefix) for r in rels), prefix


def test_R5_T16_agent_in_a_subdirectory_is_not_yielded(tmp_path):
    root = build_small_payload(tmp_path / "p", {**T14_TREE, "claude-agents/old/c.md": "c"})
    agents = [f.dest for f in _payload().enumerate_files(root) if f.kind == "agent"]
    assert "old/c.md" not in agents and "c.md" not in agents


def test_R5_T17_order_is_stable_regardless_of_creation_order(tmp_path):
    first = build_small_payload(tmp_path / "one", T14_TREE)
    second = build_small_payload(tmp_path / "two", dict(reversed(list(T14_TREE.items()))))
    payload = _payload()
    runs = [_rels(r, payload.enumerate_files(r)) for r in (first, first, second, second)]
    assert runs[0] == runs[1] == runs[2] == runs[3]


def test_R5_T18_cache_files_are_never_yielded(tmp_path):
    root = build_small_payload(tmp_path / "p", {
        **T14_TREE,
        "cfab/templates/__pycache__/m.cpython-312.pyc": "c",
        "cfab/templates/x.pyc": "c",
        "cfab/templates/.pytest_cache/v/cache/lastfailed": "{}",
    })
    for rel in _rels(root, _payload().enumerate_files(root)):
        assert "__pycache__" not in rel and not rel.endswith(".pyc") and ".pytest_cache" not in rel


def test_R14_T1_real_payload_carries_the_index_skill_and_its_agents():
    payload = _payload()
    files = list(payload.enumerate_files(payload.locate(None)))
    skills = {f.dest.split("/", 1)[0] for f in files if f.kind == "skill"}
    agents = {Path(f.dest).stem for f in files if f.kind == "agent"}
    assert "cfab-index" in skills
    assert {"index-mapper", "index-finalizer"} <= agents


def test_R5_T19_real_payload_has_every_agent_and_skill():
    payload = _payload()
    files = list(payload.enumerate_files(payload.locate(None)))
    assert len([f for f in files if f.kind == "agent"]) == 21
    assert len({f.dest.split("/", 1)[0] for f in files if f.kind == "skill"}) == 8
    assert "templates/factory/factory_bookkeeping/__main__.py" in [f.dest for f in files if f.kind == "shared"]


@pytest.fixture
def checkout_payload(tmp_path):
    repo = tmp_path / "repo"
    build_small_payload(repo / "deploy")
    _git_repo(repo)
    return repo, repo / "deploy"


def test_R5_T20_payload_in_a_work_tree_is_a_checkout(checkout_payload):
    repo, root = checkout_payload
    ident = _payload().identity(root)
    assert ident["origin"] == "checkout"
    assert ident["commit"] == _git("rev-parse", "HEAD", cwd=repo).strip()
    assert len(ident["commit"]) == 40
    assert ident["dirty"] is False


def test_R5_T21_copy_outside_any_work_tree_is_a_package(small_payload):
    assert _payload().identity(small_payload)["origin"] == "package"


def test_R5_T22_package_identity_reads_build_json(small_payload):
    (small_payload / "BUILD.json").write_text('{"commit": "abc1234", "dirty": true, "built_at": "2026-11-14T00:00:00Z"}')
    ident = _payload().identity(small_payload)
    assert (ident["commit"], ident["dirty"]) == ("abc1234", True)


def test_R5_T23_package_without_build_json_has_null_commit(small_payload):
    ident = _payload().identity(small_payload)
    assert ident["commit"] is None and ident["dirty"] is None


def test_R5_T24_git_absent_gives_null_commit_and_dirty(checkout_payload, tmp_path, monkeypatch):
    _, root = checkout_payload
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    monkeypatch.setenv("PATH", str(stubs))
    ident = _payload().identity(root)
    assert ident["origin"] == "checkout"
    assert ident["commit"] is None and ident["dirty"] is None


def test_R5_T25_dirty_flag_sees_an_edit_behind_links(tmp_path):
    repo = tmp_path / "repo"
    build_small_payload(repo / "deploy")
    links = repo / "pkg" / "payload"
    links.mkdir(parents=True)
    for name in ("claude-agents", "claude-skills", "cfab", "codex"):
        (links / name).symlink_to(f"../../deploy/{name}")
    _git_repo(repo)
    agent = repo / "deploy" / "claude-agents" / "a.md"
    agent.write_bytes(agent.read_bytes()[:-1] + b"!")
    assert _payload().identity(links)["dirty"] is True


@pytest.mark.skipif(not _in_git_tree(), reason="not inside a git work tree")
def test_R5_T26_package_links_name_the_repository_head():
    payload = _payload()
    ident = payload.identity(payload.locate(None))
    assert ident["origin"] == "checkout"
    assert ident["commit"] == _git("rev-parse", "HEAD", cwd=REPO_ROOT).strip()


def test_R5_T27_digest_is_stable(small_payload):
    payload = _payload()
    first, second = payload.identity(small_payload)["digest"], payload.identity(small_payload)["digest"]
    assert first == second
    assert len(first) == 64 and all(c in "0123456789abcdef" for c in first)


def test_R5_T28_digest_changes_with_one_byte(small_payload):
    payload = _payload()
    before = payload.identity(small_payload)["digest"]
    guide = small_payload / "cfab/guides/g.md"
    guide.write_bytes(guide.read_bytes()[:-1] + b"?")
    assert payload.identity(small_payload)["digest"] != before


def test_R5_T29_digest_changes_with_an_added_file(small_payload):
    payload = _payload()
    before = payload.identity(small_payload)["digest"]
    (small_payload / "cfab/templates/new.md").write_text("n")
    assert payload.identity(small_payload)["digest"] != before


def test_R5_T30_digest_changes_with_a_rename(small_payload):
    payload = _payload()
    before = payload.identity(small_payload)["digest"]
    (small_payload / "cfab/templates/t.md").rename(small_payload / "cfab/templates/u.md")
    assert payload.identity(small_payload)["digest"] != before


def test_R5_T31_digest_covers_the_codex_sources(small_payload):
    payload = _payload()
    before = payload.identity(small_payload)["digest"]
    source = small_payload / "codex/deploy.py"
    source.write_bytes(source.read_bytes()[:-1] + b"#")
    assert payload.identity(small_payload)["digest"] != before


def test_R5_T32_caches_change_nothing(small_payload):
    payload = _payload()
    files = [f.payload_path for f in payload.enumerate_files(small_payload)]
    ident = payload.identity(small_payload)
    for where in ("cfab/templates/factory/factory_bookkeeping", "codex"):
        cache = small_payload / where / "__pycache__"
        cache.mkdir()
        (cache / "x.cpython-312.pyc").write_bytes(b"\x00cache")
    assert [f.payload_path for f in payload.enumerate_files(small_payload)] == files
    after = payload.identity(small_payload)
    assert after["file_count"] == ident["file_count"] == len(files)
    assert after["digest"] == ident["digest"]


def _pyproject() -> dict:
    return tomllib.loads((CLI_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_R5_T33_package_data_and_its_exclusions():
    tool = _pyproject()["tool"]["setuptools"]
    assert "payload/**/*" in tool["package-data"]["cfab_cli"]
    excluded = tool["exclude-package-data"]["cfab_cli"]
    assert all(p.startswith("payload/") for p in excluded)
    for needle in ("__pycache__", "*.pyc", ".pytest_cache"):
        assert any(needle in p for p in excluded), needle


def test_R5_T34_discovery_excludes_payload_and_models_and_dependencies_are_untouched():
    data = _pyproject()
    find = data["tool"]["setuptools"]["packages"]["find"]
    assert "cfab_cli.payload*" in find["exclude"]
    assert "cfab_cli.models*" in find["exclude"]
    assert not any("branchlib" in p for p in find["exclude"])
    assert data["project"]["dependencies"] == SIBLING_DEPENDENCIES


def test_R5_T35_nothing_deployed_is_dot_named(real_payload):
    payload = _payload()
    paths = [f.payload_path for f in payload.enumerate_files(real_payload)]
    paths += [p.relative_to(real_payload).as_posix() for p in payload.codex_sources(real_payload)]
    assert paths
    for rel in paths:
        assert not any(part.startswith(".") for part in rel.split("/")), rel


def test_R5_T36_import_returns_the_packaged_library():
    from cfab_cli.verbs.branch import _import_cfab_branch

    ops, registry = _import_cfab_branch()
    assert ops.__name__ == "cfab_cli.branchlib.operations"
    assert registry.__name__ == "cfab_cli.branchlib.registry"


def test_R5_T37_injected_library_is_ignored_and_sys_path_untouched(tmp_path, monkeypatch):
    fake = tmp_path / "injected" / "cfab_branch"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text("")
    (fake / "operations.py").write_text("FAKE = True\n")
    (fake / "registry.py").write_text("FAKE = True\n")
    monkeypatch.syspath_prepend(str(tmp_path / "injected"))
    for name in list(sys.modules):
        if name.startswith("cfab_branch"):
            monkeypatch.delitem(sys.modules, name)
    from cfab_cli.verbs.branch import _import_cfab_branch

    before = list(sys.path)
    ops, registry = _import_cfab_branch()
    assert ops.__name__.startswith("cfab_cli.branchlib")
    assert registry.__name__.startswith("cfab_cli.branchlib")
    assert sys.path == before
    source = (PACKAGE / "verbs" / "branch.py").read_text(encoding="utf-8")
    assert "sys.path.insert" not in source and "sys.path.append" not in source


@pytest.mark.skipif(not _in_git_tree(), reason="not inside a git work tree")
def test_R5_T38_build_json_is_ignored():
    proc = subprocess.run(["git", "check-ignore", "-q", "cfab/cfab-cli/cfab_cli/payload/BUILD.json"],
                          cwd=REPO_ROOT)
    assert proc.returncode == 0


def test_R5_T39_validate_reports_a_missing_skills_directory(edge_env):
    env = edge_env
    from cfab_cli.setup import payload

    import shutil

    shutil.rmtree(env.payload / "claude-skills")
    with pytest.raises(payload.PayloadError) as failed:
        payload.validate(env.payload, explicit=True)
    assert "SKILL.md" in failed.value.message


def test_R5_T40_git_that_cannot_run_gives_no_commit(edge_env, monkeypatch, tmp_path):
    env = edge_env
    from cfab_cli.setup import payload

    env.add_stub("git")
    (env.payload / ".git").mkdir()

    def broken(*args, **kwargs):
        raise OSError("exec failed")

    monkeypatch.setattr(subprocess, "run", broken)
    ident = payload.identity(env.payload)
    assert ident["origin"] == "checkout" and ident["commit"] is None


def test_R5_T41_pipeline_version_without_bookkeeping_is_none(edge_env):
    env = edge_env
    from cfab_cli.setup import payload

    (env.payload / "cfab/templates/factory/factory_bookkeeping/__main__.py").unlink()
    assert payload.pipeline_version(env.payload) is None
