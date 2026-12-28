import { terminalCell } from './terminalProbe'
import { fitDrawerHeight, useTerminalStore } from './terminalStore'

/** What the drawer shows besides the terminal: its bar, the status row and the launch details. */
const DRAWER_BARS_PX = 96
const SCROLLBAR_PX = 14

/**
 * How big the view that will show a new bot is going to be. A start with that size spares the agent a redraw; the
 * view says its real size once it is there.
 */
export function likelyViewSize(): { cols: number; rows: number } | undefined {
  const cell = terminalCell()
  if (!cell) return undefined
  const open = document.querySelector('.cfab-terminal-drawer__body')?.getBoundingClientRect()
  const height = fitDrawerHeight(useTerminalStore.getState().drawerHeight, window.innerHeight) - DRAWER_BARS_PX
  const box = open ?? { width: window.innerWidth, height }
  return {
    cols: Math.max(2, Math.floor((box.width - SCROLLBAR_PX) / cell.width)),
    rows: Math.max(1, Math.floor(box.height / cell.height))
  }
}
