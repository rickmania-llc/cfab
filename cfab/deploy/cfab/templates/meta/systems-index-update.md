# Systems Agent - index.json Update Instructions

This document specifies how the `/cfab-systems` agent should update the project's `index.json` when systems are added or deleted.

---

## Systems Array Schema

Each entry in the `systems` array:

```json
{
  "slug": "string",
  "name": "string",
  "description": "string",
  "entry_points": ["string"],
  "indexed": "string"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `slug` | string | URL-safe identifier matching the `.md` filename (e.g., `"order-fulfillment"`) |
| `name` | string | Human-readable system name (e.g., `"Order Fulfillment Pipeline"`) |
| `description` | string | One-line description (max ~100 chars) |
| `entry_points` | array | 1-3 primary code entry points |
| `indexed` | string | Git commit SHA when system was documented (for staleness detection) |

---

## Entry Points Rules

1. **Maximum 3 entry points per system**
2. **Only the most important/primary entry points**
3. **Format**: Relative path from project root
   - ✅ `"api/src/routes/orders/create.ts"`
   - ✅ `"worker/src/queue/eventHandler.ts"`
   - ❌ `"/home/user/project/api/src/routes/orders/create.ts"` (absolute path)
   - ❌ `"src/routes/orders/create.ts"` (missing component prefix)

4. **Selection priority**:
   - Primary entry (documented as "Primary Entry" in system doc)
   - Most-called supporting entries
   - External-facing entries (API routes, event handlers)

---

## Add System Flow

When documenting a new system:

### Step 1: Create system document
Write `systems/{slug}.md` following the system template.

### Step 2: Read current index.json
```bash
cat ~/.cfab/knowledge/projects/{project-id}/index.json
```

### Step 3: Prepare system entry

Extract from the system document:
- `slug`: Filename without `.md` extension
- `name`: First heading (e.g., `# Order Fulfillment Pipeline` → `"Order Fulfillment Pipeline"`)
- `description`: First sentence of Summary section
- `entry_points`: Primary Entry file path + up to 2 key Supporting Entry paths
- `indexed`: Current git commit SHA (get via `git rev-parse --short HEAD`)

### Step 4: Update index.json

Add to `systems` array:
```json
{
  "slug": "order-fulfillment",
  "name": "Order Fulfillment Pipeline",
  "description": "Processes orders through payment, inventory, and shipping stages",
  "entry_points": [
    "api/src/routes/orders/create.ts",
    "worker/src/jobs/fulfillment.ts",
    "api/src/services/orderStateMachine.ts"
  ],
  "indexed": "abc123d"
}
```

Add to `files` array:
```json
"systems/order-fulfillment.md"
```

### Step 5: Write updated index.json

Preserve all other fields. Only modify `systems` and `files` arrays.

---

## Delete System Flow

When removing a system:

### Step 1: Read current index.json
```bash
cat ~/.cfab/knowledge/projects/{project-id}/index.json
```

### Step 2: Remove from systems array
Filter out the entry matching the slug.

### Step 3: Remove from files array
Filter out `"systems/{slug}.md"` from files array.

### Step 4: Delete system file
```bash
rm ~/.cfab/knowledge/projects/{project-id}/systems/{slug}.md
```

### Step 5: Write updated index.json

---

## Refine System Flow

When refining/updating a system:

1. Update the `systems/{slug}.md` file
2. Read current index.json
3. Find entry in `systems` array by slug
4. Update `name`, `description`, and/or `entry_points` as needed
5. Update `indexed` to current git commit SHA
6. Write updated index.json

**Note**: Slug should NOT change during refine. If the system name changes significantly, consider delete + add.

---

## Example: Before and After

### Before (no systems documented)

```json
{
  "id": "order-service",
  "name": "Order Service",
  "description": "E-commerce order processing microservice",
  "path": "/home/dev/projects/order-service",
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
    }
  ],
  "systems": [],
  "files": [
    "overview.md",
    "tech-stack.md",
    "code-map/index.md",
    "code-map/api/index.md"
  ]
}
```

### After (one system documented)

```json
{
  "id": "order-service",
  "name": "Order Service",
  "description": "E-commerce order processing microservice",
  "path": "/home/dev/projects/order-service",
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
    }
  ],
  "systems": [
    {
      "slug": "order-fulfillment",
      "name": "Order Fulfillment Pipeline",
      "description": "Processes orders through payment, inventory, and shipping stages",
      "entry_points": [
        "api/src/routes/orders/create.ts",
        "api/src/services/orderStateMachine.ts"
      ],
      "indexed": "abc123d"
    }
  ],
  "files": [
    "overview.md",
    "tech-stack.md",
    "code-map/index.md",
    "code-map/api/index.md",
    "systems/order-fulfillment.md"
  ]
}
```

---

## Validation Rules

Before writing index.json, verify:

- [ ] System slug matches filename (without `.md`)
- [ ] System name is human-readable (not the slug)
- [ ] Description is one line, under ~100 characters
- [ ] Entry points are 1-3 items
- [ ] Entry points use relative paths from project root
- [ ] Entry points reference files that exist in the source project
- [ ] Files array includes the new system document path
- [ ] No duplicate slugs in systems array
- [ ] No duplicate paths in files array
