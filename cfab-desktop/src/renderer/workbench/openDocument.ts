// The one way every domain opens a center document. `params` hold identity and view state, not fetched data.
import type { DockviewApi } from 'dockview-react'
import { placeCenterDocument, type OpenDocumentOptions } from './centerDocument'
import { fixedOwnerUniverse } from './panelRegistry'
import { openedBy, tellPageOpened } from './pageOpened'
import { useUniverseStore } from './universeStore'

export { centerGroupId, centerGroupPanels, isCenterGroup, placeCenterDocument } from './centerDocument'
export type { OpenDocumentOptions } from './centerDocument'

/**
 * A panel type owned by a universe switches to it first; switch and open must stay in one synchronous tick. Other
 * types open in the active universe, even if another universe already holds the same document.
 */
export function openDocument<P extends object>(api: DockviewApi, options: OpenDocumentOptions<P>): void {
  const owner = fixedOwnerUniverse(options.component)
  const { activeUniverse, switchUniverse } = useUniverseStore.getState()
  if (owner && owner !== activeUniverse) {
    if (openedBy() === 'app') return
    switchUniverse(api, owner)
  }
  placeCenterDocument(api, options)
  tellPageOpened()
}
