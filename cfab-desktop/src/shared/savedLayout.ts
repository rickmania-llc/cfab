// What a stored state of the workbench has to be before it is used. The panel types are known to the renderer only.

import type { UniverseKey, WorkbenchSessionState } from './ipc'
import { asObject } from './guards'

/** In the order of the rail. Every key has to be here: saved layouts are checked with this list. */
export const UNIVERSE_KEYS = ['knowledge', 'planning', 'factory', 'agents', 'code'] as const satisfies readonly UniverseKey[]

/** Does not compile when a section is missing above. */
type UniverseKeysAreExhaustive = Exclude<UniverseKey, (typeof UNIVERSE_KEYS)[number]> extends never ? true : never
const _universeKeysAreExhaustive: UniverseKeysAreExhaustive = true
void _universeKeysAreExhaustive

/** The list of agents that stood at the left until the bots got a page, and what stands there now. */
const OLD_LIST = 'agents-navigator'
const NEW_LIST = 'planning-navigator'
const NEW_LIST_TITLE = 'Planning'

function renamed(value: unknown): unknown {
  if (value === OLD_LIST) return NEW_LIST
  if (Array.isArray(value)) {
    const items = value.map(renamed)
    // Both names can stand in one group, and a panel may be in it only once.
    return value.includes(OLD_LIST) ? [...new Set(items)] : items
  }
  const object = asObject(value)
  return object ? Object.fromEntries(Object.entries(object).map(([key, each]) => [key === OLD_LIST ? NEW_LIST : key, renamed(each)])) : value
}

function dockWithoutOldList(dock: unknown): unknown {
  const panels = asObject(asObject(dock)?.panels)
  if (!panels || !Object.hasOwn(panels, OLD_LIST)) return renamed(dock)
  return renamed({ ...asObject(dock), panels: { ...panels, [OLD_LIST]: { ...asObject(panels[OLD_LIST]), title: NEW_LIST_TITLE } } })
}

/** A list is no document, so among the tabs of a section it goes instead of getting another name. */
function sectionWithoutOldList(section: unknown): unknown {
  const record = asObject(section)
  if (!record || !Array.isArray(record.tabs)) return section
  const tabs = record.tabs.filter((tab) => asObject(tab)?.panelType !== OLD_LIST && asObject(tab)?.id !== OLD_LIST)
  return { ...record, tabs, activeId: record.activeId === OLD_LIST ? null : record.activeId }
}

/** One name that no panel has any more would otherwise throw away the open tabs of every section. */
export function withoutOldNames(state: unknown): unknown {
  const stored = asObject(state)
  if (!stored || !JSON.stringify(stored).includes(`"${OLD_LIST}"`)) return state
  const sections = asObject(stored.universes)
  return {
    ...stored,
    dock: dockWithoutOldList(stored.dock),
    universes: sections
      ? Object.fromEntries(Object.entries(sections).map(([key, section]) => [key, sectionWithoutOldList(section)]))
      : stored.universes
  }
}

/**
 * Rejects a stored state with the wrong shape or an unknown panel type; nothing else on the path validates it.
 * A wrong field need not throw (`rightRail: {}` saves itself back broken), and a bad tab fails only at a switch.
 */
export function isUsableLayout(given: unknown, isPanelType: (name: string) => boolean): given is WorkbenchSessionState {
  const state = given as WorkbenchSessionState
  if (!state || typeof state !== 'object') return false
  if (!state.dock || typeof state.dock !== 'object') return false
  if (!state.universes || typeof state.universes !== 'object') return false

  if (!UNIVERSE_KEYS.includes(state.activeUniverse)) return false

  const rail = state.rightRail
  if (!rail || typeof rail !== 'object') return false
  if (typeof rail.activityExpanded !== 'boolean') return false
  if (typeof rail.activityWidth !== 'number' || !Number.isFinite(rail.activityWidth)) return false

  const drawer = state.drawer
  if (!drawer || typeof drawer !== 'object') return false
  if (typeof drawer.height !== 'number' || !Number.isFinite(drawer.height)) return false

  const dockPanels = state.dock.panels ?? {}
  const dockOk = Object.values(dockPanels).every((panel) => {
    if (!panel || typeof panel !== 'object') return false
    // dockview prefers this legacy field over `contentComponent`, and a prototype key in it fails only at render.
    const viewContentId = (panel as { view?: { content?: { id?: unknown } } }).view?.content?.id
    if (viewContentId !== undefined) return typeof viewContentId === 'string' && isPanelType(viewContentId)
    return panel.contentComponent === undefined || isPanelType(panel.contentComponent)
  })
  if (!dockOk) return false

  return UNIVERSE_KEYS.every((key) => {
    const record = state.universes[key]
    if (!record || typeof record !== 'object' || !Array.isArray(record.tabs)) return false
    if (record.activeId !== null && typeof record.activeId !== 'string') return false
    return record.tabs.every(
      (tab) =>
        tab !== null &&
        typeof tab === 'object' &&
        typeof tab.id === 'string' &&
        typeof tab.title === 'string' &&
        typeof tab.params === 'object' &&
        tab.params !== null &&
        typeof tab.panelType === 'string' &&
        isPanelType(tab.panelType)
    )
  })
}
