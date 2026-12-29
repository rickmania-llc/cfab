// The small card over a face on the work. There is one at a time.

import type { BotHelper, SessionInfo } from '../ipc'
import { helpersText } from './botText'
import { botsOn, type Work } from './botWork'

export interface OpenCard {
  id: string
  work: Work
  /** Where the face was that was clicked. The card stays there when the bot goes to another row. */
  at: { x: number; y: number }
}

export function cardAfterClick(open: OpenCard | null, clicked: OpenCard): OpenCard | null {
  return open?.id === clicked.id ? null : clicked
}

/** The bot of the open card while it is on the work; undefined once it has left. */
export function botOfCard(open: OpenCard | null, sessions: readonly SessionInfo[]): SessionInfo | undefined {
  return open ? botsOn(sessions, open.work).find(({ id }) => id === open.id) : undefined
}

const HEADS_SHOWN = 4

export function helperHeads(helpers: readonly BotHelper[]): { heads: BotHelper[]; more: string | null; text: string; titles: string } {
  return {
    heads: helpers.slice(0, HEADS_SHOWN),
    more: helpers.length > HEADS_SHOWN ? `+${helpers.length - HEADS_SHOWN}` : null,
    text: helpersText(helpers.length),
    titles: helpers.map(({ title }) => title).filter(Boolean).join('\n')
  }
}
