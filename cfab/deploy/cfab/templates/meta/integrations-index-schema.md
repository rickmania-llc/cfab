# Integrations index.json Schema

This document defines the schema for the `index.json` file in the integrations directory (`~/.cfab/knowledge/integrations/index.json`).

## Schema Definition

```json
{
  "version": "string (required)",
  "updated_at": "string ISO 8601 (required)",
  "integrations": "array (required)"
}
```

## Field Descriptions

| Field | Type | Description |
|-------|------|-------------|
| `version` | string | Schema version, currently `"1.0"` |
| `updated_at` | string | ISO 8601 timestamp of last modification to this file |
| `integrations` | array | List of documented integration entries |

## Integration Entry Schema

```json
{
  "id": "string (required)",
  "name": "string (required)",
  "description": "string (required)",
  "type": "string (required)",
  "projects": "array of strings (required, min 2)",
  "documented_at": "string ISO 8601 (required)",
  "status": "string (required)"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `id` | string | Unique identifier (lowercase, hyphens). Must match the markdown filename without `.md` extension |
| `name` | string | Human-readable name. Use "→" for directional, "Shared" prefix for bidirectional |
| `description` | string | One-line description of what this integration does |
| `type` | string | Integration type (see Type Enumeration below) |
| `projects` | array | Project IDs involved. Minimum 2 required. Must match IDs in `projects.json` |
| `documented_at` | string | ISO 8601 timestamp when this integration was documented |
| `status` | string | Current status: `active`, `deprecated`, or `planned` |

## Type Enumeration

| Type | Description | Example Use Cases |
|------|-------------|-------------------|
| `rest_api` | HTTP/HTTPS REST API calls | Service-to-service API, microservice communication |
| `graphql` | GraphQL API queries/mutations | Frontend-to-backend, BFF patterns |
| `grpc` | gRPC service calls | High-performance internal services |
| `message_queue` | Async messaging | RabbitMQ, SQS, Kafka, Redis pub/sub |
| `database` | Shared database access | Multiple services accessing same database |
| `websocket` | WebSocket connections | Real-time features, live updates |
| `event_stream` | Event-driven patterns | Webhooks, SSE, event sourcing |
| `file_exchange` | File-based data transfer | S3, SFTP, shared volumes |
| `shared_auth` | Shared authentication/SSO | Centralized auth service |
| `custom` | Other patterns | Proprietary protocols, hybrid approaches |

## Status Values

| Status | Description |
|--------|-------------|
| `active` | Currently in use and maintained |
| `deprecated` | Still functional but being phased out |
| `planned` | Designed but not yet implemented |

## Empty State

New installations start with:

```json
{
  "version": "1.0",
  "updated_at": "2025-12-18T00:00:00Z",
  "integrations": []
}
```

## Complete Example

```json
{
  "version": "1.0",
  "updated_at": "2025-12-18T14:30:00Z",
  "integrations": [
    {
      "id": "inventory-to-orders-api",
      "name": "Inventory → Orders API",
      "description": "Orders service checks inventory availability before confirming orders",
      "type": "rest_api",
      "projects": ["inventory-api", "orders-api"],
      "documented_at": "2025-12-18T10:00:00Z",
      "status": "active"
    },
    {
      "id": "orders-to-warehouse-queue",
      "name": "Orders → Warehouse Queue",
      "description": "Orders dispatches fulfillment jobs to warehouse worker via message queue",
      "type": "message_queue",
      "projects": ["orders-api", "warehouse-worker"],
      "documented_at": "2025-12-17T15:00:00Z",
      "status": "active"
    },
    {
      "id": "shared-user-auth",
      "name": "Shared User Authentication",
      "description": "Centralized SSO authentication used by all customer-facing services",
      "type": "shared_auth",
      "projects": ["auth-service", "customer-portal", "orders-api", "support-app"],
      "documented_at": "2025-12-16T09:00:00Z",
      "status": "active"
    },
    {
      "id": "legacy-order-sync",
      "name": "Legacy Order Sync",
      "description": "File-based sync with legacy ERP system",
      "type": "file_exchange",
      "projects": ["orders-api", "erp-connector"],
      "documented_at": "2025-12-10T08:00:00Z",
      "status": "deprecated"
    }
  ]
}
```

## Validation Rules

### File Consistency

1. Each `integrations[].id` must have a corresponding `{id}.md` file in the integrations directory
2. Each `.md` file in the integrations directory (except this schema) must have a corresponding entry in `integrations[]`

### Project References

1. Every project ID in `integrations[].projects` must exist in `~/.cfab/knowledge/projects.json`
2. If a project is removed from `projects.json`, integrations referencing it should be updated or removed

### Uniqueness

1. `integrations[].id` must be unique within the array
2. Integration IDs should follow the naming convention: `{source}-to-{target}-{qualifier}` or `{descriptive-name}`

### Array Constraints

1. `integrations[].projects` must contain at least 2 project IDs
2. Duplicate project IDs within a single integration's `projects` array are not allowed

## Agent Instructions

### For `/cfab-integrations` (Add):

1. Verify all referenced project IDs exist in `projects.json`
2. Generate unique `id` following naming conventions
3. Create `{id}.md` using integration template
4. Add entry to `integrations[]` array
5. Update `updated_at` timestamp

### For `/cfab-integrations` (Delete):

1. Remove entry from `integrations[]` array
2. Delete corresponding `{id}.md` file
3. Update `updated_at` timestamp

### For `/cfab-integrations` (Refine):

1. Update the `{id}.md` file content
2. Optionally update `name` or `description` in index
3. Update `updated_at` timestamp
4. Do NOT change `documented_at` (that's creation time)

## Relationship to Other Indexes

```
~/.cfab/knowledge/
├── projects.json                    # Master project list
│   └── projects[].id ──────────────┐
│                                    │
├── projects/{id}/                   │
│   └── index.json                   │
│       └── systems[] ◄──────────────│── Can reference in integrations
│                                    │
└── integrations/                    │
    └── index.json                   │
        └── integrations[].projects ─┘   Must reference valid project IDs
```

---

*Integrations Index Schema v1.0*
