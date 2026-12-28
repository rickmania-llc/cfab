import type { SessionViewArgs } from '../../shared/ipc'
import { terminalCell, terminalFacts } from './terminalProbe'
import { fitDrawerHeight, useTerminalStore } from './terminalStore'

/** What the drawer shows besides the terminal: its bar, the status row and the launch details. */
const DRAWER_BARS_PX = 96
const SCROLLBAR_PX = 14

/** A guess at the view that will show a new bot: a start with its size spares the agent a redraw. */
export function likelyView(): SessionViewArgs | undefined {
  const facts = terminalFacts()
  const cell = terminalCell()
  if (!cell) return undefined
  const open = document.querySelector('.cfab-terminal-drawer__body')?.getBoundingClientRect()
  const height = fitDrawerHeight(useTerminalStore.getState().drawerHeight, window.innerHeight) - DRAWER_BARS_PX
  const box = open ?? { width: window.innerWidth, height }
  const cols = Math.max(2, Math.floor((box.width - SCROLLBAR_PX) / cell.width))
  const rows = Math.max(1, Math.floor(box.height / cell.height))
  return { key: 'likely', cols, rows, px: [Math.round(cols * cell.width), Math.round(rows * cell.height)], facts }
}
