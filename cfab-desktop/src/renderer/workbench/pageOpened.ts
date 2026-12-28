// Tells the open bot of a page that was opened, and by whom.
import { tellOpenBot } from '../bots/openBotStore'

let by: 'user' | 'app' = 'user'

export function openedBy(): 'user' | 'app' {
  return by
}

export function tellPageOpened(): void {
  tellOpenBot({ what: 'page', by })
}

/**
 * Runs `body` with cross-universe opens skipped, for opens no user asked for (the feed's follow mode), which would
 * otherwise throw the user out of their universe or close the open bot. `body` must be synchronous.
 */
export function runWithoutUniverseSwitch(body: () => void): void {
  const previous = by
  by = 'app'
  try {
    body()
  } finally {
    by = previous
  }
}
