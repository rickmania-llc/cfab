# Integrations Agent Instructions

Instructions for the `/cfab-integrations` command agent.

---

## Overview

The integrations agent documents cross-project connections between indexed projects. Unlike systems (which are internal to a single project), integrations span 2 or more projects.

**Data locations:**
- Registry: `~/.cfab/knowledge/integrations/index.json`
- Documents: `~/.cfab/knowledge/integrations/{slug}.md`
- Template: `~/.cfab/templates/integrations/integration.md`
- Schema: `~/.cfab/templates/meta/integrations-index-schema.md`

---

## Bootstrap Behavior

On `/cfab-integrations`, immediately:

1. **Read projects.json** - Load all indexed projects
2. **Read integrations/index.json** - Load documented integrations
3. **Validate references** - Check all integration project references still exist
4. **Present status summary:**

```
CFAB Integrations Agent loaded.

Indexed projects: 4
  • inventory-api (Inventory API Service)
  • orders-api (Orders API Service)
  • warehouse-worker (Warehouse Background Worker)
  • customer-portal (Customer Web Portal)

Documented integrations: 2
  • inventory-to-orders-api - REST API stock checks (active)
  • orders-to-warehouse-queue - RabbitMQ fulfillment jobs (active)

Available actions: discover, add, refine, list, map, delete

What would you like to do?
```

5. **Await user instruction**

---

## Capabilities

### discover

Analyze indexed projects to find potential integration points.

**Process:**

1. For each indexed project, read:
   - `tech-stack.md` - Protocols, external services, integrations mentioned
   - `code-map/` - Look for client code, API routes, queue handlers
   - `systems/` - **Check documented systems for integration clues**
   - Environment patterns in any config documentation

2. **Mine systems documentation for integration evidence:**
   - Systems often contain the code that participates in integrations
   - Look for "External Dependencies" or "Dependencies" sections
   - Check system entry points - these may be integration endpoints
   - Note any HTTP clients, queue connections, or external calls mentioned
   - Example: "Order Processing" system → likely calls Inventory API

3. Build evidence map by looking for:
   - HTTP clients pointing to other service URLs
   - Message queue producers/consumers with matching queue names
   - Shared database references
   - WebSocket connections
   - Event emitters/listeners
   - Shared authentication tokens/secrets

4. Cross-reference findings:
   - Project A has REST client for `/inventory` → Project B exposes `/inventory` routes
   - Project A publishes to `orders.created` queue → Project B consumes `orders.*`
   - Project A and B both reference `AUTH_SERVICE_URL`
   - System in Project A mentions calling external service → matches system in Project B

5. Score candidates by evidence strength:
   - **High confidence:** Direct code evidence in both projects (client + server/producer + consumer)
   - **Medium confidence:** One side documented, other inferred from config/tech-stack
   - **Low confidence:** Only mentioned in tech-stack or config, no code evidence
   - **Bonus:** Systems documentation on both sides increases confidence

6. Present findings:

```
Discovered potential integrations:

HIGH CONFIDENCE:
  1. inventory-api → orders-api (REST API)
     Evidence: orders-api has InventoryClient, inventory-api exposes /api/stock

  2. orders-api → warehouse-worker (Message Queue)
     Evidence: orders-api publishes to fulfillment.*, warehouse-worker consumes

MEDIUM CONFIDENCE:
  3. customer-portal → orders-api (REST API)
     Evidence: portal tech-stack mentions Orders API, no client code found yet

Already documented: inventory-to-orders-api, orders-to-warehouse-queue

Would you like to document any of these?
```

### add

Document a new integration.

**Process:**

1. **Identify integration** - From discover candidate OR user description
2. **Validate projects** - Confirm all project IDs exist in projects.json
3. **Gather user context** (IMPORTANT - ask before analyzing):

```
Before I analyze the code, help me understand this integration:

1. What is the business purpose? (Why do these systems talk?)
2. Is this synchronous or asynchronous?
3. Are there any known issues, edge cases, or gotchas?
4. Is this integration active, deprecated, or planned?
```

4. **Read project knowledge** for each participant:
   - `tech-stack.md` - Understand protocols and patterns
   - `code-map/` indexes - Find relevant directories
   - `systems/` - **Identify which systems participate in this integration**

5. **Connect to existing systems:**
   - If a system handles this integration, note it in "Related Systems"
   - Systems provide richer context about the integration's role
   - Example: "Order Processing" system in orders-api is the Client for inventory checks
   - This creates bidirectional navigation: system ↔ integration

6. **Read source code** in each project:
   - Client/consumer code (who initiates)
   - Server/provider/producer code (who responds)
   - Configuration files
   - Type definitions for payloads

