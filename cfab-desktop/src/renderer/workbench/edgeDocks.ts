// The left navigator dock. It is a dockview edge group, so dockview's serialization keeps its width and collapse.
import type { DockviewApi } from 'dockview-react'
import { EDGE_GROUP_COLLAPSED_SIZE } from './dockviewTheme'

/** Stored in saved layouts, so never rename. */
export const EDGE_GROUP_IDS = {
  left: 'left-navigator-dock'
} as const

const LEFT_DOCK_SIZING = { initialSize: 280, minimumSize: 160 }

/** `addEdgeGroup` throws if the position is taken, hence the check. */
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
 * Call after every `fromJSON`: that rebuilds edge groups from their id alone, so the hidden header is lost and the
 * navigator's one-tab strip comes back.
 */
export function hideLeftDockTabHeader(api: DockviewApi): void {
  const leftGroup = api.getGroup(EDGE_GROUP_IDS.left)
  if (leftGroup) leftGroup.model.header.hidden = true
}
