// UI state only; session data is not copied here. Main decides which view of a window is joined, so a zoom needs no
// detach of the tile before it.
import { create } from 'zustand'

interface CommandCenterState {
  zoomedSessionId: string | null
  zoomSession: (id: string) => void
  closeZoom: () => void
}

export const useCommandCenterStore = create<CommandCenterState>((set) => ({
  zoomedSessionId: null,
  zoomSession: (id) => set({ zoomedSessionId: id }),
  closeZoom: () => set({ zoomedSessionId: null })
}))
