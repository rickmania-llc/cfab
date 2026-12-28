import type { SessionViewArgs } from '../../shared/ipc'
import { terminalCell, terminalFacts } from './terminalProbe'

/** What an open bot shows besides the terminal: its bar, the status row and the launch details. */
const BARS_PX = 96
const SCROLLBAR_PX = 14
/** The terminal's padding, at both sides together. */
const PADDING_PX = 8

/** A guess at the view that will show a new bot, which spares the agent a redraw unless it is larger than that view. */
export function likelyView(): SessionViewArgs | undefined {
  const facts = terminalFacts()
  const cell = terminalCell()
  if (!cell) return undefined
  // A bot can be reopened in the view that shows its last picture.
  const open = document.querySelector('.cfab-open-bot__terminal')?.getBoundingClientRect()
  const area = document.querySelector('.cfab-open-bot-area')
  const box = open ?? { width: area?.clientWidth ?? window.innerWidth, height: (area?.clientHeight ?? window.innerHeight) - BARS_PX }
  const cols = Math.max(2, Math.floor((box.width - PADDING_PX - SCROLLBAR_PX) / cell.width))
  const rows = Math.max(1, Math.floor((box.height - PADDING_PX) / cell.height))
  return { key: 'likely', cols, rows, px: [Math.round(cols * cell.width), Math.round(rows * cell.height)], facts }
}
