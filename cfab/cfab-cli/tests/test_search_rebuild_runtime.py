"""cfab rebuild gates on the ONNX runtime and the local model, and reports embed_seconds."""

from __future__ import annotations

import builtins
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.embed_support import (
    ConnectionRecorder, SessionRecorder, StubModel, invoke, purge_cli_modules, seed_knowledge,
    stand_in_model_dir,
)

CLI_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def fresh_modules(cfab_dir):
    purge_cli_modules()
    yield


@pytest.fixture
def seeded(cfab_dir):
    seed_knowledge(cfab_dir)
    purge_cli_modules()
    return cfab_dir


def _fail_runtime_import(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "onnxruntime":
            raise ImportError("No module named 'onnxruntime'", name="onnxruntime")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def _envelope(result) -> dict:
    return json.loads(result.stdout)


def _count_documents(cfab_dir) -> int:
    from cfab_cli.search.database import Database

    return Database(cfab_dir / "knowledge.db").get_document_count()


def test_R7_T1_rebuild_without_model_answers_dependency_missing(seeded):
    result = invoke(seeded, ["rebuild"])
    assert result.exit_code == 1
    data = _envelope(result)
    assert data["ok"] is False and data["error"]["code"] == "DEPENDENCY_MISSING"
    message = data["error"]["message"]
    assert "cfab model fetch" in message
    assert "[search]" not in message and "pip install cfab-cli" not in message


def test_R7_T2_fts_part_has_run_when_model_is_missing(seeded):
    assert invoke(seeded, ["rebuild"]).exit_code == 1
    assert _count_documents(seeded) == 2


def test_R7_T3_rebuild_without_runtime_names_module_and_reinstall(seeded, monkeypatch):
    _fail_runtime_import(monkeypatch)
    result = invoke(seeded, ["rebuild"])
    assert result.exit_code == 1
    data = _envelope(result)
    assert data["error"]["code"] == "DEPENDENCY_MISSING"
    message = data["error"]["message"]
    assert "onnxruntime" in message and "reinstall" in message.lower()
    assert "[search]" not in message


def test_R7_T4_without_runtime_the_model_is_never_loaded(seeded, monkeypatch):
    _fail_runtime_import(monkeypatch)
    calls = []
    with patch("cfab_cli.search.vector.get_model", side_effect=lambda: calls.append(1)):
        invoke(seeded, ["rebuild"])
    assert calls == []


def test_R7_T5_fts_only_without_model_or_runtime_succeeds(seeded, monkeypatch):
    _fail_runtime_import(monkeypatch)
    result = invoke(seeded, ["rebuild", "--fts-only"])
    assert result.exit_code == 0, result.output
    data = _envelope(result)
    assert data["ok"] is True and data["documents_indexed"] == 2
    assert "chunks_embedded" not in data and "embed_seconds" not in data


def test_R7_T6_fts_only_never_touches_runtime_or_model(seeded):
    runtime_calls, model_calls = [], []
    with patch("cfab_cli.search.embedder.ensure_runtime", side_effect=lambda: runtime_calls.append(1)), \
            patch("cfab_cli.search.vector.get_model", side_effect=lambda: model_calls.append(1)):
        assert invoke(seeded, ["rebuild", "--fts-only"]).exit_code == 0
    assert runtime_calls == [] and model_calls == []


def test_R7_T7_patched_full_rebuild_reports_embed_seconds(seeded):
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        result = invoke(seeded, ["rebuild"])
    assert result.exit_code == 0, result.output
    data = _envelope(result)
    assert data["ok"] is True and data["chunks_embedded"] >= 2
    seconds = data["embed_seconds"]
    assert isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds >= 0


def test_R7_T8_embed_seconds_is_rounded_to_three_decimals(seeded):
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()), \
            patch("cfab_cli.search.vector.monotonic", side_effect=[10.0, 11.23456]):
        data = _envelope(invoke(seeded, ["rebuild"]))
    assert data["embed_seconds"] == 1.235


def test_R7_T9_dependency_missing_prints_exactly_one_envelope(seeded):
    result = invoke(seeded, ["rebuild"])
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(result.stdout.lstrip())
    assert isinstance(obj, dict)
    assert result.stdout.lstrip()[end:].strip() == ""


