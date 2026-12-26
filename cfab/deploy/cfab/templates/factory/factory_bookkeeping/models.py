"""models.py — model tiers resolved and validated from a harness config.

Each harness passes its own config file explicitly; this module never
guesses a path. It is the only place tier values are validated, so the
orchestrator's launch check and bootstrap's run-state record agree.
Validation is by name pattern, so choosing a different model later is a
config edit, never a code change.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

TIERS = ("primary", "lens", "verify", "cross_check")
DEFAULT = "default"
LENS_WAVES_ALLOWED = (1, 2)
DEFAULT_LENS_WAVES = 1
PARALLEL_CASES_ALLOWED = (1, 2, 3, 4)
DEFAULT_PARALLEL_CASES = 3

CLAUDE_CODE = "claude-code"
CODEX = "codex"
AGY = "agy"
CLIENTS = (CLAUDE_CODE, CODEX, AGY)

CLAUDE_ALIASES = ("opus", "sonnet", "haiku", "fable")
CLAUDE_CODE_VALUES = (DEFAULT, *CLAUDE_ALIASES)
CLAUDE_NAME_RE = r"^claude-"
CODEX_NAME_RES = (
    r"^gpt-[A-Za-z0-9._-]+$",
    r"^o[0-9][A-Za-z0-9._-]*$",
    r"^codex-[A-Za-z0-9._-]+$",
)
AGY_TIERS = ("inherit", "pro", "flash", "flash_lite")
AGY_VALUES = (DEFAULT, *AGY_TIERS)
AGY_NAME_RE = r"^gemini-[A-Za-z0-9._-]+$"

_CLAUDE_NAME = re.compile(CLAUDE_NAME_RE)
_CODEX_NAMES = tuple(re.compile(pattern) for pattern in CODEX_NAME_RES)
_AGY_NAME = re.compile(AGY_NAME_RE)

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
EFFORT_PHASES = ("init", "stub_author", "execute", "qc", "triage", "contract_checker", "tester", "fixer")
INHERIT = "inherit"

RECORD_KEYS = ("client", "config", "config_found", "tiers", "lens_waves", "cross_check_enabled", "effort", "testing")


def _issue(code: str, tier: str | None, value: Any, message: str) -> dict[str, Any]:
    return {"code": code, "tier": tier, "value": value, "message": message}


def _is_codex_name(value: str) -> bool:
    return any(pattern.match(value) for pattern in _CODEX_NAMES)


def _is_claude_name(value: str) -> bool:
    return value in CLAUDE_ALIASES or bool(_CLAUDE_NAME.match(value))


def _is_agy_name(value: str) -> bool:
    return value in AGY_TIERS or bool(_AGY_NAME.match(value))


def classify(client: str, value: Any) -> str | None:
    """Return None for a valid tier value, else ``other_provider_model`` or ``unknown_tier_value``."""
    if not isinstance(value, str) or not value:
        return "unknown_tier_value"
    if value == DEFAULT:
        return None
    if client == CLAUDE_CODE:
        if value in CLAUDE_CODE_VALUES:
            return None
        return "other_provider_model" if (_is_codex_name(value) or _is_agy_name(value)) else "unknown_tier_value"
    if client == CODEX:
        if _is_codex_name(value):
            return None
        return "other_provider_model" if (_is_claude_name(value) or _is_agy_name(value)) else "unknown_tier_value"
    if client == AGY:
        if value in AGY_VALUES:
            return None
        return "other_provider_model" if (_is_claude_name(value) or _is_codex_name(value)) else "unknown_tier_value"
    return "unknown_tier_value"


def _load(config: str) -> tuple[bool, Any, dict[str, Any] | None]:
    """Return ``(found, data, error)``; a missing file is not an error."""
    if not os.path.exists(config):
        return False, {}, None
    try:
        text = Path(config).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        return True, None, _issue("unreadable_config", None, None, f"cannot read {config}: {exc}")
    try:
        data = json.loads(text)
    except ValueError as exc:
        return True, None, _issue("malformed_config", None, None, f"{config} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        return True, None, _issue("malformed_config", None, None, f"{config} must hold a JSON object")
    return True, data, None


def _lens_waves(data: dict[str, Any], errors: list[dict[str, Any]]) -> int:
    if "lens_waves" not in data:
        return DEFAULT_LENS_WAVES
    waves = data["lens_waves"]
    if isinstance(waves, bool) or not isinstance(waves, int) or waves not in LENS_WAVES_ALLOWED:
        errors.append(_issue("invalid_lens_waves", "lens_waves", waves, "lens_waves must be the integer 1 or 2"))
        return DEFAULT_LENS_WAVES
    return waves


def _testing(data: dict[str, Any], errors: list, warnings: list) -> dict[str, int]:
    raw = data.get("testing", {})
    if not isinstance(raw, dict):
        errors.append(_issue("invalid_testing", "testing", raw, "testing must be a JSON object"))
        raw = {}
    for key, value in raw.items():
        if key != "parallel_cases":
            warnings.append(_issue(
                "unknown_testing_key", key, value, f"testing.{key} is not parallel_cases and is ignored",
            ))
    cases = raw.get("parallel_cases", DEFAULT_PARALLEL_CASES)
    if isinstance(cases, bool) or not isinstance(cases, int) or cases not in PARALLEL_CASES_ALLOWED:
        errors.append(_issue(
            "invalid_parallel_cases", "testing.parallel_cases", cases,
            "testing.parallel_cases must be an integer from 1 to 4",
        ))
        cases = DEFAULT_PARALLEL_CASES
    return {"parallel_cases": cases}


def _default_tiers() -> dict[str, Any]:
    return {"primary": DEFAULT, "lens": DEFAULT, "verify": DEFAULT, "cross_check": None}


def _tiers(client: str, raw: dict[str, Any], errors: list, warnings: list) -> dict[str, Any]:
    tiers = _default_tiers()
    for key, value in raw.items():
        if key not in TIERS:
            warnings.append(_issue(
                "unknown_tier_key", key, value,
                f"model_tiers.{key} is not a tier ({', '.join(TIERS)}) and is ignored",
            ))
            continue
        if value is None:
            continue
        code = classify(client, value)
        if code is None:
            tiers[key] = value
            continue
        what = "a model of the other harness" if code == "other_provider_model" else "not a known model"
        errors.append(_issue(code, key, value, f"model_tiers.{key} = {value!r} is {what} for client {client}"))
    return tiers


def _effort_level(key: str, value: Any, errors: list) -> str | None:
    if value is None or value == INHERIT:
        return None
    if value in EFFORT_LEVELS:
        return value
    errors.append(_issue(
        "invalid_effort", key, value,
        f"effort.{key} = {value!r} is not one of {', '.join((*EFFORT_LEVELS, INHERIT))}",
    ))
    return None


def _effort(data: dict[str, Any], errors: list, warnings: list) -> dict[str, str | None]:
    """Each phase agent's effort; None means omit it, so the agent inherits the session's."""
    raw = data.get("effort", {})
    if not isinstance(raw, dict):
        errors.append(_issue("invalid_effort", "effort", raw, "effort must be a JSON object"))
        raw = {}
    base = _effort_level("default", raw.get("default"), errors)
    effort = {phase: base for phase in EFFORT_PHASES}
    for key, value in raw.items():
        if key == "default":
            continue
        if key not in EFFORT_PHASES:
            warnings.append(_issue(
                "unknown_effort_key", key, value,
                f"effort.{key} is not default or a phase ({', '.join(EFFORT_PHASES)}) and is ignored",
            ))
            continue
        effort[key] = _effort_level(key, value, errors)
    return effort


def resolve_models(client: str, config_path: Path | str) -> dict[str, Any]:
    """Resolve the four tiers, ``lens_waves``, ``effort`` and ``testing`` for ``client`` from its config; never raises, never writes."""
    config = os.path.abspath(os.path.expanduser(str(config_path)))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    found, data, load_error = _load(config)
    if load_error is not None:
        errors.append(load_error)
        data = {}
    if client not in CLIENTS:
        errors.append(_issue("unknown_client", None, client, f"unknown client {client!r}; expected one of {', '.join(CLIENTS)}"))

    raw_tiers = data.get("model_tiers", {})
    if not isinstance(raw_tiers, dict):
        errors.append(_issue("invalid_model_tiers", "model_tiers", raw_tiers, "model_tiers must be a JSON object"))
        raw_tiers = {}
    tiers = _tiers(client, raw_tiers, errors, warnings) if client in CLIENTS else _default_tiers()
    lens_waves = _lens_waves(data, errors)
    effort = _effort(data, errors, warnings)
    testing = _testing(data, errors, warnings)

    if tiers["cross_check"] is not None and tiers["cross_check"] == tiers["lens"]:
        warnings.append(_issue(
            "cross_check_equals_lens", "cross_check", tiers["cross_check"],
            "cross_check equals lens, so the sweep adds a finder of the same model as the lenses",
        ))
    return {
        "ok": not errors,
        "client": client,
        "config": config,
        "config_found": found,
        "tiers": tiers,
        "lens_waves": lens_waves,
        "cross_check_enabled": tiers["cross_check"] is not None,
        "effort": effort,
        "testing": testing,
        "warnings": warnings,
        "errors": errors,
    }


def models_record(result: dict[str, Any]) -> dict[str, Any]:
    """The run-state ``models`` value: the resolution without its status fields."""
    return {key: result[key] for key in RECORD_KEYS}
