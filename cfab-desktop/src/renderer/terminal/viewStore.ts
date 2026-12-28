// What the helper last said about each view of this window, for the bar and the line around the picture.
import { create } from 'zustand'
import type { SessionViewPayload } from '../../shared/ipc'
import { NOTICE_SHOWN_MS } from '../../shared/sessionLimits'

export interface ViewState {
  /** The size of the session, which is not always the size of the view. */
  size: { cols: number; rows: number } | null
  notice: string | null
}

const NOTHING: ViewState = { size: null, notice: null }

const useViewStore = create<Record<string, ViewState>>(() => ({}))

function change(id: string, part: Partial<ViewState>): void {
  useViewStore.setState((all) => ({ [id]: { ...(all[id] ?? NOTHING), ...part } }))
}

window.cfab.events.on('session:view', ({ id, what, cols, rows, text }: SessionViewPayload) => {
  if ((what === 'opening' || what === 'size') && cols && rows) change(id, { size: { cols, rows } })
  if (what !== 'notice' || !text) return
  change(id, { notice: text })
  setTimeout(() => {
    if (useViewStore.getState()[id]?.notice === text) change(id, { notice: null })
  }, NOTICE_SHOWN_MS)
})

/** A session that the app holds has the size of its view, and nobody else says it. */
export function noteOwnSize(id: string, cols: number, rows: number): void {
  const known = useViewStore.getState()[id]?.size
  if (known?.cols !== cols || known.rows !== rows) change(id, { size: { cols, rows } })
}

export function useViewState(id: string): ViewState {
  return useViewStore((all) => all[id] ?? NOTHING)
}
