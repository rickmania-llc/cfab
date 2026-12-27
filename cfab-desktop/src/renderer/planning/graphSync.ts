// Pure reconciler for the planning graph: it diffs by node id, so positions the user dragged survive a re-sync.
import type { Node, Edge } from '@xyflow/react'
import type { Epic, EpicSummary, Feature } from '../../shared/types/planning'

/** Key of `detailsByFeature`: a feature's `quest_refs` are only on its full read, not on the summary in its epic. */
export function featureDetailKey(epicSlug: string, featureSlug: string): string {
  return `${epicSlug}/${featureSlug}`
}

export type PlanningNodeKind = 'epic' | 'quest' | 'feature'

export interface PlanningNodeData extends Record<string, unknown> {
  kind: PlanningNodeKind
  /** The owning epic; for an epic node, its own slug. */
  epicSlug: string
  slug: string
  name: string
  status: string
  /** Set when the node is added and cleared by `PlanningGraph`'s timer; drives the entrance highlight. */
  entering: boolean
}

export type PlanningFlowNode = Node<PlanningNodeData, 'planningNode'>

export interface PlanningEdgeData extends Record<string, unknown> {
  epicSlug: string
  questSlug: string
  featureSlug: string
}

export type PlanningFlowEdge = Edge<PlanningEdgeData>

/** A node before it has a position. */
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

/** An epic whose detail has not loaded still gets its own node, so the graph never blanks out mid-load. */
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

/** One vertical band per epic: the epic on the left, its quests in the middle, its features on the right. */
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
 * Known nodes keep their position. Added nodes take their slot in the new layout, which may overlap nodes that
 * stayed where they were. Nodes no longer desired are dropped.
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
          // Only `PlanningGraph`'s timer clears this: a second watcher tick inside the highlight window must not.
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

/** Every node back at its layout slot, with no entrance animation. */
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
 * Dim ownership edges (epic to its quests and features) and dependency edges (quest to feature, from `quest_refs`,
 * within one epic). An edge is made only when both of its nodes exist.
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
