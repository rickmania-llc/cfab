import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { clipboardKey, type ClipboardKey } from '../../src/shared/terminalKeys'
import { DESKTOP_ROOT } from './fixtures'
import type { Definition } from './runner'

// Page code is loaded without its types, which need a browser.
const { ignoreHeldEnter } = createRequire(import.meta.url)('../../src/renderer/components/shared/heldEnter') as {
  ignoreHeldEnter: (page: { addEventListener: (kind: string, listen: (event: unknown) => void, isFirst: boolean) => void }) => void
}

const [A, C, V, INSERT] = [65, 67, 86, 45]

function press(keyCode: number, held: ('ctrl' | 'shift' | 'alt' | 'meta')[], hasSelection = false, type = 'keydown'): ClipboardKey | null {
  const [ctrlKey, shiftKey, altKey, metaKey] = (['ctrl', 'shift', 'alt', 'meta'] as const).map((key) => held.includes(key))
  return clipboardKey({ type, keyCode, ctrlKey, shiftKey, altKey, metaKey }, hasSelection)
}

/** What of a key press still reaches the page: both, or neither. */
function reaches(key: string, repeat: boolean, isWriting = false): boolean {
  let listen: ((event: unknown) => void) | undefined
  ignoreHeldEnter({ addEventListener: (kind, given, isFirst) => { if (kind === 'keydown' && isFirst) listen = given } })
  const stopped: string[] = []
  const note = (what: string) => () => { stopped.push(what) }
  listen?.({ key, repeat, target: { closest: () => (isWriting ? {} : null) }, preventDefault: note('default'), stopImmediatePropagation: note('page') })
  assert.ok(stopped.length === 0 || stopped.length === 2)
  return stopped.length === 0
}

export function terminalKeyChecks(): Definition[] {
  return [
    ['Ctrl+C copies a selection, and without one it stays the key that interrupts', () => {
      assert.deepEqual([press(C, ['ctrl'], true), press(C, ['ctrl'])], ['copy-and-clear', null])
    }],
    ['Ctrl+Shift+C and Ctrl+Insert copy and never interrupt', () => {
      for (const keys of [[C, ['ctrl', 'shift']], [INSERT, ['ctrl']]] as const) {
        assert.deepEqual([press(keys[0], [...keys[1]], true), press(keys[0], [...keys[1]])], ['copy', 'nothing'])
      }
    }],
    ['Ctrl+V pastes, and the other keys that paste are left to the browser', () => {
      assert.equal(press(V, ['ctrl']), 'paste-or-send')
      assert.deepEqual([press(V, ['ctrl', 'shift']), press(INSERT, ['shift'])], [null, null])
    }],
    ['every other key stays the terminal\'s', () => {
      const others = [
        press(C, [], true), press(V, []), press(A, ['ctrl'], true), press(C, ['alt'], true), press(C, ['ctrl', 'alt'], true),
        press(V, ['ctrl', 'alt']), press(C, ['ctrl', 'meta'], true), press(C, ['ctrl'], true, 'keyup'), press(V, ['ctrl'], false, 'keypress')
      ]
      assert.deepEqual(others, others.map(() => null))
    }],
    ['a held Enter acts once, so it cannot confirm the dialog that it opened', () => {
      assert.deepEqual([reaches('Enter', false), reaches('Enter', true)], [true, false])
      assert.deepEqual([reaches('Enter', true, true), reaches('ArrowDown', true), reaches('Backspace', true)], [true, true, true])
    }],
    ['every window has the rule for a held Enter', () => {
      for (const page of ['src', 'command-center', 'terminal-window']) {
        assert.match(readFileSync(join(DESKTOP_ROOT, 'src/renderer', page, 'main.tsx'), 'utf8'), /^ignoreHeldEnter\(\)$/m, page)
      }
    }]
  ]
}
