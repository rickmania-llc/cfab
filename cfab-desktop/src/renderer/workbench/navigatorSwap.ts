// The left-dock navigator swap (RD d7-workbench-shell R7, handoff D9).
// Extracted out of `ActivityRail.tsx` into its own module so R8's StatusBar
// click-throughs (SessionCount -> Agents, ActiveRunCount -> Factory) can
// reuse the EXACT same swap logic the rail itself uses, rather than
// duplicating it or importing the rail component (which would also pull in
// its own badge-count subscription for no reason).
//
// -- D:17 R1: REPLACE-not-accumulate --
// The original swap ADDED each navigator as a new tab in the left group
// (activate-if-open), so visiting all five rail icons accumulated five
// left-dock tabs -- the vertical navigator tab strip the universe model
// retires. `swapLeftNavigator` now REPLACES: it adds the incoming
// navigator, then removes every other navigator panel, so exactly one
// navigator panel exists at any time and the tab strip is gone BY
// CONSTRUCTION (not merely hidden -- the hidden tab header, `edgeDocks.ts`'s
// `hideLeftDockTabHeader`, is the cosmetic half of the same rule).
//
// Add-then-remove, never remove-then-add: removing the last panel of an
// edge group would leave the group momentarily empty (and dockview is free
// to dispose an empty group), so the incoming panel always lands first.
import type { DockviewApi } from 'dockview-react'
import type { UniverseKey } from './workbenchStore'
import type { PanelTypeName } from './panelRegistry'

export const NAVIGATOR_REGISTRY_NAMES: Record<UniverseKey, PanelTypeName> = {
  knowledge: 'knowledge-navigator',
  planning: 'planning-navigator',
  factory: 'factory-navigator',
  agents: 'agents-navigator',
  code: 'code-navigator'
}

export const NAVIGATOR_LABELS: Record<UniverseKey, string> = {
  knowledge: 'Knowledge',
  planning: 'Planning',
  factory: 'Factory',
  agents: 'Agents',
  code: 'Code'
}

/**
 * Every navigator's panel id. A navigator panel is always opened with its
 * own registry name AS its id (see `swapLeftNavigator` below and the
 * shipped default layout), so this doubles as "is this panel a navigator?"
 * -- the predicate the replace-not-accumulate swap needs.
 *
 * It is NOT what keeps navigators out of a universe's tab set (I-13
 * corrects the claim that used to stand here): the R2 capture never calls
 * this at all. Navigators are excluded structurally, by `isCenterGroup`'s
 * `location.type === 'grid'` test -- the left dock is an EDGE group, so its
 * panels are never enumerated as center tabs in the first place. Anyone
 * changing either side should know the two are independent.
 */
const NAVIGATOR_PANEL_IDS: ReadonlySet<string> = new Set<string>(Object.values(NAVIGATOR_REGISTRY_NAMES))

export function isNavigatorPanelId(id: string): boolean {
  return NAVIGATOR_PANEL_IDS.has(id)
}

/**
 * Swaps the left dock's navigator to `universe`'s registry panel (handoff
 * D9: "selecting an icon swaps the left tool window's navigator; replaces
 * all router-based navigation"), REPLACING whatever navigator was there
 * (D:17 R1) rather than adding a tab beside it.
 */
export function swapLeftNavigator(api: DockviewApi, universe: UniverseKey): void {
  const registryName = NAVIGATOR_REGISTRY_NAMES[universe]
  const leftGroup = api.getEdgeGroup('left')
  if (!leftGroup) return

  const existingPanel = api.getPanel(registryName)
  if (existingPanel) {
    existingPanel.api.setActive()
  } else {
    api.addPanel({
      id: registryName,
      component: registryName,
      title: NAVIGATOR_LABELS[universe],
      params: {},
      position: { referenceGroup: leftGroup.id, direction: 'within' }
    })
  }

  // Only AFTER the incoming navigator is in place -- see the header note on
  // add-then-remove.
  for (const panel of api.panels) {
    if (panel.id !== registryName && isNavigatorPanelId(panel.id)) api.removePanel(panel)
  }
}

// The "select a universe" entry point every chrome surface calls
// (`switchUniverse`) shipped here in its THIN R1 form -- rail wiring +
// navigator swap over the still-flat center tab pool. R2 re-homed it into
// `universeStore.ts` with the SAME signature, where it also performs the
// center tab set's capture -> close -> recreate. This module is back to
// owning exactly one thing: the left dock's navigator panel.
