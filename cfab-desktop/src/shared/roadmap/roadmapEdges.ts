// Dependency edges routed through the layout's empty space: vertical runs only in the gaps between columns
// and horizontal runs only in a lane's header band, so no segment can cross a node box.

import type { RoadmapView } from '../types/roadmap'
import type { LayoutGap, LayoutLane, LayoutNode, RoadmapLayout } from './roadmapLayout'

export type EdgePoint = [number, number]

export interface RoutedEdge {
  from: string
  to: string
  soft: boolean
  points: EdgePoint[]
}

const CHANNEL_INSET = 8
const CHANNEL_STEP = 6
const TRACK_INSET = 6
const TRACK_STEP = 4
const PORT_STEP = 6
const SLOTS = 5

/** The edges whose two ends both have a node, in stored item order: hard dependencies, then soft. */
function drawnEdges(view: RoadmapView, nodes: Map<string, LayoutNode>): { from: string; to: string; soft: boolean }[] {
  const edges: { from: string; to: string; soft: boolean }[] = []
  for (const item of view.items) {
    if (!nodes.has(item.id)) continue
    for (const [refs, soft] of [[item.depends_on, false], [item.soft_depends_on, true]] as const) {
      for (const from of refs) {
        if (nodes.has(from)) edges.push({ from, to: item.id, soft })
      }
    }
  }
  return edges
}

/** Edges on one node side get their own ports, so no two of them share an endpoint. */
function portY(node: LayoutNode, position: number, count: number): number {
  return node.y + node.height / 2 + (position - (count - 1) / 2) * PORT_STEP
}

function clean(points: EdgePoint[]): EdgePoint[] {
  const distinct = points.filter((point, index) => index === 0 || point[0] !== points[index - 1][0] || point[1] !== points[index - 1][1])
  return distinct.filter((point, index) => {
    if (index === 0 || index === distinct.length - 1) return true
    const [prev, next] = [distinct[index - 1], distinct[index + 1]]
    return !((prev[0] === point[0] && point[0] === next[0]) || (prev[1] === point[1] && point[1] === next[1]))
  })
}

export function routeEdges(view: RoadmapView, layout: RoadmapLayout): RoutedEdge[] {
  const nodes = new Map(layout.nodes.map((node) => [node.id, node]))
  const columnIndex = new Map(layout.columns.map((column, index) => [column.id, index]))
  const gaps = new Map<number, LayoutGap>(layout.gaps.map((gap) => [gap.index, gap]))
  const lanes = new Map<string, LayoutLane>(layout.lanes.map((lane) => [lane.id, lane]))
  const edges = drawnEdges(view, nodes)

  const exits = new Map<string, number>()
  const entries = new Map<string, number>()
  for (const edge of edges) {
    exits.set(edge.from, (exits.get(edge.from) ?? 0) + 1)
    entries.set(edge.to, (entries.get(edge.to) ?? 0) + 1)
  }
  const exitsUsed = new Map<string, number>()
  const entriesUsed = new Map<string, number>()
  const channelSlots = new Map<number, number>()
  const trackSlots = new Map<string, number>()

  const channel = (gapIndex: number): number => {
    const gap = gaps.get(gapIndex)
    const slot = channelSlots.get(gapIndex) ?? 0
    channelSlots.set(gapIndex, slot + 1)
    return (gap?.x ?? 0) + CHANNEL_INSET + (slot % SLOTS) * CHANNEL_STEP
  }
  const track = (lane: LayoutLane): number => {
    const slot = trackSlots.get(lane.id) ?? 0
    trackSlots.set(lane.id, slot + 1)
    return lane.bandY + TRACK_INSET + (slot % SLOTS) * TRACK_STEP
  }

  return edges.map(({ from, to, soft }) => {
    const source = nodes.get(from) as LayoutNode
    const target = nodes.get(to) as LayoutNode
    const exitPosition = exitsUsed.get(from) ?? 0
    exitsUsed.set(from, exitPosition + 1)
    const entryPosition = entriesUsed.get(to) ?? 0
    entriesUsed.set(to, entryPosition + 1)
    const exitY = portY(source, exitPosition, exits.get(from) ?? 1)
    const entryY = portY(target, entryPosition, entries.get(to) ?? 1)
    const sourceColumn = columnIndex.get(source.column) ?? 0
    const targetColumn = columnIndex.get(target.column) ?? 0
    const start: EdgePoint = [source.x + source.width, exitY]
    const end: EdgePoint = [target.x, entryY]

    let points: EdgePoint[]
    if (targetColumn === sourceColumn + 1) {
      const x = channel(sourceColumn)
      points = [start, [x, exitY], [x, entryY], end]
    } else {
      const out = channel(sourceColumn)
      const lane = lanes.get(target.lane)
      const y = lane ? track(lane) : target.y
      const into = channel(targetColumn - 1)
      points = [start, [out, exitY], [out, y], [into, y], [into, entryY], end]
    }
    return { from, to, soft, points: clean(points) }
  })
}
