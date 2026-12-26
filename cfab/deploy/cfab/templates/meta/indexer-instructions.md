# Indexer Agent - Template Usage Instructions

This document provides the template references and instructions for initial project indexing (creating
a brand-new project's documentation from scratch) to produce consistent output. Initial indexing is
run by `/cfab-index` through the `cfab` gateway's index verbs (`register-project`, `index orient`,
`index write-node`, `index finalize`); `index update-codemap`/`refine-codemap` maintain a project once
it is complete.

---

## Templates Location

All meta-file templates are in `~/.cfab/templates/meta/`:

| Template | Output File | Purpose |
|----------|-------------|---------|
| `overview.md` | `{project}/overview.md` | Project summary and architecture |
| `tech-stack.md` | `{project}/tech-stack.md` | Technologies, patterns, conventions |
| `project-index-schema.md` | `{project}/index.json` | Schema reference for index.json |

Code-map templates remain in `~/.cfab/templates/knowledge/`:

| Template | Output Files | Purpose |
|----------|--------------|---------|
| `top_level.md` | `code-map/index.md` | Project root documentation |
| `mid_level.md` | `code-map/{component}/index.md` | Component/service directories |
| `leaf_level.md` | `code-map/{...}/index.md` | Detailed file/function documentation |

---

## File Creation Order

Create files in this exact order:

1. **Create output directory structure**
   ```
   mkdir -p ~/.cfab/knowledge/projects/{id}/code-map
   mkdir -p ~/.cfab/knowledge/projects/{id}/systems
   ```

2. **Read all templates**
   ```
   cat ~/.cfab/templates/meta/overview.md
   cat ~/.cfab/templates/meta/tech-stack.md
   cat ~/.cfab/templates/meta/project-index-schema.md
   cat ~/.cfab/templates/knowledge/top_level.md
   cat ~/.cfab/templates/knowledge/mid_level.md
   cat ~/.cfab/templates/knowledge/leaf_level.md
   ```

3. **Analyze project** (before writing any files)
   - Read root config files (package.json, etc.)
   - Map complete directory structure
   - Identify all major directories
   - Plan the full code-map hierarchy

4. **Create overview.md**
   - Follow `templates/meta/overview.md` structure exactly
   - Remove "Template Usage Notes" section from output
   - Architecture diagram must reflect actual discovered components

5. **Create tech-stack.md**
   - Follow `templates/meta/tech-stack.md` structure exactly
   - Remove "Template Usage Notes" section from output
   - Only include actually-used technologies

6. **Create code-map/ hierarchy** (depth-first)
   - `code-map/index.md` using `top_level.md` template
   - Recursively create all sub-indexes
   - Verify every link has a corresponding file

7. **Create index.json** (LAST)
   - Follow schema in `templates/meta/project-index-schema.md`
   - `systems` array must be empty `[]` for new projects
   - `files` array must list ALL created files

---

## overview.md Requirements

Follow the template structure:

```markdown
# {Project Name} - Project Overview

## What is {Project Name}?
{2-3 sentences}

## Role in the Ecosystem
{Project Name} is the {role} component that:
- {responsibility 1}
- {responsibility 2}
- {responsibility 3}
- {responsibility 4}

## System Architecture
{ASCII diagram - REQUIRED}

## Key Capabilities
### {Category 1}
- {capability}
...
```

**ASCII Diagram Rules:**
- Use box-drawing characters: `┌ ┐ └ ┘ │ ─ ├ ┤ ┬ ┴ ┼ ► ◄ ▲ ▼`
- Maximum width: 80 characters
- Show: external actors, internal services, data stores, external dependencies
- Show communication flow with arrows

---

## tech-stack.md Requirements

Follow the template structure with these sections:

1. **Languages & Runtimes** - table format
2. **Frameworks** - table format with component column
3. **Key Libraries** - grouped by component
4. **Data Stores** - table format
5. **External Services & Integrations** - table format
6. **Design Patterns** - architectural and code patterns
7. **Coding Conventions** - observed from actual code
8. **Build & Development** - tools and commands

**Discovery sources:**
- Package manifests (package.json, pyproject.toml, etc.)
- Import statements
- Configuration files
- Docker/compose files

---

## index.json Requirements

**Required fields:**

```json
{
  "id": "{directory-name-lowercase-hyphens}",
  "name": "{Display Name}",
  "description": "{One-line description}",
  "path": "{/absolute/path/to/project}",
  "branch": "{git-branch}",
  "indexed_at": "{ISO 8601 timestamp}",
  "entry_point": "code-map/index.md",
  "overview": "overview.md",
  "tech_stack": "tech-stack.md",
  "components": [...],
  "systems": [],
  "files": [...]
}
```

**Components array:**
- One entry per major architectural component
- Types: `backend`, `frontend`, `worker`, `service`, `library`, `cli`

**Systems array:**
- Must be empty `[]` for new indexes
- Preserve existing entries when syncing

**Files array:**
- Must include ALL generated documentation files
- Relative paths from project knowledge directory

---

## Sync Behavior

When syncing an existing project:

1. Read existing `index.json` to get current `systems` array
2. Regenerate all documentation files
3. Create new `index.json` with:
   - Updated `indexed_at` timestamp
   - Preserved `systems` array from old index
   - Updated `files` array reflecting current files
   - Updated `components` if project structure changed

---

## Verification Checklist

Before completing indexing, verify:

- [ ] `overview.md` has architecture diagram
- [ ] `overview.md` has Key Capabilities section
- [ ] `tech-stack.md` has all sections from template
- [ ] `code-map/index.md` exists with links to components
- [ ] Every linked sub-index file exists
- [ ] `index.json` has all required fields
- [ ] `index.json` `files` array is complete
- [ ] `index.json` `systems` array is `[]` (new) or preserved (sync)
