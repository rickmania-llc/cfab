// Client state of the workbench chrome. The per-universe tab sets live in `universeStore.ts`.
import { create } from 'zustand'
import type { DockviewApi } from 'dockview-react'

// Declared in `shared/ipc.ts` as part of the persisted layout.
export type { UniverseKey } from '../../shared/ipc'

export interface WorkbenchState {
  /** Set by `DockLayout`'s `onReady`, so chrome outside it (rail, status bar, palette) can reach the dock. */
  dockviewApi: DockviewApi | null
  setDockviewApi: (api: DockviewApi | null) => void
  /**
   * A project the code navigator should show next. The navigator takes no params, so "Open source" sets this,
   * and the navigator reads it once and clears it.
   */
  pendingCodeRoot: string | null
  setPendingCodeRoot: (projectId: string | null) => void
  /** The right rail's activity panel. It has no close button: the rail toggle only expands and collapses it. */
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

export const ACTIVITY_WIDTH_DEFAULT = 300

export const ACTIVITY_WIDTH_MIN = 220
export const ACTIVITY_WIDTH_MAX = 720

/** What a narrow window must still leave to the rest of the workbench. */
export const ACTIVITY_MIN_REMAINING_WIDTH = 480

/**
 * The bounds that do not depend on the window; `fitActivityWidth` adds the one that does. A non-finite width
 * from a damaged layout file becomes the default.
 */
export function clampActivityWidth(width: number): number {
  if (!Number.isFinite(width)) return ACTIVITY_WIDTH_DEFAULT
  return Math.min(ACTIVITY_WIDTH_MAX, Math.max(ACTIVITY_WIDTH_MIN, width))
}

/**
 * Apply when rendering and bounding the sash, never write the result back: it is auto-saved, and a brief
 * shrink of the window would lose the user's chosen width.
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
  // Clamped in the setter, so neither the sash nor a restored layout can store an out-of-range width.
  setActivityWidth: (width) => set({ activityWidth: clampActivityWidth(width) }),
  settingsOpen: false,
  settingsSection: null,
  settingsRequest: 0,
  openSettings: (section) =>
    set((state) => ({ settingsOpen: true, settingsSection: section ?? null, settingsRequest: state.settingsRequest + 1 })),
  closeSettings: () => set({ settingsOpen: false, settingsSection: null })
}))
