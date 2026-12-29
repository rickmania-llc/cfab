// Copy and paste in a terminal: keys, and what its menu does.
import type { Terminal } from '@xterm/xterm'
import { clipboardKey } from '../../shared/terminalKeys'

/** What `Ctrl+V` sends. Claude Code then takes a picture from the clipboard itself. */
const CTRL_V = '\x16'

export async function copySelection(terminal: Terminal, isCleared: boolean): Promise<void> {
  const text = terminal.getSelection()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    if (isCleared) terminal.clearSelection()
  } catch (error) {
    console.error('[terminal] copying failed:', error)
  }
}

export async function pasteInto(terminal: Terminal, isAgent: boolean): Promise<void> {
  const text = await navigator.clipboard.readText().catch(() => '')
  if (text) terminal.paste(text)
  else if (isAgent) terminal.input(CTRL_V)
}

/** Answers with what takes the listener away. The browser pastes for `Ctrl+V` too, so that what is typed right after it stays behind it. */
export function addClipboardKeys(terminal: Terminal, container: HTMLElement): () => void {
  let isCtrlV = false
  terminal.attachCustomKeyEventHandler((event) => {
    const key = clipboardKey(event, terminal.hasSelection())
    if (event.type === 'keydown') isCtrlV = key === 'paste-or-send'
    if (key === null) return true
    if (key === 'paste-or-send') return false
    event.preventDefault()
    if (key !== 'nothing') void copySelection(terminal, key === 'copy-and-clear')
    return false
  })
  function takePaste(event: ClipboardEvent): void {
    if (event.clipboardData?.getData('text/plain')) return
    event.preventDefault()
    event.stopPropagation()
    if (isCtrlV) terminal.input(CTRL_V)
  }
  container.addEventListener('paste', takePaste, true)
  return () => container.removeEventListener('paste', takePaste, true)
}
