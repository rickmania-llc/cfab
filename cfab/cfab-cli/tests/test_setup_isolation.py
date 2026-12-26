"""No test of this suite can reach the real home, store or agent-client directories."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from tests import conftest

CLI_ROOT = Path(__file__).resolve().parents[1]
FENCE_FILE = CLI_ROOT.parent / "branch-lib" / "tests" / "account_fence.py"

# Read while pytest collects, after the conftest redirected the process.
COLLECTED_HOME_ENV = os.environ["HOME"]
COLLECTED_HOME_EXPANDED = os.path.expanduser("~")


def _run_inner(tmp_path: Path, body: str, env_overrides: dict[str, str | None] | None = None,
               extra_files: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run a test file in a fresh pytest that loads this suite's conftest as a plugin."""
    inner_dir = tmp_path / "inner"
    inner_dir.mkdir()
    (inner_dir / "test_inner.py").write_text(textwrap.dedent(body), encoding="utf-8")
    for name, text in (extra_files or {}).items():
        (inner_dir / name).write_text(textwrap.dedent(text), encoding="utf-8")
    env = dict(os.environ)
    for key, value in (env_overrides or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(inner_dir / "test_inner.py"), "-q", "-p", "tests.conftest",
         "-p", "no:cacheprovider", "--basetemp", str(tmp_path / "inner-tmp")],
        cwd=str(CLI_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )


def _snapshot(root: Path) -> dict:
    found = {}
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        content = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        found[str(path.relative_to(root))] = (st.st_mode, st.st_mtime_ns, content)
    return found


@pytest.fixture
def stand_in(tmp_path: Path):
    """A stand-in protected root under tmp_path, seeded before it is protected."""
    root = tmp_path / "standin"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_text("x", encoding="utf-8")
    (root / "a.txt").chmod(0o644)
    (root / "sub" / "c.txt").write_text("c", encoding="utf-8")
    (tmp_path / "free").mkdir()
    before = _snapshot(root)
    with conftest.ACCOUNT_FENCE.stand_in(root):
        yield root
    assert _snapshot(root) == before


def _tmp_root() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def test_R1_T1_home_is_its_own_directory_under_tmp_path(tmp_path):
    home = os.environ["HOME"]
    assert os.path.expanduser("~") == home
    assert Path(home).resolve().is_relative_to(tmp_path.resolve())
    assert home != conftest.ACCOUNT_FENCE.recorded["home_env"]


