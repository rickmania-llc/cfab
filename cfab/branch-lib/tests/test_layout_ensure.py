"""Creating the branch layout, and completing one that was started."""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

ENTRIES = ("templates", "guides", "scripts", "CLAUDE.md")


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
def lay(home, monkeypatch):
    module = _fresh("cfab_branch.layout")
    monkeypatch.setattr(module, "LOCK_WAIT_SECONDS", 1.0)
    return module


def _registry(root: Path, names: list[str], active: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "active_branch": active,
            "branches": [{"name": n, "created_at": "2026-01-01T00:00:00+00:00", "description": None} for n in names]}
    (root / "metadata.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _tree(root: Path, normalise_registry: bool = False) -> dict:
    found = {}
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        if path.name == ".branch-lock":
            continue
        if path.is_symlink():
            found[rel] = ("link", os.readlink(path).replace(str(root), "<root>"))
        elif path.is_file():
            body = path.read_bytes()
            if normalise_registry and path.name == "metadata.json":
                data = json.loads(body)
                for b in data["branches"]:
                    b["created_at"] = "*"
                body = json.dumps(data).encode()
            found[rel] = ("file", body)
        else:
            found[rel] = ("dir", None)
    return found


def _stat_tree(root: Path) -> dict:
    return {str(p): (p.lstat().st_mtime_ns, p.lstat().st_ino) for p in sorted(root.rglob("*"))
            if not p.is_dir() or p.is_symlink()}


def test_R3_T1_created_and_store_links_to_main(home, lay):
    assert lay.ensure_layout(lay.resolve_layout()) == "created"
    store = home / ".cfab"
    assert store.is_symlink()
    assert store.resolve() == (home / ".cfab-branches" / "main").resolve()


def test_R3_T2_main_holds_the_three_stubs(home, lay):
    lay.ensure_layout(lay.resolve_layout())
    main = home / ".cfab-branches" / "main"
    assert json.loads((main / "knowledge" / "projects.json").read_text()) == {"projects": []}
    assert json.loads((main / "knowledge" / "integrations" / "index.json").read_text()) == {"integrations": []}
    assert json.loads((main / "planning" / "epics.json").read_text()) == {"version": "1.0", "epics": []}


def test_R3_T3_main_holds_four_relative_shared_links(home, lay):
    lay.ensure_layout(lay.resolve_layout())
    main = home / ".cfab-branches" / "main"
    for entry in ENTRIES:
        assert (main / entry).is_symlink()
        assert os.readlink(main / entry) == f"../_shared/{entry}"


def test_R3_T4_links_exist_before_the_shared_entries(home, lay):
    lay.ensure_layout(lay.resolve_layout())
    main = home / ".cfab-branches" / "main"
    for entry in ENTRIES:
        assert os.path.lexists(main / entry)
    assert not (home / ".cfab-branches" / "_shared" / "templates").exists()


def test_R3_T5_registry_lists_main_only_and_active(home, lay):
    lay.ensure_layout(lay.resolve_layout())
    root = home / ".cfab-branches"
    data = json.loads((root / "metadata.json").read_text())
    assert [b["name"] for b in data["branches"]] == ["main"]
    assert data["active_branch"] == "main"
    for path in (root, root / "_shared", root / "_setup"):
        assert path.is_dir()


def test_R3_T6_second_run_is_unchanged(home, lay):
    layout = lay.resolve_layout()
    assert lay.ensure_layout(layout) == "created"
    before = _stat_tree(home)
    assert lay.ensure_layout(layout) == "unchanged"
    assert _stat_tree(home) == before


@pytest.mark.parametrize("step", range(1, 9))
def test_R3_T7_interrupted_after_each_step_ends_like_an_uninterrupted_run(tmp_path, monkeypatch, step):
    reference_home = tmp_path / "ref"
    reference_home.mkdir()
    monkeypatch.setenv("HOME", str(reference_home))
    monkeypatch.delenv("CFAB_DIR", raising=False)
    lay = _fresh("cfab_branch.layout")
    lay.ensure_layout(lay.resolve_layout())
    expected = _tree(reference_home, normalise_registry=True)

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    lay = _fresh("cfab_branch.layout")
    name = lay._STEP_NAMES[step - 1]

    def stop(_layout):
        raise RuntimeError("stop")

    with monkeypatch.context() as m:
        m.setattr(lay, name, stop)
        with pytest.raises(RuntimeError):
            lay.ensure_layout(lay.resolve_layout())
    lay.ensure_layout(lay.resolve_layout())
    assert _tree(home, normalise_registry=True) == expected


def test_R3_T8_existing_projects_json_is_kept(home, lay):
    knowledge = home / ".cfab-branches" / "main" / "knowledge"
    knowledge.mkdir(parents=True)
    (knowledge / "projects.json").write_text(json.dumps({"projects": [{"id": "p1"}]}))
    lay.ensure_layout(lay.resolve_layout())
    assert json.loads((knowledge / "projects.json").read_text()) == {"projects": [{"id": "p1"}]}
    assert (knowledge / "integrations" / "index.json").is_file()
    assert (home / ".cfab-branches" / "main" / "planning" / "epics.json").is_file()


def test_R3_T9_scaffold_writes_only_missing_stubs(home, tmp_path):
    operations = _fresh("cfab_branch.operations")
    branch = tmp_path / "branch"
    (branch / "planning").mkdir(parents=True)
    epics = branch / "planning" / "epics.json"
    epics.write_text(json.dumps({"version": "1.0", "epics": [{"slug": "e1"}]}))
    os.utime(epics, ns=(1_000_000_000, 1_000_000_000))
    operations._create_empty_scaffold(branch)
    assert json.loads(epics.read_text()) == {"version": "1.0", "epics": [{"slug": "e1"}]}
    assert epics.stat().st_mtime_ns == 1_000_000_000
    assert json.loads((branch / "knowledge" / "projects.json").read_text()) == {"projects": []}


def test_R3_T10_real_templates_moves_into_empty_shared_area(home, lay):
    main = home / ".cfab-branches" / "main"
    (main / "templates").mkdir(parents=True)
    (main / "templates" / "x.md").write_text("abc")
    lay.ensure_layout(lay.resolve_layout())
    assert (home / ".cfab-branches" / "_shared" / "templates" / "x.md").read_text() == "abc"
    assert os.readlink(main / "templates") == "../_shared/templates"


def test_R3_T11_real_templates_beside_shared_goes_to_backups(home, lay):
    root = home / ".cfab-branches"
    (root / "main" / "templates").mkdir(parents=True)
    (root / "main" / "templates" / "x.md").write_text("mine")
    (root / "_shared" / "templates").mkdir(parents=True)
    (root / "_shared" / "templates" / "x.md").write_text("shared")
    lay.ensure_layout(lay.resolve_layout())
    backups = [p for p in (root / "_setup" / "backups").rglob("x.md") if str(p).endswith("templates/x.md")]
    assert [p.read_text() for p in backups] == ["mine"]
    assert (root / "_shared" / "templates" / "x.md").read_text() == "shared"
    assert os.readlink(root / "main" / "templates") == "../_shared/templates"


def test_R3_T12_shared_entries_are_moved_never_deleted(home, lay):
    root = home / ".cfab-branches"
    (root / "main" / "guides").mkdir(parents=True)
    (root / "main" / "guides" / "g.md").write_text("g")
    (root / "main" / "CLAUDE.md").write_text("c")
    (root / "_shared" / "guides").mkdir(parents=True)
    lay.ensure_layout(lay.resolve_layout())
    contents = [p.read_text() for base in (root / "_shared", root / "_setup")
                for p in base.rglob("*") if p.is_file() and not p.is_symlink()]
    assert "g" in contents and "c" in contents


def test_R3_T13_complete_layout_with_other_active_branch_gets_only_its_link(home, lay):
    root = home / ".cfab-branches"
    lay.ensure_layout(lay.resolve_layout())
    (home / ".cfab").unlink()
    (root / "feature-x").mkdir()
    lay_mod = sys.modules["cfab_branch.paths"]
    lay_mod.create_shared_symlinks(root / "feature-x")
    _registry(root, ["main", "feature-x"], "feature-x")
    before = (root / "metadata.json").read_bytes()
    assert lay.ensure_layout(lay.resolve_layout()) == "completed"
    assert (home / ".cfab").resolve() == (root / "feature-x").resolve()
    assert (root / "metadata.json").read_bytes() == before


def test_R3_T14_no_main_when_registry_names_branches(home, lay):
    root = home / ".cfab-branches"
    _registry(root, ["feature-x"], "feature-x")
    (root / "feature-x").mkdir()
    lay.ensure_layout(lay.resolve_layout())
    assert not (root / "main").exists()


def test_R3_T15_interrupted_layout_is_completed_and_marker_removed(home, lay):
    root = home / ".cfab-branches"
    (root / "main").mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / "_setup" / "migration.json").write_text("{}")
    (home / ".cfab").symlink_to(root / "main")
    layout = lay.resolve_layout()
    assert layout.state == "interrupted"
    assert lay.ensure_layout(layout) == "completed"
    assert json.loads((root / "metadata.json").read_text())["active_branch"] == "main"
    assert not (root / "_setup" / "migration.json").exists()


