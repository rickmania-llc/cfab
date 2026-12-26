"""cfab search — keyword/semantic/hybrid search over the knowledge index.

Output: JSON envelope to stdout matching the gateway format.

Degradation:
  - Default mode is ``keyword`` (safe, always available).
  - Embedding runtime not importable (ImportError) → degrade to keyword with notice.
  - Model not installed on this machine (any load failure) → degrade to keyword with warning.
  - No embeddings in store (NoEmbeddingsError) → degrade to keyword with notice.
  - A search query must NEVER trigger build_index().

auto mode:
  Run keyword first; if result_count == 0, escalate to semantic if available.
"""

from __future__ import annotations

import json
import os
from typing import Optional

import click

from ..config import CFAB_DIR
from ..search.config import DEFAULT_SEARCH_LIMIT

# ---------------------------------------------------------------------------
# Allowed doc_type values.
#
# R7/W-1: ``integration`` IS advertised — the classifier was fixed during the
# lift (``write_through._classify_doc`` / ``indexer`` classify integration docs
# at ``integrations/<id>.md`` as ``doc_type="integration"``), so the filter now
# targets real rows instead of silently returning nothing.  The set mirrors the
# doc_type values the classifiers can actually produce.
# ---------------------------------------------------------------------------

_DOC_TYPES = ["code-map", "system", "integration", "overview", "tech-stack"]

# R2: planning-entity facet, distinct from the knowledge-only --doc-type
# above. Keyword-path only (see _run_search) — never reachable from
# --mode semantic|hybrid, which only ever embeds knowledge/**.md content.
_ENTITY_TYPES = ["epic", "quest", "feature"]


# ---------------------------------------------------------------------------
# Click command
# ---------------------------------------------------------------------------


