// The roadmap graph's fixed grid: lanes are rows, columns are horizons, and each item sits in its lane's
// row of its column at its derived `cell_index`. Nothing can be dragged; the same view lays out the same way.

import type { RoadmapView } from '../types/roadmap'

export const NODE_W = 212
export const NODE_H = 64
export const GAP = 40
export const GUTTER_W = 168
export const HEADER_H = 36
export const BAND_H = 28
export const ROW_GAP = 16
export const LANE_PAD = 16
export const COLLAPSED_W = 64

export interface RoadmapViewState {
  hiddenLanes: readonly string[]
  landedCollapsed: boolean
}

export interface LayoutColumn {
  id: string
  x: number
  width: number
  collapsed: boolean
}

export interface LayoutLane {
  id: string
  y: number
  height: number
  bandY: number
  landedCount: number
}

export interface LayoutNode {
  id: string
  x: number
  y: number
  width: number
  height: number
  lane: string
  column: string
}

/** The empty strip right of column `index`; index -1 is the leading gap before column 0. */
export interface LayoutGap {
  index: number
  x: number
  width: number
}

export interface RoadmapLayout {
  width: number
  height: number
  columns: LayoutColumn[]
  lanes: LayoutLane[]
  nodes: LayoutNode[]
  gaps: LayoutGap[]
  order: string[]
}

export function layoutRoadmap(view: RoadmapView, state: RoadmapViewState): RoadmapLayout {
  const hidden = new Set(state.hiddenLanes)
  const columns: LayoutColumn[] = []
  const gaps: LayoutGap[] = [{ index: -1, x: GUTTER_W, width: GAP }]
  let x = GUTTER_W + GAP
  view.columns.forEach((id, index) => {
    const collapsed = id === 'landed' && state.landedCollapsed
    const width = collapsed ? COLLAPSED_W : NODE_W
    columns.push({ id, x, width, collapsed })
    gaps.push({ index, x: x + width, width: GAP })
    x += width + GAP
  })
  const columnById = new Map(columns.map((column, index) => [column.id, { column, index }]))

  const visibleLanes = [...view.lanes].sort((a, b) => a.index - b.index).filter((lane) => !hidden.has(lane.id))
  const placed = view.items.filter((item) => {
    const entry = columnById.get(item.column)
    return entry !== undefined && !entry.column.collapsed && visibleLanes.some((lane) => lane.id === item.lane)
  })

  const lanes: LayoutLane[] = []
  const nodes: LayoutNode[] = []
  const order: string[] = []
  let y = HEADER_H
  for (const lane of visibleLanes) {
    const own = placed
      .filter((item) => item.lane === lane.id)
      .sort((a, b) => (columnById.get(a.column)?.index ?? 0) - (columnById.get(b.column)?.index ?? 0) || a.cell_index - b.cell_index)
    const rows = Math.max(1, ...own.map((item) => item.cell_index + 1))
    const height = BAND_H + rows * NODE_H + (rows - 1) * ROW_GAP + LANE_PAD
    const landedCount = view.items.filter((item) => item.lane === lane.id && item.column === 'landed').length
    lanes.push({ id: lane.id, y, height, bandY: y, landedCount })
    for (const item of own) {
      const column = columnById.get(item.column)?.column
      if (!column) continue
      nodes.push({
        id: item.id,
        x: column.x,
        y: y + BAND_H + item.cell_index * (NODE_H + ROW_GAP),
        width: NODE_W,
        height: NODE_H,
        lane: lane.id,
        column: item.column
      })
      order.push(item.id)
    }
    y += height
  }

  return { width: x, height: y, columns, lanes, nodes, gaps, order }
}
