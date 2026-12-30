"""``cfab testconfig set`` — per-project test config write.

The config lives in ``knowledge/projects/{id}/test-config.json``, separate from
``index.json`` so a re-index cannot clobber user edits. The write is gated: it
validates the shape, optionally checks a base token inside the file lock, and
commits through ``Transaction`` (temp -> fsync -> ``os.replace``). An induced
``LockTimeoutError`` maps to exit 4.
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
from pathlib import Path
from typing import Any, NoReturn, Optional, TypeGuard

import click

from ...config import CFAB_DIR
from ...engine.transaction import Transaction, LockTimeoutError
from ...validation.errors import PreconditionError
from ...views.test_config import CHECK_KEYS, current_token, token_for_bytes
from ... import envelope as env
from .arguments import safe_id

_VALUE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _refuse(message: str, key: Optional[str], index: Optional[int] = None, field: Optional[str] = None) -> NoReturn:
    raise PreconditionError(
        f"testconfig set: {message}",
        details={"key": key, "index": index, "field": field},
    )


def _non_empty_str(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value)


def _validate_checks(payload: dict) -> None:
    for key in CHECK_KEYS:
        if key not in payload:
            _refuse(f"check '{key}' is required", key)
        check = payload[key]
        if not isinstance(check, dict):
            _refuse(f"check '{key}' must be an object", key)
        if not isinstance(check.get("enabled"), bool):
            _refuse(f"check '{key}' needs a boolean 'enabled'", key, field="enabled")
        if "instructions" in check and not isinstance(check["instructions"], str):
            _refuse(f"check '{key}' instructions must be a string", key, field="instructions")


def _validate_tracks(tracks: Any) -> None:
    if not isinstance(tracks, list):
        _refuse("'tracks' must be a list", "tracks")
    seen: set[str] = set()
    for index, track in enumerate(tracks):
        if not isinstance(track, dict):
            _refuse(f"track {index} must be an object", "tracks", index)
        track_id = track.get("id")
        if not _non_empty_str(track_id) or re.search(r"\s", track_id):
            _refuse(f"track {index} needs a non-empty 'id' without whitespace", "tracks", index, "id")
        if track_id in seen:
            _refuse(f"track id '{track_id}' is not unique", "tracks", index, "id")
        seen.add(track_id)
        if not _non_empty_str(track.get("label")):
            _refuse(f"track {index} needs a non-empty 'label'", "tracks", index, "label")
        values = track.get("values")
        if not isinstance(values, dict) or not all(
            isinstance(name, str) and _VALUE_NAME.match(name) and isinstance(value, str)
            for name, value in values.items()
        ):
            _refuse(
                f"track {index} 'values' must map identifier names to strings", "tracks", index, "values"
            )


def _dest_segments(dest: Any) -> Optional[list[str]]:
    """The destination's path segments, or None when it could escape the worktree."""
    if not _non_empty_str(dest) or "\0" in dest or dest.startswith(("/", "~")):
        return None
    segments = [segment for segment in dest.split("/") if segment not in ("", ".")]
    if not segments or ".." in segments or ".git" in segments:
        return None
    return segments


def _validate_files(files: Any) -> None:
    if not isinstance(files, list):
        _refuse("'files' must be a list", "files")
    seen: set[str] = set()
    for index, entry in enumerate(files):
        if not isinstance(entry, dict):
            _refuse(f"file entry {index} must be an object", "files", index)
        if not _non_empty_str(entry.get("source")):
            _refuse(f"file entry {index} needs a non-empty 'source'", "files", index, "source")
        segments = _dest_segments(entry.get("dest"))
        if segments is None:
            _refuse(
                f"file entry {index} 'dest' must be a relative path inside the worktree, outside .git",
                "files", index, "dest",
            )
        normalized = posixpath.join(*segments)
        if normalized in seen:
            _refuse(f"file destination '{normalized}' is not unique", "files", index, "dest")
        seen.add(normalized)


