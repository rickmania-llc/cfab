// The Zustand client-state store (RD d7-workbench-shell R4/R6/R7; handoff
// §3.3 "Zustand for client state" -- distinct from store-derived-from-IPC
// data, which is never optimistically patched, D3/D4). Built incrementally:
// R4 shipped the maximize-center snapshot; R6 added the shared live
// `DockviewApi` handle; R7 added the ActivityRail's active-navigator
// selection. (R6's active-perspective name was removed along with the
// perspective system -- the workbench has one fixed standard layout now.)
//
// -- What D:17 left here --
// R1/R2 moved the universe model out (it lives in `universeStore.ts` with
// the per-universe tab records), and R6 RETIRED the maximize-center
// snapshot along with the F12 binding itself: "all three edge docks
// collapsed" stopped being a meaningful state the moment two of the three
// docks were retired, and the Activity toggle + terminal-minimize replace
// the affordance (Pinned Decision 4). What remains is the live
// `DockviewApi` handle, the `pendingCodeRoot` one-shot handoff, and R4's
// right-rail chrome state.
import { create } from 'zustand'
import type { DockviewApi } from 'dockview-react'

// `UniverseKey` is single-sourced in `shared/ipc.ts` (it is part of the
// persisted v3 payload, so main and renderer must agree on it by
// construction). Re-exported here because this module was its home from
// D:17 R1 until R6, and every renderer consumer already imports it from
// the workbench.
export type { UniverseKey } from '../../shared/ipc'

export interface WorkbenchState {
  /**
   * The live `DockviewApi` once `DockLayout`'s `onReady` has run against
   * the current instance (R6) -- `null` before the first mount, and
   * (briefly, dev-only) between a StrictMode-disposed instance and its
   * replacement's own `onReady` firing. Lets sibling chrome OUTSIDE
   * `DockLayout`'s own subtree (`ActivityRail`, `StatusBar`, the command
   * palette) reach the dock without prop-drilling a ref through `App.tsx`.
   */
  dockviewApi: DockviewApi | null
  setDockviewApi: (api: DockviewApi | null) => void
  /**
   * R-B1 (d16-desktop-punch-list): a project id "Open source" wants the
   * `code-navigator` pre-scoped to, the next time it mounts/updates --
   * `CodeNavigator` (a paramless singleton navigator, `navigatorSwap.ts`'s
   * `swapLeftNavigator` always opens it with `params:{}`) has no per-open
   * identity of its own to carry this through `openDocument`'s params
   * channel, so this one-shot piece of shared state is the handoff: a
   * producer (`ProjectOverview`'s "Open source root", `CodeMapViewer`'s
   * "Open source") sets it then activates the code navigator;
   * `CodeNavigator` consumes + clears it on the next render it sees a
   * non-null value.
   */
  pendingCodeRoot: string | null
  setPendingCodeRoot: (projectId: string | null) => void
  /**
   * D:17 R4 -- the right rail's activity panel state, now that the feed is
   * plain chrome instead of a dockview edge dock (which used to carry both
   * flags in the serialized blob for free). Persisted as v3's
   * `rightRail: {activityExpanded, activityWidth}` (R6).
   *
   * There is no `activityClosed` and never will be: the panel has NO close
   * affordance anywhere -- the rail toggle is the only affordance (RD R4).
   */
  activityExpanded: boolean
  activityWidth: number
  setActivityExpanded: (expanded: boolean) => void
  setActivityWidth: (width: number) => void
  /** The Settings dialog, here so any part of the workbench can open it, optionally at one section. */
  settingsOpen: boolean
  settingsSection: string | null
  /** Bumped on every open; the dialog is keyed by it, so each request mounts it at its section. */
  settingsRequest: number
  openSettings: (section?: string) => void
  closeSettings: () => void
}

/** The shipped activity-panel width -- the retired right dock's own 300px, so the re-homed feed opens at the width users already had (RD R6's "300px-class width"). */
export const ACTIVITY_WIDTH_DEFAULT = 300