def test_R1_T2_overrides_are_unset_even_when_launched_with_them(tmp_path):
    proc = _run_inner(tmp_path, """
        import os

        def test_inner():
            for key in ("CFAB_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
                assert key not in os.environ, key
    """, {"CFAB_DIR": "/srv/x/store", "CODEX_HOME": "/srv/x/codex", "CLAUDE_CONFIG_DIR": "/srv/x/claude"})
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R1_T3_recorded_home_is_the_launching_home(tmp_path):
    launch = tmp_path / "launch-home"
    launch.mkdir()
    proc = _run_inner(tmp_path, f"""
        import os
        from tests import conftest

        def test_inner():
            assert conftest.LAUNCH_HOME == {str(launch)!r}
            assert os.environ["HOME"] != {str(launch)!r}
    """, {"HOME": str(launch)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not Path(conftest.LAUNCH_HOME).resolve().is_relative_to(_tmp_root())
    assert conftest.LAUNCH_HOME == conftest.ACCOUNT_FENCE.recorded["home_env"]


def test_R1_T4_user_base_is_the_launching_one_and_a_child_imports_click():
    recorded = conftest.ACCOUNT_FENCE.recorded["user_base"]
    assert recorded
    assert os.environ["PYTHONUSERBASE"] == recorded
    proc = subprocess.run([sys.executable, "-c", "import click"], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_R1_T5_child_inherits_throwaway_home_and_no_store_override(tmp_path):
    code = "import os; print(os.environ['HOME']); print('CFAB_DIR' in os.environ)"
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    home, has_store = proc.stdout.splitlines()
    assert home == os.environ["HOME"]
    assert Path(home).resolve().is_relative_to(tmp_path.resolve())
    assert has_store == "False"


def test_R1_T6_module_level_values_read_during_collection_are_throwaway():
    launch = conftest.ACCOUNT_FENCE.recorded["home_env"]
    for value in (COLLECTED_HOME_ENV, COLLECTED_HOME_EXPANDED):
        assert Path(value).resolve().is_relative_to(_tmp_root())
        assert value != launch


def test_R1_T7_modules_imported_before_install_are_dropped(tmp_path):
    home = tmp_path / "child-home"
    home.mkdir()
    script = textwrap.dedent(f"""
        import importlib.util, os, sys
        from pathlib import Path
        import cfab_cli.config
        spec = importlib.util.spec_from_file_location("cfab_account_fence", {str(FENCE_FILE)!r})
        fence = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fence)
        fence.install()
        left = [n for n in sys.modules if n.startswith(("cfab_cli", "cfab_branch"))]
        assert left == [], left
        import cfab_cli.config as config
        assert config.CFAB_DIR == Path(os.environ["HOME"]) / ".cfab", config.CFAB_DIR
        assert os.environ["HOME"] != {str(home)!r}
        print("ok")
    """)
    env = dict(os.environ, HOME=str(home))
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "ok"


def test_R1_T8_protected_roots_hold_the_five_names_written_and_resolved(tmp_path):
    real = tmp_path / "real-home"
    real.mkdir()
    for name in (".cfab", ".cfab-branches", ".claude", ".agents", ".codex"):
        (real / name).mkdir()
    linked = tmp_path / "linked-home"
    linked.symlink_to(real)
    fence = conftest._FENCE_MODULE.AccountFence.from_environment({"HOME": str(linked)}, pwd_home=str(linked))
    roots = fence.protected_roots
    for name in (".cfab", ".cfab-branches", ".claude", ".agents", ".codex"):
        assert str(linked / name) in roots
        assert str((real / name).resolve()) in roots


def test_R1_T9_recorded_store_codex_and_claude_overrides_are_protected():
    env = {"HOME": "/srv/x/home", "CFAB_DIR": "/srv/x/store", "CODEX_HOME": "/srv/x/codex",
           "CLAUDE_CONFIG_DIR": "/srv/x/claude"}
    fence = conftest._FENCE_MODULE.AccountFence.from_environment(env, pwd_home="/srv/x/home")
    for root in ("/srv/x/store", "/srv/x/store-branches", "/srv/x/codex", "/srv/x/claude"):
        assert root in fence.protected_roots


def test_R1_T10_open_for_reading_raises(stand_in):
    with pytest.raises(PermissionError):
        with open(stand_in / "a.txt", encoding="utf-8") as handle:
            pytest.fail(f"read {handle.read()!r}")


def test_R1_T11_open_for_writing_and_appending_raise(stand_in):
    with pytest.raises(PermissionError):
        open(stand_in / "a.txt", "w")
    with pytest.raises(PermissionError):
        open(stand_in / "new.txt", "a")
    assert not (stand_in / "new.txt").exists()


def test_R1_T12_listing_raises(stand_in):
    with pytest.raises(PermissionError):
        os.listdir(stand_in)
    with pytest.raises(PermissionError):
        os.scandir(stand_in)


def test_R1_T13_mkdir_raises_and_creates_nothing(stand_in):
    with pytest.raises(PermissionError):
        os.mkdir(stand_in / "newdir")
    assert not (stand_in / "newdir").exists()


def test_R1_T14_rename_into_or_out_of_root_raises(stand_in, tmp_path):
    free_b = tmp_path / "free" / "b.txt"
    free_b.write_text("b", encoding="utf-8")
    with pytest.raises(PermissionError):
        os.rename(free_b, stand_in / "b.txt")
    with pytest.raises(PermissionError):
        os.rename(stand_in / "a.txt", tmp_path / "free" / "a.txt")
    assert free_b.exists() and (stand_in / "a.txt").exists()
    free_b.unlink()


def test_R1_T15_links_pointing_into_root_raise(stand_in, tmp_path):
    with pytest.raises(PermissionError):
        os.symlink(stand_in / "a.txt", tmp_path / "free" / "l")
    with pytest.raises(PermissionError):
        os.link(stand_in / "a.txt", tmp_path / "free" / "h")
    assert not os.path.lexists(tmp_path / "free" / "l")
    assert not os.path.lexists(tmp_path / "free" / "h")


def test_R1_T16_remove_chmod_and_utime_raise(stand_in):
    target = stand_in / "a.txt"
    mtime = target.stat().st_mtime_ns
    for call in (lambda: os.remove(target), lambda: os.chmod(target, 0o600), lambda: os.utime(target)):
        with pytest.raises(PermissionError):
            call()
    assert target.exists()
    assert target.stat().st_mode & 0o777 == 0o644
    assert target.stat().st_mtime_ns == mtime


def test_R1_T17_shutil_copy_move_and_rmtree_raise(stand_in, tmp_path):
    for call in (lambda: shutil.copy2(stand_in / "sub" / "c.txt", tmp_path / "free" / "c.txt"),
                 lambda: shutil.move(str(stand_in / "sub"), str(tmp_path / "free" / "sub")),
                 lambda: shutil.rmtree(stand_in)):
        with pytest.raises(PermissionError):
            call()
    assert (stand_in / "sub" / "c.txt").exists()


def test_R1_T18_sqlite_connect_raises(stand_in):
    with pytest.raises(PermissionError):
        sqlite3.connect(stand_in / "knowledge.db")
    assert not (stand_in / "knowledge.db").exists()


def test_R1_T19_root_reached_through_a_link_is_protected(tmp_path):
    root = tmp_path / "standin"
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    with conftest.ACCOUNT_FENCE.stand_in(root):
        with pytest.raises(PermissionError):
            open(alias / "a.txt", "w")
    assert not (root / "a.txt").exists()


def test_R1_T20_stand_in_tree_is_byte_identical_after_every_probe(tmp_path):
    root = tmp_path / "standin"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_text("x", encoding="utf-8")
    (root / "sub" / "c.txt").write_text("c", encoding="utf-8")
    (tmp_path / "free").mkdir()
    (tmp_path / "free" / "b.txt").write_text("b", encoding="utf-8")
    before = _snapshot(root)
    probes = [
        lambda: open(root / "a.txt").read(),
        lambda: open(root / "a.txt", "w"),
        lambda: os.listdir(root),
        lambda: os.mkdir(root / "d"),
        lambda: os.rename(tmp_path / "free" / "b.txt", root / "b.txt"),
        lambda: os.symlink(root / "a.txt", tmp_path / "free" / "l"),
        lambda: os.remove(root / "a.txt"),
        lambda: os.chmod(root / "a.txt", 0o600),
        lambda: shutil.rmtree(root),
        lambda: sqlite3.connect(root / "k.db"),
    ]
    with conftest.ACCOUNT_FENCE.stand_in(root):
        for probe in probes:
            with pytest.raises(PermissionError):
                probe()
    assert _snapshot(root) == before


def test_R1_T21_exempt_directory_inside_root_is_free(tmp_path):
    root = tmp_path / "standin"
    repo = root / "repo"
    repo.mkdir(parents=True)
    with conftest.ACCOUNT_FENCE.stand_in(root, exempt=[repo]):
        (repo / "f.txt").write_text("f", encoding="utf-8")
        assert (repo / "f.txt").read_text(encoding="utf-8") == "f"
        assert "f.txt" in os.listdir(repo)
        (repo / "d").mkdir()
        os.rename(repo / "f.txt", repo / "g.txt")
        os.symlink(repo / "g.txt", repo / "l")
        os.remove(repo / "l")
        os.remove(repo / "g.txt")
        sqlite3.connect(repo / "db.sqlite").close()
        assert conftest.ACCOUNT_FENCE.violations == []


def test_R1_T22_path_sharing_a_prefix_with_the_root_is_free(tmp_path):
    root = tmp_path / "standin"
    root.mkdir()
    other = tmp_path / "standin-other"
    other.mkdir()
    with conftest.ACCOUNT_FENCE.stand_in(root):
        (other / "x.txt").write_text("x", encoding="utf-8")
        assert (other / "x.txt").read_text(encoding="utf-8") == "x"
        (other / "x.txt").unlink()
        assert conftest.ACCOUNT_FENCE.violations == []


def test_R1_T23_existence_and_stat_do_not_raise(stand_in):
    assert os.path.exists(stand_in / "a.txt")
    assert os.stat(stand_in / "a.txt").st_size == 1


def test_R1_T24_swallowed_violation_fails_the_test_naming_the_path(tmp_path):
    target = tmp_path / "guarded" / "a.txt"
    target.parent.mkdir()
    proc = _run_inner(tmp_path, f"""
        from tests import conftest

        def test_swallows():
            conftest.ACCOUNT_FENCE.protect({str(target.parent)!r})
            try:
                open({str(target)!r}, "w")
            except Exception:
                pass
    """)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "1 failed" in proc.stdout
    assert str(target) in proc.stdout


def test_R1_T25_violation_list_is_cleared_for_the_next_test(tmp_path):
    target = tmp_path / "guarded" / "a.txt"
    target.parent.mkdir()
    proc = _run_inner(tmp_path, f"""
        from tests import conftest

        def test_a_swallows():
            conftest.ACCOUNT_FENCE.protect({str(target.parent)!r})
            try:
                open({str(target)!r}, "w")
            except Exception:
                pass

        def test_b_clean():
            assert conftest.ACCOUNT_FENCE.violations == []
    """)
    assert "1 failed, 1 passed" in proc.stdout, proc.stdout + proc.stderr


def test_R1_T26_raised_error_names_the_path(stand_in):
    with pytest.raises(PermissionError) as raised:
        open(stand_in / "a.txt", "w")
    assert str(stand_in / "a.txt") in str(raised.value)


def test_R1_T29_model_isolation_holds_beside_the_home_redirect():
    from cfab_cli.search import model_store

    with pytest.raises(model_store.ModelNotFoundError):
        model_store.resolve()
    assert conftest.LAUNCH_HOME == conftest.ACCOUNT_FENCE.recorded["home_env"]
    assert conftest.LAUNCH_MODEL_DIR != os.environ.get("CFAB_MODEL_DIR")