@click.command("search")
@click.argument("query")
@click.option(
    "--mode",
    type=click.Choice(["keyword", "semantic", "hybrid", "auto"], case_sensitive=False),
    default="keyword",
    show_default=True,
    help="Search mode.  'auto' runs keyword first, escalates to semantic if no results.",
)
@click.option("--project", default=None, help="Filter results to a specific project ID.")
@click.option(
    "--doc-type",
    "doc_type",
    type=click.Choice(_DOC_TYPES, case_sensitive=False),
    default=None,
    help="Filter results by document type (knowledge documents only).",
)
@click.option(
    "--entity-type",
    "entity_type",
    type=click.Choice(_ENTITY_TYPES, case_sensitive=False),
    default=None,
    help=(
        "Filter results to planning entities (epic|quest|feature), distinct "
        "from --doc-type. Keyword-path only — never escalates to semantic/hybrid."
    ),
)
@click.option(
    "--limit",
    default=DEFAULT_SEARCH_LIMIT,
    show_default=True,
    help="Maximum number of results to return.",
)
@click.pass_context
def search_cmd(
    ctx: click.Context,
    query: str,
    mode: str,
    project: Optional[str],
    doc_type: Optional[str],
    entity_type: Optional[str],
    limit: int,
) -> None:
    """Search the knowledge index.

    Emits a JSON envelope on stdout:
      {"ok": true, "verb": "search", "query": "...", "mode": "...",
       "result_count": N, "results": [...]}

    Each result has: path, project_id, project_path, doc_type, entity_type,
    epic, slug, title, source_path, snippet, score. ``entity_type``/``epic``/
    ``slug`` are populated only for planning-entity rows (R2); knowledge
    documents carry ``entity_type: null``.

    Pass --mode semantic or hybrid to use vector search (requires the
    embedding model on local disk — see 'cfab model fetch' — and
    'cfab rebuild' to have been run). --entity-type is a keyword-path-only facet: it is
    never threaded into semantic/hybrid mode, which only ever embeds
    knowledge/**.md content, not planning entities.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR) if ctx.obj else CFAB_DIR

    # With no store there is nothing to find, and opening a database would create the store.
    if not os.path.exists(cfab_dir):
        click.echo(json.dumps({"ok": True, "verb": "search", "query": query, "mode": mode.lower(),
                               "result_count": 0, "results": []}))
        return

    results, effective_mode, degraded, degraded_reason = _run_search(
        cfab_dir=cfab_dir,
        query=query,
        mode=mode.lower(),
        project_id=project,
        doc_type=doc_type,
        limit=limit,
        entity_type=entity_type,
    )

    envelope: dict = {
        "ok": True,
        "verb": "search",
        "query": query,
        "mode": effective_mode,
        "result_count": len(results),
        "results": results,
    }
    if degraded:
        envelope["degraded"] = True
        envelope["degraded_reason"] = degraded_reason
        envelope["available_modes"] = ["keyword"]

    click.echo(json.dumps(envelope))


# ---------------------------------------------------------------------------
# Search dispatcher (also called by rebuild and tests)
# ---------------------------------------------------------------------------


def _run_search(
    cfab_dir: Path,
    query: str,
    mode: str,
    project_id: Optional[str],
    doc_type: Optional[str],
    limit: int,
    entity_type: Optional[str] = None,
) -> tuple[list[dict], str, bool, str]:
    """Execute the search and return (results, effective_mode, degraded, reason).

    Degradation semantics:
      - If the embedding runtime is not importable → keyword, degraded=True
      - If the model cannot be loaded (e.g. not installed) → keyword, degraded=True
      - If no embeddings in store → keyword, degraded=True (no build_index call)

    ``entity_type`` is threaded only into keyword-path ``fts.search()``
    calls — planning entities are never embedded, so semantic/hybrid mode
    calls to ``vector.search``/``hybrid.search`` never receive it. This
    keeps the palette's ``--entity-type`` facet structurally confined to the
    ~140 ms keyword floor, never the ~3.6 s semantic/hybrid path.
    """
    from ..search.database import Database
    from ..search.reader import KnowledgeReader
    from ..search.fts import FTSSearch

    db_path = cfab_dir / "knowledge.db"
    knowledge_root = cfab_dir / "knowledge"

    db = Database(db_path)
    reader = KnowledgeReader(knowledge_root)
    fts = FTSSearch(db, reader)

    # -----------------------------------------------------------------
    # keyword — always available
    # -----------------------------------------------------------------
    if mode == "keyword":
        return (
            fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
            "keyword",
            False,
            "",
        )

    # -----------------------------------------------------------------
    # semantic / hybrid / auto — may degrade
    # -----------------------------------------------------------------

    # Step 1: the embedding runtime must be importable
    try:
        from ..search.embedder import ensure_runtime
        ensure_runtime()
    except ImportError as exc:
        missing = exc.name or str(exc)
        return (
            fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
            "keyword",
            True,
            f"search runtime not installed ({missing}); semantic search unavailable",
        )

    # Step 2: try to load the model from local disk
    try:
        from ..search.vector import get_model, VectorIndex, NoEmbeddingsError
        get_model()  # raises ModelNotFoundError when no local copy exists
    except Exception as exc:  # any load failure degrades
        return (
            fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
            "keyword",
            True,
            f"embedding model not available: {exc}",
        )

    vector = VectorIndex(db, reader)

    # Step 3: check embeddings exist (no build_index call!)
    if not vector.embeddings_exist():
        return (
            fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
            "keyword",
            True,
            "no embeddings in store — run 'cfab rebuild' to build the vector index",
        )

    # -----------------------------------------------------------------
    # All checks passed — run the requested mode
    # -----------------------------------------------------------------

    if mode == "semantic":
        try:
            results = vector.search(query, project_id, doc_type, limit)
            return results, "semantic", False, ""
        except NoEmbeddingsError as exc:
            return (
                fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
                "keyword",
                True,
                str(exc),
            )

    elif mode == "hybrid":
        from ..search.hybrid import HybridSearch
        hybrid = HybridSearch(fts, vector)
        try:
            results = hybrid.search(query, project_id, doc_type, limit)
            return results, "hybrid", False, ""
        except Exception as exc:
            return (
                fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
                "keyword",
                True,
                f"hybrid search failed: {exc}",
            )

    elif mode == "auto":
        # Run keyword first; escalate to semantic if no results
        keyword_results = fts.search(query, project_id, doc_type, limit, entity_type=entity_type)
        if keyword_results:
            return keyword_results, "keyword", False, ""
        # Escalate to semantic.  NoEmbeddingsError is an expected "nothing to
        # escalate to" condition → fall back to the (empty) keyword result
        # silently.  Any OTHER exception is a genuine semantic-path failure and
        # MUST surface as a degraded result with a reason (W-2) — never be
        # swallowed as a normal keyword success.
        try:
            semantic_results = vector.search(query, project_id, doc_type, limit)
            return semantic_results, "semantic", False, ""
        except NoEmbeddingsError:
            return keyword_results, "keyword", False, ""
        except Exception as exc:
            return (
                keyword_results,
                "keyword",
                True,
                f"semantic escalation failed: {exc}",
            )

    # Fallback (unreachable given Click choices)
    return (
        fts.search(query, project_id, doc_type, limit, entity_type=entity_type),
        "keyword",
        False,
        "",
    )
