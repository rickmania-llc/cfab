// graphSync (RD d10-knowledge-panels R5 -- the pure reconciler, "the single
// largest risk in an otherwise-mechanical feature"). `(currentNodes,
// desiredNodes) -> nextNodes` (+ the edge equivalent): diffs by identity
// (project id / edge id), inserts added nodes at a non-overlapping grid
// slot with a transient entrance-highlight flag, PRESERVES the existing
// `position` of updated nodes (never resets a user's pan/drag), and drops
// removed nodes + their incident edges. A pure function -- no I/O, no
// `@xyflow/react` state hooks -- so it is independently reasoned about
// (Notes for Implementation: "were the testing posture different, unit-
// testable").
import type { Node, Edge } from '@xyflow/react'
import type { GraphNodePosition } from '../../shared/ipc'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import { integrationTypeMeta, MIXED_EDGE_COLOR } from './integrationTypes'

export interface ProjectNodeData extends Record<string, unknown> {
  projectId: string
  displayName: string
  status: string
  branch: string
  /** Bookkeeping only (never rendered) -- the grid slot this node was originally assigned, so a later re-sync's "next free slot" never collides with (or reflows) an existing node. */
  gridIndex: number
  /** Transient -- true only for the render cycle right after this node was added, driving the CSS entrance-highlight; cleared by `KnowledgeGraph`'s own timer, never re-set by a later reconcile of the SAME node. */
  entering: boolean
}

export type ProjectFlowNode = Node<ProjectNodeData, 'projectNode'>

export interface IntegrationEdgeData extends Record<string, unknown> {
  /** Every integration linking this project pair (store order). An edge is one per PAIR, never one per integration, so parallel links never draw as indistinguishable overlapping curves. */
  integrations: Integration[]
}

export type IntegrationFlowEdge = Edge<IntegrationEdgeData>

const GRID_COLS = 4
const GRID_COL_WIDTH = 230
const GRID_ROW_HEIGHT = 200

function gridPositionForIndex(index: number): { x: number; y: number } {
  const col = index % GRID_COLS
  const row = Math.floor(index / GRID_COLS)
  return { x: col * GRID_COL_WIDTH, y: row * GRID_ROW_HEIGHT }
}

/**
 * Diffs `current` against `desired` (`ProjectSummary[]`, R6's
 * `useProjects()`) by project id: added projects land at their remembered
 * position when `seedPositions` has one, else at a fresh non-overlapping
 * grid slot, with `entering:true`; updated projects merge fresh `data` but
 * keep their existing `position` verbatim (a user's pan/drag, persisted by
 * ReactFlow's own `onNodesChange`, is never reset); a project no longer in
 * `desired` is simply not carried forward (removed).
 */
export function reconcileProjectNodes(
  current: readonly ProjectFlowNode[],
  desired: readonly ProjectSummary[],
  seedPositions: Readonly<Record<string, GraphNodePosition>> = {}
): ProjectFlowNode[] {
  const currentById = new Map(current.map((node) => [node.id, node]))
  let maxGridIndex = current.reduce((max, node) => Math.max(max, node.data.gridIndex), -1)

  return desired.map((project) => {
    const existing = currentById.get(project.id)
    if (existing) {
      return {
        ...existing,
        data: {
          ...existing.data,
          displayName: project.display_name,
          status: project.status,
          branch: project.branch,
          // PRESERVE the transient flag -- `KnowledgeGraph`'s 1.4s timer is
          // its ONLY clearer (the `entering` doc-comment's contract). One
          // store index operation fires several watcher ticks (project dir
          // + projects.json), so a second reconcile lands within ~100ms of
          // the add; hard-setting `false` here wiped the flag before the
          // entrance highlight ever painted (found via e2e: a 100ms-cadence
          // class timeline never once caught `--entering`).
          entering: existing.data.entering
        }
      }
    }

    maxGridIndex += 1
    const seeded = seedPositions[project.id]
    return {
      id: project.id,
      type: 'projectNode',
      position: seeded ? { x: seeded.x, y: seeded.y } : gridPositionForIndex(maxGridIndex),
      data: {
        projectId: project.id,
        displayName: project.display_name,
        status: project.status,
        branch: project.branch,
        gridIndex: maxGridIndex,
        entering: true
      }
    }
  })
}

/**
 * A CLEAN full rebuild -- every node gets a fresh grid slot in `desired`'s
 * own order, `entering:false` (RD R5: "on `store:reloaded`... no per-node
 * entrance animation for the bulk rebuild"). Also the manual "layout re-
 * run" toolbar action (GraphToolbar) -- both are the same "discard and
 * rebuild clean" operation, just triggered by a different caller.
 */
export function rebuildProjectNodes(desired: readonly ProjectSummary[]): ProjectFlowNode[] {
  return desired.map((project, index) => ({
    id: project.id,
    type: 'projectNode',
    position: gridPositionForIndex(index),
    data: {
      projectId: project.id,
      displayName: project.display_name,
      status: project.status,
      branch: project.branch,
      gridIndex: index,
      entering: false
    }
  }))
}

/**
 * One edge per unordered project pair (ids sorted, so A->B and B->A from two
 * integrations merge). An N>2-project integration still contributes a chain
 * of consecutive-pair edges -- the same "never silently drop data" choice
 * `IntegrationCard`'s own N>2 extension makes. Fully derived from its
 * inputs: edges carry no user state worth preserving across a rebuild.
 */
export function buildIntegrationEdges(
  desired: readonly Integration[],
  nodeIds: ReadonlySet<string>
): IntegrationFlowEdge[] {
  const byPair = new Map<string, { source: string; target: string; integrations: Integration[] }>()

  for (const integration of desired) {
    const { projects } = integration
    for (let i = 0; i + 1 < projects.length; i++) {
      const [source, target] = [projects[i], projects[i + 1]].sort()
      if (source === target || !nodeIds.has(source) || !nodeIds.has(target)) continue

      const id = `${source}--${target}`
      const pair = byPair.get(id) ?? { source, target, integrations: [] }
      if (!pair.integrations.some((entry) => entry.id === integration.id)) pair.integrations.push(integration)
      byPair.set(id, pair)
    }
  }

  return Array.from(byPair, ([id, pair]) => ({
    id,
    source: pair.source,
    target: pair.target,
    data: { integrations: pair.integrations }
  }))
}

/**
 * The edge as drawn under the toolbar's type filter: only visible-type
 * integrations survive (`null` when none do), labeled by name for one and
 * by count for several, stroked in the type color or the mixed tone, and
 * dashed when any surviving integration is not `active`.
 */
export function presentIntegrationEdge(
  edge: IntegrationFlowEdge,
  hiddenTypes: ReadonlySet<string>
): IntegrationFlowEdge | null {
  const visible = (edge.data?.integrations ?? []).filter((integration) => !hiddenTypes.has(integration.type))
  if (visible.length === 0) return null

  const types = new Set(visible.map((integration) => integration.type))
  const allActive = visible.every((integration) => integration.status === 'active')

  return {
    ...edge,
    data: { integrations: visible },
    label: visible.length === 1 ? visible[0].name : `${visible.length} integrations`,
    labelBgPadding: [6, 3],
    labelBgBorderRadius: 4,
    style: {
      stroke: types.size === 1 ? integrationTypeMeta(visible[0].type).colorVar : MIXED_EDGE_COLOR,
      strokeDasharray: allActive ? undefined : '6 4'
    }
  }
}
