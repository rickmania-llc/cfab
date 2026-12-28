import type { SyntheticEvent } from 'react'

/** What happens on a bot, or in its menu, is not meant for the card around it. */
export function keepFromCard(event: SyntheticEvent): void {
  event.stopPropagation()
}
