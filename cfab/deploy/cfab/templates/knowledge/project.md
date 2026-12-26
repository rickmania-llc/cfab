# {Project Name}

> {One-line description of what this project does}

## Quick Reference

| | |
|-|-|
| **Stack** | {language/framework, e.g., "Node.js/Express, MongoDB"} |
| **Run** | `{command to start, e.g., "yarn start"}` |
| **Test** | `{command to test, e.g., "yarn test"}` |
| **Port** | {default port if applicable} |

## What This Does

{2-3 sentences explaining the project's purpose and role in the larger system. What problem does it solve? Who/what uses it?}

## Structure

```
{project}/
├── {dir1}/          # {one-line purpose}
├── {dir2}/          # {one-line purpose}
├── {dir3}/          # {one-line purpose}
└── {config-files}   # Configuration
```

## Architecture

{Simple ASCII diagram showing major data flow - only if it helps understanding}

```
{Input} → {Processing} → {Output}
              ↓
         {Database}
```

## External Integrations

{Only if this project talks to other services/systems}

| Service | How | Purpose |
|---------|-----|---------|
| {service-name} | {REST/WS/Queue} | {what data flows} |

## Entry Points

- **Main**: `{file}` - {what starts here}
- **API**: `{file}` - {routes defined here}
- **Config**: `{file}` - {environment/settings}

## Gotchas

{Non-obvious things someone working in this codebase should know}

- {gotcha 1}
- {gotcha 2}

---

**Template Notes (remove from output):**
- Keep this under 50 lines of actual content
- Only document what can't be easily discovered by reading code
- Focus on "where to look" not "what it does in detail"
- Architecture diagram is optional - skip if trivial