// centerDocument -- the center-grid placement PRIMITIVES, split out of
// `openDocument.ts` at D:17 R2.
//
// Why a separate module (the only file this feature adds beyond the RD's
// own File References list): D:17 gives `openDocument` a universe-routing
// responsibility (R3 -- resolve the panel type's owning universe, switch
// first, then open), so `openDocument.ts` must import `universeStore`. But
// `universeStore`'s recreate step must ALSO place panels through the exact
// same placement rule -- importing it back from `openDocument.ts` would
// make the two modules mutually circular. Hoisting the primitives both
// sides need into this leaf (it imports only `edgeDocks` + `panelRegistry`)
// breaks the cycle at the structural level instead of relying on
// ES-module live bindings to paper over it.
//
// `openDocument.ts` re-exports everything below, so no pre-existing
// importer changed its import path.
//
// `params` = identity ONLY (D:7 rule): the panel host re-fetches live data
// from these identity fields on mount/restore; never stuff fetched data here.
import type { DockviewApi, DockviewGroupPanel, IDockviewPanel } from 'dockview-react'
import { EDGE_GROUP_IDS } from './edgeDocks'
import { isAlwaysRenderPanel } from './panelRegistry'

export interface OpenDocumentOptions<P extends object = Record<string, unknown>> {
  /** Stable, identity-derived panel id (`project-overview:atlas`, `epic-detail:cfab-v2`) -- reused to ACTIVATE an already-open document instead of duplicating it. */
  id: string
  /** Registered panel-type name (`project-overview`, `run-monitor`, `code-viewer`, ...). */
  component: string
  /** Identity-only params (D:7 rule); omit for a paramless singleton like `knowledge-graph`. */
  params?: P
  title: string
  /**
   * In-panel navigation seed (web-parity containment): when the target panel
   * is ALREADY open, these params are merged into it via `updateParameters`
   * (dockview merge semantics -- unlisted keys survive) before activation,
   * so a cross-link can re-point an open quest/feature document at a
   * specific inner view (tab/selection) instead of only focusing it. Omit
   * for plain opens -- activation then never clobbers the panel's own local
   * view state. The same keys must also be baked into `params` so a FRESH
   * open lands on the same view.
   */
  navigate?: Partial<P>
}

const EDGE_GROUP_ID_SET: ReadonlySet<string> = new Set<string>(Object.values(EDGE_GROUP_IDS))

/** A grid group that is not one of D:7's frozen edge docks -- the one edge-exclusion rule `centerGroupId` and D:17's universe capture (`universeStore.ts`) share, rather than each re-deriving it. */
export function isCenterGroup(group: DockviewGroupPanel): boolean {
  return group.api.location.type === 'grid' && !EDGE_GROUP_ID_SET.has(group.id)
}

/**
 * Resolves the CENTER document group -- the grid group that is not one of
 * D:7's frozen edge docks (`EDGE_GROUP_IDS`; floating/popout groups are
 * skipped too, so a floated panel never captures document opens). Prefers the
 * active group when it is already a center group (respects a user's split
 * focus), else the first center group; `undefined` when the grid holds no
 * center group at all (the user X'd out every center panel), which
 * `placeCenterDocument` handles explicitly.
 */
export function centerGroupId(api: DockviewApi): string | undefined {
  const active = api.activeGroup
  if (active && isCenterGroup(active)) return active.id
  return api.groups.find(isCenterGroup)?.id
}

/**
 * Every CENTER document panel currently materialized, in tab-bar order --
 * the enumeration D:17 R2's universe capture walks.
 *
 * Deliberately spans EVERY center group, not just `centerGroupId`'s single
 * pick. The locked dock (`disableDnd`) means the user cannot split the
 * center by dragging, but `CodeNavigator`'s "Open to side" still creates a
 * second center group on purpose -- and a capture that saw only one group
 * would leave the other group's tabs materialized in the WRONG universe
 * after a switch. Recreation collapses them back into one center group
 * (the universe model's own "a universe is a tab SET, not a grid
 * arrangement" doctrine): a side-by-side split does not survive a universe
 * round-trip, which is a deliberate simplification, not a lost tab.
 */
export function centerGroupPanels(api: DockviewApi): IDockviewPanel[] {
  return api.groups.filter(isCenterGroup).flatMap((group) => group.panels)
}

/**
 * Closes the active universe's whole tab set; other universes' tabs are not materialized, so they are untouched.
 * `panel.api.close()` (not `api.removePanel`) keeps dockview's 'user' origin, which the session auto-save requires.
 * Background tabs go first so no closing tab hands activation to a neighbour that would mount only to be closed.
 */
export function closeAllCenterDocuments(api: DockviewApi): void {
  const activePanels = new Set(api.groups.filter(isCenterGroup).map((group) => group.activePanel))
  const panels = centerGroupPanels(api)
  const ordered = [...panels.filter((panel) => !activePanels.has(panel)), ...panels.filter((panel) => activePanels.has(panel))]
  for (const panel of ordered) panel.api.close()
}

/**
 * The center-placement rule itself -- opens (or, if a panel with `id` is
 * already open, activates) a center document panel.
 *
 * Placement (D:10 R7): pin the new panel to the center group as a tab. When NO
 * center group exists -- the user closed every center panel, so the grid is
 * empty and only edge docks remain -- an omitted position (or `within` with
 * no reference) would fall back to the ACTIVE group, which after a navigator
 * click is the left dock: the exact bug this centralization prevents. An
 * AbsolutePosition (`direction` with no reference) resolves against the whole
 * grid, not the active group, so it creates a fresh center group in the empty
 * grid, never the edge dock. Mirrors `navigatorSwap.ts`'s explicit pin for
 * the opposite (left-dock) direction.
 *
 * ALWAYS_RENDER panels (xterm/graph/Monaco -- they need a real, non-zero size
 * for `fit()`/`.layout()`) get `renderer:'always'` on this imperative open
 * too, not only in serialized layouts: `ALWAYS_RENDER_PANEL_NAMES` is
 * the single source of truth for both paths.
 *
 * This is the RAW placement -- no universe routing. `universeStore`'s
 * recreate step calls it directly so a mid-switch rebuild can never
 * re-enter `openDocument` and trigger a second universe switch.
 */
export function placeCenterDocument<P extends object>(api: DockviewApi, options: OpenDocumentOptions<P>): void {
  const existing = api.getPanel(options.id)
  if (existing) {
    if (options.navigate) existing.api.updateParameters(options.navigate)
    existing.api.setActive()
    return
  }
  const referenceGroup = centerGroupId(api)
  api.addPanel({
    id: options.id,
    component: options.component,
    params: options.params,
    title: options.title,
    ...(isAlwaysRenderPanel(options.component) ? { renderer: 'always' as const } : {}),
    position: referenceGroup
      ? { referenceGroup, direction: 'within' as const }
      : { direction: 'right' as const }
  })
}
