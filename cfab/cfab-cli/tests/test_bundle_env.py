"""The bundle feature's dependency declaration and test interpreter."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _pyproject() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def test_R1_T1_d4_declares_pyzipper_as_core_dependency():
    assert "pyzipper>=0.4.0" in _pyproject()["project"]["dependencies"]


def test_R1_T2_d4_pyzipper_is_under_no_optional_extra():
    extras = _pyproject()["project"].get("optional-dependencies", {})
    for name, requirements in extras.items():
        for requirement in requirements:
            assert not re.match(r"\s*pyzipper\b", requirement, re.IGNORECASE), name


def test_R1_T3_d4_pyzipper_imports_in_the_test_interpreter():
    import pyzipper

    assert hasattr(pyzipper, "AESZipFile")
    assert hasattr(pyzipper, "WZ_AES")
