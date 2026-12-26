"""The account roots and the prerequisite lookups of one setup run."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest


def _roots():
    from cfab_cli.setup.roots import resolve_roots

    return resolve_roots()


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    h = tmp_path / "h"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    return h


def test_R6_T1_plain_environment_gives_the_default_locations(home):
    roots = _roots()
    assert roots.home == home
    assert roots.store_path == home / ".cfab"
    assert roots.branches_root == home / ".cfab-branches"
    assert roots.claude_dir == home / ".claude"
    assert roots.codex_skills == home / ".agents" / "skills"
    assert roots.codex_home == home / ".codex"


def test_R6_T2_codex_home_names_the_codex_home(home, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "t" / "codex"))
    roots = _roots()
    assert roots.codex_home == tmp_path / "t" / "codex"
    assert roots.codex_skills == home / ".agents" / "skills"


def test_R6_T3_store_override_outside_home(home, tmp_path, monkeypatch):
    monkeypatch.setenv("CFAB_DIR", str(tmp_path / "t" / "vault" / "store"))
    roots = _roots()
    assert roots.store_path == tmp_path / "t" / "vault" / "store"
    assert roots.branches_root == tmp_path / "t" / "vault" / "store-branches"
    for path in (roots.store_path, roots.branches_root):
        assert path not in (home / ".cfab", home / ".cfab-branches")
        assert not path.is_relative_to(home)


def test_R6_T4_roots_follow_the_environment_at_call_time(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("HOME", str(a))
    import sys

    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            monkeypatch.delitem(sys.modules, name)
    import cfab_cli.config as config
    from cfab_cli.setup.roots import resolve_roots

    monkeypatch.setenv("HOME", str(b))
    roots = resolve_roots()
    for path in (roots.home, roots.store_path, roots.branches_root, roots.claude_dir, roots.codex_skills,
                 roots.codex_home):
        assert path.is_relative_to(b) and not path.is_relative_to(a)
    assert config.CFAB_DIR == a / ".cfab"


def test_R6_T5_setup_account_roots_are_under_tmp_path(setup_account, tmp_path):
    roots = setup_account.roots()
    for path in (roots.home, roots.store_path, roots.branches_root, roots.claude_dir, roots.codex_skills,
                 roots.codex_home):
        assert path.is_relative_to(tmp_path)


def test_R6_T6_setup_account_path_is_the_stub_directory_alone(setup_account, tmp_path):
    entries = os.environ["PATH"].split(os.pathsep)
    assert entries == [str(setup_account.stubs)]
    assert setup_account.stubs.is_relative_to(tmp_path)
    for name in ("claude", "codex", "git", "python3"):
        assert shutil.which(name) is None


def test_R6_T7_setup_account_scan_finds_nothing(setup_account):
    import cfab_cli.branchlib.mcp_notify as mcp_notify

    assert mcp_notify.find_mcp_processes() == []


def test_R6_T8_present_stubs_are_found(setup_account):
    from cfab_cli.setup.roots import prerequisites

    paths = {name: setup_account.add_stub(name) for name in ("claude", "codex", "git", "python3")}
    found = prerequisites()
    for name, path in paths.items():
        assert found[name] == {"present": True, "path": str(path)}


def test_R6_T9_no_stub_means_missing(setup_account):
    from cfab_cli.setup.roots import prerequisites

    assert all(not v["present"] and v["path"] is None for v in prerequisites().values())


def test_R6_T10_non_executable_codex_is_missing(setup_account):
    from cfab_cli.setup.roots import find_tool

    setup_account.add_stub("codex", mode=0o644)
    assert find_tool("codex") is None


def test_R6_T11_lookups_never_run_the_tools(setup_account):
    from cfab_cli.setup.roots import prerequisites

    for name in ("claude", "codex", "git", "python3"):
        setup_account.add_stub(name)
    prerequisites()
    for name in ("claude", "codex", "git", "python3"):
        assert setup_account.stub_log(name) == ""


@pytest.mark.parametrize("value, expected", [("", ".cfab"), ("~/x", "x")])
def test_R6_T12_every_reader_of_cfab_dir_agrees_with_setup(home, monkeypatch, value, expected):
    import importlib
    import sys

    monkeypatch.setenv("CFAB_DIR", value)
    for name in ("cfab_cli.config", "cfab_cli.search.config"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    config = importlib.import_module("cfab_cli.config")
    search_config = importlib.import_module("cfab_cli.search.config")
    assert _roots().store_path == home / expected
    assert config.CFAB_DIR == home / expected
    assert search_config.CFAB_DIR == home / expected
