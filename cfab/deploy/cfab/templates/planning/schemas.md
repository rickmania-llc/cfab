# Planning Layer JSON Schemas

Reference document for all JSON structures in the CFAB Planning Layer.

**Version:** 1.6
**Updated:** March 20, 2026

---

## Timestamp Format

All timestamp fields use **ISO 8601** format: `YYYY-MM-DDTHH:MM:SSZ`

**Rules:**
- Hours must be `00`–`23`. `T24:00:00` is **invalid** — use `T00:00:00Z` on the next day instead.
- Example: `"2026-03-20T15:30:00Z"` (valid), `"2026-03-20T24:00:00Z"` (INVALID)
- Always include the `Z` suffix for UTC.

---

## epics.json (Registry)

Location: `~/.cfab/planning/epics.json`

The master registry of all epics.

```json
{
  "version": "1.0",
  "epics": [
    {
      "slug": "inventory-system",
      "name": "Inventory System Modernization",
      "status": "active",
      "created_at": "2025-12-20T10:00:00Z",
      "updated_at": "2025-12-28T10:00:00Z"
    }
  ]
}
```

### Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `version` | string | Yes | Schema version |
| `epics` | array | Yes | List of epic summaries |
| `epics[].slug` | string | Yes | URL-safe identifier |
| `epics[].name` | string | Yes | Display name |
| `epics[].status` | string | Yes | `active`, `archived` |
| `epics[].created_at` | string | Yes | ISO 8601 timestamp |
| `epics[].updated_at` | string | Yes | ISO 8601 timestamp |

---

## epic.json

Location: `~/.cfab/planning/epics/{epic-slug}/epic.json`

Metadata for a single epic, including summaries of its quests and features.

```json
{
  "slug": "inventory-system",
  "name": "Inventory System Modernization",
  "status": "active",
  "created_at": "2025-12-20T10:00:00Z",
  "updated_at": "2025-12-28T10:00:00Z",
  
  "related_projects": ["inventory-service", "notification-hub"],
  
  "quests": [
    {
      "slug": "stock-tracking-research",
      "name": "Stock Tracking Patterns",
      "status": "complete"
    },
    {
      "slug": "notification-patterns",
      "name": "Notification Delivery Patterns",
      "status": "complete"
    },
    {
      "slug": "real-time-thresholds",
      "name": "Real-Time Threshold Configuration",
      "status": "pending",
      "created_by_feature": "stock-notifications"
    }
  ],
  
  "features": [
    {
      "slug": "stock-notifications",
      "name": "Real-Time Stock Level Notifications",
      "status": "rds_complete",
      "type": "standard",
      "quest_progress": "2/3",
      "rd_progress": "2/2"
    },
    {
      "slug": "config-cleanup",
      "name": "Config Cleanup",
      "status": "dev_frd",
      "type": "dev_frd"
    }
  ]
}
```

### Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | URL-safe identifier |
| `name` | string | Yes | Display name |
| `status` | string | Yes | `active`, `archived` |
| `created_at` | string | Yes | ISO 8601 timestamp |
| `updated_at` | string | Yes | ISO 8601 timestamp |
| `related_projects` | array | No | Project IDs from Knowledge Layer |
| `quests` | array | Yes | Quest summaries (for quick status display) |
| `quests[].slug` | string | Yes | Quest identifier |
| `quests[].name` | string | Yes | Quest display name |
| `quests[].status` | string | Yes | Quest status (synced from quest.json) |
| `quests[].created_by_feature` | string | No | Feature that created this quest |
| `features` | array | Yes | Feature summaries |
| `features[].slug` | string | Yes | Feature identifier |
| `features[].name` | string | Yes | Feature display name |
| `features[].status` | string | Yes | Feature status (synced from feature.json) |
| `features[].type` | string | No | Feature type (synced from feature.json). `"standard"` (default) or `"dev_frd"` |
| `features[].quest_progress` | string | No | "{complete}/{total}" quest count |
| `features[].rd_progress` | string | No | "{complete}/{total}" RD count |

### Status Sync Rule

The `quests[]` and `features[]` arrays are **denormalized summaries** for quick display. The authoritative status lives in `quest.json` and `feature.json` respectively. 

**Any agent that updates status MUST update both locations.**

### Dev FRD Feature Count

The `feature_dev_frd` count tracks the number of features with `type: "dev_frd"` in the epic. This count is:
- Independent of `feature_count`, `feature_complete`, and `feature_executed`
- Computed by counting entries in `features[]` where `type == "dev_frd"`
- Used by the EpicSummary model to display dev FRD features separately from the standard pipeline metrics

