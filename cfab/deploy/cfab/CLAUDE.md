# CFAB Knowledge Base

CFAB is a knowledge management system that maintains comprehensive documentation of software projects, their internal systems, and cross-project integrations.

## Purpose

Give AI assistants complete understanding of your technical ecosystem by:
- Indexing codebases into hierarchical documentation
- Documenting functional systems that span multiple files
- Mapping integrations between projects

## Directory Structure

```
~/.cfab/
├── CLAUDE.md                   # This file
│
├── templates/
│   ├── knowledge/              # Indexer templates
│   │   ├── top_level.md        # Project root code-map
│   │   ├── mid_level.md        # Component/service index
│   │   └── leaf_level.md       # Detailed directory index
│   └── systems/
│       └── system.md           # System documentation template
│
├── scripts/
│   └── validate-repo.sh        # Git repository validation
│
└── knowledge/
    ├── projects.json           # Master project index
    │
    ├── projects/               # Indexed project data
    │   └── {project-id}/
    │       ├── index.json      # Project entry point
    │       ├── overview.md     # Project summary
    │       ├── tech-stack.md   # Technologies & patterns
    │       ├── code-map/       # Hierarchical index.md network
    │       └── systems/        # System documentation
    │
    └── integrations/           # Cross-project documentation
        ├── index.json          # Integration registry
        └── *.md                # Integration documents

├── planning/                   # Epics, quests, features, RDs, plans (gated via cfab CLI)
└── backlogs/                   # Per-project bug, fix, and vulnerability backlogs (gated via cfab backlog)
```

## Command Agents

CFAB provides three command agents (in `~/.claude/commands/`):

### /cfab-systems
Document functional systems within a project. Systems are cohesive units that span multiple files:
- User Authentication System
- Background Job Processor
- Notification Pipeline

### /cfab-integrations
Document how indexed projects communicate:
- API calls between services
- Message queues
- Shared databases

## Data Formats

### projects.json

```json
{
  "projects": [
    {
      "id": "example-api",
      "name": "Example API Service",
      "path": "/home/user/projects/example-api",
      "branch": "main",
      "indexed_at": "2025-12-12T00:00:00Z",
      "knowledge_path": "projects/example-api"
    }
  ]
}
```

### Project index.json

```json
{
  "project": "example-api",
  "name": "Example API Service",
  "description": "Backend API service",
  "entry_point": "code-map/index.md",
  "overview": "overview.md",
  "tech_stack": "tech-stack.md",
  "generated_at": "2025-12-12T00:00:00Z",
  "components": [
    {
      "name": "src",
      "path": "code-map/src/index.md",
      "description": "Source code"
    }
  ],
  "systems": []
}
```

## Quick Reference

| Task | Command |
|------|---------|
| Re-index existing project | `/cfab-knowledge` → "update" |
| List indexed projects | `/cfab-knowledge` → "status" |
| Document a system | `/cfab-systems` → "add" |
| Find cross-project connections | `/cfab-integrations` → "discover" |