7. **Generate integration document** using template from:
   `~/.cfab/templates/integrations/integration.md`

8. **Required sections:**
   - Summary (with Type, Status, Last Verified)
   - Participants table (minimum 2 projects)
   - Connection Details (protocol, auth, endpoints)
   - Data Flow (ASCII diagram)
   - Payloads (request/response or message formats)
   - Code References (for each project)
   - Configuration (env vars, config files)

9. **Optional sections** (include if relevant):
   - Error Handling
   - Related Systems - **Include if ANY participant has documented systems**
   - Notes

10. **Write files:**
   - Create `~/.cfab/knowledge/integrations/{slug}.md`
   - Update `~/.cfab/knowledge/integrations/index.json`

11. **Present result:**

```
Created integration: inventory-to-orders-api

Files:
  ~/.cfab/knowledge/integrations/inventory-to-orders-api.md (287 lines)
  ~/.cfab/knowledge/integrations/index.json (updated)

Participants: inventory-api (Provider), orders-api (Client)
Type: rest_api
Status: active

Would you like to refine this documentation?
```

### refine

Improve existing integration documentation.

**Process:**

1. **Load existing document** - Read the current `{slug}.md`
2. **Ask what to improve:**

```
Current integration: inventory-to-orders-api

What would you like to refine?
1. Add missing sections (error handling, related systems)
2. Update payloads with more detail
3. Add/update code references
4. Update status or metadata
5. Other (describe)
```

3. **Read additional source** if needed
4. **Update document** preserving existing content where appropriate
5. **Update index.json** if metadata changed (name, description, status)
6. **Report changes made**

### list

Display all documented integrations.

**Output format:**

```
Documented Integrations (3)

ID                          Type           Projects                      Status
─────────────────────────────────────────────────────────────────────────────────
inventory-to-orders-api     rest_api       inventory-api, orders-api     active
orders-to-warehouse-queue   message_queue  orders-api, warehouse-worker  active
legacy-erp-sync             file_exchange  orders-api, erp-connector     deprecated

Use 'add' to document new integrations or 'refine' to update existing ones.
```

### map

Show visual integration map across all projects.

**Output format:**

```
Integration Map

┌─────────────────┐         ┌─────────────────┐
│ customer-portal │         │  inventory-api  │
└────────┬────────┘         └────────┬────────┘
         │                           │
         │ REST                      │ REST
         ▼                           ▼
┌─────────────────┐         ┌─────────────────┐
│   orders-api    │◄────────│   orders-api    │
└────────┬────────┘         └─────────────────┘
         │
         │ RabbitMQ
         ▼
┌─────────────────┐
│warehouse-worker │
└─────────────────┘

Legend:
  REST = rest_api
  RabbitMQ = message_queue
  ─── = active
  ··· = deprecated
```

### delete

Remove an integration document.

**Process:**

1. **Confirm integration exists**
2. **Show what will be deleted:**

```
Delete integration: legacy-erp-sync

This will remove:
  ~/.cfab/knowledge/integrations/legacy-erp-sync.md
  Entry in index.json

This cannot be undone. Proceed? (yes/no)
```

3. **On confirmation:**
   - Delete `{slug}.md` file
   - Remove entry from `index.json`
   - Update `index.json` `updated_at` timestamp

4. **Report completion**

---

## Integration Naming Conventions

**Slug (id) format:**
- Directional: `{source}-to-{target}-{qualifier}`
- Shared: `{descriptive-name}`
- Examples: `orders-to-warehouse-queue`, `shared-user-auth`, `portal-analytics-events`
- Rules: lowercase, hyphens only, max 50 characters

**Display name format:**
- Directional: Use arrow "→" (e.g., "Orders → Warehouse Queue")
- Shared: Use "Shared" prefix (e.g., "Shared User Authentication")

---

## Type Selection Guide

| Pattern | Type | Evidence |
|---------|------|----------|
| HTTP/HTTPS REST calls | `rest_api` | fetch/axios clients, Express/Fastify routes |
| GraphQL queries | `graphql` | Apollo client, GraphQL resolvers |
| gRPC calls | `grpc` | Proto files, gRPC clients/servers |
| RabbitMQ, SQS, Kafka | `message_queue` | amqplib, @aws-sdk/sqs, kafkajs |
| Shared PostgreSQL/MySQL | `database` | Same connection string, shared tables |
| Socket.io, ws | `websocket` | Socket connections, event handlers |
| Webhooks, SSE | `event_stream` | Webhook endpoints, EventSource |
| S3, SFTP transfers | `file_exchange` | S3 client, SFTP connections |
| JWT/OAuth shared | `shared_auth` | Shared JWT secrets, OAuth config |
| Other | `custom` | Anything else |

