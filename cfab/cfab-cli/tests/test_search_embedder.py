"""OnnxEmbedder batching, pooling and tokenizer overrides, and load_embedder()."""

from __future__ import annotations

import builtins
import hashlib
import os
import random
import sys

import numpy as np
import pytest

from tests.embed_support import (
    SEP_ID, FakeSession, SessionRecorder, histogram, load_tokenizer, stand_in_model_dir, text_of,
    write_tokenizer,
)

SCRAMBLED = [11, 3, 17, 8, 22, 5, 14, 20, 9, 4, 16, 12, 21, 6, 19, 10, 15, 7, 18, 13]


@pytest.fixture
def embedder(monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    from cfab_cli.search import embedder as module

    return module


@pytest.fixture
def tokenizer(tmp_path):
    return load_tokenizer(write_tokenizer(tmp_path / "stand-in" / "tokenizer.json"))


@pytest.fixture
def session():
    return FakeSession()


@pytest.fixture
def make(embedder, tokenizer, session):
    return embedder.OnnxEmbedder(session, tokenizer)


def _ids(tokenizer, text):
    return tokenizer.encode(text).ids


def test_R5_T1_empty_list_encodes_to_0_by_384(make, session):
    out = make.encode([])
    assert out.shape == (0, 384) and out.dtype == np.float32
    assert session.calls == []


def test_R5_T2_short_text_is_normalised_histogram(make):
    out = make.encode(["alpha beta beta"])
    assert out.shape == (1, 384) and out.dtype == np.float32
    expected = histogram([2, 4, 5, 5, 3])
    np.testing.assert_allclose(out[0], expected, atol=1e-6)
    assert abs(float(np.linalg.norm(out[0])) - 1.0) < 1e-6


def test_R5_T3_padding_never_leaks(embedder, tokenizer):
    texts = [text_of(3), text_of(40, 1), text_of(130, 2)]
    joint = embedder.OnnxEmbedder(FakeSession(), tokenizer).encode(texts)
    for i, text in enumerate(texts):
        alone = embedder.OnnxEmbedder(FakeSession(), tokenizer).encode([text])
        np.testing.assert_allclose(joint[i], alone[0], atol=1e-6)
    assert joint[0][0] == 0.0


def test_R5_T4_rows_come_back_in_callers_order(embedder, tokenizer):
    texts = [text_of(n, i) for i, n in enumerate(SCRAMBLED)]
    joint = embedder.OnnxEmbedder(FakeSession(), tokenizer).encode(texts)
    for i, text in enumerate(texts):
        alone = embedder.OnnxEmbedder(FakeSession(), tokenizer).encode([text])
        np.testing.assert_allclose(joint[i], alone[0], atol=1e-6)


def test_R5_T5_twenty_texts_go_in_batches_of_8_8_4(make, session):
    make.encode([text_of(n, i) for i, n in enumerate(SCRAMBLED)])
    assert len(session.calls) == 3
    assert session.rows == [8, 8, 4]


def test_R5_T6_each_batch_is_padded_to_its_longest(make, session):
    make.encode([text_of(n, i) for i, n in enumerate(SCRAMBLED)])
    assert session.widths == [22, 14, 6]


def test_R5_T7_batch_widths_never_increase(make, session, tokenizer):
    rng = random.Random(1234)
    lengths = [rng.randint(3, 200) for _ in range(25)]
    make.encode([text_of(n, i) for i, n in enumerate(lengths)])
    for _, feeds in session.calls:
        width = feeds["input_ids"].shape[1]
        assert width == int(feeds["attention_mask"].sum(axis=1).max())
    assert session.widths == sorted(session.widths, reverse=True)


def test_R5_T8_text_over_256_tokens_reaches_session_at_256(make, session):
    make.encode([text_of(300)])
    _, feeds = session.calls[0]
    assert feeds["input_ids"].shape[1] == 256
    assert int(feeds["attention_mask"][0].sum()) == 256
    assert int(feeds["input_ids"][0][-1]) == SEP_ID


def test_R5_T9_text_of_170_tokens_is_not_cut_to_128(make, session):
    make.encode([text_of(170)])
    assert session.widths == [170]


def test_R5_T10_five_token_text_reaches_session_5_wide(make, session):
    make.encode([text_of(5)])
    assert session.widths == [5]


def test_R5_T11_attention_mask_marks_exactly_the_real_tokens(make, session):
    make.encode([text_of(9), text_of(5)])
    _, feeds = session.calls[0]
    assert feeds["attention_mask"][1].tolist() == [1, 1, 1, 1, 1, 0, 0, 0, 0]
    assert feeds["input_ids"][1][5:].tolist() == [0, 0, 0, 0]
    assert feeds["attention_mask"][0].tolist() == [1] * 9


def test_R5_T12_token_type_ids_are_zero_with_input_shape(make, session):
    make.encode([text_of(9), text_of(5)])
    _, feeds = session.calls[0]
    assert feeds["token_type_ids"].shape == feeds["input_ids"].shape == (2, 9)
    assert not feeds["token_type_ids"].any()


def test_R5_T13_session_is_fed_three_int64_inputs(make, session):
    make.encode(["alpha"])
    output_names, feeds = session.calls[0]
    assert set(feeds) == {"input_ids", "attention_mask", "token_type_ids"}
    assert all(v.dtype == np.int64 for v in feeds.values())
    assert output_names is None


def test_R5_T14_all_zero_hidden_state_gives_finite_zero_row(embedder, tokenizer):
    out = embedder.OnnxEmbedder(FakeSession(zeros=True), tokenizer).encode(["alpha beta"])
    assert out[0].tolist() == [0.0] * 384
    assert np.isfinite(out).all()


def test_R5_T15_duplicate_texts_give_identical_rows(make):
    out = make.encode(["alpha beta", "alpha beta"])
    assert out.shape[0] == 2
    np.testing.assert_allclose(out[0], out[1], atol=1e-7)


def test_R5_T16_progress_bar_writes_nothing_to_stdout(make, capsys):
    make.encode([text_of(n, i) for i, n in enumerate(SCRAMBLED)], show_progress_bar=True)
    assert capsys.readouterr().out == ""


def test_R5_T17_progress_bar_gives_same_rows(make):
    texts = [text_of(n, i) for i, n in enumerate(SCRAMBLED)]
    np.testing.assert_allclose(make.encode(texts, show_progress_bar=True),
                               make.encode(texts, show_progress_bar=False), atol=1e-7)


def test_R5_T18_padded_volume_stays_within_5_percent(make, session):
    lengths = [4 if i % 2 == 0 else 200 for i in range(64)]
    assert sum(lengths) == 6528
    make.encode([text_of(n, i) for i, n in enumerate(lengths)])
    sent = sum(r * w for r, w in zip(session.rows, session.widths))
    assert sent <= 6854


def test_R5_T19_embedding_constants_have_rd_values():
    from cfab_cli.search import config

    assert config.EMBED_BATCH_SIZE == 8
    assert config.EMBEDDING_DIM == 384
    assert config.EMBED_MAX_TOKENS == 256
    assert config.EMBEDDING_MODEL == "all-MiniLM-L6-v2"


@pytest.fixture
def recorder(monkeypatch):
    import onnxruntime

    rec = SessionRecorder()
    monkeypatch.setattr(onnxruntime, "InferenceSession", rec)
    return rec


@pytest.fixture
def stand_in_dir(embedder, tmp_path, monkeypatch):
    from cfab_cli.search import model_store

    directory, files = stand_in_model_dir(tmp_path / "stand-in-model")
    monkeypatch.setattr(model_store, "MODEL_FILES", files)
    monkeypatch.setenv("CFAB_MODEL_DIR", str(directory))
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    return directory


def test_R5_T20_load_embedder_with_no_model_raises(embedder, recorder):
    from cfab_cli.search.model_store import ModelNotFoundError

    with pytest.raises(ModelNotFoundError):
        embedder.load_embedder()
    assert recorder.calls == []


def test_R5_T21_load_embedder_lets_runtime_import_error_through(embedder, stand_in_dir, recorder, monkeypatch):
    monkeypatch.delitem(sys.modules, "onnxruntime", raising=False)
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "onnxruntime":
            raise ImportError("No module named 'onnxruntime'", name="onnxruntime")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError) as info:
        embedder.load_embedder()
    assert info.value.name == "onnxruntime"
    assert recorder.calls == []


