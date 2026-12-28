import type { SyntheticEvent } from 'react'
import { isAppShortcut } from '../../shared/bots/openView'

/** What happens on a bot, or in its menu, is not meant for the card around it. */
export function keepFromCard(event: SyntheticEvent): void {
  if (!isAppShortcut(event)) event.stopPropagation()
}
