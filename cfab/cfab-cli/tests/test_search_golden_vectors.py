"""The ONNX embedder reproduces the pre-swap stack's vectors on the real pinned model.

These tests read the real model files where the launching environment would
find them, and skip when there is none. They never write to that directory.
"""

from __future__ import annotations

import itertools
import os
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pytest

from tests import conftest

ATOL = 1e-5

TEXTS = {
    "T1": "How do I reset my password?",
    "T2": "The deployment pipeline builds a package and installs it.",
    "T3": "Semantic search ranks documents by meaning, not by exact words.",
    "T4": "invoice payment overdue reminder",
    "T5": " ".join(["The scheduler retries a failed job three times before it gives up."] * 12),
    "T6": " ".join(["Each worker reads one message from the queue and writes one row."] * 40),
}
QUERIES = {"Q1": "forgot my login credentials", "Q2": "how are documents ordered by relevance"}

FIRST_EIGHT = {
    "T1": [0.006903, -0.063023, -0.072044, -0.032496, -0.042709, 0.070429, 0.009074, 0.015408],
    "T2": [-0.009189, -0.060028, 0.000616, -0.066846, 0.019766, -0.065774, -0.033353, -0.030428],
    "T3": [0.070873, 0.021719, 0.004691, 0.005152, 0.008291, -0.042640, -0.032692, 0.044741],
    "T4": [-0.074317, 0.038232, 0.044368, -0.047521, -0.047953, -0.061881, -0.029997, 0.067389],
    "T5": [-0.084158, -0.013066, -0.029207, 0.002842, -0.027315, -0.012258, -0.047042, -0.048862],
    "T6": [0.020672, -0.019431, -0.015908, 0.010228, -0.087720, -0.040070, 0.093639, -0.107743],
    "Q1": [-0.022621, 0.008546, -0.004614, -0.000305, -0.025606, 0.076959, 0.066974, -0.022130],
    "Q2": [-0.003305, 0.063542, 0.045706, 0.025024, 0.019123, 0.065301, 0.004488, 0.076595],
}

COSINES = {
    ("T1", "T2"): -0.069019, ("T1", "T3"): -0.074019, ("T1", "T4"): 0.057908,
    ("T1", "T5"): 0.109656, ("T1", "T6"): -0.011276, ("T2", "T3"): 0.117369,
    ("T2", "T4"): 0.017932, ("T2", "T5"): 0.064295, ("T2", "T6"): 0.021891,
    ("T3", "T4"): -0.045599, ("T3", "T5"): 0.023831, ("T3", "T6"): 0.063119,
    ("T4", "T5"): 0.212028, ("T4", "T6"): 0.062781, ("T5", "T6"): 0.344917,
}

SCORES = {
    "Q1": ([0.665312, -0.070385, -0.097275, 0.111691, 0.072602, -0.134416],
           ["T1", "T4", "T5", "T2", "T3", "T6"]),
    "Q2": ([-0.036231, 0.121090, 0.512360, 0.040307, 0.037917, 0.172259],
           ["T3", "T6", "T2", "T4", "T5", "T1"]),
}

SKIP_REASON = "pinned model not installed; run 'cfab model fetch' to place it"


def locate_real_model(override: Optional[str], package_dir: Path, xdg_data_home: Optional[str],
                      home: str) -> tuple[Optional[Path], str]:
    """Find the directory the launching environment would resolve, checked against the pinned sizes."""
    from cfab_cli.search.model_store import MODEL_FILES
    from cfab_cli.search.config import EMBEDDING_MODEL

    user_base = Path(xdg_data_home) if xdg_data_home else Path(home) / ".local" / "share"
    places = [Path(override)] if override else []
    places += [package_dir, user_base / "cfab" / "models" / EMBEDDING_MODEL]
    for place in places:
        files = [place / f.name for f in MODEL_FILES]
        if all(p.is_file() and p.stat().st_size == f.size for p, f in zip(files, MODEL_FILES)):
            return place, ""
    return None, SKIP_REASON


