"""The one layout rule: where a store's branches root is, and which state the store is in."""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest


def _fresh(name: str):
    for mod in list(sys.modules):
        if mod.startswith("cfab_branch"):
            del sys.modules[mod]
    return importlib.import_module(name)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CFAB_DIR", raising=False)
    return h


@pytest.fixture
def layout_mod(home):
    return _fresh("cfab_branch.layout")


def _registry(root: Path, names: list[str], active: str | None = None) -> None:
    root.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "active_branch": active or names[0],
            "branches": [{"name": n, "created_at": "2026-01-01T00:00:00+00:00", "description": None} for n in names]}
    (root / "metadata.json").write_text(json.dumps(data), encoding="utf-8")
    for n in names:
        (root / n).mkdir(exist_ok=True)


def _snapshot(root: Path) -> dict:
    found = {}
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        body = path.read_bytes() if path.is_file() and not path.is_symlink() else os.readlink(path) if path.is_symlink() else None
        found[str(path)] = (st.st_mtime_ns, body)
    return found


def test_R2_T1_default_layout_names_store_and_sibling(home, layout_mod):
    layout = layout_mod.resolve_layout()
    assert layout.store_path == home / ".cfab"
    assert layout.branches_root == home / ".cfab-branches"
    assert layout.shared_dir == home / ".cfab-branches" / "_shared"
    assert layout.registry_file == home / ".cfab-branches" / "metadata.json"
    assert layout.lock_file == home / ".cfab-branches" / ".branch-lock"
    assert layout.setup_dir == home / ".cfab-branches" / "_setup"


def test_R2_T2_constants_are_todays_values_when_unset(home):
    config = _fresh("cfab_branch.config")
    assert config.CFAB_SYMLINK == home / ".cfab"
    assert config.BRANCHES_ROOT == home / ".cfab-branches"
    assert config.SHARED_DIR == home / ".cfab-branches" / "_shared"
    assert config.METADATA_FILE == home / ".cfab-branches" / "metadata.json"
    assert config.LOCK_FILE == home / ".cfab-branches" / ".branch-lock"


def test_R2_T3_store_override_gives_its_own_sibling(home, tmp_path, monkeypatch, layout_mod):
    store = tmp_path / "t" / "elsewhere" / "store"
    monkeypatch.setenv("CFAB_DIR", str(store))
    layout = layout_mod.resolve_layout()
    assert layout.branches_root == tmp_path / "t" / "elsewhere" / "store-branches"
    for path in (layout.store_path, layout.branches_root, layout.shared_dir, layout.registry_file,
                 layout.lock_file, layout.setup_dir):
        assert not path.is_relative_to(home)


def test_R2_T4_constants_follow_the_override(home, tmp_path, monkeypatch):
    store = tmp_path / "t" / "elsewhere" / "store"
    monkeypatch.setenv("CFAB_DIR", str(store))
    config = _fresh("cfab_branch.config")
    assert config.CFAB_SYMLINK == store
    assert config.BRANCHES_ROOT == tmp_path / "t" / "elsewhere" / "store-branches"
    for path in (config.CFAB_SYMLINK, config.BRANCHES_ROOT, config.SHARED_DIR, config.METADATA_FILE,
                 config.LOCK_FILE):
        assert not path.is_relative_to(home)


def test_R2_T5_empty_override_is_unset(home, monkeypatch):
    monkeypatch.setenv("CFAB_DIR", "")
    config = _fresh("cfab_branch.config")
    assert config.CFAB_SYMLINK == home / ".cfab"
    assert config.BRANCHES_ROOT == home / ".cfab-branches"


def test_R2_T6_store_path_is_absolute_and_links_are_kept(home, layout_mod):
    (home / "real").mkdir()
    (home / ".cfab").symlink_to(home / "real")
    layout = layout_mod.resolve_layout("~/.cfab")
    assert layout.store_path == home / ".cfab"
    assert layout.store_path.is_absolute()


def test_R2_T7_absent_with_nothing(home, layout_mod):
    layout = layout_mod.resolve_layout()
    assert layout.state == "absent"
    assert layout.branches_root == home / ".cfab-branches"


def test_R2_T8_absent_with_empty_sibling(home, layout_mod):
    (home / ".cfab-branches").mkdir()
    assert layout_mod.resolve_layout().state == "absent"


def test_R2_T9_absent_with_setup_folder_and_lock_only(home, layout_mod):
    (home / ".cfab-branches" / "_setup").mkdir(parents=True)
    (home / ".cfab-branches" / ".branch-lock").write_text("{}", encoding="utf-8")
    assert layout_mod.resolve_layout().state == "absent"


def test_R2_T10_plain_with_content(home, layout_mod):
    (home / ".cfab" / "knowledge").mkdir(parents=True)
    (home / ".cfab" / "knowledge" / "projects.json").write_text("{}", encoding="utf-8")
    layout = layout_mod.resolve_layout()
    assert layout.state == "plain"
    assert layout.branches_root == home / ".cfab-branches"


