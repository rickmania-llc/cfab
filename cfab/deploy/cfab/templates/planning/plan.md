# {Feature Name} — {RD Scope} Implementation Plan

**Source RD**: [{rd-slug}.md](../rds/{rd-slug}.md)
**Scope**: {project-id} | {layer}

---

## Implementation Order

{Sequenced list of RD requirements in dependency order. Each entry references
the RD requirement by number and title, with a brief note on why it's ordered here.}

1. **{RD Requirement Title}** (RD Req #{N})
   - {Why this goes first — e.g., "foundation model other requirements depend on"}

2. **{RD Requirement Title}** (RD Req #{N})
   - {Ordering rationale}

3. **{RD Requirement Title}** (RD Req #{N})
   - {Ordering rationale}

---

## Cross-Cutting Concerns

{Issues that span multiple requirements. Only include sections that apply.}

### Backward Compatibility
- {Notes on maintaining backward compatibility, if applicable}

### Testing
- Sequence unit-test work alongside each requirement per the RD's Unit Test Plan (do not re-specify framework, structure, or scenarios here — the RD owns those).
- {Note any integration / manual verification steps not already covered by the RD's Unit Test Plan, if applicable.}

### Performance
- {Performance considerations, if applicable}

### Security
- {Security considerations, if applicable}

---

## Completion Checklist

{Checklist derived from RD acceptance criteria plus any plan-level verification.}

- [ ] {Criterion from RD acceptance criteria}
- [ ] {Criterion from RD acceptance criteria}
- [ ] {Additional verification item discovered during planning}
