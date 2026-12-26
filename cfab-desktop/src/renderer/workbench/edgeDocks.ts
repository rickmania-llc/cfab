// The left navigator dock (RD d7-workbench-shell R3, grail Theme 5 +
// Entry Points "Edge docks / collapse"; component-catalog 2.2).
//
// -- D:17 R4/R5/R6: three docks became one --
// This module used to create and govern THREE collapsible edge docks. The
// right (ambient/activity-feed) and bottom (terminal) docks are retired --
// their contents are plain React chrome now (`ActivityPanel.tsx`,
// `TerminalDrawer.tsx`, governed by `RightRail.tsx`) -- and with them went:
//   * `EdgeDockCollapseChevron.tsx` (deleted -- it only ever rendered for
//     the right/bottom docks; the left has always collapsed via the rail's
//     already-active icon instead),
//   * `useEdgeSplitterDoubleClickCollapse` and its whole `.dv-sash`
//     adjacency DOM heuristic (deleted -- it, too, only ever targeted
//     right/bottom, and splitter double-click now collapses nothing),
//   * the `right`/`bottom` entries in `EDGE_GROUP_IDS`/the sizing table.
//
// The LEFT dock stays a dockview edge group by plan pin: its width,
// collapse state and sash keep coming free from dockview serialization
// inside the v3 `dock` blob, and the rail's active-click collapse
// affordance survives untouched.
//
// -- Implementation-time reconciliation (RD-named check, kept) --
// Verified the exact `EdgeGroupOptions` field names/defaults against the
// shipped `dockview-react@7.0.2` -> `dockview` -> `dockview-core@7.0.2`
// `.d.ts` (`dockviewShell.d.ts`): `{ id: string; initialSize?: number;
// minimumSize?: number; maximumSize?: number; collapsedSize?: number;
// collapsed?: boolean }` -- an EXACT match to the RD's assumed spelling.
// Also verified `DockviewGroupPanelApi`'s `collapse()`/`expand()`/
// `isCollapsed()`/`onDidCollapsedChange`. Recorded here so neither check
// is re-run.
import type { DockviewApi } from 'dockview-react'
import { EDGE_GROUP_COLLAPSED_SIZE } from './dockviewTheme'

/**
 * Frozen edge-group ids -- these round-trip inside every stored/canned
 * dock blob, so treat them the same as a registry name: never rename.
 * Only `left` remains (D:17 R4/R5 retired `right`/`bottom`); the object
 * shape is kept so `centerDocument.ts`'s edge-exclusion keeps reading one
 * source of truth for "which grid group ids are NOT center groups".
 */
export const EDGE_GROUP_IDS = {
  left: 'left-navigator-dock'
} as const

const LEFT_DOCK_SIZING = { initialSize: 280, minimumSize: 160 }

/**
 * Creates the left navigator dock. Idempotent by construction:
 * `addEdgeGroup` throws if a group already exists at a position, so this
 * always checks `getEdgeGroup` first -- defense in depth alongside the
 * caller's own instance-identity guard (`strictModeGuard.ts`), never
 * relying on being called exactly once.
 */
export function createLeftNavigatorDock(api: DockviewApi): void {
  if (api.getEdgeGroup('left')) return
  api.addEdgeGroup('left', {
    id: EDGE_GROUP_IDS.left,
    initialSize: LEFT_DOCK_SIZING.initialSize,
    minimumSize: LEFT_DOCK_SIZING.minimumSize,
    collapsedSize: EDGE_GROUP_COLLAPSED_SIZE
  })
}

/**
 * Hides the LEFT edge group's tab header (D:17 R1) -- with
 * replace-not-accumulate navigator swapping (`navigatorSwap.ts`) exactly
 * one navigator panel ever exists, so its tab strip is pure noise.
 *
 * -- Implementation-time reconciliation (RD-named check) --
 * The RD asked for `tabsContainer.hidden` and pre-approved a CSS fallback
 * if the model route proved awkward. Verified against the installed
 * `dockview-core@7.0.2` `.d.ts`: `tabsContainer` itself is a PRIVATE field
 * of `DockviewGroupPanelModel`, but the same object is exposed publicly as
 * `IDockviewGroupPanelModel.header: IHeader` (`{ hidden: boolean;
 * direction }`), whose `hidden` setter is exactly the tabs container's
 * (`this.element.style.display = value ? 'none' : ''`). So this is the
 * RD's model route under its public spelling -- no CSS fallback needed.
 *
 * -- This call is LOAD-BEARING on every restore, not belt-and-braces --
 * The flag does NOT survive serialization for an EDGE group. The group's
 * own `toJSON` does emit `hideHeader: true` (verified:
 * `dockviewGroupPanelModel.js` writes it when `header.hidden`), but
 * `DockviewComponent.fromJSON` rebuilds edge groups with
 * `this.addEdgeGroup(position, { id })` -- id ONLY, no `hideHeader`, no
 * sizing -- and then restores their views separately. (Grid groups DO get
 * their full `GroupPanelViewState`; edge groups are the exception.) So the
 * shipped v3 default deliberately carries no `hideHeader` field, and
 * `applyWorkbenchState` calls this immediately after every `fromJSON`.
 * Move or drop that call and the navigator's tab strip comes back.
 *
 * Idempotent, and a no-op when the left group does not exist yet.
 */
export function hideLeftDockTabHeader(api: DockviewApi): void {
  const leftGroup = api.getGroup(EDGE_GROUP_IDS.left)
  if (leftGroup) leftGroup.model.header.hidden = true
}
