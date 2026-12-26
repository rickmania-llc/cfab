# Projects Directory

This directory contains indexed project knowledge.

Each subdirectory corresponds to an indexed project and contains:
- `index.json` - Project entry point
- `overview.md` - Project summary
- `tech-stack.md` - Technologies and patterns
- `code-map/` - Hierarchical documentation
- `systems/` - System documentation (optional)

A project is registered with `cfab register-project`, usually through `/cfab-index`, which also
runs its initial index; once complete, `cfab index update-codemap`/`refine-codemap` (via the
`knowledge-index` sub-agent) maintain a project's code-map here.