def test_R7_T10_patched_full_rebuild_attempts_no_connection(seeded, monkeypatch):
    sockets = ConnectionRecorder().install(monkeypatch)
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        data = _envelope(invoke(seeded, ["rebuild"]))
    assert data["ok"] is True and data["chunks_embedded"] >= 2
    assert sockets.attempts == []


def test_R7_T11_rebuild_never_calls_the_download_code(seeded, monkeypatch):
    from cfab_cli.search import model_store

    opened = []
    monkeypatch.setattr(model_store, "open_url", lambda *a, **k: opened.append(a))
    data = _envelope(invoke(seeded, ["rebuild"]))
    assert data["error"]["code"] == "DEPENDENCY_MISSING"
    assert opened == []


@pytest.fixture
def seam_only(seeded):
    """Patch get_model alone, with no model on disk, and record which modules the run loads."""
    before = set(sys.modules)
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        rebuilt = _envelope(invoke(seeded, ["rebuild"]))
        yield {"dir": seeded, "rebuild": rebuilt, "before": before}


def _search(cfab_dir, query, mode) -> dict:
    result = invoke(cfab_dir, ["search", query, "--mode", mode])
    assert result.exit_code == 0, result.output
    return _envelope(result)


def test_R7_T12_seam_alone_rebuilds_and_searches_semantic(seam_only):
    assert seam_only["rebuild"]["ok"] is True and seam_only["rebuild"]["chunks_embedded"] >= 2
    data = _search(seam_only["dir"], "auth", "semantic")
    assert data["mode"] == "semantic" and "degraded" not in data


def test_R7_T13_seam_alone_searches_hybrid(seam_only):
    data = _search(seam_only["dir"], "auth", "hybrid")
    assert data["mode"] == "hybrid" and "degraded" not in data


def test_R7_T14_seam_alone_lets_auto_escalate(seam_only):
    data = _search(seam_only["dir"], "zqxvw", "auto")
    assert data["mode"] == "semantic" and "degraded" not in data


def test_R7_T15_seam_only_run_imports_no_torch(seam_only):
    for mode in ("semantic", "hybrid"):
        _search(seam_only["dir"], "auth", mode)
    _search(seam_only["dir"], "zqxvw", "auto")
    added = set(sys.modules) - seam_only["before"]
    banned = [m for m in added if m in ("torch", "sentence_transformers")
              or m.startswith(("torch.", "sentence_transformers."))]
    assert banned == []


@pytest.fixture
def offline(seeded, tmp_path, monkeypatch):
    """Real embedder path with a stand-in model file, the real stand-in tokenizer and a fake session."""
    import onnxruntime

    from cfab_cli.search import model_store

    directory, files = stand_in_model_dir(tmp_path / "offline-model")
    monkeypatch.setattr(model_store, "MODEL_FILES", files)
    monkeypatch.setenv("CFAB_MODEL_DIR", str(directory))
    monkeypatch.setattr(onnxruntime, "InferenceSession", SessionRecorder())
    sockets = ConnectionRecorder().install(monkeypatch)
    rebuilt = _envelope(invoke(seeded, ["rebuild"]))
    return {"dir": seeded, "rebuild": rebuilt, "sockets": sockets}


def test_R7_T16_offline_real_embedder_rebuilds_undegraded(offline):
    data = offline["rebuild"]
    assert data["ok"] is True, data
    assert data["chunks_embedded"] >= 2 and data["embed_seconds"] >= 0
    assert offline["sockets"].attempts == []


def test_R7_T17_offline_real_embedder_searches_undegraded(offline):
    data = _search(offline["dir"], "auth", "semantic")
    assert data["mode"] == "semantic" and "degraded" not in data
    assert offline["sockets"].attempts == []


def test_R7_T18_no_cli_file_names_the_old_stack_or_the_hub():
    for path in (CLI_ROOT / "cfab_cli").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for banned in ("sentence_transformers", "HF_HUB_OFFLINE", "huggingface_hub"):
            assert banned not in text, (str(path), banned)
