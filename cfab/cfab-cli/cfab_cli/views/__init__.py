"""Read/retrieval layer for the cfab CLI.

This package contains the curated read-surface: list, show, context bundles,
project path resolution, and the validate/doctor presentation.

It imports the shared readers (KnowledgeReader, PlanningReader) and the gateway
envelope — it NEVER imports from the write/consistency engine (cfab_cli.engine)
or the search core (cfab_cli.search).
The two roadmap modules are the exception: ``roadmap_model`` imports the pure
``latest_sign_off`` and ``roadmap_reader`` imports ``run_feature`` lazily.
"""
