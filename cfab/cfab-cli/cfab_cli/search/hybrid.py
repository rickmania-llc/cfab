"""Hybrid search combining FTS5 and vector search via Reciprocal Rank Fusion.

Lifted from cfab_mcp.index.hybrid — no mcp.* imports.
"""

import logging
from typing import Optional

from .config import DEFAULT_SEARCH_LIMIT, RRF_K
from .fts import FTSSearch
from .vector import VectorIndex

logger = logging.getLogger("cfab.search.hybrid")


class HybridSearch:
    """Combines keyword and semantic search using Reciprocal Rank Fusion (RRF).

    RRF score = Σ 1/(k + rank) for each result list.
    """

    def __init__(self, fts: FTSSearch, vector: VectorIndex) -> None:
        self.fts = fts
        self.vector = vector

    def search(
        self,
        query: str,
        project_id: Optional[str] = None,
        doc_type: Optional[str] = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
        rrf_k: int = RRF_K,
    ) -> list[dict]:
        """Hybrid search using Reciprocal Rank Fusion.

        Combines keyword and semantic result lists.  Documents appearing in
        both lists receive boosted scores.

        Args:
            query: Search query string.
            project_id: Optional project filter.
            doc_type: Optional document type filter.
            limit: Maximum number of results.
            rrf_k: RRF smoothing constant (higher = less aggressive re-ranking).

        Returns:
            List of result dicts sorted by combined RRF score.
        """
        fts_results = self.fts.search(query, project_id, doc_type, limit=limit * 2)
        vector_results = self.vector.search(query, project_id, doc_type, limit=limit * 2)

        rrf_scores: dict[str, float] = {}
        result_data: dict[str, dict] = {}

        for rank, result in enumerate(fts_results):
            path = result["path"]
            rrf_scores[path] = rrf_scores.get(path, 0.0) + 1.0 / (rrf_k + rank + 1)
            result_data[path] = result
            result_data[path]["keyword_rank"] = rank + 1
            result_data[path]["keyword_score"] = result.get("score", 0)

        for rank, result in enumerate(vector_results):
            path = result["path"]
            rrf_scores[path] = rrf_scores.get(path, 0.0) + 1.0 / (rrf_k + rank + 1)

            if path in result_data:
                result_data[path]["semantic_rank"] = rank + 1
                result_data[path]["semantic_score"] = result.get("score", 0)
                result_data[path]["in_both"] = True
            else:
                result_data[path] = result
                result_data[path]["semantic_rank"] = rank + 1
                result_data[path]["semantic_score"] = result.get("score", 0)
                result_data[path]["in_both"] = False

        sorted_paths = sorted(
            rrf_scores.keys(),
            key=lambda p: rrf_scores[p],
            reverse=True,
        )

        results: list[dict] = []
        for path in sorted_paths[:limit]:
            result = result_data[path].copy()
            result["combined_score"] = rrf_scores[path]
            result["score"] = rrf_scores[path]
            results.append(result)

        return results
