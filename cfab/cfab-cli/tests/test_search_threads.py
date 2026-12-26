"""The embedding runtime is thread-bounded by default and checked before use."""

from __future__ import annotations

import builtins
import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

CLI_ROOT = Path(__file__).resolve().parents[1]
POOLS = ("RAYON_NUM_THREADS", "OPENBLAS_NUM_THREADS")


@pytest.fixture
def embedder(monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    from cfab_cli.search import embedder as module

    return module


@pytest.fixture
def cores(monkeypatch):
    def set_cores(n):
        monkeypatch.setattr(os, "cpu_count", lambda: n)

    set_cores(16)
    return set_cores


@pytest.fixture
def clean_env(monkeypatch):
    for var in (*POOLS, "CFAB_EMBED_THREADS"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


def _warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING]


def _fail_import(monkeypatch, module: str, exc: ImportError) -> None:
    monkeypatch.delitem(sys.modules, module, raising=False)
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == module or name.startswith(module + "."):
            raise exc
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def _fresh_python(script: str, env_overrides: dict[str, str | None]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    for key, value in env_overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return subprocess.run([sys.executable, "-c", textwrap.dedent(script)], cwd=str(CLI_ROOT),
                          env=env, capture_output=True, text=True, timeout=120)


def test_R4_T1_default_cap_is_4_on_16_cores(embedder, cores, clean_env):
    assert embedder.thread_cap() == 4


def test_R4_T2_default_cap_follows_smaller_core_count(embedder, cores, clean_env):
    cores(2)
    assert embedder.thread_cap() == 2


def test_R4_T3_unknown_core_count_gives_1(embedder, cores, clean_env):
    cores(None)
    assert embedder.thread_cap() == 1


def test_R4_T4_override_2_lowers_the_cap(embedder, cores, clean_env):
    clean_env.setenv("CFAB_EMBED_THREADS", "2")
    assert embedder.thread_cap() == 2


def test_R4_T5_override_8_raises_the_cap(embedder, cores, clean_env):
    clean_env.setenv("CFAB_EMBED_THREADS", "8")
    assert embedder.thread_cap() == 8


def test_R4_T6_valid_override_is_not_clamped_to_cores(embedder, cores, clean_env):
    cores(2)
    clean_env.setenv("CFAB_EMBED_THREADS", "8")
    assert embedder.thread_cap() == 8


def test_R4_T7_zero_gives_default_with_one_warning(embedder, cores, clean_env, caplog):
    clean_env.setenv("CFAB_EMBED_THREADS", "0")
    with caplog.at_level(logging.WARNING):
        assert embedder.thread_cap() == 4
    records = _warnings(caplog)
    assert len(records) == 1
    assert "CFAB_EMBED_THREADS" in records[0].getMessage() and "0" in records[0].getMessage()


def test_R4_T8_minus_one_gives_default_with_warning(embedder, cores, clean_env, caplog):
    clean_env.setenv("CFAB_EMBED_THREADS", "-1")
    with caplog.at_level(logging.WARNING):
        assert embedder.thread_cap() == 4
    assert any("CFAB_EMBED_THREADS" in r.getMessage() and "-1" in r.getMessage() for r in _warnings(caplog))


def test_R4_T9_abc_gives_default_with_warning(embedder, cores, clean_env, caplog):
    clean_env.setenv("CFAB_EMBED_THREADS", "abc")
    with caplog.at_level(logging.WARNING):
        assert embedder.thread_cap() == 4
    assert any("CFAB_EMBED_THREADS" in r.getMessage() and "abc" in r.getMessage() for r in _warnings(caplog))


def test_R4_T10_non_integer_number_gives_default_with_warning(embedder, cores, clean_env, caplog):
    clean_env.setenv("CFAB_EMBED_THREADS", "2.5")
    with caplog.at_level(logging.WARNING):
        assert embedder.thread_cap() == 4
    assert any("CFAB_EMBED_THREADS" in r.getMessage() for r in _warnings(caplog))


def test_R4_T11_empty_value_gives_default_without_warning(embedder, cores, clean_env, caplog):
    clean_env.setenv("CFAB_EMBED_THREADS", "")
    with caplog.at_level(logging.WARNING):
        assert embedder.thread_cap() == 4
    assert _warnings(caplog) == []


def test_R4_T12_default_constant_is_4():
    from cfab_cli.search import config

    assert config.EMBED_THREADS_DEFAULT == 4


def test_R4_T13_importing_embedder_loads_no_runtime_library():
    proc = _fresh_python("""
        import sys
        import cfab_cli.search.embedder
        print(sorted({"numpy", "onnxruntime", "tokenizers"} & set(sys.modules)))
    """, {})
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]"


def test_R4_T14_ensure_runtime_sets_unset_pools_to_cap(embedder, cores, clean_env):
    embedder.ensure_runtime()
    assert os.environ["RAYON_NUM_THREADS"] == "4"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"


def test_R4_T14_ensure_runtime_turns_runtime_telemetry_off(embedder, cores, clean_env):
    clean_env.delenv("ORT_DISABLE_TELEMETRY", raising=False)
    embedder.ensure_runtime()
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"


def test_R4_T14_ensure_runtime_keeps_a_user_telemetry_setting(embedder, cores, clean_env):
    clean_env.setenv("ORT_DISABLE_TELEMETRY", "0")
    embedder.ensure_runtime()
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "0"


def test_R4_T15_ensure_runtime_follows_override(embedder, cores, clean_env):
    clean_env.setenv("CFAB_EMBED_THREADS", "2")
    embedder.ensure_runtime()
    assert os.environ["RAYON_NUM_THREADS"] == "2"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "2"


def test_R4_T16_user_rayon_value_is_left_alone(embedder, cores, clean_env):
    clean_env.setenv("RAYON_NUM_THREADS", "7")
    embedder.ensure_runtime()
    assert os.environ["RAYON_NUM_THREADS"] == "7"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"


def test_R4_T17_user_openblas_value_is_left_alone(embedder, cores, clean_env):
    clean_env.setenv("OPENBLAS_NUM_THREADS", "7")
    embedder.ensure_runtime()
    assert os.environ["OPENBLAS_NUM_THREADS"] == "7"
    assert os.environ["RAYON_NUM_THREADS"] == "4"


def test_R4_T18_invalid_override_still_caps_pools_at_default(embedder, cores, clean_env):
    clean_env.setenv("CFAB_EMBED_THREADS", "abc")
    embedder.ensure_runtime()
    assert os.environ["RAYON_NUM_THREADS"] == "4"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"


def test_R4_T19_pools_are_set_before_libraries_import():
    proc = _fresh_python("""
        import json, os, sys

        seen = {}

        class Recorder:
            def find_spec(self, name, path=None, target=None):
                if name in ("numpy", "tokenizers") and name not in seen:
                    seen[name] = {v: os.environ.get(v) for v in ("RAYON_NUM_THREADS", "OPENBLAS_NUM_THREADS")}
                return None

        sys.meta_path.insert(0, Recorder())
        from cfab_cli.search.embedder import ensure_runtime
        ensure_runtime()
        print(json.dumps(seen))
    """, {"RAYON_NUM_THREADS": None, "OPENBLAS_NUM_THREADS": None, "CFAB_EMBED_THREADS": "3"})
    assert proc.returncode == 0, proc.stderr
    import json

    seen = json.loads(proc.stdout.strip().splitlines()[-1])
    assert seen["numpy"]["OPENBLAS_NUM_THREADS"] == "3"
    assert seen["tokenizers"]["RAYON_NUM_THREADS"] == "3"


def test_R4_T20_ensure_runtime_does_not_write_embed_threads(embedder, cores, clean_env):
    embedder.ensure_runtime()
    assert "CFAB_EMBED_THREADS" not in os.environ


def test_R4_T21_ensure_runtime_imports_the_three_libraries(embedder, cores, clean_env):
    assert embedder.ensure_runtime() is None
    assert {"numpy", "onnxruntime", "tokenizers"} <= set(sys.modules)


def test_R4_T22_missing_onnxruntime_propagates_import_error(embedder, cores, clean_env):
    _fail_import(clean_env, "onnxruntime",
                 ImportError("No module named 'onnxruntime'", name="onnxruntime"))
    with pytest.raises(ImportError) as info:
        embedder.ensure_runtime()
    assert type(info.value) is ImportError
    assert info.value.name == "onnxruntime" or "onnxruntime" in str(info.value)


def test_R4_T23_missing_tokenizers_propagates_import_error(embedder, cores, clean_env):
    _fail_import(clean_env, "tokenizers", ImportError("No module named 'tokenizers'", name="tokenizers"))
    with pytest.raises(ImportError) as info:
        embedder.ensure_runtime()
    assert info.value.name == "tokenizers" or "tokenizers" in str(info.value)
