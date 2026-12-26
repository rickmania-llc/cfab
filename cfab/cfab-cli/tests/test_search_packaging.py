"""The CLI's packaging carries the embedding runtime as core dependencies."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _toml() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def _name(spec: str) -> str:
    return re.split(r"[\s<>=!~;\[]", spec.strip(), maxsplit=1)[0].lower().replace("_", "-")


def _by_name(specs: list[str]) -> dict[str, str]:
    return {_name(s): s for s in specs}


def test_R1_T1_core_dependencies_carry_runtime_at_floors():
    deps = _by_name(_toml()["project"]["dependencies"])
    assert deps.get("onnxruntime", "").replace(" ", "") == "onnxruntime>=1.19"
    assert deps.get("tokenizers", "").replace(" ", "") == "tokenizers>=0.15,<1"
    assert deps.get("numpy", "").replace(" ", "") == "numpy>=1.21.6"


def test_R1_T2_existing_core_dependencies_kept():
    data = _toml()
    names = set(_by_name(data["project"]["dependencies"]))
    assert {"click", "rich", "pydantic", "pyzipper"} <= names
    dev = set(_by_name(data["project"]["optional-dependencies"]["dev"]))
    assert {"pytest", "pytest-cov"} <= dev


def test_R1_T3_search_extra_is_an_empty_alias():
    extras = _toml()["project"]["optional-dependencies"]
    assert "search" in extras
    assert extras["search"] == []


def test_R1_T4_no_torch_or_sentence_transformers():
    text = PYPROJECT.read_text(encoding="utf-8").lower()
    assert "sentence-transformers" not in text
    assert "sentence_transformers" not in text
    data = _toml()["project"]
    specs = list(data["dependencies"])
    for extra in data.get("optional-dependencies", {}).values():
        specs.extend(extra)
    assert "torch" not in {_name(s) for s in specs}


def test_R1_T5_no_extra_package_index():
    text = PYPROJECT.read_text(encoding="utf-8")
    assert "download.pytorch.org" not in text
    assert "extra-index-url" not in text


def _collect_data_entries(node, found: list[str], inside: bool = False) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            hit = inside or any(k in key.lower() for k in ("package-data", "data-files", "include"))
            _collect_data_entries(value, found, hit)
    elif isinstance(node, list):
        for item in node:
            _collect_data_entries(item, found, inside)
    elif inside:
        found.append(str(node))


def test_R1_T6_no_package_data_ships_the_model():
    entries: list[str] = []
    _collect_data_entries(_toml().get("tool", {}), entries)
    for entry in entries:
        low = entry.lower()
        assert "models" not in low
        assert ".onnx" not in low
        assert "tokenizer.json" not in low
