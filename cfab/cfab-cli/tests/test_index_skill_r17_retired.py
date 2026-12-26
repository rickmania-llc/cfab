"""The legacy indexer package is gone and the CLI's own source no longer names it."""

from __future__ import annotations

import os
from pathlib import Path

CFAB_ROOT = Path(__file__).resolve().parents[2]
PACKAGE = CFAB_ROOT / "cfab-cli" / "cfab_cli"


def _own_python_files() -> list[Path]:
    # payload/ links into the deploy sources, which hold a skill of the same name; links are not followed.
    found = []
    for root, dirs, files in os.walk(PACKAGE, followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
        found += [Path(root) / name for name in files if name.endswith(".py")]
    return found


def test_R17_T1_legacy_package_is_gone_and_unnamed_in_the_cli_source() -> None:
    assert not (CFAB_ROOT / "index-cli").exists()
    files = _own_python_files()
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        for name in ("cfab-index", "index-cli"):
            assert name not in text, f"{path.relative_to(CFAB_ROOT)} names {name}"
