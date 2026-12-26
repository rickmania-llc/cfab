"""``cfab model`` — report and place the local embedding model.

These verbs never touch the store, so they work with no store present and
while an import holds the store gate. The search modules are imported inside
the commands so loading the CLI never loads the embedder.
"""

from __future__ import annotations

from typing import Optional

import click

from .. import envelope as env


@click.group("model", cls=env.GatewayGroup)
def model_group() -> None:
    """The embedding model semantic search uses: where it resolves, and placing it."""


@model_group.command("status")
@click.option("--verify", is_flag=True, default=False, help="Also check both files' SHA-256 against the pins.")
def model_status(verify: bool) -> None:
    """Report what the CLI resolves; read-only, no network, exit 0 in every state."""
    from ..search import embedder, model_store
    from ..search.config import EMBEDDING_MODEL

    walk = list(model_store.candidates())
    found = next((c for c in walk if c.usable), None)
    verified: Optional[bool] = None
    if verify:
        verified = found is not None and model_store.verify_dir(found.path)
    env.data("model status", {
        "model": EMBEDDING_MODEL,
        "repo": model_store.MODEL_REPO,
        "revision": model_store.MODEL_REVISION,
        "license": model_store.MODEL_LICENSE,
        "available": found is not None,
        "source": found.source if found else None,
        "path": str(found.path) if found else None,
        "candidates": [
            {"source": c.source, "path": str(c.path) if c.path else None, "usable": c.usable, "detail": c.detail}
            for c in walk
        ],
        "verified": verified,
        "threads": embedder.thread_cap(),
    })


@model_group.command("fetch")
@click.option("--from", "source", default=None, help="Copy from a local directory instead of downloading.")
@click.option("--dest", default=None, help="Place the files here instead of the per-user location.")
@click.option("--force", is_flag=True, default=False, help="Place the files even when a verified copy is there.")
def model_fetch(source: Optional[str], dest: Optional[str], force: bool) -> None:
    """Verify and place model.onnx and tokenizer.json."""
    from ..search import model_store

    verb = "model fetch"
    try:
        result = model_store.fetch(source=source, dest=dest, force=force)
    except model_store.SourceError as exc:
        env.error(verb, env.EC_VALIDATION, str(exc), details=exc.details, exit_code=env.EXIT_VALIDATION)
    except model_store.IntegrityMismatch as exc:
        env.error(verb, env.EC_INTEGRITY, str(exc), details=exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error(verb, env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    files = result.pop("files_touched")
    env.success(verb, files_touched=files, extra=result)
