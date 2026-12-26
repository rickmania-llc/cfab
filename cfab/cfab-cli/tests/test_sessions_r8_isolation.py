"""The isolation of session tests: private folders, no agent session inherited, nothing left running."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests import conftest
from tests.test_setup_isolation import _run_inner

BOOKKEEPING = Path(__file__).resolve().parents[2] / "deploy" / "cfab" / "templates" / "factory"
AGENT_VARIABLES = {
    "CFAB_SESSION_ID": "3f9a1c0b7d2e4f68", "CFAB_SESSIONS": "off", "GEMINI_CONFIG_DIR": "/srv/x/gemini",
    "CLAUDE_CODE_SESSION_ID": "c-1", "CLAUDECODE": "1", "CLAUDE_CONFIG_DIR": "/srv/x/claude",
    "ANTIGRAVITY_CONVERSATION_ID": "c-2",
}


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
    import json

    env = json.loads(proc.stdout)
    assert env["CFAB_SESSIONS_RECORD"] == "off"
    for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        assert Path(env[name]).is_relative_to(home)
    assert "CFAB_SESSION_ID" not in env and "CLAUDE_CODE_SESSION_ID" not in env
