"""factory_bookkeeping — Deterministic file I/O for the /cfab-factory CLI orchestrator.

This package is invoked via `python3 -m factory_bookkeeping <command> ...` and
performs every deterministic write the CLI orchestrator needs:

- run-state.json (atomic-rename)
- project.json in run-dir (atomic-rename, schemaVersion:2)
- feature.json factory_runs[] / plans[] updates (flock + atomic-rename)
- QC / Triage / e2e report mirroring to feature-dir
- DIFF.md + diff.html generation
- Worktree bootstrap

It is intentionally self-contained: it holds its own copy of every contract
surface (PHASES whitelist, run-state schema, project.json field names,
feature.json structure).

Recipe A: terminal writes only — the package never writes status="running"
to disk for v1. Status starts at "completed", "failed" or "cancelled".

The companion patch (Req 6/7/8) adds a `source: "cli"` and
`last_heartbeat_at` field for live UI visibility via the filesystem
watcher.
"""

__version__ = "0.1.0"