---

## quest.json

Location: `~/.cfab/planning/epics/{epic-slug}/quests/{quest-slug}/quest.json`

Metadata for a single quest, including shard map and feature references.

```json
{
  "slug": "stock-tracking-research",
  "name": "Stock Tracking Patterns",
  "status": "complete",
  "created_at": "2025-12-24T10:30:00Z",
  "updated_at": "2025-12-25T14:00:00Z",
  
  "goal_summary": "Understand how stock levels are tracked and updated across the system",
  
  "shard_map": [
    {
      "slug": "data-models",
      "question": "What data models represent stock levels?",
      "status": "complete",
      "priority": 1,
      "completed_at": "2025-12-24T11:00:00Z"
    },
    {
      "slug": "update-flow",
      "question": "How are stock levels updated when inventory changes?",
      "status": "complete",
      "priority": 2,
      "depends_on": ["data-models"],
      "completed_at": "2025-12-24T12:30:00Z"
    },
    {
      "slug": "query-patterns",
      "question": "How do services query current stock levels?",
      "status": "complete",
      "priority": 2,
      "completed_at": "2025-12-24T13:45:00Z"
    }
  ],
  
  "recommended_questions": [
    "How does caching affect stock level accuracy?"
  ],
  
  "referenced_by_features": ["stock-notifications"],
  "created_by_feature": null,
  
  "related_projects": ["inventory-service"],
  "related_systems": ["stock-sync"]
}
```

### Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | URL-safe identifier |
| `name` | string | Yes | Display name |
| `status` | string | Yes | Quest status (see values below) |
| `created_at` | string | Yes | ISO 8601 timestamp |
| `updated_at` | string | Yes | ISO 8601 timestamp |
| `goal_summary` | string | Yes | One-line description of quest goal |
| `shard_map` | array | Yes | List of shard definitions |
| `shard_map[].slug` | string | Yes | Shard identifier |
| `shard_map[].question` | string | Yes | Research question to answer |
| `shard_map[].status` | string | Yes | `pending`, `researching`, `complete` |
| `shard_map[].priority` | number | No | Execution order (1 = first) |
| `shard_map[].depends_on` | array | No | Slugs of prerequisite shards |
| `shard_map[].completed_at` | string | No | ISO 8601 when completed |
| `recommended_questions` | array | No | Additional questions discovered during research |
| `referenced_by_features` | array | No | Feature slugs that depend on this quest |
| `created_by_feature` | string | No | Feature that created this quest (if any) |
| `related_projects` | array | No | Project IDs from Knowledge Layer |
| `related_systems` | array | No | System slugs from Knowledge Layer |

### Quest Status Values

| Status | Description |
|--------|-------------|
| `pending` | Quest created, goal defined, no shards researched |
| `planning` | Being decomposed into shards by quest-creator |
| `researching` | At least one shard being researched |
| `evaluating` | All shards complete, reviewing before synthesis |
| `synthesizing` | Grail being written |
| `complete` | Grail exists, quest done |

### Status Sync Rule

When updating `quest.json` status:
1. Update `epic.json` → `quests[]` entry with matching slug
2. If status becomes `complete`, check all Features in `referenced_by_features`
3. Update each Feature's `quest_refs[]` status
4. If all Feature's quest_refs are complete, update Feature status to `ready`

---

## feature.json

Location: `~/.cfab/planning/epics/{epic-slug}/features/{feature-slug}/feature.json`

Metadata for a single feature, including quest dependencies, RDs, and status.

