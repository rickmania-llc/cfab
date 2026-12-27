// UI state only; session data is not copied here. Zooming is async because a window's second attach to a session is
// ignored (`sinks.ts`): the old view must be detached before `zoomedSessionId` changes and the new one attaches.
import { create } from 'zustand'

interface CommandCenterState {
  zoomedSessionId: string | null
  hoveredTileId: string | null
  setHoveredTile: (id: string | null) => void
  zoomSession: (id: string) => Promise<void>
  closeZoom: () => Promise<void>
}

export const useCommandCenterStore = create<CommandCenterState>((set, get) => ({
  zoomedSessionId: null,
  hoveredTileId: null,

  setHoveredTile: (id) => set({ hoveredTileId: id }),

  zoomSession: async (id) => {
    const { zoomedSessionId } = get()
    if (zoomedSessionId === id) return
    // Free the old zoomed view and the new tile's view before the state changes.
    if (zoomedSessionId) await window.cfab.sessions.detach(zoomedSessionId).catch(() => {})
    await window.cfab.sessions.detach(id).catch(() => {})
    set({ zoomedSessionId: id })
  },

  closeZoom: async () => {
    const { zoomedSessionId } = get()
    if (!zoomedSessionId) return
    await window.cfab.sessions.detach(zoomedSessionId).catch(() => {})
    set({ zoomedSessionId: null })
  }
}))
