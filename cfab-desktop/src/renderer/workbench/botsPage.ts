// The one page of the section Bots, apart from openEntity.ts because the switch of sections needs it too.
import type { DockviewApi } from 'dockview-react'
import { botsViewOf } from '../../shared/bots/views'
import type { BotsView } from '../../shared/ipc'
import type { BotsPageParams } from '../bots/BotsPage'
import { placeCenterDocument, type OpenDocumentOptions } from './centerDocument'

export function botsDocument(wanted?: BotsView): OpenDocumentOptions<BotsPageParams> {
  const view = botsViewOf(wanted)
  return { id: 'bots', component: 'bots', params: { view }, navigate: { view }, title: 'Bots' }
}

/** The section has no list to open something from, so without its page it would show nothing at all. */
export function ensureBotsPage(api: DockviewApi): void {
  if (!api.getPanel('bots')) placeCenterDocument(api, botsDocument())
}
