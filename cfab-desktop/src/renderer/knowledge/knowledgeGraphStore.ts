// Node positions and pan/zoom are workbench state, not panel params: the graph panel and the board's graph view
// share them, and `layoutPersistence.ts` saves and restores them.
import { create } from 'zustand'
import type { GraphNodePosition, GraphViewport, KnowledgeGraphGeometry } from '../../shared/ipc'

interface KnowledgeGraphStore extends KnowledgeGraphGeometry {
  setPositions: (positions: Record<string, GraphNodePosition>) => void
  setViewport: (viewport: GraphViewport) => void
  /** For re-running the layout: with nothing remembered, the graph starts from the grid and fits to view. */
  reset: () => void
  /** Restores saved geometry. A missing or malformed part is dropped on its own and never throws. */
  seed: (geometry: KnowledgeGraphGeometry | undefined) => void
}

const EMPTY: KnowledgeGraphGeometry = { positions: {}, viewport: null }

function isFinitePoint(value: unknown): value is GraphNodePosition {
  if (!value || typeof value !== 'object') return false
  const point = value as Partial<GraphNodePosition>
  return Number.isFinite(point.x) && Number.isFinite(point.y)
}

function sameViewport(a: GraphViewport | null, b: GraphViewport | null): boolean {
  if (a === b) return true
  if (!a || !b) return false
  return a.x === b.x && a.y === b.y && a.zoom === b.zoom
}

export const useKnowledgeGraphStore = create<KnowledgeGraphStore>()((set, get) => ({
  ...EMPTY,
  setPositions: (positions) => set({ positions }),
  // No-op on an equal viewport: a programmatic restore echoes back through
  // React Flow's move-end, and that echo must not schedule a save.
  setViewport: (viewport) => {
    if (sameViewport(get().viewport, viewport)) return
    set({ viewport })
  },
  reset: () => set({ ...EMPTY }),
  seed: (geometry) => {
    const positions: Record<string, GraphNodePosition> = {}
    const rawPositions = geometry?.positions
    if (rawPositions && typeof rawPositions === 'object') {
      for (const [id, point] of Object.entries(rawPositions)) {
        if (isFinitePoint(point)) positions[id] = { x: point.x, y: point.y }
      }
    }
    const rawViewport = geometry?.viewport
    const viewport =
      isFinitePoint(rawViewport) && Number.isFinite(rawViewport.zoom) && rawViewport.zoom > 0
        ? { x: rawViewport.x, y: rawViewport.y, zoom: rawViewport.zoom }
        : null
    set({ positions, viewport })
  }
}))

export function captureKnowledgeGraphGeometry(): KnowledgeGraphGeometry {
  const { positions, viewport } = useKnowledgeGraphStore.getState()
  return { positions, viewport }
}
