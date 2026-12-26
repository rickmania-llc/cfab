// terminalStore (RD d9-terminal-dock R3; REPURPOSED at d17-universe-tabs
// R5). The client-only, cross-component surface for "which session the
// bottom DRAWER is showing, and how tall the drawer is" -- the mechanism
// `useOpenTerminal`/`useResumeTerminal` (hooks/useOpenTerminal.ts), the
// `TerminalDrawer`, and the RightRail's session icons all share.
//
// -- What D:17 R5 dissolved --
// D:9 modelled the terminal as ONE dockview panel owning many session TABS
// in-body, so this store tracked `openSessionIds` ("which sessions are
// tabs") and `hasAutoSpawnedDefault` ("did we already spawn the
// first-launch shell"). Both concepts are gone:
//   - The bottom dock and its tab bar are retired. EVERY live session has a
//     rail icon (derived from `sessions.list()`, never mirrored here), and
//     the drawer shows exactly ONE session at a time -- so "which sessions
//     are open" is no longer a thing to track; only which one is showing.
//   - The first-launch auto-spawn is retired outright ([RESOLVED] in the
//     RD): the dock's "never empty on first launch" rationale belonged to
//     an always-visible dock. The drawer is transient, and an empty rail
//     with a `+` is the correct idle state.
//
// Detach-not-kill (D:9) still governs everything here: minimizing the
// drawer, switching it to another session, and closing an exited session's
// bar all tear down VIEWS only -- never `sessions.kill`. The pty keeps
// running and keeps its rail icon.
import { create } from 'zustand'

/** The shipped drawer height -- the retired bottom dock's own 220px, so the re-homed terminal opens at the height users already had. Persisted as v3's `drawer.height` (R6). */
export const DRAWER_HEIGHT_DEFAULT = 220

export const DRAWER_HEIGHT_MIN = 120
export const DRAWER_HEIGHT_MAX = 900

/** Never let the drawer eat the whole workbench -- the center dock keeps at least this much room. */
export const DRAWER_MIN_REMAINING_HEIGHT = 220

/**
 * Sanitizes a stored drawer height to the drawer's ABSOLUTE bounds (D:17
 * triage, QC W-2). Mirror of `clampActivityWidth` -- the RD asks the two
 * sashes to mirror each other, so their geometry helpers do too.
 */
export function clampDrawerHeight(height: number): number {
  if (!Number.isFinite(height)) return DRAWER_HEIGHT_DEFAULT
  return Math.min(DRAWER_HEIGHT_MAX, Math.max(DRAWER_HEIGHT_MIN, height))
}

/**
 * The viewport-relative ceiling, applied at CONSUMPTION (render + sash
 * bound), never written back to the store -- mirror of `fitActivityWidth`,
 * and see that function for why the write-back version was wrong.
 *
 * The height axis is the one that fails hard, which is why this must be
 * applied on EVERY render rather than only on drag: in `App.tsx` the
 * DockLayout wrapper is `flex:1; minHeight:0` (scaled shrink factor 0)
 * while the drawer is `flex-shrink:0`, so nothing absorbs negative free
 * space -- an over-tall height resolves the wrapper to 0px and every open
 * document disappears while the drawer overflows the column. Fitting at
 * render means the document area keeps `DRAWER_MIN_REMAINING_HEIGHT` at
 * every viewport size, including one the user shrank to after dragging the
 * drawer tall on a bigger screen, and the tall height comes back when they
 * grow the window again.
 */
export function fitDrawerHeight(height: number, viewportHeight: number): number {
  const ceiling = Math.max(
    DRAWER_HEIGHT_MIN,
    Math.min(DRAWER_HEIGHT_MAX, viewportHeight - DRAWER_MIN_REMAINING_HEIGHT)
  )
  return Math.min(ceiling, clampDrawerHeight(height))
}

interface TerminalStoreState {
  /**
   * Whether the drawer is showing at all. Minimizing sets this `false`,
   * which UNMOUNTS the drawer entirely -- no strip, no tabs, nothing left
   * behind (RD R5). Deliberately NOT persisted: only the height is (R6);
   * ptys die with the app, so a restored-open drawer would have nothing to
   * show.
   */
  drawerOpen: boolean
  /** The session the drawer is showing (one at a time -- Pinned Decision 3); `null` when nothing has been opened yet. */
  activeSessionId: string | null
  drawerHeight: number
  /** Opens the drawer on `id` (idempotent -- re-opening the session already showing just keeps it showing). */
  openInDrawer: (id: string) => void
  /** Minimize: hides the drawer entirely. Never `sessions.kill` -- the session keeps running and keeps its rail icon (detach-not-kill). */
  closeDrawer: () => void
  setDrawerHeight: (height: number) => void
  /** Restart (D:9 R3): swaps the drawer's session identity in place, so a restarted session keeps showing without a second click. */
  replaceSession: (oldId: string, newId: string) => void
}

export const useTerminalStore = create<TerminalStoreState>((set, get) => ({
  drawerOpen: false,
  activeSessionId: null,
  drawerHeight: DRAWER_HEIGHT_DEFAULT,

  openInDrawer: (id) => set({ drawerOpen: true, activeSessionId: id }),

  closeDrawer: () => set({ drawerOpen: false }),

  // Clamped HERE, not at the call site (QC W-2) -- the sash, the v3
  // restore and the window-resize re-clamp all funnel through this setter.
  setDrawerHeight: (height) => set({ drawerHeight: clampDrawerHeight(height) }),

  replaceSession: (oldId, newId) => {
    const { activeSessionId } = get()
    if (activeSessionId === oldId) set({ activeSessionId: newId })
  }
}))
