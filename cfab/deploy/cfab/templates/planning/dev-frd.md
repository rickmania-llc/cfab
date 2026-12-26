# Feature Request Document: {Feature Name}

**Size:** {S | M | L} (~{n} requirements, {codebases}, test surface {none | unit | e2e-local | e2e-deployed})

---

## Summary

{Plain-language explanation of what we're building and why. Answer: "If someone asked what this feature is, what would I tell them?"

Include a concrete example if helpful:

"For example, when a developer needs to add a configuration cleanup utility, this dev FRD describes the feature requirements directly without requiring quest research or grail documentation."}

---

## Prerequisites

{Setup and understanding requirements before the developer can begin work.}

- Get {environment} set up and running
- General testing of {system}, especially {critical functionality}
- Understand how {process/script} works
- Review {relevant code area}

---

## Research

{Topics the developer should investigate independently before implementation. Unlike the standard FRD's "Research Dependencies" section, this does NOT reference quests or grails — it lists areas of the codebase, documentation, or domain knowledge the developer should explore on their own.}

- Investigate {topic 1}: {what to understand and where to look}
- Investigate {topic 2}: {what to understand and where to look}
- Review {existing pattern or module}: {why it's relevant}

---

## Requirements

{Feature requirements from a *what* perspective, not *how*. Be specific about what needs to be built, but leave technical implementation to the engineer.}

- {Requirement 1: what the feature does}
- {Requirement 2: business logic to implement}
- Like in {existing system}, if {condition}, {action}
- Add a new {field} to track {information}
- Update the UI to display {information}

---

## Notes

{Optional section for additional context, constraints, or considerations.}

- {Note 1}
- {Note 2}

---

<!-- Template Usage Notes (remove from final dev FRD)

DEV FRD SIZING:
Sizes describe scope, never time or cost (no sprints, weeks, hours, dollars or tokens):
- S  — one component in one codebase, up to ~5 requirements, unit tests or none
- M  — one codebase, a few components, ~5-15 requirements, testing that already exists
- L  — a new subsystem, two codebases, ~15-30 requirements, deployed end-to-end testing, or a risky change
- XL — more than one factory run should carry: split it into Features of L or smaller
Round up between sizes. The feature-creator agent's Sizing Guide has the full rules.

Below S: Skip Planning Layer, create an issue directly

DEV FRD vs STANDARD FRD:
Dev FRDs bypass the quest/grail/RD/plan pipeline entirely:
- No Research Dependencies section (no quest/grail references)
- No Related Knowledge section
- No Acceptance Criteria section (criteria live in the RD/plan layer)
- No Status progression (dev_frd status is terminal, set at creation)
- No Epic metadata line (epic context is implicit from directory)
- "Research" section replaces "Research Dependencies" — lists topics
  for the developer to investigate independently, not quest references

Dev FRDs are appropriate when:
- The feature scope is well-understood without formal research
- Domain knowledge already exists in the team or codebase
- A single spec document is sufficient to begin implementation
- The quest/grail pipeline would add overhead without value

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

CFAB HANDOFF:
This dev FRD is input to CFAB Factory. The engineer will:
1. Read the Research section for investigation topics
2. Create an Implementation Plan (technical spec) directly
3. Generate User Stories
(Steps skip the quest/grail research pipeline)

-->