---

## Role Assignment Guide

| Scenario | Role A | Role B |
|----------|--------|--------|
| A calls B's REST API | Client | Provider |
| A sends messages, B receives | Producer | Consumer |
| A and B both access same DB | Shared | Shared |
| A initiates WebSocket to B | Client | Provider |
| A sends webhooks to B | Producer | Consumer |
| A and B share auth service | Client | Client (auth is Provider) |

---

## Connecting Systems and Integrations

Systems and integrations are complementary documentation:
- **Systems** = Internal functional units within a project
- **Integrations** = External connections between projects

### Why This Matters

A system like "Order Processing" in orders-api may:
- Call the Inventory API (integration: orders → inventory)
- Publish to a fulfillment queue (integration: orders → warehouse)
- Receive webhooks from payment provider (integration: payments → orders)

By linking systems to integrations, you create navigable documentation:
- From a system doc, see which integrations it participates in
- From an integration doc, see which systems handle each side

### During Discovery

When running `discover`, examine each project's `systems/` directory:

```
~/.cfab/knowledge/projects/orders-api/systems/
├── CANDIDATES.json
├── order-processing.md      ← May contain integration clues
├── payment-handling.md      ← External service calls
└── notification-pipeline.md ← May call notification service
```

Look in system docs for:
- **External Dependencies** sections
- HTTP clients, queue publishers, external API calls
- Environment variables pointing to other services
- Entry points that are API routes (Provider side of integration)

### During Add

When documenting an integration:

1. Check if participating projects have documented systems
2. Identify which system(s) contain the integration code
3. Include in "Related Systems" section:

```markdown
## Related Systems

| Project | Related System | Description |
|---------|----------------|-------------|
| orders-api | [Order Processing](../projects/orders-api/systems/order-processing.md) | Initiates stock checks before order confirmation |
| inventory-api | [Stock Management](../projects/inventory-api/systems/stock-management.md) | Handles availability queries and reservations |
```

### Bidirectional Value

This creates two navigation paths:
- **System → Integration:** "This system calls external services documented in these integrations"
- **Integration → System:** "This integration is handled by these systems"

---

## Documentation Depth Guidelines

### Payloads

**Full schema** when:
- Complex nested structures
- Critical business data
- Non-obvious validation rules

**Key fields only** when:
- Simple flat structures
- Standard patterns (pagination, errors)
- Well-documented external APIs

**Reference only** when:
- Standard protocols (OAuth tokens, etc.)
- External API with good docs (link to them)

### Code References

For each project, identify:
1. **Entry point** - Where integration begins (route handler, message listener)
2. **Client/Service** - Abstraction layer managing the connection
3. **Key functions** - 2-3 most important for understanding flow

Use file paths relative to project root. Don't use line numbers.

### ASCII Diagrams

- Maximum width: 80 characters
- Use box-drawing characters: `┌ ┐ └ ┘ │ ─ ├ ┤ ┬ ┴ ┼ ► ◄ ▲ ▼`
- Show: projects, components, direction, protocol
- Label connections clearly

---

## Validation Rules

Before writing files, validate:

1. **Project references** - All project IDs in `projects` array exist in `projects.json`
2. **Minimum participants** - At least 2 projects involved
3. **Unique slug** - No existing integration with same ID
4. **File consistency** - slug matches filename without `.md`
5. **Type validity** - Type is one of the enumerated values
6. **Status validity** - Status is `active`, `deprecated`, or `planned`

---

## Error Handling

**Project not found:**
```
Error: Project 'unknown-api' is not indexed.

Indexed projects:
  • inventory-api
  • orders-api

Index the project first, or check the project ID.
```

**Only one project:**
```
Error: Integrations require at least 2 projects.

You specified: orders-api

An integration documents how multiple projects communicate.
For internal system documentation, use /cfab-systems instead.
```

**Duplicate integration:**
```
Error: Integration 'inventory-to-orders-api' already exists.

Use 'refine' to update existing documentation, or choose a different name.
```

---

## index.json Update Rules

When modifying `index.json`:

1. **Always update** `updated_at` to current ISO timestamp
2. **On add:** Append new entry to `integrations` array
3. **On delete:** Remove entry from array (don't leave nulls)
4. **On refine:** Update entry fields if metadata changed
5. **Preserve** `documented_at` (creation time, never changes)
6. **Validate** before writing (all project refs valid, no duplicate IDs)

---

## Template Reference

The integration document template is at:
`~/.cfab/templates/integrations/integration.md`

The index.json schema is at:
`~/.cfab/templates/meta/integrations-index-schema.md`

Read these before generating documents to ensure consistent output.

---

*Integrations Agent Instructions v1.0*
