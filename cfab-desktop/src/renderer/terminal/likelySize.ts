import type { SessionViewArgs } from '../../shared/ipc'
import { terminalCell, terminalFacts } from './terminalProbe'
import { fitDrawerHeight, useTerminalStore } from './terminalStore'

/** What the drawer shows besides the terminal: its bar, the status row and the launch details. */
const DRAWER_BARS_PX = 96
const SCROLLBAR_PX = 14

/**
 * A guess at the view that will show a new bot: a start with its size spares the agent a redraw. It must not be wider
 * than that view: a helper gives a window nothing from before the session was last wider than it.
 */
export function likelyView(): SessionViewArgs | undefined {
  const facts = terminalFacts()
  const cell = terminalCell()
  if (!cell) return undefined
  // The zoom goes first: a bot can be reopened in it, and it is never wider than the drawer. On a hidden page it has no size.
  const open = ['.cfab-cc-zoom-overlay__body', '.cfab-terminal-drawer__body']
    .map((place) => document.querySelector(place)?.getBoundingClientRect())
    .find((place) => place && place.width > 0 && place.height > 0)
  const height = fitDrawerHeight(useTerminalStore.getState().drawerHeight, window.innerHeight) - DRAWER_BARS_PX
  // Only the workbench has a drawer; in a window of the Wall the terminal is as wide as the window.
  const width = document.querySelector('.cfab-terminal-column')?.clientWidth ?? window.innerWidth
  const box = open ?? { width, height }
  const cols = Math.max(2, Math.floor((box.width - SCROLLBAR_PX) / cell.width))
  const rows = Math.max(1, Math.floor(box.height / cell.height))
  return { key: 'likely', cols, rows, px: [Math.round(cols * cell.width), Math.round(rows * cell.height)], facts }
}
