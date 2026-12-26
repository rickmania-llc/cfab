"""No test can see or change the real embedding model."""

from __future__ import annotations

import os
import site
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

CLI_ROOT = Path(__file__).resolve().parents[1]


def _run_inner(tmp_path: Path, body: str, env_overrides: dict[str, str | None]) -> subprocess.CompletedProcess:
    """Run a one-test file in a fresh pytest that loads this suite's conftest as a plugin."""
    inner_dir = tmp_path / "inner"
    inner_dir.mkdir()
    test_file = inner_dir / "test_inner.py"
    test_file.write_text(textwrap.dedent(body), encoding="utf-8")
    # Pin the user site so a redirected HOME still finds packages installed there.
    env = dict(os.environ, PYTHONUSERBASE=site.getuserbase())
    for key, value in env_overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(test_file), "-q", "-p", "tests.conftest",
         "-p", "no:cacheprovider", "--basetemp", str(tmp_path / "inner-tmp")],
        cwd=str(CLI_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )


def _is_inside(path: str, root: Path) -> bool:
    return Path(path).resolve().is_relative_to(root.resolve())


def test_R2_T1_model_override_is_empty_dir_under_tmp_path(tmp_path):
    value = os.environ.get("CFAB_MODEL_DIR")
    assert value
    model_dir = Path(value)
    assert model_dir.is_dir()
    assert _is_inside(value, tmp_path)
    assert list(model_dir.iterdir()) == []


def test_R2_T2_xdg_data_home_points_inside_tmp_path(tmp_path):
    value = os.environ.get("XDG_DATA_HOME")
    assert value
    assert _is_inside(value, tmp_path)
    assert Path(value) != Path(os.environ["CFAB_MODEL_DIR"])


def test_R2_T3_developer_embed_threads_is_removed(tmp_path):
    proc = _run_inner(tmp_path, """
        import os

        def test_inner():
            assert "CFAB_EMBED_THREADS" not in os.environ
    """, {"CFAB_EMBED_THREADS": "7"})
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R2_T4_launching_values_are_recorded(tmp_path):
    a, b, c = tmp_path / "launch-a", tmp_path / "launch-b", tmp_path / "launch-c"
    proc = _run_inner(tmp_path, f"""
        import os
        from pathlib import Path
        from tests import conftest

        def test_inner(tmp_path):
            assert conftest.LAUNCH_MODEL_DIR == {str(a)!r}
            assert conftest.LAUNCH_XDG_DATA_HOME == {str(b)!r}
            assert conftest.LAUNCH_HOME == {str(c)!r}
            assert os.environ["CFAB_MODEL_DIR"] != {str(a)!r}
            assert Path(os.environ["CFAB_MODEL_DIR"]).is_relative_to(tmp_path)
    """, {"CFAB_MODEL_DIR": str(a), "XDG_DATA_HOME": str(b), "HOME": str(c)})
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_R2_T5_unset_launching_value_is_recorded_as_absent(tmp_path):
    proc = _run_inner(tmp_path, """
        from tests import conftest

        def test_inner():
            assert conftest.LAUNCH_MODEL_DIR is None
            assert conftest.LAUNCH_XDG_DATA_HOME is None
    """, {"CFAB_MODEL_DIR": None, "XDG_DATA_HOME": None})
    assert proc.returncode == 0, proc.stdout + proc.stderr


_seen_model_dirs: list[Path] = []


def test_R2_T6_first_test_writes_into_its_model_dir():
    model_dir = Path(os.environ["CFAB_MODEL_DIR"])
    (model_dir / "model.onnx").write_bytes(b"x")
    _seen_model_dirs.append(model_dir)


def test_R2_T6_second_test_gets_its_own_empty_model_dir():
    if not _seen_model_dirs:
        pytest.skip("runs after test_R2_T6_first_test_writes_into_its_model_dir")
    model_dir = Path(os.environ["CFAB_MODEL_DIR"])
    assert model_dir != _seen_model_dirs[0]
    assert list(model_dir.iterdir()) == []


def test_R2_T7_isolation_sits_beside_cfab_dir(cfab_dir, tmp_path):
    assert Path(os.environ["CFAB_DIR"]) == tmp_path / "cfab"
    model_dir = Path(os.environ["CFAB_MODEL_DIR"])
    assert model_dir.is_dir() and list(model_dir.iterdir()) == []
    assert model_dir.is_relative_to(tmp_path)
    assert not model_dir.is_relative_to(cfab_dir)
    assert Path(os.environ["XDG_CONFIG_HOME"]) == tmp_path / "xdg"


def test_R2_T8_fixture_creates_nothing_at_launching_locations(tmp_path):
    a, b = tmp_path / "absent-a", tmp_path / "absent-b"
    proc = _run_inner(tmp_path, """
        def test_inner():
            pass
    """, {"CFAB_MODEL_DIR": str(a), "XDG_DATA_HOME": str(b)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not a.exists()
    assert not b.exists()
