// The left dock's navigator. A swap replaces it, so only one navigator panel exists. The new one is added before the
// old one is removed, because dockview may dispose a group that is left empty.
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

/** A navigator is opened with its registry name as its panel id. */
const NAVIGATOR_PANEL_IDS: ReadonlySet<string> = new Set<string>(Object.values(NAVIGATOR_REGISTRY_NAMES))

export function isNavigatorPanelId(id: string): boolean {
  return NAVIGATOR_PANEL_IDS.has(id)
}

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

  for (const panel of api.panels) {
    if (panel.id !== registryName && isNavigatorPanelId(panel.id)) api.removePanel(panel)
  }
}
