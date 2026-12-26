// graphSync (RD d11-planning-panels R3 -- the pure reconciler; "the single
// largest risk in an otherwise-mechanical feature"; reuses the D:10
// `graphSync.ts` PATTERN rather than re-deriving it, per the RD's own
// instruction). `(currentNodes, desiredNodes) -> nextNodes` (+ the edge
// equivalent): diffs by identity (epic/quest/feature slug), inserts added
// nodes at a non-overlapping grid slot with a transient entrance-highlight
// flag, PRESERVES the existing `position` of updated nodes (never resets a
// user's pan/drag), and drops removed nodes + their incident edges. A pure
// function -- no I/O, no `@xyflow/react` state hooks.
//
// Node model (RD R3): status-colored nodes for the epic -> quest/feature
// HIERARCHY, laid out as per-epic BANDS -- each epic occupies a vertical
// band with its epic node on the left, its quests in a middle column, and
// its features in a right column (`computePlanningLayout`). Edges are of two
// kinds: dim `ownership` edges (epic -> its quests/features) that make the
// tree structure legible, and the emphasized quest -> feature `dependency`
// edges (a feature's `quest_refs`) the RD's edge model calls for. (The
// original port drew ONLY the dependency edges over a flat two-column stack,
// which read as two disconnected lists rather than a hierarchy -- a UX-review
// finding this layout addresses.)
import type { Node, Edge } from '@xyflow/react'
import type { Epic, EpicSummary, Feature } from '../../shared/types/planning'

/** Keys `detailsByFeature` (`reconcilePlanningEdges`'s own extra "entity read" beyond `store.getEpics()`/`getEpic()`) -- `Feature.quest_refs` (the edge data) lives only on the FULL per-feature read, not on the `FeatureSummary` embedded in `Epic.features`. */
export function featureDetailKey(epicSlug: string, featureSlug: string): string {
  return `${epicSlug}/${featureSlug}`
}

export type PlanningNodeKind = 'epic' | 'quest' | 'feature'

export interface PlanningNodeData extends Record<string, unknown> {
  kind: PlanningNodeKind
  /** The owning epic's slug for every kind (an epic node's own slug, for `epic`). */
  epicSlug: string
  /** This node's own slug (quest/feature slug, or the epic slug again for `epic`). */
  slug: string
  name: string
  status: string
  /** Transient -- true only for the render cycle right after this node was added, driving the CSS entrance highlight; cleared by `PlanningGraph`'s own timer, never re-set by a later reconcile of the SAME node. */
  entering: boolean
}

export type PlanningFlowNode = Node<PlanningNodeData, 'planningNode'>

export interface PlanningEdgeData extends Record<string, unknown> {
  epicSlug: string
  questSlug: string
  featureSlug: string
}

export type PlanningFlowEdge = Edge<PlanningEdgeData>

/** A desired node descriptor, BEFORE positioning is assigned (the reconciler's own job). */
export interface DesiredPlanningNode {
  id: string
  kind: PlanningNodeKind
  epicSlug: string
  slug: string
  name: string
  status: string
}

export function epicNodeId(epicSlug: string): string {
  return `epic:${epicSlug}`
}

export function questNodeId(epicSlug: string, questSlug: string): string {
  return `quest:${epicSlug}:${questSlug}`
}

export function featureNodeId(epicSlug: string, featureSlug: string): string {
  return `feature:${epicSlug}:${featureSlug}`
}

/**
 * Builds the full desired node set from a fresh `store.getEpics()` read
 * (`epics`) plus each epic's own detail (`detailsByEpic`, keyed by epic
 * slug, populated only for epics whose `useEpic`-equivalent read has
 * resolved) -- an epic whose detail hasn't loaded yet still gets its own
 * epic node (so the graph never blanks out mid-load), just no quest/feature
 * children until it does.
 */
export function buildDesiredNodes(
  epics: readonly EpicSummary[],
  detailsByEpic: ReadonlyMap<string, Epic>
): DesiredPlanningNode[] {
  const desired: DesiredPlanningNode[] = []

  for (const epic of epics) {
    desired.push({
      id: epicNodeId(epic.slug),
      kind: 'epic',
      epicSlug: epic.slug,
      slug: epic.slug,
      name: epic.name,
      status: epic.status
    })

    const detail = detailsByEpic.get(epic.slug)
    if (!detail) continue

    for (const quest of detail.quests) {
      desired.push({
        id: questNodeId(epic.slug, quest.slug),
        kind: 'quest',
        epicSlug: epic.slug,
        slug: quest.slug,
        name: quest.name,
        status: quest.status
      })
    }
    for (const feature of detail.features) {
      desired.push({
        id: featureNodeId(epic.slug, feature.slug),
        kind: 'feature',
        epicSlug: epic.slug,
        slug: feature.slug,
        name: feature.name,
        status: feature.status
      })
    }
  }

  return desired
}

