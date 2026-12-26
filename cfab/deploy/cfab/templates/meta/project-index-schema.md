# Project index.json Schema

This document defines the schema for the `index.json` file created in each indexed project's knowledge directory.

`index.json` never records where the source lives on disk: that location is machine-specific. Resolve it with `cfab project path <id>`.

## Schema Definition

```json
{
  "id": "string (required)",
  "name": "string (required)",
  "description": "string (required)",
  "branch": "string (required)",
  "indexed_at": "string ISO 8601 (required)",
  "entry_point": "string (required)",
  "overview": "string (required)",
  "tech_stack": "string (required)",
  "components": "array (required)",
  "systems": "array (required, initially empty)",
  "files": "array (required)"
}
```

## Field Descriptions

| Field | Type | Description |
|-------|------|-------------|
| `id` | string | Unique identifier, typically directory name (lowercase, hyphens) |
| `name` | string | Display name for the project |
| `description` | string | One-line description of the project's purpose |
| `branch` | string | Git branch that was indexed |
| `indexed_at` | string | ISO 8601 timestamp of when indexing completed |
| `entry_point` | string | Relative path to main navigation file: `"code-map/index.md"` |
| `overview` | string | Relative path to overview: `"overview.md"` |
| `tech_stack` | string | Relative path to tech stack: `"tech-stack.md"` |
| `components` | array | Major architectural components (see below) |
| `systems` | array | Documented functional systems (see below) |
| `files` | array | Complete list of generated documentation files |

## Components Array Schema

Each component represents a major architectural unit (service, app, library):

```json
{
  "name": "string",
  "type": "string",
  "technology": "string",
  "description": "string"
}
```

| Field | Description |
|-------|-------------|
| `name` | Directory name of the component |
| `type` | Category: `backend`, `frontend`, `worker`, `service`, `library`, `cli` |
| `technology` | Primary tech stack (e.g., "Node.js/Express/TypeScript") |
| `description` | One-line description of what this component does |

## Systems Array Schema

**Initially empty.** Populated by `/cfab-systems` agent when systems are documented.

Each system represents a documented functional system:

```json
{
  "slug": "string",
  "name": "string", 
  "description": "string",
  "entry_points": ["string", "string", "string"]
}
```

| Field | Description |
|-------|-------------|
| `slug` | URL-safe identifier (lowercase, hyphens), matches filename |
| `name` | Human-readable system name |
| `description` | One-line description of what this system does |
| `entry_points` | 1-3 primary code entry points (relative paths from project root) |

**Entry points rules:**
- Maximum of 3 entry points per system
- Should be the most important/primary entry points only
- Format: relative path from project root (e.g., `"api/src/routes/auth/index.ts"`)

## Complete Example

```json
{
  "id": "order-service",
  "name": "Order Service",
  "description": "E-commerce order processing and fulfillment microservice",
  "branch": "main",
  "indexed_at": "2025-12-14T10:30:00.000Z",
  "entry_point": "code-map/index.md",
  "overview": "overview.md",
  "tech_stack": "tech-stack.md",
  "components": [
    {
      "name": "api",
      "type": "backend",
      "technology": "Node.js/Fastify/TypeScript",
      "description": "REST API for order management"
    },
    {
      "name": "worker",
      "type": "worker",
      "technology": "Node.js/BullMQ",
      "description": "Background job processor for fulfillment tasks"
    },
    {
      "name": "web",
      "type": "frontend",
      "technology": "React/TypeScript/Vite",
      "description": "Admin dashboard for order management"
    }
  ],
  "systems": [
    {
      "slug": "order-fulfillment",
      "name": "Order Fulfillment Pipeline",
      "description": "Processes orders through payment, inventory, and shipping stages",
      "entry_points": [
        "api/src/routes/orders/create.ts",
        "worker/src/jobs/fulfillment.ts",
        "api/src/services/orderStateMachine.ts"
      ]
    },
    {
      "slug": "inventory-sync",
      "name": "Inventory Synchronization",
      "description": "Real-time inventory updates between warehouse and order system",
      "entry_points": [
        "worker/src/jobs/inventorySync.ts",
        "api/src/services/inventoryService.ts"
      ]
    }
  ],
  "files": [
    "overview.md",
    "tech-stack.md",
    "code-map/index.md",
    "code-map/api/index.md",
    "code-map/api/src/index.md",
    "code-map/api/src/routes/index.md",
    "code-map/api/src/services/index.md",
    "code-map/worker/index.md",
    "code-map/web/index.md",
    "code-map/web/src/index.md",
    "systems/order-fulfillment.md",
    "systems/inventory-sync.md"
  ]
}
```

## Agent Instructions

### For initial project indexing:

1. `index finalize` writes `index.json` at the end of the run; no agent composes it
2. The CLI computes the `files` array from the documents and the nodes on disk
3. The `systems` array is empty `[]` for a new index, and an existing one is preserved
4. `index finalize` sets `indexed_at`

### For `/cfab-systems` (Add/Delete):

When a system is documented:
1. Read current `index.json`
2. Add entry to `systems` array with slug, name, description, and up to 3 entry_points
3. Add system file path to `files` array
4. Write updated `index.json`

When a system is deleted:
1. Read current `index.json`
2. Remove entry from `systems` array by slug
3. Remove system file path from `files` array
4. Write updated `index.json`
