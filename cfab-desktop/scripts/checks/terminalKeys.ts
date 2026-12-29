import assert from 'node:assert/strict'
import { clipboardKey, type ClipboardKey } from '../../src/shared/terminalKeys'
import type { Definition } from './runner'

const [A, C, V, INSERT] = [65, 67, 86, 45]

function press(keyCode: number, held: ('ctrl' | 'shift' | 'alt' | 'meta')[], hasSelection = false, type = 'keydown'): ClipboardKey | null {
  const [ctrlKey, shiftKey, altKey, metaKey] = (['ctrl', 'shift', 'alt', 'meta'] as const).map((key) => held.includes(key))
  return clipboardKey({ type, keyCode, ctrlKey, shiftKey, altKey, metaKey }, hasSelection)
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
    }]
  ]
}
