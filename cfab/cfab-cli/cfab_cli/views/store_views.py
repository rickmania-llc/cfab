"""``cfab store status`` (the store manifest read verb) and ``cfab store migrate``.

Exposes the unified store manifest (``store_schema_version``, ``cli_version``,
``active_branch``, ``generation``) via a JSON-envelope read verb so the app
never parses ``manifest.json`` directly — this is D:3's startup version-check
call and the value D:4's watcher confirms via a single-file watch.

``store migrate`` runs the structured project-path migration explicitly (it
also runs lazily on every CLI entry) and reports its result for diagnosis.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from dataclasses import asdict

from .. import envelope as env
from .. import error_mapping
from ..config import CFAB_DIR
from .. import manifest as _manifest


@click.group("store", cls=env.GatewayGroup)
def store_group() -> None:
    """Store-level verbs (manifest / schema-version status, path migration)."""


@store_group.command("status")
@click.pass_context
def store_status(ctx: click.Context) -> None:
    """Return the store manifest: schema version, cli version, active branch, generation.

    Returns ``{store_schema_version, cli_version, active_branch, generation}``.
    If no write-through mutation has ever landed (a brand-new store), returns
    the default manifest shape with ``generation: 0`` rather than an error —
    "no manifest yet" is not a fault.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    data = _manifest.read_manifest(cfab_dir)
    if data is None:
        data = _manifest.default_manifest()

    payload = {
        "ok": True,
        "verb": "store status",
        "data": data,
    }
    sys.stdout.write(json.dumps(payload, indent=2))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)


@store_group.command("migrate")
@click.pass_context
def store_migrate(ctx: click.Context) -> None:
    """Migrate project paths to folder names now; a migrated store reports its marker.

    Emits the ``MigrationResult`` as ``post_cascade`` (status, legacy_roots,
    git_remotes_captured, overrides_written, missing_locally, seeded_roots).
    """
    from ..engine.path_migration import ensure_store_migrated

    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        result = ensure_store_migrated(Path(cfab_dir))
    except Exception as exc:
        error_mapping.emit_mapped_error("store migrate", exc)
    extra = asdict(result)
    files_touched = extra.pop("files_touched")
    env.success(
        "store migrate",
        statuses={"path_migration": result.status},
        files_touched=files_touched,
        extra=extra,
    )