export const ACTIVITY_WIDTH_MIN = 220
export const ACTIVITY_WIDTH_MAX = 720

/** Never let the panel eat the whole workbench on a narrow window -- the center dock keeps at least this much room. */
export const ACTIVITY_MIN_REMAINING_WIDTH = 480

/**
 * Sanitizes a stored activity-panel width to the panel's ABSOLUTE bounds
 * (D:17 triage, QC W-2). Viewport-independent on purpose -- see
 * `fitActivityWidth` for the other half, and read both before changing
 * either.
 *
 * The invariant used to live only inside `dragSash`'s pointermove closure,
 * so it held for a live drag and nothing else: `applyWorkbenchState` wrote
 * a persisted value straight into a bare `set(...)` and no `resize`
 * listener existed anywhere in the renderer (the BrowserWindow carries no
 * `minWidth`/`minHeight` either). Dockview gave this away for free before
 * D:17 -- `Splitview.layout` re-clamps on every container resize via its
 * own `ResizeObserver` -- and plain chrome has no equivalent.
 *
 * A non-finite input (the `rightRail: {}` blob of QC W-4, which lands
 * `undefined` in a `number` field and makes the sash compute `NaN`) folds
 * back to the shipped default, which is itself inside the bounds.
 */
export function clampActivityWidth(width: number): number {
  if (!Number.isFinite(width)) return ACTIVITY_WIDTH_DEFAULT
  return Math.min(ACTIVITY_WIDTH_MAX, Math.max(ACTIVITY_WIDTH_MIN, width))
}

/**
 * The viewport-relative ceiling, applied at CONSUMPTION -- when rendering
 * the panel and when bounding its sash -- never written back to the store.
 *
 * This split is deliberate and was the subject of a triage self-review
 * finding. The first version of this fix re-clamped on `resize` and wrote
 * the result back through the setter, which `useLayoutAutoSave` persists:
 * that made every transient window shrink DESTROY the user's chosen size,
 * on disk, with no way back -- drag the panel to 600px on a wide monitor,
 * snap the window to half width, and 600 was gone for good, because the
 * clamp only ever shrinks and nothing remembered the preference. Storing
 * the preferred size and fitting it per render keeps the guarantee that
 * matters (the center dock always keeps `ACTIVITY_MIN_REMAINING_WIDTH`)
 * while making a narrow window a temporary condition rather than a
 * permanent edit.
 */
export function fitActivityWidth(width: number, viewportWidth: number): number {
  const ceiling = Math.max(
    ACTIVITY_WIDTH_MIN,
    Math.min(ACTIVITY_WIDTH_MAX, viewportWidth - ACTIVITY_MIN_REMAINING_WIDTH)
  )
  return Math.min(ceiling, clampActivityWidth(width))
}

export const useWorkbenchStore = create<WorkbenchState>((set) => ({
  dockviewApi: null,
  setDockviewApi: (api) => set({ dockviewApi: api }),
  pendingCodeRoot: null,
  setPendingCodeRoot: (projectId) => set({ pendingCodeRoot: projectId }),
  activityExpanded: true,
  activityWidth: ACTIVITY_WIDTH_DEFAULT,
  setActivityExpanded: (expanded) => set({ activityExpanded: expanded === true }),
  // Clamped HERE, not at the call site (QC W-2): the sash, the v3 restore
  // and the window-resize re-clamp all funnel through this one setter, so
  // no path can seat an out-of-range width.
  setActivityWidth: (width) => set({ activityWidth: clampActivityWidth(width) }),
  settingsOpen: false,
  settingsSection: null,
  settingsRequest: 0,
  openSettings: (section) =>
    set((state) => ({ settingsOpen: true, settingsSection: section ?? null, settingsRequest: state.settingsRequest + 1 })),
  closeSettings: () => set({ settingsOpen: false, settingsSection: null })
}))
