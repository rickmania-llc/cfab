# Requirements Document: {RD Name}

**Feature:** {feature-slug}  
**Epic:** {epic-slug}  
**Scope:** {project-id} | {layer: backend/frontend/full-stack}  
**Complexity:** {simple | moderate | complex}  
**Order:** {N} of {total}

---

## Objective

{One paragraph describing what this RD produces. If the Feature was 
decomposed into multiple RDs, explain what subset of the Feature this 
RD covers and how it relates to other RDs in the set.}

---

## Research Foundation

{Grails and Knowledge Layer documents that inform this work. Only include 
documents relevant to THIS RD's scope.}

| Document | Type | Provides |
|----------|------|----------|
| [grail.md](../quests/{quest-slug}/grail.md) | Grail | {what knowledge this provides} |
| [{project}/systems/{slug}.md]({path}) | System | {what context this provides} |
| [{project}/code-map/{path}/index.md]({path}) | Code Map | {entry points and structure} |

---

## Technical Context

{Key technical details extracted from research that the plan-writer needs.
This section grounds the requirements in the actual codebase.}

### Models & Data

{Primary data models involved, their relationships, and key fields.}

- **{ModelName}**: {purpose} — key fields: {field1}, {field2}
- **{ModelName}**: {purpose} — relates to {OtherModel} via {relationship type}

### Services & Components

{Key services, controllers, or components that will be created or modified.}

- **{ServiceName}** (`{path}`): {responsibility}
- **{ComponentName}** (`{path}`): {responsibility}

### API Surface

{Endpoints to create or modify, if applicable. Omit section if no API work.}

| Method | Endpoint | Purpose |
|--------|----------|---------|
| {GET/POST/PUT/DELETE} | `/api/{path}` | {what it does} |

### Patterns to Follow

{Existing patterns in the codebase that should be followed for consistency.}

- {Pattern description} — reference: `{file path}`
- {Pattern description} — reference: `{file path}`

---

## Requirements

{Numbered, technical requirements scoped to this RD. More specific than 
FRD requirements — includes file areas, model names, and technical approach.
These are the items the plan-writer will expand into detailed implementation.}

### 1. {Requirement Title}

{Description with technical specificity. What needs to be built and 
where in the codebase it belongs.}

**Affects:**
- `{file/directory}` — {what changes or additions}
- `{file/directory}` — {what changes or additions}

**Pattern:** Follow `{existing file}` as reference

**Notes:** {Constraints, edge cases, or implementation considerations}

---

### 2. {Requirement Title}

{Description with technical specificity.}

**Affects:**
- `{file/directory}` — {what changes}

**Pattern:** {Reference to existing pattern, or "New pattern needed"}

**Notes:** {Notes}

---

### 3. {Requirement Title}

{Continue for each requirement scoped to this RD...}

---

## File References

{Files that will be created, modified, or used as reference patterns.
Categorize each file by action type.}

- **Create**: `{project-id}:src/{path}` — {what this new file contains}
- **Create**: `{project-id}:src/{path}` — {what this new file contains}
- **Modify**: `{project-id}:src/{path}` — {what changes are needed}
- **Modify**: `{project-id}:src/{path}` — {what changes are needed}
- **Reference**: `{project-id}:src/{path}` — {use as pattern for what}

---

## Acceptance Criteria

{Inherited from FRD, filtered to criteria relevant to this RD's scope.
These will be expanded with technical detail in the Implementation Plan.}

- [ ] {Criterion relevant to this RD}
- [ ] {Criterion relevant to this RD}
- [ ] {Criterion relevant to this RD}

---

## Dependencies

{Dependencies on other RDs, external systems, or prerequisites.}

### Other RDs in This Feature

{If Feature has multiple RDs, note the dependency relationships.
Omit section if this is the only RD.}

- **Depends on:** {rd-slug} — {what it needs from that RD}
- **Blocks:** {rd-slug} — {what this RD provides that others need}

### External Dependencies

{Prerequisites outside the RD system.}

- {External dependency, prerequisite, or constraint}

---

## Notes for Implementation

{Guidance, warnings, or considerations for implementation planning
and execution.}

- {Note about complexity, risk areas, or things to watch for}
- {Note about patterns to follow or avoid}
- {Note about coordination with other RDs if applicable}

---

## Unit Test Plan

{The final section of the RD. Instructs the Factory how to test the
work without enumerating every file the Factory may create. Has three
parts: discovered context (concrete), coverage policy (standing rule),
per-requirement scenarios (specification).

OMIT THIS ENTIRE SECTION if Test Discovery found no existing test
structure in the project (no test framework, no test directory, no
test files). Do not invent or recommend a framework — the Factory
will not write tests for this RD. When omitted, add this line to
Notes for Implementation: "Project has no test structure; no unit
tests required for this RD."}

### Discovered Context

{Captured during Test Discovery research — fill in with what was found
in the target project's codebase.}

- **Test framework:** {e.g. pytest 8.x, vitest 1.x, go test}
- **Runner command:** {e.g. `pytest`, `npm test`, `go test ./...`}
- **Test directory layout:** {e.g. `tests/` parallel tree, `__tests__/`
  colocated, `*_test.go` siblings}
- **Naming convention:** {e.g. `test_*.py`, `*.test.ts`, `*_test.go`}
- **Coverage tool:** {e.g. coverage.py + `pytest --cov`, c8, nyc} —
  invocation: `{command}`
- **Reference test files:** mirror style from `{path/to/example_test}`
  and `{path/to/another_test}`

### Coverage Policy

{Standing rule the Factory applies to every file it produces — including
helpers, types, and utilities the RD did not anticipate.}

- Every new module, class, or exported function gets unit tests.
- Target full coverage of new code: all branches, error paths, and
  edge cases.
- Mirror the discovered directory layout and naming convention for any
  new test files.
- Use the discovered framework, fixture style, and mocking approach.
- Run the coverage tool after implementation; verify new code reaches
  100% coverage before marking the requirement complete.

### Per-Requirement Test Scenarios

{Specification-level test cases per numbered requirement above. Lists
WHAT must be verified, not WHERE the test file lives. Stays valid even
if the Factory adds files the RD did not name.}

#### Requirement 1: {Title}
- **Happy path:** {scenario}
- **Edge cases:** {scenario}, {scenario}
- **Error paths:** {scenario}, {scenario}

#### Requirement 2: {Title}
- **Happy path:** {scenario}
- **Edge cases:** {scenario}
- **Error paths:** {scenario}

#### Requirement 3: {Title}
- {Continue for each requirement...}

---

<!-- Template Notes (remove from final output)

RD COMPLEXITY LEVELS:
- simple: 1-2 requirements, single area of codebase
- moderate: 3-4 requirements, multiple related areas
- complex: 5+ requirements, significant new functionality

SCOPE VALUES:
- Use project-id for project-specific RDs (e.g., "inventory-service")
- Add layer qualifier if splitting within project (e.g., "inventory-service | backend")

RESEARCH FOUNDATION:
- Only include docs actually relevant to THIS RD
- Grails provide domain knowledge
- Systems provide architectural context  
- Code Maps provide navigation entry points

FILE REFERENCES:
- Categorize as Create, Modify, or Reference
- Create: new files to be added
- Modify: existing files that need changes
- Reference: existing files to use as patterns

-->