def _validate_shape(payload: Any) -> None:
    """Shape only: unknown keys are kept, and listed-file sources are never checked for existence."""
    if not isinstance(payload, dict):
        _refuse(f"config must be a JSON object, not {type(payload).__name__}", None)
    _validate_checks(payload)
    if "tracks" in payload:
        _validate_tracks(payload["tracks"])
    if "files" in payload:
        _validate_files(payload["files"])


def _encoded(payload: dict) -> bytes:
    # Transaction.write_json's encoding, so the returned token matches the committed bytes.
    return (json.dumps(payload, indent=2, default=str) + "\n").encode("utf-8")


@click.group("testconfig", cls=env.GatewayGroup)
def testconfig_group() -> None:
    """Per-project test configuration (``test-config.json``)."""


@testconfig_group.command("set")
@click.argument("project_id", callback=safe_id)
@click.option(
    "--config-file",
    "config_file",
    required=True,
    help="Path to the TestConfig JSON body, or '-' for stdin.",
)
@click.option(
    "--base-token",
    "base_token",
    default=None,
    help=(
        "Optional base token from `cfab show test-config` (sha256:... or none). "
        "The write is refused when the file's current base token differs."
    ),
)
@click.pass_context
def testconfig_set(
    ctx: click.Context, project_id: str, config_file: str, base_token: Optional[str]
) -> None:
    """Write a project's test-config.json atomically (separate from index.json).

    Accepts the config JSON via ``--config-file <path>`` or ``-`` for stdin
    (the existing ``--index-md-file -`` convention). Re-running ``set`` on an
    existing config replaces it cleanly (whole-file overwrite, atomic).
    With ``--base-token`` the write only lands when the file still has that
    base token.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    project_dir = cfab_dir / "knowledge" / "projects" / project_id
    config_path = project_dir / "test-config.json"

    try:
        if config_file == "-":
            raw = sys.stdin.read()
        else:
            bp = Path(config_file)
            if not bp.exists():
                raise PreconditionError(
                    f"testconfig set: config-file not found: {config_file}",
                    details={"config_file": config_file},
                )
            raw = bp.read_text(encoding="utf-8")
    except PreconditionError as exc:
        # A missing --config-file is a caller precondition failure, NOT a store
        # I/O fault. Emit the JSON error envelope (exit 1) instead of re-raising
        # — this handler is sequential, not enclosing, so a bare `raise` here
        # escapes past GatewayGroup.main (which only catches Click exceptions),
        # producing a raw traceback with no envelope (violating C1/R7).
        env.error(
            "testconfig set", exc.code, exc.message, exc.details,
            exit_code=env.EXIT_VALIDATION,
        )
    except Exception as exc:  # noqa: BLE001
        env.error("testconfig set", env.EC_IO, f"Failed to read config: {exc}", exit_code=env.EXIT_IO)

    try:
        if not project_dir.exists():
            raise PreconditionError(
                f"testconfig set: project '{project_id}' not found "
                f"(no knowledge/projects/{project_id}/ directory)",
                details={"project_id": project_id},
            )

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PreconditionError(
                f"testconfig set: malformed JSON: {exc}",
                details={"error": str(exc)},
            )

        _validate_shape(payload)

        with Transaction(cfab_dir, lock_files=[config_path]) as txn:
            if base_token is not None:
                on_disk = current_token(config_path)
                if on_disk != base_token:
                    raise PreconditionError(
                        "testconfig set: stale base token — the file changed since it was read",
                        details={"reason": "stale_base_token", "current_token": on_disk},
                    )
            txn.write_json(config_path, payload)
        new_token = token_for_bytes(_encoded(payload))

    except (PreconditionError,) as exc:
        env.error("testconfig set", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except LockTimeoutError as exc:
        env.error("testconfig set", env.EC_LOCK_TIMEOUT, str(exc), exit_code=env.EXIT_LOCK_TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        env.error("testconfig set", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "testconfig set",
        statuses={project_id: "test-config-updated"},
        files_touched=[str(config_path)],
        extra={"extra": {"token": new_token}},
    )
