"""JSON file I/O for the cfab CLI.

Note: update_json performs a SHALLOW dict merge — do not rely on deep-merge
semantics for nested structures (especially index.json partitions).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class JsonReadError(Exception):
    """Raised when a JSON file cannot be read or parsed."""


class JsonWriteError(Exception):
    """Raised when a JSON file cannot be written."""


def read_json(path: Path) -> dict[str, Any]:
    """Read and parse a JSON file.

    Raises:
        JsonReadError: If the file is missing, unreadable, or contains invalid JSON.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise JsonReadError(f"File not found: {path}")
    except PermissionError:
        raise JsonReadError(f"Permission denied reading: {path}")
    except json.JSONDecodeError as exc:
        raise JsonReadError(f"Invalid JSON in {path}: {exc}")
    except OSError as exc:
        raise JsonReadError(f"Error reading {path}: {exc}")


def read_json_optional(path: Path) -> dict[str, Any] | None:
    """Read a JSON file; return None if it does not exist.

    Raises:
        JsonReadError: If the file exists but cannot be parsed.
    """
    if not path.exists():
        return None
    return read_json(path)


def write_json(path: Path, data: dict[str, Any], indent: int = 2) -> None:
    """Write *data* to *path* as pretty-printed JSON.

    Creates parent directories if they do not exist.

    Raises:
        JsonWriteError: If the file cannot be written.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=indent, ensure_ascii=False)
            fh.write("\n")
    except PermissionError:
        raise JsonWriteError(f"Permission denied writing: {path}")
    except TypeError as exc:
        raise JsonWriteError(f"Data not JSON-serialisable: {exc}")
    except OSError as exc:
        raise JsonWriteError(f"Error writing {path}: {exc}")


def update_json(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    """Read *path*, shallow-merge *updates*, and write it back.

    WARNING: this is a SHALLOW merge — nested keys are replaced wholesale,
    not merged.  For index.json partition writes use read-modify-write
    directly to avoid cross-partition clobber.

    Returns the updated data.

    Raises:
        JsonReadError / JsonWriteError: on I/O or parse failure.
    """
    data = read_json(path)
    data.update(updates)
    write_json(path, data)
    return data
