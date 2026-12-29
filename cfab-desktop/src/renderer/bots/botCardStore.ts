import { create } from 'zustand'
import type { SessionInfo } from '../../shared/ipc'
import type { Work } from '../../shared/bots/botWork'
import { cardAfterClick, type OpenCard } from '../../shared/bots/smallCard'

const GAP = 6

export const useBotCardStore = create<{ open: OpenCard | null }>(() => ({ open: null }))

let face: Element | null = null
/** The face that has the focus back, with the card that it came from. */
let returned: { open: OpenCard; face: Element } | null = null

/** Opens the card below the face that was clicked, or closes it when it is that bot's. */
export function clickOnWork(bot: Pick<SessionInfo, 'id'>, work: Work, clicked: Element): void {
  const box = clicked.getBoundingClientRect()
  const open = cardAfterClick(useBotCardStore.getState().open, { id: bot.id, work, at: { x: box.left, y: box.bottom + GAP } })
  if (!open) return closeBotCard()
  face = clicked
  returned = null
  useBotCardStore.setState({ open })
}

/** An answer can move the bot to another row, where it has a new face. Only a focus that would be lost goes there. */
function newFaceOf({ id, at }: OpenCard): Element | undefined {
  const { activeElement } = document
  if (activeElement !== document.body && !activeElement?.closest('.cfab-bot-card')) return undefined
  const far = (each: Element): number => { const { left, bottom } = each.getBoundingClientRect(); return Math.hypot(left - at.x, bottom - at.y) }
  return [...document.querySelectorAll(`[data-bot-face="${CSS.escape(id)}"]`)].filter((each) => each.getClientRects().length > 0).sort((one, other) => far(one) - far(other))[0]
}

/** The focus goes back to the face, unless the user has just put it somewhere else. */
export function closeBotCard(givesFocusBack = true): void {
  const { open } = useBotCardStore.getState()
  if (open === null) return
  const target = face?.isConnected ? face : newFaceOf(open)
  useBotCardStore.setState({ open: null })
  if (givesFocusBack && target) giveFocus(open, target)
  face = null
}

function giveFocus(open: OpenCard, target: Element): void {
  if (!(target instanceof HTMLElement || target instanceof SVGElement)) return
  target.focus({ preventScroll: true })
  returned = { open, face: target }
}

/** An answer that comes through after the card was closed can still move the bot, and its face with the focus goes. */
export function followFace(): void {
  if (!returned || (returned.face.isConnected && document.activeElement === returned.face)) return
  const { open, face: last } = returned
  returned = null
  const target = last.isConnected ? undefined : newFaceOf(open)
  if (target) giveFocus(open, target)
}
