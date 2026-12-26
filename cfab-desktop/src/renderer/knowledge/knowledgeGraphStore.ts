// The knowledge graph's remembered geometry (node positions + pan/zoom) as
// workbench state rather than panel params: two hosts render the same graph
// (the standalone `knowledge-graph` panel and the board's graph view) and
// must share one memory. `layoutPersistence.ts` composes it into the
// session blob, seeds it on restore, and treats a change as a save trigger
// -- the same plain-chrome pattern as the right rail and the drawer.
import { create } from 'zustand'
import type { GraphNodePosition, GraphViewport, KnowledgeGraphGeometry } from '../../shared/ipc'

interface KnowledgeGraphStore extends KnowledgeGraphGeometry {
  setPositions: (positions: Record<string, GraphNodePosition>) => void
  setViewport: (viewport: GraphViewport) => void
  /** The "re-run layout" reset: forget every position and the viewport, so the next seed is the grid and the next open fits. */
  reset: () => void
  /** Restore-time seed. Tolerates a missing or malformed field (an older blob, a hand-edited one) part by part -- never throws. */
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

/** The persisted slice, for `composeWorkbenchState`. */
export function captureKnowledgeGraphGeometry(): KnowledgeGraphGeometry {
  const { positions, viewport } = useKnowledgeGraphStore.getState()
  return { positions, viewport }
}