```json
{
  "slug": "stock-notifications",
  "name": "Real-Time Stock Level Notifications",
  "status": "complete",
  "type": "standard",
  "created_at": "2025-12-28T10:00:00Z",
  "updated_at": "2025-12-29T16:00:00Z",
  
  "size": "M",
  "size_details": {
    "requirements": 9,
    "codebases": ["inventory-api"],
    "test_surface": "e2e-local",
    "compared_with": ["low-stock-report (M)"]
  },
  
  "quest_refs": [
    {
      "slug": "stock-tracking-research",
      "status": "complete",
      "provides": "Inventory data models and tracking patterns",
      "grail_path": "../quests/stock-tracking-research/grail.md"
    },
    {
      "slug": "notification-patterns",
      "status": "complete",
      "provides": "Push notification delivery mechanisms",
      "grail_path": "../quests/notification-patterns/grail.md"
    }
  ],
  
  "related_projects": ["inventory-service", "notification-hub"],
  "related_systems": ["stock-sync", "push-delivery"],
  "related_integrations": ["inventory-to-notification"],
  
  "rds": [
    {
      "slug": "1-inventory-service",
      "name": "Inventory Service - Stock Thresholds",
      "scope": "inventory-service",
      "layer": "backend",
      "status": "complete",
      "path": "rds/1-inventory-service.md",
      "created_at": "2025-12-29T14:00:00Z",
      "updated_at": "2025-12-29T14:00:00Z"
    },
    {
      "slug": "2-notification-hub",
      "name": "Notification Hub - Stock Alerts",
      "scope": "notification-hub",
      "layer": "backend",
      "status": "complete",
      "path": "rds/2-notification-hub.md",
      "created_at": "2025-12-29T14:30:00Z",
      "updated_at": "2025-12-29T14:30:00Z"
    }
  ],
  
  "plans": [
    {
      "slug": "1-inventory-service-plan",
      "name": "Inventory Service Implementation Plan",
      "rd_slug": "1-inventory-service",
      "status": "complete",
      "path": "plans/1-inventory-service-plan.md",
      "requirements": 3,
      "created_at": "2025-12-29T15:00:00Z",
      "updated_at": "2025-12-29T15:00:00Z"
    },
    {
      "slug": "2-notification-hub-plan",
      "name": "Notification Hub Implementation Plan",
      "rd_slug": "2-notification-hub",
      "status": "complete",
      "path": "plans/2-notification-hub-plan.md",
      "requirements": 4,
      "created_at": "2025-12-29T16:00:00Z",
      "updated_at": "2025-12-29T16:00:00Z"
    }
  ]
}
```

### Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | URL-safe identifier |
| `name` | string | Yes | Display name |
| `status` | string | Yes | Feature status (see values below) |
| `type` | string | No | Feature type: `"standard"` (default) or `"dev_frd"`. When omitted, treat as `"standard"` |
| `created_at` | string | Yes | ISO 8601 timestamp |
| `updated_at` | string | Yes | ISO 8601 timestamp |
| `size` | string | No | `S`, `M`, `L`, `XL` (older features may hold `S-M` or `M-L`). A size describes scope, never time or cost |
| `size_details` | object | No | The scope facts behind the size. Free-form; these keys are conventional |
| `size_details.requirements` | number | No | Approximate count of the FRD's requirements |
| `size_details.codebases` | array | No | Codebases with real work: project IDs, or the apps or packages within a project that holds several |
| `size_details.test_surface` | string | No | `none`, `unit`, `e2e-local` or `e2e-deployed` |
| `size_details.risk` | array | No | Any of `migration`, `security`, `shared-contract` |
| `size_details.compared_with` | array | No | The closest executed features, with their sizes |
| `size_details.note` | string | No | One sentence on what drove the size |
| `size_details.sprint_estimate`, `size_details.duration` | string | No | Legacy time estimates on older features; no longer written |
| `quest_refs` | array | Yes | References to quests this feature depends on |
| `quest_refs[].slug` | string | Yes | Quest slug |
| `quest_refs[].status` | string | Yes | Current quest status (synced from quest.json) |
| `quest_refs[].provides` | string | Yes | What knowledge this quest provides |
| `quest_refs[].grail_path` | string | No | Relative path to grail.md (when complete) |
| `related_projects` | array | No | Project IDs from Knowledge Layer |
| `related_systems` | array | No | System slugs from Knowledge Layer |
| `related_integrations` | array | No | Integration slugs from Knowledge Layer |
| `rds` | array | Yes | Requirements Documents |
| `plans` | array | Yes | Implementation Plans (1 per RD) |
| `executed_at` | string | No | ISO 8601 timestamp when implementation was completed |

### rds[] Entry

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | RD identifier (e.g., "1-inventory-service") |
| `name` | string | Yes | Human-readable name |
| `scope` | string | Yes | Project ID or scope description |
| `layer` | enum | No | `backend`, `frontend`, `full-stack` |
| `status` | enum | Yes | `draft`, `complete` |
| `path` | string | Yes | Relative path to RD file |
| `created_at` | string | Yes | ISO 8601 timestamp |
| `updated_at` | string | Yes | ISO 8601 timestamp |

### plans[] Entry

Each plan corresponds to exactly one RD (1 RD → 1 Plan).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | Plan identifier (e.g., "1-inventory-service-plan") |
| `name` | string | Yes | Human-readable name |
| `rd_slug` | string | Yes | The RD this plan was created from |
| `status` | enum | Yes | `draft`, `complete` |
| `path` | string | Yes | Relative path to plan file |
| `requirements` | number | No | Number of requirements in the plan |
| `created_at` | string | Yes | ISO 8601 timestamp |
| `updated_at` | string | Yes | ISO 8601 timestamp |