def test_R5_T22_session_gets_cap_one_inter_op_and_cpu_provider(embedder, stand_in_dir, recorder):
    embedder.load_embedder()
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert str(call["path"]) == str(stand_in_dir / "model.onnx")
    assert (call["intra"], call["inter"]) == (4, 1)
    assert call["providers"] == ["CPUExecutionProvider"]


def test_R5_T23_embed_threads_2_gives_two_intra_op_threads(embedder, stand_in_dir, recorder, monkeypatch):
    monkeypatch.setenv("CFAB_EMBED_THREADS", "2")
    embedder.load_embedder()
    assert (recorder.calls[0]["intra"], recorder.calls[0]["inter"]) == (2, 1)


def test_R5_T24_tokenizer_comes_from_file_never_pretrained(embedder, stand_in_dir, recorder, monkeypatch):
    import tokenizers

    real = tokenizers.Tokenizer
    seen: list[str] = []

    class Wrapped:
        @staticmethod
        def from_file(path):
            seen.append(str(path))
            return real.from_file(path)

        @staticmethod
        def from_pretrained(*_a, **_k):
            raise AssertionError("from_pretrained must never be called")

    monkeypatch.setattr(tokenizers, "Tokenizer", Wrapped)
    embedder.load_embedder()
    assert seen == [str(stand_in_dir / "tokenizer.json")]


def test_R5_T25_tokenizer_override_applies_on_load_route(embedder, stand_in_dir, recorder):
    model = embedder.load_embedder()
    model.encode([text_of(5)])
    model.encode([text_of(170)])
    assert recorder.session.widths == [5, 170]


def test_R5_T26_load_embedder_hashes_nothing(embedder, stand_in_dir, recorder, monkeypatch):
    def _no_hash(*_a, **_k):
        raise AssertionError("load_embedder() must not hash")

    monkeypatch.setattr(hashlib, "sha256", _no_hash)
    assert isinstance(embedder.load_embedder(), embedder.OnnxEmbedder)
