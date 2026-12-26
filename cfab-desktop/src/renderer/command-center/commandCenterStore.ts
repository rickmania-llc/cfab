// commandCenterStore (RD d15-command-center R1/R3). The Zustand CLIENT-state
// store the RD's own Module Structure names -- matching the sibling
// Zustand-client convention (handoff §3.3 / D:9's `terminalStore.ts` / D:14's
// stores). NO session data lives here -- every count/state/attachment/
// uptime/activity-line/prompt-excerpt flows from D:6 IPC and is rendered
// directly, never optimistically patched (D4).
//
// R1 seeded `hoveredTileId` (R4's hover role-flip trigger) and
// `zoomedSessionId`. An exited tile's Close is a real main-process remove
// (`sessions.remove`), so the grid renders the roster directly and no
// client-side dismissed set lives here.
//
// R5 (this commit) replaces R3's placeholder synchronous `setZoomedSession`
// with the real `zoomSession`/`closeZoom` actions, now that
// `ZoomedSessionView` exists to promote/demote against. These are ASYNC,
// not plain setters, because promoting/demoting a view's D:6 fan-out role
// (Decision 7 -- see `tileRenderCore.ts`'s header comment for the full
// concrete-mapping rationale) requires a `sessions.detach` round-trip to
// complete BEFORE the store flips `zoomedSessionId` and React re-renders:
// D:6's `SessionSinkManager.attach` is a no-op when this window's
// webContents is ALREADY registered against a session (first-attach-wins)
// -- so the tile's existing passive registration must be torn down before
// `ZoomedSessionView`'s own `sessions.attach(id, 'interactive')` call (on
// mount, once `zoomedSessionId` flips) can actually take effect. Awaiting
// the detach here, before `set(...)`, removes the race entirely rather
// than relying on effect-cleanup ordering across two separate components.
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
    // Release the departing zoomed view's interactive slot (if any) and the
    // incoming tile's passive slot -- both BEFORE flipping state, per this
    // module's header comment.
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
