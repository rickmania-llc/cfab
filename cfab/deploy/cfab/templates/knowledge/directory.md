# {Directory Name}

> {One sentence: what this directory contains and why it exists}

## Contents

| File/Dir | Purpose |
|----------|---------|
| `{file1.ts}` | {one-line description} |
| `{file2.ts}` | {one-line description} |
| `{subdir}/` | {one-line description} → [index](subdir/index.md) |

## Architecture

{Optional: Simple diagram if data flow isn't obvious from file names}

```
{Request} → {Handler} → {Database}
```

## Key Patterns

{Only document patterns that aren't obvious from reading the code}

- **{Pattern name}**: {brief explanation}
- **{Pattern name}**: {brief explanation}

## API Routes

{Only for directories that define routes}

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/resource` | {description} |
| POST | `/resource` | {description} |

## Environment Variables

{Only list variables specific to this directory}

| Variable | Purpose |
|----------|---------|
| `{VAR}` | {what it configures} |

## Gotchas

{Non-obvious issues, bugs, security concerns - things that would bite someone}

- {gotcha 1}
- {gotcha 2}

## Navigation

- **Up**: [../](../index.md)
- **Related**: [{sibling}/](../{sibling}/index.md)

---

**Template Notes (remove from output):**

This template replaces both mid_level.md and leaf_level.md.

**DO NOT document:**
- Function parameters and return types (Claude can read the code)
- Step-by-step function behavior (Claude can read the code)
- Every interface and type (Claude can read the code)
- Code examples copied from source (Claude has the source)

**DO document:**
- What this directory IS (purpose)
- What's IN it (file list with one-liners)
- How pieces CONNECT (architecture, only if non-obvious)
- What's NOT OBVIOUS (gotchas, known bugs, security issues)
- Where to GO NEXT (navigation)

**Target length:** 30-60 lines of actual content

**The goal:** Help Claude know WHERE to look, not WHAT the code does.
Claude can read the code itself - this just provides navigation context.