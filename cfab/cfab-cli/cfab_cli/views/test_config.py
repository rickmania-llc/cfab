"""Read view over a project's ``test-config.json``: state, base token and testing summary.

Read-only. ``testconfig set`` imports the token function from here, never the
reverse, so the views layer stays free of engine imports.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

CHECK_KEYS = ("lint", "type_check", "unit_tests", "deploy", "smoke_test", "e2e", "manual")
TOKEN_NONE = "none"

STATE_CONFIGURED = "configured"
STATE_NOT_CONFIGURED = "not_configured"
STATE_MISSING = "missing"
STATE_INVALID = "invalid"


def config_path(cfab_dir: Path, project_id: str) -> Path:
    return cfab_dir / "knowledge" / "projects" / project_id / "test-config.json"


def token_for_bytes(data: Optional[bytes]) -> str:
    if data is None:
        return TOKEN_NONE
    return "sha256:" + hashlib.sha256(data).hexdigest()


def current_token(path: Path) -> str:
    """The base token of the file as it is on disk now."""
    if not path.is_file():
        return TOKEN_NONE
    return token_for_bytes(path.read_bytes())


def _check(config: dict, key: str) -> dict:
    check = config.get(key)
    return check if isinstance(check, dict) else {}


def _is_enabled(check: dict) -> bool:
    return check.get("enabled") is True


def _has_instructions(check: dict) -> bool:
    instructions = check.get("instructions")
    return isinstance(instructions, str) and bool(instructions.strip())


def config_state(config: dict) -> str:
    for key in CHECK_KEYS:
        check = _check(config, key)
        if _is_enabled(check) or _has_instructions(check):
            return STATE_CONFIGURED
    return STATE_NOT_CONFIGURED


def _track_summaries(config: dict) -> list[dict]:
    tracks = config.get("tracks")
    if not isinstance(tracks, list):
        return []
    return [
        {"id": track.get("id"), "label": track.get("label")}
        for track in tracks
        if isinstance(track, dict)
    ]


def testing_summary(state: Optional[str], config: Optional[dict]) -> dict:
    # A broken file gates the executed mark instead of silently reading as "not configured".
    if state == STATE_INVALID:
        return {"applies": False, "verdict": "not_run", "reason": "invalid test config"}
    if state != STATE_CONFIGURED or config is None:
        return {"applies": False, "verdict": "n/a", "reason": "not configured"}
    e2e = _check(config, "e2e")
    if not _is_enabled(e2e):
        return {"applies": False, "verdict": "n/a", "reason": "disabled in test config"}
    if not _has_instructions(e2e):
        return {"applies": False, "verdict": "not_run", "reason": "no e2e instructions"}
    return {
        "applies": True,
        "reason": None,
        "tracks": _track_summaries(config),
        "deploy_enabled": _is_enabled(_check(config, "deploy")),
    }


def read_test_config(path: Path) -> dict[str, Any]:
    """Return ``{state, token, config, testing, error}`` for the file at *path*."""
    if not path.exists():
        return _result(STATE_MISSING, TOKEN_NONE, None, None)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return _result(STATE_INVALID, TOKEN_NONE, None, f"cannot read test-config.json: {exc}")
    token = token_for_bytes(raw)
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        return _result(STATE_INVALID, token, None, str(exc))
    if not isinstance(parsed, dict):
        return _result(
            STATE_INVALID, token, None,
            f"test-config.json is not a JSON object (got {type(parsed).__name__})",
        )
    return _result(config_state(parsed), token, parsed, None)


def _result(state: str, token: str, config: Optional[dict], error: Optional[str]) -> dict[str, Any]:
    return {
        "state": state,
        "token": token,
        "config": config,
        "testing": testing_summary(state, config),
        "error": error,
    }


def project_test_config(cfab_dir: Path, project_id: str) -> dict[str, Any]:
    return read_test_config(config_path(cfab_dir, project_id))


def bundle_keys(cfab_dir: Path, project_id: Optional[str]) -> dict[str, Any]:
    """The four test-config keys of the factory bundle, in their published order."""
    if not project_id:
        return {
            "test_config": None,
            "test_config_state": None,
            "test_config_token": None,
            "testing": {"applies": False, "verdict": "n/a", "reason": "no project"},
        }
    read = project_test_config(cfab_dir, project_id)
    return {
        "test_config": read["config"],
        "test_config_state": read["state"],
        "test_config_token": read["token"],
        "testing": read["testing"],
    }
