// The single custom `DockviewTheme` (RD d7-workbench-shell R1, grail Theme
// 5 + Recommendation 1). `DockviewTheme` itself is metadata only (name,
// className, colorScheme, edgeGroupCollapsedSize, ...) -- the actual
// `--dv-*` variable VALUES live in the co-located `dockviewTheme.css`
// stylesheet under the `className` selector below; the two files together
// are the one source of truth every panel body inherits.
//
// `edgeGroupCollapsedSize` was R3's 35px "thin restore strip"
// (component-catalog 2.2), deliberately equal to `dockviewTheme.css`'s
// `--dv-tabs-and-actions-container-height` so a collapsed edge group's strip
// and its expanded tab strip read as the same visual element.
//
// It is now 0. D:17 R1 hides the left dock's tab header outright
// (`hideLeftDockTabHeader` -- with replace-not-accumulate navigator swapping
// exactly one navigator ever exists, so a one-tab strip is pure noise), and
// `left` is the ONLY surviving edge group (R4/R5 retired `right`/`bottom`).
// So there is no longer a strip to render in that space and nothing for the
// size to agree with: 35px bought a dead column between the icon rail and
// the center panel with zero visible descendants. The rail icon remains the
// documented collapse/expand affordance (`ActivityRail.handleRailClick`),
// and the sash still sits at the boundary, so drag-to-expand survives.
//
// NOTE: `--dv-tabs-and-actions-container-height` stays 35px -- it is the tab
// strip height for EVERY group, including the center document tab bar. Only
// the collapsed edge-group size is zeroed; the two values are intentionally
// no longer coupled.
import type { DockviewTheme } from 'dockview-react'

export const EDGE_GROUP_COLLAPSED_SIZE = 0

export const cfabDockviewTheme: DockviewTheme = {
  name: 'cfab',
  className: 'dockview-theme-cfab',
  colorScheme: 'dark',
  edgeGroupCollapsedSize: EDGE_GROUP_COLLAPSED_SIZE
}
