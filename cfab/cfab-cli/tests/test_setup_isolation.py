"""No test of this suite can reach the real home, store or agent-client directories."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from tests import conftest

CLI_ROOT = Path(__file__).resolve().parents[1]
FENCE_FILE = CLI_ROOT.parent / "branch-lib" / "tests" / "account_fence.py"
BOOKKEEPING = Path(__file__).resolve().parents[2] / "deploy" / "cfab" / "templates" / "factory"
AGENT_VARIABLES = {
    "CFAB_SESSION_ID": "3f9a1c0b7d2e4f68", "CFAB_SESSIONS": "off", "GEMINI_CONFIG_DIR": "/srv/x/gemini",
    "CLAUDE_CODE_SESSION_ID": "c-1", "CLAUDECODE": "1", "CLAUDE_CONFIG_DIR": "/srv/x/claude",
    "ANTIGRAVITY_CONVERSATION_ID": "c-2",
}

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


def test_R8_T1_private_session_folders_and_recording_off(tmp_path):
    proc = _run_inner(tmp_path, """
        import os, stat
        from pathlib import Path

        def test_inner(tmp_path):
            assert Path(os.environ["XDG_STATE_HOME"]).is_relative_to(tmp_path)
            runtime = Path(os.environ["XDG_RUNTIME_DIR"])
            assert runtime != Path("/srv/x/runtime")
            assert stat.S_IMODE(runtime.stat().st_mode) == 0o700
            assert os.environ["CFAB_SESSIONS_RECORD"] == "off"
    """, {"XDG_STATE_HOME": "/srv/x/state", "XDG_RUNTIME_DIR": "/srv/x/runtime", "CFAB_SESSIONS_RECORD": None})
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R8_T2_no_variable_of_the_launching_agent_is_inherited(tmp_path):
    proc = _run_inner(tmp_path, f"""
        import os

        def test_inner():
            for name in {sorted(AGENT_VARIABLES)!r}:
                assert name not in os.environ, name
            assert not [n for n in os.environ if n.startswith(("CLAUDE", "ANTIGRAVITY"))]
    """, AGENT_VARIABLES)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _fence(home: Path, uid: int):
    return conftest._FENCE_MODULE.AccountFence.from_environment({"HOME": str(home)}, pwd_home=str(home), uid=uid)


def test_R8_T3_fence_refuses_every_real_session_place(tmp_path):
    home = tmp_path / "h"
    fence = _fence(home, 4242)
    for path in ("/run/user/4242/cfab/sessions/x", home / ".gemini/x", home / ".bashrc", home / ".zshrc",
                 home / ".config/cfab/sessions.json", home / ".local/share/cfab/sessions/run.py",
                 home / ".local/state/cfab/sessions/records/x.json"):
        with pytest.raises(conftest._FENCE_MODULE.FenceViolation):
            fence.check("open", (str(path), "w", 0))
        assert not os.path.exists(path)


def test_R8_T4_fence_allows_the_search_model(tmp_path):
    home = tmp_path / "h"
    model = home / ".local/share/cfab/models/model.onnx"
    model.parent.mkdir(parents=True)
    model.write_text("m")
    fence = _fence(home, 4242)
    fence.check("open", (str(model), "r", 0))
    assert model.read_text() == "m"
    assert fence.violations == []


def test_R8_T5_a_session_process_cannot_reach_the_real_user_manager(session_lab):
    env = session_lab.env()
    assert "DBUS_SESSION_BUS_ADDRESS" not in env
    assert stat.S_IMODE(os.stat(env["XDG_RUNTIME_DIR"]).st_mode) == 0o700
    found = subprocess.run(["sh", "-c", "command -v systemd-run"], env=env, capture_output=True, text=True)
    assert found.stdout.strip() == str(session_lab.bin / "systemd-run")


STAND_IN_TEST = """
    import json, os, subprocess
    from pathlib import Path
    from cfab_cli.sessionlib import live, places, procs

    def test_inner(session_lab):
        pid = {pid}
        if pid is None:
            pid = subprocess.Popen(["sleep", "60"], start_new_session=True).pid
        Path({note!r}).write_text(str(pid))
        who = procs.identity(pid)
        places.prepare(session_lab.places)
        helper = {{"pid": pid, "start": who["start"] - {off}, "version": "1", "proto": 1, "socket": ""}}
        agent = {{"name": "agent", **who, "start": who["start"] - {off}}}
        live.write_live(session_lab.places, live.make_live("3f9a1c0b7d2e4f68", agent, helper, "/", state_dir="/",
                                                           store="/", start_options=None, started_at=""))
        session_lab.grace = 0.1
"""


def test_R8_T6_a_helper_that_outlives_its_test_fails_it_and_is_killed(tmp_path):
    from cfab_cli.sessionlib import procs

    note = tmp_path / "pid"
    proc = _run_inner(tmp_path, STAND_IN_TEST.format(pid=None, note=str(note), off=0))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "a helper outlived the test" in proc.stdout
    assert procs.read_stat(int(note.read_text())) is None or procs.read_stat(int(note.read_text())).state == "Z"


def test_R8_T7_a_process_that_only_shares_the_pid_is_not_signalled(tmp_path):
    stand_in = subprocess.Popen(["sleep", "60"])
    try:
        proc = _run_inner(tmp_path, STAND_IN_TEST.format(pid=stand_in.pid, note=str(tmp_path / "pid"), off=1))
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert stand_in.poll() is None
    finally:
        stand_in.kill()
        stand_in.wait()


def test_R8_T8_bookkeeping_tests_see_no_agent_session(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    (inner / "test_inner.py").write_text("""
import os
from pathlib import Path

def test_inner(tmp_path, isolated_client_transcripts):
    for name in ("CFAB_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        assert name not in os.environ
    assert os.environ["CLAUDE_CONFIG_DIR"] == str(isolated_client_transcripts)
    for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        assert Path(os.environ[name]).is_relative_to(tmp_path)
""", encoding="utf-8")
    env = {**os.environ, **AGENT_VARIABLES, "CLAUDE_CONFIG_DIR": "/launching"}
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(inner / "test_inner.py"), "-q", "-p", "tests.conftest", "-p",
         "no:cacheprovider", "--basetemp", str(tmp_path / "inner-tmp")],
        cwd=BOOKKEEPING, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R8_T9_deploy_guard_passes_on_nothing_of_the_callers_session(tmp_path):
    code = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_closed_loop_guards import cli_env
print(json.dumps(cli_env(Path(sys.argv[2]))))
"""
    home = tmp_path / "guard-home"
    home.mkdir()
    guards = Path(__file__).resolve().parents[2] / "deploy" / "tests"
    proc = subprocess.run([sys.executable, "-c", code, str(guards), str(home)], env={**os.environ, **AGENT_VARIABLES},
                          capture_output=True, text=True, timeout=60)
    env = json.loads(proc.stdout)
    assert env["CFAB_SESSIONS_RECORD"] == "off"
    for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        assert Path(env[name]).is_relative_to(home)
    assert "CFAB_SESSION_ID" not in env and "CLAUDE_CODE_SESSION_ID" not in env
