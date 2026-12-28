// The bot that this window shows at full size. Each window has its own.
import { create } from 'zustand'
import { usePaletteStore } from '../ambient/paletteStore'
import { openViewAfter, type OpenView, type OpenViewEvent } from '../../shared/bots/openView'

export const useOpenBotStore = create<OpenView>(() => ({ id: null }))

let hadFocus: Element | null = null

/** The focus is noted before the pages are covered, which takes it from them. A page that is opened instead has its own. */
export function tellOpenBot(event: OpenViewEvent): void {
  const before = useOpenBotStore.getState()
  const after = openViewAfter(before, event)
  if (after.id === before.id) return
  const palette = usePaletteStore.getState()
  if (before.id === null) hadFocus = palette.isOpen ? palette.hadFocus : document.activeElement
  if (event.what === 'page') hadFocus = null
  useOpenBotStore.setState(after)
}

/** For after the pages can be reached again. They stay where they were scrolled to. */
export function giveFocusBack(): void {
  if (hadFocus instanceof HTMLElement && hadFocus.isConnected) hadFocus.focus({ preventScroll: true })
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