def test_R2_T11_plain_when_empty(home, layout_mod):
    (home / ".cfab").mkdir()
    assert layout_mod.resolve_layout().state == "plain"


def test_R2_T12_plain_beside_leftover_migration_marker(home, layout_mod):
    (home / ".cfab").mkdir()
    (home / ".cfab-branches" / "_setup").mkdir(parents=True)
    (home / ".cfab-branches" / "_setup" / "migration.json").write_text("{}", encoding="utf-8")
    assert layout_mod.resolve_layout().state == "plain"


def test_R2_T13_branch_through_link_takes_target_parent(home, tmp_path, layout_mod):
    vault = tmp_path / "t" / "vault"
    _registry(vault, ["main"])
    (home / ".cfab").symlink_to(vault / "main")
    layout = layout_mod.resolve_layout()
    assert layout.state == "branch"
    assert layout.branches_root == vault


def test_R2_T14_branch_directory_addressed_directly(home, tmp_path, monkeypatch, layout_mod):
    vault = tmp_path / "t" / "vault"
    _registry(vault, ["main", "dev"])
    monkeypatch.setenv("CFAB_DIR", str(vault / "dev"))
    layout = layout_mod.resolve_layout()
    assert layout.state == "branch"
    assert layout.branches_root == vault


def test_R2_T15_constants_for_a_direct_branch_directory(home, tmp_path, monkeypatch):
    vault = tmp_path / "t" / "vault"
    _registry(vault, ["dev"])
    monkeypatch.setenv("CFAB_DIR", str(vault / "dev"))
    config = _fresh("cfab_branch.config")
    assert config.BRANCHES_ROOT == vault
    assert config.METADATA_FILE == vault / "metadata.json"
    assert config.BRANCHES_ROOT != vault / "dev-branches"


def test_R2_T16_interrupted_link_with_marker_and_no_registry(home, layout_mod):
    root = home / ".cfab-branches"
    (root / "main").mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / "_setup" / "migration.json").write_text("{}", encoding="utf-8")
    (home / ".cfab").symlink_to(root / "main")
    layout = layout_mod.resolve_layout()
    assert layout.state == "interrupted"
    assert layout.branches_root == root


def test_R2_T17_interrupted_missing_store_beside_main(home, layout_mod):
    (home / ".cfab-branches" / "main").mkdir(parents=True)
    assert layout_mod.resolve_layout().state == "interrupted"


def test_R2_T18_interrupted_missing_store_beside_complete_layout(home, layout_mod):
    root = home / ".cfab-branches"
    _registry(root, ["main"])
    (root / "_shared").mkdir()
    assert layout_mod.resolve_layout().state == "interrupted"


def test_R2_T19_unsupported_dangling_link(home, layout_mod):
    (home / ".cfab").symlink_to(home / "gone")
    layout = layout_mod.resolve_layout()
    assert layout.state == "unsupported"
    assert isinstance(layout.reason, str) and layout.reason


def test_R2_T20_unsupported_link_outside_any_registry(home, tmp_path, layout_mod):
    (tmp_path / "t" / "loose").mkdir(parents=True)
    (home / ".cfab").symlink_to(tmp_path / "t" / "loose")
    assert layout_mod.resolve_layout().state == "unsupported"


def test_R2_T21_unsupported_link_to_unlisted_directory(home, tmp_path, layout_mod):
    vault = tmp_path / "t" / "vault"
    _registry(vault, ["main"])
    (vault / "other").mkdir()
    (home / ".cfab").symlink_to(vault / "other")
    assert layout_mod.resolve_layout().state == "unsupported"


def test_R2_T22_unsupported_regular_file(home, layout_mod):
    (home / ".cfab").write_text("x", encoding="utf-8")
    assert layout_mod.resolve_layout().state == "unsupported"


def test_R2_T23_unsupported_plain_beside_claimed_sibling(home, layout_mod):
    (home / ".cfab").mkdir()
    (home / ".cfab-branches" / "main").mkdir(parents=True)
    assert layout_mod.resolve_layout().state == "unsupported"


def test_F14_plain_beside_shared_only_sibling_is_plain(home, layout_mod):
    root = home / ".cfab-branches"
    (home / ".cfab").mkdir()
    (root / "_shared" / "templates").mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / ".branch-lock").write_text("", encoding="utf-8")
    assert layout_mod.resolve_layout().state == "plain"


def test_F14_absent_store_beside_shared_only_sibling_is_absent(home, layout_mod):
    (home / ".cfab-branches" / "_shared").mkdir(parents=True)
    assert layout_mod.resolve_layout().state == "absent"