def _snapshot(directory: Path) -> dict:
    return {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in directory.iterdir()}


@pytest.fixture(scope="module")
def real_model():
    from cfab_cli.search import model_store

    directory, reason = locate_real_model(conftest.LAUNCH_MODEL_DIR, model_store.package_model_dir(),
                                          conftest.LAUNCH_XDG_DATA_HOME, conftest.LAUNCH_HOME)
    if directory is None:
        pytest.skip(reason)
    before = _snapshot(directory)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CFAB_MODEL_DIR", str(directory))
        mp.delenv("CFAB_EMBED_THREADS", raising=False)
        from cfab_cli.search.embedder import load_embedder

        model = load_embedder()
    names = [*TEXTS, *QUERIES]
    vectors = model.encode([{**TEXTS, **QUERIES}[n] for n in names])
    return {"dir": directory, "before": before, "model": model,
            "vec": {n: vectors[i] for i, n in enumerate(names)}}


def test_R5_T27_golden_t1_to_t4_match_reference(real_model):
    for name in ("T1", "T2", "T3", "T4"):
        np.testing.assert_allclose(real_model["vec"][name][:8], FIRST_EIGHT[name], atol=ATOL, err_msg=name)


def test_R5_T28_long_golden_texts_match_reference(real_model):
    for name in ("T5", "T6"):
        np.testing.assert_allclose(real_model["vec"][name][:8], FIRST_EIGHT[name], atol=ATOL, err_msg=name)


def test_R5_T29_golden_queries_match_reference(real_model):
    for name in ("Q1", "Q2"):
        np.testing.assert_allclose(real_model["vec"][name][:8], FIRST_EIGHT[name], atol=ATOL, err_msg=name)


def test_R5_T30_every_golden_vector_has_unit_norm(real_model):
    for name, vec in real_model["vec"].items():
        assert abs(float(np.linalg.norm(vec)) - 1.0) < ATOL, name


def test_R5_T31_pairwise_cosines_match(real_model):
    vec = real_model["vec"]
    for a, b in itertools.combinations(TEXTS, 2):
        assert abs(float(vec[a] @ vec[b]) - COSINES[(a, b)]) < ATOL, (a, b)


def _scores(real_model, query):
    vec = real_model["vec"]
    return [float(vec[query] @ vec[t]) for t in TEXTS]


def test_R5_T32_q1_scores_and_ranks_as_reference(real_model):
    scores = _scores(real_model, "Q1")
    np.testing.assert_allclose(scores, SCORES["Q1"][0], atol=ATOL)
    assert [t for _, t in sorted(zip(scores, TEXTS), reverse=True)] == SCORES["Q1"][1]


def test_R5_T33_q2_scores_and_ranks_as_reference(real_model):
    scores = _scores(real_model, "Q2")
    np.testing.assert_allclose(scores, SCORES["Q2"][0], atol=ATOL)
    assert [t for _, t in sorted(zip(scores, TEXTS), reverse=True)] == SCORES["Q2"][1]


def test_R5_T34_joint_and_single_encodes_agree(real_model):
    model = real_model["model"]
    joint = model.encode(list(TEXTS.values()))
    for i, text in enumerate(TEXTS.values()):
        np.testing.assert_allclose(joint[i], model.encode([text])[0], atol=ATOL)


def test_R5_T35_locator_skips_with_the_remedy_when_nothing_is_found(tmp_path):
    directory, reason = locate_real_model(str(tmp_path / "o"), tmp_path / "p", str(tmp_path / "x"),
                                          str(tmp_path / "h"))
    assert directory is None
    assert "cfab model fetch" in reason
    directory, reason = locate_real_model(None, tmp_path / "p", None, str(tmp_path / "h"))
    assert directory is None and "cfab model fetch" in reason


def test_R5_T36_golden_tests_leave_real_files_untouched(real_model):
    assert _snapshot(real_model["dir"]) == real_model["before"]