def test_R3_T16_existing_store_link_is_never_replaced(home, lay):
    root = home / ".cfab-branches"
    (root / "main").mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / "_setup" / "migration.json").write_text("{}")
    text = str(root / "main")
    (home / ".cfab").symlink_to(text)
    inode = (home / ".cfab").lstat().st_ino
    lay.ensure_layout(lay.resolve_layout())
    assert os.readlink(home / ".cfab") == text
    assert (home / ".cfab").lstat().st_ino == inode


def _hold_lock(lock_file: Path) -> None:
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text(json.dumps({"pid": os.getpid(), "operation": "test", "acquired_at": "now"}))


def test_R3_T17_second_caller_waits_then_reports_unchanged(home, lay, monkeypatch):
    layout = lay.resolve_layout()
    lay.ensure_layout(layout)
    monkeypatch.setattr(lay, "LOCK_WAIT_SECONDS", 2.0)
    _hold_lock(layout.lock_file)
    timer = threading.Timer(0.2, layout.lock_file.unlink)
    timer.start()
    started = time.monotonic()
    try:
        assert lay.ensure_layout(layout) == "unchanged"
    finally:
        timer.join()
    assert time.monotonic() - started >= 0.2


def test_R3_T18_lock_held_past_the_wait_raises_and_creates_nothing(home, lay, monkeypatch):
    layout = lay.resolve_layout()
    monkeypatch.setattr(lay, "LOCK_WAIT_SECONDS", 0.2)
    _hold_lock(layout.lock_file)
    with pytest.raises(TimeoutError):
        lay.ensure_layout(layout)
    root = home / ".cfab-branches"
    assert not (root / "main").exists()
    assert not (root / "metadata.json").exists()
    assert not os.path.lexists(home / ".cfab")


