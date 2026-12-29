import { create } from 'zustand'
import type { SessionInfo } from '../../shared/ipc'
import type { Work } from '../../shared/bots/botWork'
import { cardAfterClick, type OpenCard } from '../../shared/bots/smallCard'

const GAP = 6

export const useBotCardStore = create<{ open: OpenCard | null }>(() => ({ open: null }))

let face: Element | null = null

/** Opens the card below the face that was clicked, or closes it when it is that bot's. */
export function clickOnWork(bot: Pick<SessionInfo, 'id'>, work: Work, clicked: Element): void {
  const box = clicked.getBoundingClientRect()
  const open = cardAfterClick(useBotCardStore.getState().open, { id: bot.id, work, at: { x: box.left, y: box.bottom + GAP } })
  if (!open) return closeBotCard()
  face = clicked
  useBotCardStore.setState({ open })
}

/** The focus goes back to the face, unless the user has just put it somewhere else. */
export function closeBotCard(givesFocusBack = true): void {
  if (useBotCardStore.getState().open === null) return
  useBotCardStore.setState({ open: null })
  if (givesFocusBack && (face instanceof HTMLElement || face instanceof SVGElement) && face.isConnected) face.focus({ preventScroll: true })
  face = null
}
