import type { BotsView } from '../ipc'

/** The switch of the page Bots. The ended bots are a page of Crew. */
export const BOTS_VIEWS: readonly { value: BotsView; label: string }[] = [
  { value: 'crew', label: 'Crew' }, { value: 'floor', label: 'Floor' }, { value: 'wall', label: 'Wall' }
]

/** A saved layout can name a view of another version. */
export function botsViewOf(view: unknown): BotsView {
  return view === 'ended' || BOTS_VIEWS.some(({ value }) => value === view) ? (view as BotsView) : 'crew'
}
