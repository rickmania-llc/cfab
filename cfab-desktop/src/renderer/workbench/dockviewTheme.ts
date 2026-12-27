// The `--dv-*` values are in dockviewTheme.css. A collapsed edge group takes no space, as its tab strip is hidden
// and there is nothing to show; the activity-rail icon and the sash reopen it.
import type { DockviewTheme } from 'dockview-react'

export const EDGE_GROUP_COLLAPSED_SIZE = 0

export const cfabDockviewTheme: DockviewTheme = {
  name: 'cfab',
  className: 'dockview-theme-cfab',
  colorScheme: 'dark',
  edgeGroupCollapsedSize: EDGE_GROUP_COLLAPSED_SIZE
}
