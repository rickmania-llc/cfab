// Center-grid placement, apart from openDocument.ts because universeStore needs it too, and openDocument imports
// universeStore. `params` hold identity and view state, never fetched data.
import type { DockviewApi, DockviewGroupPanel, IDockviewPanel } from 'dockview-react'
import { EDGE_GROUP_IDS } from './edgeDocks'
import { isAlwaysRenderPanel } from './panelRegistry'

export interface OpenDocumentOptions<P extends object = Record<string, unknown>> {
  /** Derived from identity; opening an id that is already open activates that panel. */
  id: string
  component: string
  /** Identity only; omit for a singleton such as `knowledge-graph`. */
  params?: P
  title: string
  /**
   * Merged into an already open panel's params before activating it, so a link can point it at a tab or selection.
   * Put the same keys in `params` too, for a fresh open.
   */
  navigate?: Partial<P>
}

const EDGE_GROUP_ID_SET: ReadonlySet<string> = new Set<string>(Object.values(EDGE_GROUP_IDS))

export function isCenterGroup(group: DockviewGroupPanel): boolean {
  return group.api.location.type === 'grid' && !EDGE_GROUP_ID_SET.has(group.id)
}

/** The active center group, else the first; undefined when every center tab has been closed. */
export function centerGroupId(api: DockviewApi): string | undefined {
  const active = api.activeGroup
  if (active && isCenterGroup(active)) return active.id
  return api.groups.find(isCenterGroup)?.id
}

/**
 * Spans every center group: "Open to side" makes a second one despite the locked layout, and a universe switch must
 * not leave its tabs behind.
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
 * Opens or activates a center panel, without switching universe. With no center group left it needs an absolute
 * position: the default is the active group, which may be the left dock.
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