@pytest.mark.parametrize("shape", ["file", "link"])
def test_F14_shared_that_is_not_a_directory_still_claims_the_sibling(home, tmp_path, layout_mod, shape):
    root = home / ".cfab-branches"
    (home / ".cfab").mkdir()
    root.mkdir()
    if shape == "file":
        (root / "_shared").write_text("x", encoding="utf-8")
    else:
        (tmp_path / "elsewhere").mkdir()
        (root / "_shared").symlink_to(tmp_path / "elsewhere")
    assert layout_mod.resolve_layout().state == "unsupported"


def test_R2_T24_unsupported_unparseable_registry(home, tmp_path, layout_mod):
    vault = tmp_path / "t" / "vault"
    (vault / "main").mkdir(parents=True)
    (vault / "metadata.json").write_text("{not json", encoding="utf-8")
    (home / ".cfab").symlink_to(vault / "main")
    assert layout_mod.resolve_layout().state == "unsupported"


def _fixtures(home: Path, tmp: Path):
    def link(target):
        (home / ".cfab").symlink_to(target)

    def t13():
        _registry(tmp / "vault", ["main"]); link(tmp / "vault" / "main")

    def t16():
        r = home / ".cfab-branches"; (r / "main").mkdir(parents=True); (r / "_setup").mkdir()
        (r / "_setup" / "migration.json").write_text("{}"); link(r / "main")

    def t24():
        (tmp / "vault" / "main").mkdir(parents=True); (tmp / "vault" / "metadata.json").write_text("{x")
        link(tmp / "vault" / "main")

    return [
        lambda: None,
        lambda: (home / ".cfab-branches").mkdir(),
        lambda: (home / ".cfab").mkdir(),
        t13, t16,
        lambda: (home / ".cfab-branches" / "main").mkdir(parents=True),
        lambda: link(home / "gone"),
        lambda: (home / ".cfab").write_text("x"),
        lambda: ((home / ".cfab").mkdir(), (home / ".cfab-branches" / "main").mkdir(parents=True)),
        t24,
    ]


def test_R2_T25_resolve_layout_writes_nothing(home, tmp_path, layout_mod):
    import shutil

    for index, build in enumerate(_fixtures(home, tmp_path / "t")):
        for path in (home, tmp_path / "t"):
            shutil.rmtree(path, ignore_errors=True)
            path.mkdir()
        build()
        before = _snapshot(tmp_path)
        layout_mod.resolve_layout()
        assert _snapshot(tmp_path) == before, index


def test_R2_T26_not_initialized_message_names_cfab_setup(home):
    registry = _fresh("cfab_branch.registry")
    message = str(registry.BranchNotInitializedError())
    assert "cfab setup" in message
    assert "cfab-branch init" not in message


def test_R2_T27_branch_env_ignores_a_launching_store_override(tmp_path, monkeypatch, request):
    monkeypatch.setenv("CFAB_DIR", "/srv/x/store")
    env = request.getfixturevalue("branch_env")
    config = env.config
    for path in (config.CFAB_SYMLINK, config.BRANCHES_ROOT, config.SHARED_DIR, config.METADATA_FILE,
                 config.LOCK_FILE):
        assert path.is_relative_to(env.tmp_path)
        assert not str(path).startswith("/srv/x")


def test_R2_T28_layout_elsewhere_names_nothing_under_the_import_home(tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("HOME", str(a))
    monkeypatch.delenv("CFAB_DIR", raising=False)
    _fresh("cfab_branch")
    from cfab_branch.layout import resolve_layout

    layout = resolve_layout(b / "store")
    for path in (layout.store_path, layout.branches_root, layout.shared_dir, layout.registry_file,
                 layout.lock_file, layout.setup_dir):
        assert not path.is_relative_to(a)


def test_R2_T29_config_imports_first_without_a_cycle(home):
    _fresh("cfab_branch.config")
    for name in ("cfab_branch.layout", "cfab_branch.lock", "cfab_branch.registry"):
        assert importlib.import_module(name)


@pytest.mark.parametrize("body", ['["main"]', '{"branches": null}', '{"branches": ["main"]}',
                                  '{"branches": [{"name": 1}]}', '{"active_branch": 3, "branches": []}'])
def test_R2_T31_wrong_shape_registry_is_unsupported_wherever_it_sits(home, tmp_path, layout_mod, body):
    vault = tmp_path / "t" / "vault"
    (vault / "main").mkdir(parents=True)
    (vault / "metadata.json").write_text(body, encoding="utf-8")
    (home / ".cfab").symlink_to(vault / "main")
    assert layout_mod.resolve_layout().state == "unsupported"
    (home / ".cfab").unlink()
    sibling = home / ".cfab-branches"
    sibling.mkdir()
    (sibling / "metadata.json").write_text(body, encoding="utf-8")
    layout = layout_mod.resolve_layout()
    assert layout.state == "unsupported"
    assert layout_mod.registry_view(layout) is None