### Factory Run Hand-off

`factory_runs[].project_id` records the registered project ID resolved when the run was recorded, carried forward across re-recordings so later backlog commands do not need to re-infer it.

`factory_runs[].hand_off` says whether the run's latest sign-off left a follow-up for the planner. It is written by `cfab record-sign-off` (`open` or `none`), and by `cfab mark-hand-off-handled` and `cfab append-roadmap-log` (`handled`). An entry from before has none.

```json
"hand_off": {"signed_at": "2026-12-20T10:00:00Z", "state": "handled",
             "handled_at": "2026-12-20T11:00:00Z", "by": "cfab-planner", "note": null}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `signed_at` | string | Yes | The time of the sign-off it belongs to, which is the entry's latest |
| `state` | enum | Yes | `open`, `none`, `handled` |
| `handled_at` | string | Only when `handled` | ISO 8601 timestamp, else `null` |
| `by` | string | No | `cfab-planner` or `roadmap:<slug>`, else `null` |
| `note` | string | No | Free text, else `null` |

### Backlog Items of a Run (`backlog-items.json`)

Which backlog items of its feature a run fixed. `cfab backlog confirm` writes it into the run's folder and the recording mirrors it to `factory-runs/{run_id}/`. It changes no item: an approved `cfab record-sign-off` closes the items whose result is `gone` and puts the others back to open. A run whose feature has no backlog items has no such file.

```json
{"schema_version": 1, "run_id": "11111111-1111-4111-8111-111111111111",
 "items": [{"item": "shop-api-12", "uid": "7f3c9a52b1e84d0c9b6a2f1d8e4c7a90", "result": "gone",
            "commit": "<40 digits>", "fixed_in": "<40 digits>", "note": "The export reads every page.",
            "evidence": [{"ref": "src/orders/export.ts:88", "note": "loop over pages"}],
            "cases": ["M-3"], "by": "backlog-checker", "at": "2026-01-15T10:20:00Z"}]}