def test_R3_T19_correct_link_is_left_alone(home, tmp_path):
    paths = _fresh("cfab_branch.paths")
    branch = tmp_path / "b"
    branch.mkdir()
    os.symlink("../_shared/templates", branch / "templates")
    st = (branch / "templates").lstat()
    paths.create_shared_symlinks(branch)
    after = (branch / "templates").lstat()
    assert (after.st_ino, after.st_mtime_ns) == (st.st_ino, st.st_mtime_ns)


def test_R3_T20_correct_dangling_links_do_not_raise(home, tmp_path):
    paths = _fresh("cfab_branch.paths")
    (tmp_path / "_shared").mkdir()
    branch = tmp_path / "b"
    branch.mkdir()
    for entry in ENTRIES:
        os.symlink(f"../_shared/{entry}", branch / entry)
    before = {e: (branch / e).lstat().st_ino for e in ENTRIES}
    paths.create_shared_symlinks(branch)
    assert {e: (branch / e).lstat().st_ino for e in ENTRIES} == before


def test_R3_T21_branch_state_changes_nothing(home, lay):
    root = home / ".cfab-branches"
    lay.ensure_layout(lay.resolve_layout())
    (root / "dev").mkdir()
    sys.modules["cfab_branch.paths"].create_shared_symlinks(root / "dev")
    (root / "dev" / "note.txt").write_text("d")
    _registry(root, ["main", "dev"], "dev")
    (home / ".cfab").unlink()
    (home / ".cfab").symlink_to(root / "dev")
    layout = lay.resolve_layout()
    assert layout.state == "branch"
    before = _tree(root), _stat_tree(root)
    assert lay.ensure_layout(layout) == "unchanged"
    assert (_tree(root), _stat_tree(root)) == before


def test_R3_T22_uses_its_own_layout_paths(tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("HOME", str(a))
    monkeypatch.delenv("CFAB_DIR", raising=False)
    lay = _fresh("cfab_branch.layout")
    import cfab_branch.config  # noqa: F401
    seen: list[Path] = []
    from cfab_branch import lock as lock_mod

    original = lock_mod.BranchLock._acquire

    def record(self):
        seen.append(self.lock_path)
        return original(self)

    monkeypatch.setattr(lock_mod.BranchLock, "_acquire", record)
    lay.ensure_layout(lay.resolve_layout(b / "store"))
    assert (b / "store-branches" / "metadata.json").is_file()
    assert seen == [b / "store-branches" / ".branch-lock"]
    assert list(a.iterdir()) == []
