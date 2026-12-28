// Which bot a window shows at full size.

/** Null while the pages are in front. */
export interface OpenView {
  readonly id: string | null
}

export type OpenViewEvent =
  | { what: 'open'; id: string }
  /** A click on a face in the right bar. */
  | { what: 'face'; id: string }
  | { what: 'back' }
  /** A page or a section was opened. */
  | { what: 'page'; by: 'user' | 'app' }
  /** `ended` is an end that the user asked for: a bot that ends by itself stays with its last picture. */
  | { what: 'ended' | 'removed' | 'popped-out'; id: string }
  /** A restarted session has another ID. */
  | { what: 'replaced'; id: string; next: string }

export function openViewAfter(view: OpenView, event: OpenViewEvent): OpenView {
  switch (event.what) {
    case 'open':
      return { id: event.id }
    case 'face':
      return { id: event.id === view.id ? null : event.id }
    case 'back':
      return { id: null }
    case 'page':
      return event.by === 'user' ? { id: null } : view
    case 'replaced':
      return event.id === view.id ? { id: event.next } : view
    default:
      return event.id === view.id ? { id: null } : view
  }
}

/** What stands over the open bot and has an Escape of its own. */
export interface Above {
  dialog: boolean
  menu: boolean
  palette: boolean
}

/** Escape alone goes to the agent, which stops its turn with it. */
export function takesKeyForBack({ key, shiftKey }: { key: string; shiftKey: boolean }, { dialog, menu, palette }: Above): boolean {
  return key === 'Escape' && shiftKey && !dialog && !menu && !palette
}

/** Such as Ctrl+Shift+P. Not Enter or the space bar, which act on a card with a modifier too, and not a click. */
export function isAppShortcut(event: object): boolean {
  if (!('key' in event && 'ctrlKey' in event && 'metaKey' in event)) return false
  return Boolean(event.ctrlKey || event.metaKey) && event.key !== 'Enter' && event.key !== ' '
}
