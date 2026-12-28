// The bot that this window shows at full size. Each window has its own.
import { create } from 'zustand'
import { openViewAfter, type OpenView, type OpenViewEvent } from '../../shared/bots/openView'

export const useOpenBotStore = create<OpenView>(() => ({ id: null }))

let hadFocus: Element | null = null

/** The focus is noted before the pages are covered, which takes it from them. */
export function tellOpenBot(event: OpenViewEvent): void {
  const before = useOpenBotStore.getState()
  const after = openViewAfter(before, event)
  if (after.id === before.id) return
  if (before.id === null) hadFocus = document.activeElement
  // The page that was opened instead has a focus of its own.
  if (event.what === 'page') hadFocus = null
  useOpenBotStore.setState(after)
}

/** For after the pages can be reached again. */
export function giveFocusBack(): void {
  if (hadFocus instanceof HTMLElement && hadFocus.isConnected) hadFocus.focus()
  hadFocus = null
}

export function showBot(id: string): void {
  tellOpenBot({ what: 'open', id })
}

/** This view goes first, so that the new window finds the session free. */
export async function popOut(id: string): Promise<void> {
  tellOpenBot({ what: 'popped-out', id })
  await window.cfab.windows.openTerminalWindow(id)
}

window.cfab.events.on('session:removed', ({ id }) => tellOpenBot({ what: 'removed', id }))
