// Which keys copy and paste in a terminal of the app.

export type ClipboardKey = 'copy' | 'copy-and-clear' | 'paste-or-send' | 'nothing'

interface Pressed {
  type: string
  keyCode: number
  ctrlKey: boolean
  shiftKey: boolean
  altKey: boolean
  metaKey: boolean
}

const [C, V, INSERT] = [67, 86, 45]

/**
 * Null for a key that stays the terminal's. `Ctrl+Shift+V` and `Shift+Insert` are among them, because the terminal leaves
 * them to the browser, which pastes. Key codes, as the terminal has them: they are right on keyboards of any language.
 */
export function clipboardKey({ type, keyCode, ctrlKey, shiftKey, altKey, metaKey }: Pressed, hasSelection: boolean): ClipboardKey | null {
  if (type !== 'keydown' || !ctrlKey || altKey || metaKey) return null
  if (keyCode === V && !shiftKey) return 'paste-or-send'
  if (keyCode === C && shiftKey) return hasSelection ? 'copy' : 'nothing'
  if (keyCode === C) return hasSelection ? 'copy-and-clear' : null
  return keyCode === INSERT && !shiftKey ? (hasSelection ? 'copy' : 'nothing') : null
}
