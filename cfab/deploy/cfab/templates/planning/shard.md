# Shard Template

A Shard is a focused research document that answers a specific question. Shards are internal artifacts within a Quest, later synthesized into a Grail.

---

## Template

```markdown
# Shard: {Descriptive Title}

**Question:** {The specific question this shard answers}
**Date:** {YYYY-MM-DD}
**Status:** complete | partial

---

## Summary

{2-4 sentence executive summary of findings. What did you learn? What's the answer to the question?}

---

## Findings

{Organize findings by logical topics. Use as many subsections as needed.}

### {Topic 1}

{Detailed findings on this aspect. Be specific - include file paths, function names, configuration details.}

### {Topic 2}

{Detailed findings on this aspect.}

### {Topic N}

{Additional topics as needed.}

---

## Architecture

{ASCII diagram showing relevant system architecture, data flow, or component relationships. Only include if it aids understanding.}

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│  Component  │────▶│  Component  │────▶│  Component  │
└─────────────┘     └─────────────┘     └─────────────┘
```

---

## Entry Points

{Key code locations relevant to this research. These are starting points for implementation or further investigation.}

| Component | File | Function/Route | Purpose |
|-----------|------|----------------|---------|
| {component} | `{file path}` | `{function/route}` | {what it does} |
| {component} | `{file path}` | `{function/route}` | {what it does} |

---

## Patterns & Conventions

{Patterns observed that should be followed. These inform implementation decisions.}

- **{Pattern Name}**: {description of the pattern and where it's used}
- **{Convention}**: {coding convention, naming pattern, or architectural rule}

---

## Considerations

{Things to be aware of for implementation. Gotchas, edge cases, performance concerns, security considerations.}

- {consideration 1}
- {consideration 2}

---

## Open Questions

{Anything that couldn't be fully resolved. Questions that emerged during research. Areas needing further investigation.}

- {question 1}
- {question 2}

---

## Sources

{Knowledge and code files referenced during research. Provides traceability.}

**Knowledge Layer:**
- `~/.cfab/knowledge/projects/{project}/overview.md`
- `~/.cfab/knowledge/projects/{project}/systems/{system}.md`
- `~/.cfab/knowledge/projects/{project}/code-map/{path}/index.md`

**Source Code:**
{Cite source as `project-id:path/inside/repo[:line]` — never an absolute filesystem path.}
- `{project-id}:src/auth/handler.ts:42`
- `{project-id}:src/models/user.ts`
```

---

## Guidelines

### Scope

A Shard answers **ONE specific question**. If you find yourself answering multiple distinct questions, consider splitting into multiple shards.

Good shard questions:
- "How does user authentication work in ProjectX?"
- "What is the data model for inventory items?"
- "How do ProjectA and ProjectB communicate?"

Bad shard questions (too broad):
- "How does the system work?"
- "What should we build?"

### Depth

Go deep enough to be useful for implementation:
- Include specific file paths and function names
- Note configuration requirements
- Document error handling approaches
- Identify integration points

### Status

- **complete**: The question is fully answered
- **partial**: Some aspects couldn't be resolved (document in Open Questions)

### Entry Points

Entry points are critical - they tell implementers where to start. Include:
- API routes/endpoints
- Main functions
- Configuration files
- Database models
- Key classes/modules

### Architecture Diagrams

Use ASCII diagrams for:
- Data flow
- System interactions
- Component relationships
- Request/response flows

Keep diagrams simple and focused on what's relevant to the question.

---

## Example

```markdown
# Shard: Inventory API Authentication Flow

**Question:** How does authentication work in the Inventory API?
**Date:** 2025-12-26
**Status:** complete

---

## Summary

The Inventory API uses JWT-based authentication with refresh tokens. Tokens are validated by middleware on every request. The auth system integrates with the central Identity Service for user verification.

---

## Findings

### Token Structure

JWTs contain user ID, roles, and expiration. Tokens expire after 15 minutes, with refresh tokens valid for 7 days.

```json
{
  "sub": "user-uuid",
  "roles": ["inventory-admin", "warehouse-read"],
  "exp": 1703612400,
  "iat": 1703611500
}
```

### Middleware Chain

All API routes pass through the auth middleware stack:
1. `extractToken` - Pulls JWT from Authorization header
2. `validateToken` - Verifies signature and expiration
3. `loadUser` - Fetches user context from cache/database
4. `checkPermissions` - Route-specific permission checks

### Identity Service Integration

User verification happens via gRPC call to Identity Service. Results are cached in Redis for 5 minutes to reduce latency.

---

## Architecture

```
┌──────────┐     ┌─────────────┐     ┌──────────────┐
│  Client  │────▶│  API Guard  │────▶│  Route       │
└──────────┘     └─────────────┘     └──────────────┘
                       │
                       ▼
               ┌───────────────┐     ┌──────────────┐
               │  Redis Cache  │◀───▶│  Identity    │
               └───────────────┘     │  Service     │
                                     └──────────────┘
```

---

## Entry Points

| Component | File | Function/Route | Purpose |
|-----------|------|----------------|---------|
| Middleware | `src/middleware/auth.ts` | `validateToken()` | JWT validation |
| Middleware | `src/middleware/auth.ts` | `checkPermissions()` | Role checking |
| Service | `src/services/identity.ts` | `verifyUser()` | Identity Service client |
| Config | `src/config/auth.ts` | - | JWT secrets, expiry settings |

---

## Patterns & Conventions

- **Guard Pattern**: All routes use `@UseGuards(AuthGuard)` decorator
- **Role Decorator**: Permissions specified via `@Roles('inventory-admin')`
- **Error Format**: Auth failures return `{ error: 'UNAUTHORIZED', message: '...' }`

---

## Considerations

- Token refresh must happen client-side before expiration
- Redis cache failure falls back to direct Identity Service call (slower)
- Rate limiting applies per-user based on JWT sub claim

---

## Open Questions

- How are service-to-service calls authenticated? (Not user JWTs)
- What happens when Identity Service is unavailable?

---

## Sources

**Knowledge Layer:**
- `~/.cfab/knowledge/projects/inventory-api/systems/authentication.md`
- `~/.cfab/knowledge/projects/inventory-api/code-map/src/middleware/index.md`

**Source Code:**
- `inventory-api:src/middleware/auth.ts`
- `inventory-api:src/services/identity.ts`
- `inventory-api:src/config/auth.ts`
```

---

*Shard Template v1.0 - CFAB Planning Layer*
