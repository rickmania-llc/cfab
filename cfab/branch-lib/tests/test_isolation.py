"""No test of the branch library's suite can reach the real home, store or agent-client directories."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from tests import conftest

LIB_ROOT = Path(__file__).resolve().parents[1]


def _run_inner(tmp_path: Path, body: str, env_overrides: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run a test file in a fresh pytest that loads this suite's conftest as a plugin."""
    inner_dir = tmp_path / "inner"
    inner_dir.mkdir()
    (inner_dir / "test_inner.py").write_text(textwrap.dedent(body), encoding="utf-8")
    env = dict(os.environ, **(env_overrides or {}))
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(inner_dir / "test_inner.py"), "-q", "-p", "tests.conftest",
         "-p", "no:cacheprovider", "--basetemp", str(tmp_path / "inner-tmp")],
        cwd=str(LIB_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )


def test_R1_T27_library_tests_get_a_throwaway_home_and_unset_overrides(tmp_path):
    launch = tmp_path / "launch-home"
    launch.mkdir()
    proc = _run_inner(tmp_path, f"""
        import os, tempfile
        from pathlib import Path

        def test_inner():
            home = Path(os.environ["HOME"]).resolve()
            assert home.is_relative_to(Path(tempfile.gettempdir()).resolve())
            assert str(home) != {str(launch)!r}
            for key in ("CFAB_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
                assert key not in os.environ, key
    """, {"HOME": str(launch), "CFAB_DIR": "/srv/x/store", "CODEX_HOME": "/srv/x/codex",
          "CLAUDE_CONFIG_DIR": "/srv/x/claude"})
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R1_T27_this_process_home_is_throwaway():
    home = Path(os.environ["HOME"]).resolve()
    assert home.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert str(home) != conftest.ACCOUNT_FENCE.recorded["home_env"]
    for key in ("CFAB_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        assert key not in os.environ


def test_R1_T28_library_suite_fails_a_swallowed_violation(tmp_path):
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


def test_R1_T28_library_suite_fence_denies_a_stand_in_root(tmp_path):
    root = tmp_path / "standin"
    root.mkdir()
    (root / "a.txt").write_text("x", encoding="utf-8")
    with conftest.ACCOUNT_FENCE.stand_in(root):
        with pytest.raises(PermissionError):
            open(root / "a.txt", "w")
        with pytest.raises(PermissionError):
            os.listdir(root)
    assert (root / "a.txt").read_text(encoding="utf-8") == "x"


def test_R1_T8_library_fence_protects_the_five_names_of_the_recorded_home():
    home = conftest.ACCOUNT_FENCE.recorded["home_env"]
    for name in (".cfab", ".cfab-branches", ".claude", ".agents", ".codex"):
        assert os.path.abspath(os.path.join(home, name)) in conftest.ACCOUNT_FENCE.protected_roots