const EPIC_X = 0
const QUEST_X = 300
const FEATURE_X = 620
const ROW_HEIGHT = 76
const BAND_GAP = 44

/**
 * Deterministic per-epic-BAND layout: each epic gets a vertical band; its
 * epic node sits on the left (vertically centered in the band), its quests
 * stack in a middle column, and its features stack in a right column. The
 * epic -> child -> dependency structure then reads left-to-right as a tree.
 * Pure and total over `desired`. Used to place FRESHLY-added nodes only
 * (reconcile keeps a user's dragged positions); a full rebuild re-applies it
 * to every node.
 */
export function computePlanningLayout(
  desired: readonly DesiredPlanningNode[]
): Map<string, { x: number; y: number }> {
  const epicSlugs: string[] = []
  const questIdsByEpic = new Map<string, string[]>()
  const featureIdsByEpic = new Map<string, string[]>()
  for (const item of desired) {
    if (item.kind === 'epic') {
      epicSlugs.push(item.epicSlug)
      questIdsByEpic.set(item.epicSlug, [])
      featureIdsByEpic.set(item.epicSlug, [])
    } else if (item.kind === 'quest') {
      questIdsByEpic.get(item.epicSlug)?.push(item.id)
    } else {
      featureIdsByEpic.get(item.epicSlug)?.push(item.id)
    }
  }

  const position = new Map<string, { x: number; y: number }>()
  let bandTop = 0
  for (const epicSlug of epicSlugs) {
    const questIds = questIdsByEpic.get(epicSlug) ?? []
    const featureIds = featureIdsByEpic.get(epicSlug) ?? []
    const rows = Math.max(1, questIds.length, featureIds.length)
    const bandHeight = rows * ROW_HEIGHT
    position.set(epicNodeId(epicSlug), { x: EPIC_X, y: bandTop + (bandHeight - ROW_HEIGHT) / 2 })
    questIds.forEach((id, index) => position.set(id, { x: QUEST_X, y: bandTop + index * ROW_HEIGHT }))
    featureIds.forEach((id, index) => position.set(id, { x: FEATURE_X, y: bandTop + index * ROW_HEIGHT }))
    bandTop += bandHeight + BAND_GAP
  }
  return position
}

/**
 * Diffs `current` against `desired` by node id: added nodes get a fresh
 * non-overlapping grid slot (per kind-column) + `entering:true`; updated
 * nodes merge fresh `data` (status color, name) but keep their existing
 * `position` verbatim (a user's pan/drag, persisted by ReactFlow's own
 * `onNodesChange`, is never reset); a node no longer in `desired` is simply
 * not carried forward (removed, along with its incident edges via the
 * separate edge reconciler below).
 */
export function reconcilePlanningNodes(
  current: readonly PlanningFlowNode[],
  desired: readonly DesiredPlanningNode[]
): PlanningFlowNode[] {
  const currentById = new Map(current.map((node) => [node.id, node]))
  const layout = computePlanningLayout(desired)

  return desired.map((item) => {
    const existing = currentById.get(item.id)
    if (existing) {
      return {
        ...existing,
        data: {
          ...existing.data,
          name: item.name,
          status: item.status,
          // PRESERVE the transient flag -- `PlanningGraph`'s own timer is its
          // ONLY clearer (mirrors `knowledge/graphSync.ts`'s own finding: a
          // single store write can fire several coalesced watcher ticks in
          // quick succession, so a second reconcile landing within the
          // entrance window must not wipe the highlight before it paints).
          entering: existing.data.entering
        }
      }
    }

    return {
      id: item.id,
      type: 'planningNode',
      position: layout.get(item.id) ?? { x: 0, y: 0 },
      data: {
        kind: item.kind,
        epicSlug: item.epicSlug,
        slug: item.slug,
        name: item.name,
        status: item.status,
        entering: true
      }
    }
  })
}

