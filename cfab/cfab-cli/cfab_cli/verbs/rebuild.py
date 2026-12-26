"""cfab rebuild — explicit full-rebuild of the FTS and vector index.

This command re-indexes all knowledge markdown files from scratch and
optionally re-embeds all document chunks into the SQLite BLOB store.

IMPORTANT: A search query must NEVER trigger build_index().  This command
is the only way to (re-)build the vector index.  If embeddings are stale
because new documents were written via knowledge verbs, run 'cfab rebuild'
to bring them up to date.

Legacy staleness note:
  If an older installation stored embeddings in an embeddings.npz file, that
  file is now ignored.  Run 'cfab rebuild' once to migrate to BLOB storage.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import click

from ..config import CFAB_DIR


@click.command("rebuild")
@click.option(
    "--fts-only",
    "fts_only",
    is_flag=True,
    default=False,
    help="Rebuild FTS index only; skip vector embeddings.",
)
@click.option(
    "--verbose",
    is_flag=True,
    default=False,
    help="Emit extra progress information on stderr.",
)
@click.pass_context
def rebuild_cmd(
    ctx: click.Context,
    fts_only: bool,
    verbose: bool,
) -> None:
    """Rebuild the FTS and/or vector search index from scratch.

    Clears and re-indexes all knowledge markdown files.  With --fts-only,
    skips the (slower) vector embedding step.

    Output: {"ok": true, "verb": "rebuild", "documents_indexed": N,
             "chunks_embedded": M, "embed_seconds": S}

    A full rebuild needs the embedding runtime and the model on local disk
    ('cfab model fetch'); without either it answers DEPENDENCY_MISSING
    after the FTS part has run.

    Note: this is the ONLY command that should call build_index().  The
    search command degrades gracefully when no embeddings exist instead of
    triggering a rebuild automatically.

    Legacy staleness exception: if you have an existing embeddings.npz file
    from a pre-BLOB-storage installation, run this command once to migrate —
    the .npz file will be ignored going forward.
    """
    import sys
    from rich.console import Console

    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR) if ctx.obj else CFAB_DIR
    stderr = Console(file=sys.stderr)

    from ..search.database import Database
    from ..search.reader import KnowledgeReader
    from ..search.indexer import Indexer

    db_path = cfab_dir / "knowledge.db"
    knowledge_root = cfab_dir / "knowledge"

    # Clear the recovery journal before rebuilding so the full rebuild
    # establishes a clean derived baseline with no stale pending markers (R6).
    from ..search.journal import clear_all as _journal_clear_all
    _journal_clear_all(cfab_dir)

    db = Database(db_path)
    reader = KnowledgeReader(knowledge_root)
    indexer = Indexer(db, reader)

    if verbose:
        stderr.print("[bold]Rebuilding FTS index…[/bold]")

    documents_indexed = indexer.index_all()

    if verbose:
        stderr.print(f"  Indexed {documents_indexed} documents")

    chunks_embedded: Optional[int] = None
    embed_seconds: Optional[float] = None

    if not fts_only:
        from ..search import vector as vector_module

        try:
            from ..search.embedder import ensure_runtime
            ensure_runtime()
        except ImportError as exc:
            _dependency_missing(
                f"search runtime not installed ({exc.name or exc}) — reinstall the cfab CLI to restore it"
            )
        try:
            vector_module.get_model()
        except Exception as exc:
            _dependency_missing(f"embedding model not available: {exc}")

        from ..search.vector import VectorIndex

        if verbose:
            stderr.print("[bold]Building vector index…[/bold]")

        vector = VectorIndex(db, reader)
        chunks_embedded = vector.build_index(show_progress=verbose)
        embed_seconds = round(vector.last_embed_seconds, 3)

        if verbose:
            stderr.print(f"  Embedded {chunks_embedded} chunks")

    envelope: dict = {
        "ok": True,
        "verb": "rebuild",
        "documents_indexed": documents_indexed,
    }
    if chunks_embedded is not None:
        envelope["chunks_embedded"] = chunks_embedded
    if embed_seconds is not None:
        envelope["embed_seconds"] = embed_seconds

    click.echo(json.dumps(envelope))


def _dependency_missing(message: str) -> None:
    click.echo(json.dumps({
        "ok": False,
        "verb": "rebuild",
        "error": {"code": "DEPENDENCY_MISSING", "message": message},
    }))
    raise SystemExit(1)
