// Which session the terminal drawer shows and how tall it is. Nothing here ends a session.
import { create } from 'zustand'

export const DRAWER_HEIGHT_DEFAULT = 220

export const DRAWER_HEIGHT_MIN = 120
export const DRAWER_HEIGHT_MAX = 900

/** The center dock always keeps at least this height. */
export const DRAWER_MIN_REMAINING_HEIGHT = 220

/** Absolute bounds only; a non-finite value (a bad stored layout) gives the default. */
export function clampDrawerHeight(height: number): number {
  if (!Number.isFinite(height)) return DRAWER_HEIGHT_DEFAULT
  return Math.min(DRAWER_HEIGHT_MAX, Math.max(DRAWER_HEIGHT_MIN, height))
}

/**
 * Applied at render and never written back, so a shrunk window does not lose the user's height. Without it the
 * drawer (`flex-shrink: 0`) can squeeze the dock above to 0px and every open document disappears.
 */
export function fitDrawerHeight(height: number, viewportHeight: number): number {
  const ceiling = Math.max(
    DRAWER_HEIGHT_MIN,
    Math.min(DRAWER_HEIGHT_MAX, viewportHeight - DRAWER_MIN_REMAINING_HEIGHT)
  )
  return Math.min(ceiling, clampDrawerHeight(height))
}

interface TerminalStoreState {
  /** Not persisted: ptys die with the app, so a restored drawer would have nothing to show. */
  drawerOpen: boolean
  /** Null until a session has been opened. */
  activeSessionId: string | null
  drawerHeight: number
  openInDrawer: (id: string) => void
  /** Only hides it; the session keeps running. */
  closeDrawer: () => void
  setDrawerHeight: (height: number) => void
  /** Keeps the drawer on a restarted session, which has a new id. */
  replaceSession: (oldId: string, newId: string) => void
}

export const useTerminalStore = create<TerminalStoreState>((set, get) => ({
  drawerOpen: false,
  activeSessionId: null,
  drawerHeight: DRAWER_HEIGHT_DEFAULT,

  openInDrawer: (id) => set({ drawerOpen: true, activeSessionId: id }),

  closeDrawer: () => set({ drawerOpen: false }),

  // Clamped here, so neither the sash nor a layout restore can store an out-of-range height.
  setDrawerHeight: (height) => set({ drawerHeight: clampDrawerHeight(height) }),

  replaceSession: (oldId, newId) => {
    const { activeSessionId } = get()
    if (activeSessionId === oldId) set({ activeSessionId: newId })
  }
}))
