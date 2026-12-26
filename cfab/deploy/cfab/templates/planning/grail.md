# Grail Template

A Grail is the synthesized output of a Quest - comprehensive domain knowledge created by combining all shard research into a cohesive document.

---

## Template

```markdown
# Grail: {Quest Name}

**Quest:** {quest-slug}
**Completed:** {YYYY-MM-DD}
**Shards Synthesized:** {N}

---

## Summary

{Executive summary of the complete domain knowledge gained from this quest. 3-5 sentences covering the key understanding. This should enable a reader to quickly grasp what was learned.}

---

## Domain Knowledge

{Main body of the grail - organized by THEME, not by original shard. This section synthesizes and integrates findings from all shards into cohesive coverage of the domain.}

### {Theme 1}

{Comprehensive coverage of this aspect of the domain. Integrate findings from multiple shards. Write for someone who needs to understand this to implement features.}

### {Theme 2}

{Another thematic section. Group related concepts together regardless of which shard they came from.}

### {Theme N}

{Additional themes as needed to fully cover the domain.}

---

## Architecture

{Comprehensive ASCII diagram(s) showing the full system/domain architecture. This should give a complete picture, not just individual component views.}

```
┌─────────────────┐         ┌─────────────────┐
│                 │         │                 │
│   Component A   │────────▶│   Component B   │
│                 │         │                 │
└────────┬────────┘         └────────┬────────┘
         │                           │
         ▼                           ▼
┌─────────────────┐         ┌─────────────────┐
│                 │         │                 │
│   Component C   │◀───────▶│   Component D   │
│                 │         │                 │
└─────────────────┘         └─────────────────┘
```

{Explanation of the architecture, data flows, and key relationships.}

---

## Entry Points

{Consolidated table of ALL key code locations from all shards. Deduplicated and organized by component or flow.}

| Component | File | Function/Route | Purpose |
|-----------|------|----------------|---------|
| {component} | `{file path}` | `{function/route}` | {what it does} |
| {component} | `{file path}` | `{function/route}` | {what it does} |

---

## Patterns & Conventions

{Consolidated patterns observed across all research. These guide implementation decisions.}

- **{Pattern Name}**: {Description of the pattern, where it's used, and why}
- **{Convention}**: {Coding convention, naming pattern, or architectural rule to follow}
- **{Practice}**: {Best practice observed in the codebase}

---

## Implementation Guidance

{Actionable recommendations based on the complete research. This section helps someone go from understanding to implementation.}

### Recommended Approach

{What overall approach should implementers take based on the research?}

### Key Considerations

- {Important consideration 1}
- {Important consideration 2}
- {Important consideration 3}

### Pitfalls to Avoid

- {Common mistake or pitfall 1}
- {Common mistake or pitfall 2}

### Integration Points

{Where and how new code should integrate with existing systems}

---

## Open Questions

{Consolidated list of unresolved questions from all shards, plus any new questions that emerged during synthesis. These may require additional research or decisions.}

- {Unresolved question 1}
- {Unresolved question 2}

---

## Shard Index

{Reference to the source shards for traceability}

| Shard | Question Answered | Status |
|-------|-------------------|--------|
| [{shard-slug}](shards/{shard-slug}.md) | {question} | complete |
| [{shard-slug}](shards/{shard-slug}.md) | {question} | complete |

---

## Sources

{Consolidated and deduplicated sources from all shards}

**Knowledge Layer:**
- `~/.cfab/knowledge/projects/{project}/overview.md`
- `~/.cfab/knowledge/projects/{project}/systems/{system}.md`

**Source Code:**
{Cite source as `project-id:path/inside/repo[:line]` — never an absolute filesystem path.}
- `{project-id}:src/path/to/file.ts:120-145`
- `{project-id}:src/other/file.ts`
```

---

## Guidelines

### Purpose

A Grail serves as the **authoritative domain knowledge** for a Quest. It should:
- Enable someone to understand the domain without reading individual shards
- Provide clear guidance for implementation
- Serve as a reference during feature development

### Synthesis vs. Summary

A Grail is **synthesized knowledge**, not a summary of shards:
- Integrate findings across shards into cohesive themes
- Resolve contradictions or note them explicitly
- Create new insights from combined understanding
- Eliminate redundancy between shards

### Organization

Organize by **theme**, not by shard:
- Group related concepts regardless of source
- Create a logical narrative flow
- Structure for the reader (implementer), not the researcher

### Completeness

A Grail should be **self-contained**:
- Reader shouldn't need to read individual shards
- All key findings should be represented
- Entry points should be comprehensive
- Patterns should be consolidated

### Actionability

A Grail should **enable implementation**:
- Clear entry points for starting work
- Specific recommendations and guidance
- Identified patterns to follow
- Pitfalls to avoid

---

## Quality Checklist

Before finalizing a Grail:

- [ ] Summary captures the essential understanding
- [ ] Domain knowledge is organized by theme, not shard
- [ ] Architecture diagram shows the complete picture
- [ ] Entry points table is comprehensive and deduplicated
- [ ] Patterns are consolidated and actionable
- [ ] Implementation guidance is specific
- [ ] Open questions are documented
- [ ] All shards are referenced in the index
- [ ] Sources are consolidated and deduplicated

---

*Grail Template v1.0 - CFAB Planning Layer*
