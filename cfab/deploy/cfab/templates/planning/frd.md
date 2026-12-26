# Feature Request Document: {Feature Name}

**Epic:** {epic-slug}  
**Size:** {S | M | L} (~{n} requirements, {codebases}, test surface {none | unit | e2e-local | e2e-deployed})  
**Status:** {defined | ready | complete}

---

## Summary

{Plain-language explanation of what we're building and why. Answer: "If someone asked what this feature is, what would I tell them?"

Include a concrete example if helpful:

"For example, when a warehouse manager sets a low-stock threshold of 50 units for a product, the system will automatically send a push notification to their mobile device when inventory drops below that level."}

---

## Prerequisites

{Setup and understanding requirements before the developer can begin work.}

- Get {environment} set up and running
- General testing of {system}, especially {critical functionality}
- Understand how {process/script} works
- Review {relevant code area}

---

## Research Dependencies

{Quests that provide domain knowledge for this feature. This section links the Planning Layer research to the implementation work.}

### Complete (Grails Available)

| Quest | Grail | Provides |
|-------|-------|----------|
| {quest-slug} | [grail.md](../quests/{quest-slug}/grail.md) | {what knowledge this provides} |

### Pending (Research Needed)

| Quest | Goal | Provides |
|-------|------|----------|
| {quest-slug} | [goal.md](../quests/{quest-slug}/goal.md) | {what knowledge this will provide} |

*Note: Feature becomes READY when all pending Quests are complete.*

---

## Requirements

{Feature requirements from a *what* perspective, not *how*. Be specific about what needs to be built, but leave technical implementation to the engineer.}

- {Requirement 1: what the feature does}
- {Requirement 2: business logic to implement}
- Like in {existing system}, if {condition}, {action}
- Add a new {field} to track {information}
- Update the UI to display {information}

---

## Acceptance Criteria

{How we'll verify this feature is complete and working correctly.}

- [ ] {Testable criterion 1}
- [ ] {Testable criterion 2}
- [ ] {Testable criterion 3}

---

## Related Knowledge

{Links to Knowledge Layer documentation relevant to this feature. These provide implementation context beyond the Quest research.}

| Type | Document | Relevance |
|------|----------|-----------|
| System | `{project}/systems/{slug}.md` | {why it's relevant} |
| Integration | `integrations/{slug}.md` | {why it's relevant} |
| Code Map | `{project}/code-map/{path}/index.md` | {entry point for X} |

---

## Notes

{Optional section for additional context, constraints, or considerations.}

- {Note 1}
- {Note 2}

---

<!-- Template Usage Notes (remove from final FRD)

FRD SIZING:
Sizes describe scope, never time or cost (no sprints, weeks, hours, dollars or tokens):
- S  — one component in one codebase, up to ~5 requirements, unit tests or none
- M  — one codebase, a few components, ~5-15 requirements, testing that already exists
- L  — a new subsystem, two codebases, ~15-30 requirements, deployed end-to-end testing, or a risky change
- XL — more than one factory run should carry: split it into Features of L or smaller
Round up between sizes. The feature-creator agent's Sizing Guide has the full rules.

Below S: Skip Planning Layer, create an issue directly

FEATURE STATUSES:
- defined: FRD exists, Quest references defined (some may be pending)
- ready: All referenced Quests complete (have Grails)
- complete: Has RDs and Implementation Plans

KEY PRINCIPLES:

Be Specific But Not Prescriptive:
✓ "Add a new 'threshold' field to the StockLevel model"
✗ "Create a function called checkThreshold() at line 45..."

Focus on What, Not How:
✓ "Allow administrators to configure notification thresholds per product"
✗ "Create a React component with useState hooks..."

Reference Existing Patterns:
- "Like the existing stock alerts: if a threshold is breached, queue a notification"
- "The configuration UI should mirror the existing settings panel"

RESEARCH DEPENDENCIES:
This section links Planning Layer to CFAB Factory:
- Grails provide domain knowledge for implementation
- Pending Quests block the feature from being READY
- When all Quests complete, feature transitions to READY

CFAB HANDOFF:
This FRD is input to CFAB Factory. The engineer will:
1. Read Grails for domain understanding
2. Investigate items in Related Knowledge
3. Create Implementation Plan (technical spec)
4. Generate User Stories

-->
