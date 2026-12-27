// The one way every domain opens a center document. `params` hold identity and view state, not fetched data.
import type { DockviewApi } from 'dockview-react'
import { placeCenterDocument, type OpenDocumentOptions } from './centerDocument'
import { fixedOwnerUniverse } from './panelRegistry'
import { getActiveUniverse, switchUniverse } from './universeStore'

export { centerGroupId, centerGroupPanels, isCenterGroup, placeCenterDocument } from './centerDocument'
export type { OpenDocumentOptions } from './centerDocument'

/**
 * A panel type owned by a universe switches to it first; switch and open must stay in one synchronous tick. Other
 * types open in the active universe, even if another universe already holds the same document.
 */
export function openDocument<P extends object>(api: DockviewApi, options: OpenDocumentOptions<P>): void {
  const owner = fixedOwnerUniverse(options.component)
  if (owner && owner !== getActiveUniverse()) {
    if (crossUniversePolicy === 'skip') return
    switchUniverse(api, owner)
  }
  placeCenterDocument(api, options)
}

/** `skip` only inside `runWithoutUniverseSwitch`. */
let crossUniversePolicy: 'switch' | 'skip' = 'switch'

/**
 * Runs `body` with cross-universe opens skipped, for opens no user asked for (the feed's follow mode), which would
 * otherwise throw the user out of their universe. `body` must be synchronous.
 */
export function runWithoutUniverseSwitch(body: () => void): void {
  const previous = crossUniversePolicy
  crossUniversePolicy = 'skip'
  try {
    body()
  } finally {
    crossUniversePolicy = previous
  }
}
