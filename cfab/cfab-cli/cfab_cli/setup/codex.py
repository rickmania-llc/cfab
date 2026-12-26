"""The codex component: a bridge to the Codex adapter the payload carries.

The adapter prints its report; every call captures it, so the CLI's stdout
keeps carrying one envelope.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import os
import re
import sys
from pathlib import Path
from typing import Optional

from .roots import find_tool

DEPLOY = "deploy"
CHECK = "check"
DRY_RUN = "dry_run"
UNINSTALL = "uninstall"
UNINSTALL_DRY_RUN = "uninstall_dry_run"

NOT_FOUND = "codex not found on PATH"
NEEDS_311 = "the Codex adapter needs Python 3.11 or newer"

_CHANGE = re.compile(r"^\s*(WRITE|REMOVE)\s+(\S.*)$")
_KEEP = re.compile(r"^\s*KEEP edited artifact:\s*(\S.*)$")


def adapter_path(payload_root: Path) -> Path:
    return payload_root / "codex" / "deploy.py"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location("cfab_setup_codex_adapter", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def skipped(reason: str, output: str = "", warn: bool = False) -> dict:
    result = {"status": "skipped", "reason": reason, "output": output, "returncode": None,
              "changes": [], "kept": [], "warnings": []}
    if warn:
        result["warnings"].append(reason)
    return result


@contextlib.contextmanager
def _store_env(store_dir: Path):
    """The adapter finds the shared factory assets through CFAB_DIR; point it at the store setup resolved."""
    before = os.environ.get("CFAB_DIR")
    os.environ["CFAB_DIR"] = str(store_dir)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("CFAB_DIR", None)
        else:
            os.environ["CFAB_DIR"] = before


def run_adapter(roots, payload_root: Path, mode: str, present: Optional[bool] = None,
                store_dir: Optional[Path] = None) -> dict:
    """Run the adapter in one mode; a failure or an absent prerequisite is a skipped component, never an exception.

    Removing the adapter's files needs no codex binary, so the uninstall modes run whether or not it is present.
    """
    if mode not in (UNINSTALL, UNINSTALL_DRY_RUN):
        if present is None:
            present = find_tool("codex") is not None
        if not present:
            return skipped(NOT_FOUND)
    if sys.version_info < (3, 11):
        return skipped(NEEDS_311)
    path = adapter_path(payload_root)
    if not path.is_file():
        return skipped(f"the payload has no codex/deploy.py ({path})", warn=True)

    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured), \
                _store_env(store_dir or roots.store_path):
            module = _load(path)
            args = argparse.Namespace(
                check=mode == CHECK, uninstall=mode in (UNINSTALL, UNINSTALL_DRY_RUN),
                dry_run=mode in (DRY_RUN, UNINSTALL_DRY_RUN), yes=True,
                home=roots.home, codex_home=roots.codex_home, skip_prerequisite_commands=True,
            )
            code = module.run(args)
    except ImportError as exc:
        if "tomllib" in str(exc) or getattr(exc, "name", None) == "tomllib":
            return skipped(NEEDS_311, captured.getvalue())
        return _failed(exc, captured.getvalue())
    except Exception as exc:
        return _failed(exc, captured.getvalue())

    output = captured.getvalue()
    if code not in (0, 3):
        return _failed(f"it returned {code}", output)
    changes, kept = [], []
    for line in output.splitlines():
        match = _CHANGE.match(line)
        if match:
            changes.append({"op": match.group(1).lower(), "path": match.group(2).strip()})
        keep = _KEEP.match(line)
        if keep:
            kept.append(keep.group(1).strip())
    status = "deployed" if changes else "unchanged"
    if mode == CHECK:
        status = "drifted" if code == 3 else "current"
    return {"status": status, "reason": None, "output": output, "returncode": code,
            "changes": changes, "kept": kept, "warnings": []}


def failed(result: dict) -> bool:
    """Whether the adapter was reached and could not do its work, as opposed to being skipped for a prerequisite."""
    return result["status"] == "skipped" and bool(result["warnings"])


def _failed(exc, output: str) -> dict:
    reason = f"the Codex adapter failed: {exc}"
    if output.strip():
        reason += f" (adapter output: {output.strip()})"
    result = skipped(reason, output)
    result["warnings"].append(reason)
    return result