/** A CLEAN full rebuild -- every node gets a fresh grid slot in `desired`'s own order, `entering:false` (on `store:reloaded`, no per-node entrance animation for the bulk rebuild). Also the manual "layout re-run" toolbar action. */
export function rebuildPlanningNodes(desired: readonly DesiredPlanningNode[]): PlanningFlowNode[] {
  const layout = computePlanningLayout(desired)
  return desired.map((item) => ({
    id: item.id,
    type: 'planningNode',
    position: layout.get(item.id) ?? { x: 0, y: 0 },
    data: {
      kind: item.kind,
      epicSlug: item.epicSlug,
      slug: item.slug,
      name: item.name,
      status: item.status,
      entering: false
    }
  }))
}

/**
 * Quest -> feature DEPENDENCY edges (RD R3's node/edge model): one edge per
 * `Feature.quest_refs` entry whose `slug` matches a quest under the SAME
 * epic, when both endpoint nodes are present. `Feature.quest_refs` lives
 * only on the FULL per-feature read (`store.getFeature`), not on the
 * `FeatureSummary` embedded in `Epic.features` -- `detailsByFeature`
 * (keyed by `featureDetailKey`) is that extra "entity read" the caller
 * fans out for edge-building only (node data comes from the cheaper
 * `Epic.features` summaries). Reconciled by edge id so an edge whose
 * incident node disappeared is dropped, mirroring `knowledge/graphSync.ts`'s
 * own `buildIntegrationEdges`.
 */
export function reconcilePlanningEdges(
  current: readonly PlanningFlowEdge[],
  epics: readonly EpicSummary[],
  detailsByEpic: ReadonlyMap<string, Epic>,
  detailsByFeature: ReadonlyMap<string, Feature>,
  nodeIds: ReadonlySet<string>
): PlanningFlowEdge[] {
  const currentById = new Map(current.map((edge) => [edge.id, edge]))
  const next: PlanningFlowEdge[] = []

  for (const epic of epics) {
    const detail = detailsByEpic.get(epic.slug)
    if (!detail) continue
    const epicNode = epicNodeId(epic.slug)
    const questSlugs = new Set(detail.quests.map((quest) => quest.slug))

    // OWNERSHIP edges: epic -> each of its quests/features. Dim chrome that
    // makes the hierarchy legible (styled via `.cfab-edge--ownership`).
    if (nodeIds.has(epicNode)) {
      for (const quest of detail.quests) {
        const target = questNodeId(epic.slug, quest.slug)
        if (!nodeIds.has(target)) continue
        next.push({
          id: `own:${epic.slug}:quest:${quest.slug}`,
          source: epicNode,
          target,
          type: 'smoothstep',
          className: 'cfab-edge--ownership',
          data: { epicSlug: epic.slug, questSlug: quest.slug, featureSlug: '' }
        })
      }
      for (const featureSummary of detail.features) {
        const target = featureNodeId(epic.slug, featureSummary.slug)
        if (!nodeIds.has(target)) continue
        next.push({
          id: `own:${epic.slug}:feature:${featureSummary.slug}`,
          source: epicNode,
          target,
          type: 'smoothstep',
          className: 'cfab-edge--ownership',
          data: { epicSlug: epic.slug, questSlug: '', featureSlug: featureSummary.slug }
        })
      }
    }

    // DEPENDENCY edges (RD R3's primary relationship): quest -> feature, one
    // per `Feature.quest_refs` entry whose quest lives under the same epic.
    for (const featureSummary of detail.features) {
      const featureDetail = detailsByFeature.get(featureDetailKey(epic.slug, featureSummary.slug))
      if (!featureDetail) continue

      for (const questRef of featureDetail.quest_refs) {
        if (!questSlugs.has(questRef.slug)) continue
        const source = questNodeId(epic.slug, questRef.slug)
        const target = featureNodeId(epic.slug, featureSummary.slug)
        if (!nodeIds.has(source) || !nodeIds.has(target)) continue

        const id = `${epic.slug}:${questRef.slug}->${featureSummary.slug}`
        const existing = currentById.get(id)
        next.push({
          id,
          source,
          target,
          className: 'cfab-edge--dependency',
          animated: existing?.animated ?? false,
          data: { epicSlug: epic.slug, questSlug: questRef.slug, featureSlug: featureSummary.slug }
        })
      }
    }
  }

  return next
}