```

| Field of `items[]` | Type | Required | Description |
|-------|------|----------|-------------|
| `item`, `uid` | string | Yes | The item's name and its ID that never changes |
| `result` | enum | Yes | `gone`, `still_there`, `unclear` |
| `commit` | string | Yes | The commit that was looked at, contained in the run's dev branch |
| `fixed_in` | string | No | The commit that brought the fix, else `null` |
| `evidence` | array | For `gone` | `{ref, note}`; `ref` is a path inside the project with a line |
| `cases` | array | No | The run's end-to-end cases that show the fix; one that failed keeps the item from being closed |
| `note`, `by`, `at` | string | No | What was seen, by whom and when |

A later record of the same item takes the place of the earlier one.

### Feature Status Values

| Status | Description |
|--------|-------------|
| `created` | Description exists, no quests/grails linked |
| `defined` | Has quest references AND frd.md exists |
| `ready` | All referenced quests have complete grails |
| `rds_complete` | All RDs written |
| `planning` | Plans being created |
| `complete` | All RDs have Implementation Plans |
| `executed` | Implementation code has been written |
| `dev_frd` | Developer FRD — bypasses quest/grail/RD/plan pipeline. Terminal status. |

### Status Transition Rules

- `created` → `defined`: When feature-creator completes with quest_refs and frd.md
- `defined` → `ready`: When ALL quest_refs have status `complete` (automatic via grail-synthesizer)
- `ready` → `rds_complete`: When rd-writer completes all RDs
- `rds_complete` → `planning`: When plan-writer starts creating first plan
- `planning` → `complete`: When all RDs have plans
- `complete` → `executed`: When implementation code has been written (manual trigger)

**Dev FRD Status:**
- `dev_frd` does not participate in the standard status progression above
- `dev_frd` status is set at feature creation time by the `feature-creator` agent
- Dev FRD features have `type: "dev_frd"` and empty `quest_refs`, `rds`, and `plans` arrays
- `dev_frd` is a terminal status — it does not transition to other statuses

### Executed Status Notes

The `executed` status indicates that the implementation code has been written based on the plan. This transition is currently **manual** - triggered when the user confirms implementation is complete.

**Future automation possibilities:**
- Detect git commits referencing the feature/plan
- Track PR merges that implement the feature
- Integration with issue tracking systems

**UI indicators** (when implemented):
- Features with `executed` status should display a distinct visual indicator
- Consider showing execution date/timestamp

---

## RD Naming Convention

RD files are stored at `features/{feature-slug}/rds/{order}-{scope}.md`

### Format

- Pattern: `{order}-{scope}.md`
- Order: Single digit indicating sequence (1, 2, 3...)
- Scope: Project ID or descriptive scope (lowercase, hyphens)

### Examples

- `1-inventory-service.md`
- `2-notification-hub.md`
- `1-backend-api.md`
- `2-dashboard-ui.md`

### Validation

- Slug must match pattern: `^[0-9]+-[a-z][a-z0-9-]*$`
- Order must be unique within feature

---

## Status Synchronization Summary

### Who Updates What

| Agent | Primary Update | Must Also Sync To |
|-------|----------------|-------------------|
| `quest-creator` | quest.json (pending→planning) | epic.json quests[] |
| `shard-researcher` | quest.json shard_map[].status | epic.json quests[] |
| `grail-synthesizer` | quest.json (→complete) | epic.json quests[], feature.json quest_refs[], epic.json features[] |
| `feature-creator` | feature.json (defined) | epic.json features[], creates quest entries |
| `feature-creator` (dev FRD) | feature.json (type=dev_frd, status=dev_frd) | epic.json features[] (type, status) |
| `rd-writer` | feature.json rds[] | epic.json features[].rd_progress, feature.json status |
| `plan-writer` | feature.json plans[] (per RD) | epic.json features[].status (→planning on first, →complete when all) |
| `manual/user` | feature.json (→executed) | epic.json features[].status |

### Sync Checklist for grail-synthesizer

When marking a quest complete:
1. ✅ Update `quest.json` → `status: "complete"`
2. ✅ Update `epic.json` → `quests[]` entry → `status: "complete"`
3. ✅ Read `quest.json` → `referenced_by_features`
4. ✅ For each feature slug:
   - Read `feature.json`
   - Find `quest_refs[]` entry with matching slug
   - Set `status: "complete"` and add `grail_path`
   - Count: are ALL quest_refs now complete?
   - If yes: set feature `status: "ready"`
   - Write `feature.json`
   - Update `epic.json` → `features[]` entry

### Sync Checklist for rd-writer

When creating RDs:
1. ✅ Create RD file(s) in `features/{slug}/rds/`
2. ✅ Update `feature.json`:
   - Add entry to `rds[]` for each RD
   - Set `status` to `rds_complete` when all done
   - Update `updated_at`
3. ✅ Update `epic.json`:
   - Find feature in `features[]`
   - Set `status` to `rds_complete`
   - Set `rd_progress` (e.g., "2/2")

### Sync Checklist for plan-writer

When creating a plan (one plan per RD):
1. ✅ Create plan file in `features/{slug}/plans/{rd-slug}-plan.md`
2. ✅ Update `feature.json`:
   - Add entry to `plans[]` with `rd_slug` reference
   - If this is the FIRST plan: set `status` to `planning`
   - Check: do ALL RDs now have plans?
   - If yes: set `status` to `complete`
   - Update `updated_at`
3. ✅ Update `epic.json`:
   - Find feature in `features[]`
   - Set `status` to `planning` (first plan) or `complete` (all plans done)

### Sync Checklist for executed status (manual)

When user confirms implementation is complete:
1. ✅ Update `feature.json`:
   - Set `status` to `executed`
   - Update `updated_at`
   - Optionally add `executed_at` timestamp
2. ✅ Update `epic.json`:
   - Find feature in `features[]`
   - Set `status` to `executed`

---

## Directory Structure

```
~/.cfab/planning/
├── epics.json                           # Registry
│
└── epics/
    └── {epic-slug}/
        ├── epic.json                    # Epic metadata + quest/feature summaries
        ├── description.md               # Epic vision (free-form)
        │
        ├── quests/
        │   └── {quest-slug}/
        │       ├── quest.json           # Quest metadata + shard map
        │       ├── goal.md              # Quest objective (free-form)
        │       ├── shards/
        │       │   ├── {shard-slug}.md  # Shard research documents
        │       │   └── ...
        │       └── grail.md             # Synthesized output (when complete)
        │
        └── features/
            └── {feature-slug}/
                ├── feature.json         # Feature metadata + quest refs + rds + plans
                ├── description.md       # Initial goal (free-form)
                ├── frd.md               # Feature Request Document
                ├── rds/                 # Requirements Documents
                │   ├── 1-{scope}.md
                │   └── 2-{scope}.md
                └── plans/               # Implementation Plans (1 per RD)
                    ├── 1-{scope}-plan.md
                    └── 2-{scope}-plan.md
```

---

*Planning Layer JSON Schemas v1.5 - Updated February 2026*
