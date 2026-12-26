"""The product version, read from the BUILD.json the package build stamps into the payload."""

from __future__ import annotations

import json
import os
from pathlib import Path

DEV_VERSION = "0.0.0.dev0"
BUILD_FILE = "BUILD.json"


def read_product_version(payload_dir: Path) -> str:
    """The stamped version in *payload_dir*, or the development placeholder for any unusable file."""
    try:
        build = json.loads((Path(payload_dir) / BUILD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEV_VERSION
    version = build.get("version") if isinstance(build, dict) else None
    return version if isinstance(version, str) and version else DEV_VERSION


# The package's own payload folder, never a --payload override, so a deploy source cannot relabel the CLI.
PAYLOAD_DIR = Path(os.path.abspath(__file__)).parent / "payload"
PRODUCT_VERSION: str = read_product_version(PAYLOAD_DIR)
