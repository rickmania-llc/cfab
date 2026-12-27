// Pure functions that turn projects and integrations into graph nodes and edges.
import type { Node, Edge } from '@xyflow/react'
import type { GraphNodePosition } from '../../shared/ipc'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import { integrationTypeMeta, MIXED_EDGE_COLOR } from './integrationTypes'

export interface ProjectNodeData extends Record<string, unknown> {
  projectId: string
  displayName: string
  status: string
  branch: string
  /** The grid slot counted out at creation, so a later node takes a higher one. Not rendered. */
  gridIndex: number
  /** Set when a node is added and cleared by `KnowledgeGraph`'s timer; drives the entrance highlight. */
  entering: boolean
}

export type ProjectFlowNode = Node<ProjectNodeData, 'projectNode'>

export interface IntegrationEdgeData extends Record<string, unknown> {
  /** Every integration between this pair: one edge per pair, so parallel links do not draw over each other. */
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

/** Known projects keep their position; new ones take their remembered position or the next grid slot. */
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
          // Kept as it is: one index operation fires several watcher ticks, and clearing the flag on the second
          // merge would drop the highlight before it paints.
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

/** Every node on a fresh grid slot with no highlight: for `store:reloaded` and for "Re-run layout". */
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

/** One edge per unordered project pair. An integration of three or more projects links them in a chain. */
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

/** The edge as drawn under the type filter, or null when all its types are hidden. Dashed if any is not active. */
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
