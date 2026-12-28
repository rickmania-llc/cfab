import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { afterResize, beforeResize, movesCursor, resizeWithCursor, type ResizableTerminal } from '../../src/shared/terminal/resizeCursor'
import type { Definition } from './runner'

interface Terminal extends ResizableTerminal {
  readonly buffer: { readonly active: ResizableTerminal['buffer']['active'] & { readonly length: number } }
  write(text: string, done?: () => void): void
}

// Its own types would bring those of a browser into every file of the main process.
const { Terminal } = createRequire(import.meta.url)('@xterm/xterm') as {
  Terminal: new (options: { cols: number; rows: number; scrollback: number; allowProposedApi: boolean }) => Terminal
}

function numbered(first: number, last: number): string[] {
  return Array.from({ length: last - first + 1 }, (_each, index) => `line ${String(first + index).padStart(4, '0')}`)
}

const SIXTY = numbered(1, 60)

/** The redraw of Claude Code: each row is erased on its own, and the cursor ends below the prompt. */
function redraw(rows: number): string {
  const shown = [...SIXTY, `[100x${rows}]`, '> '].slice(-(rows - 1))
  return `\x1b[H${'\x1b[2K\x1b[1B'.repeat(rows)}\x1b[H${shown.map((row) => `${row}\r\r\n`).join('')}`
}

/** Where the cursor waits for what the user types: not on the last row, so xterm.js alone takes no line back. */
const INTO_PROMPT = '\x1b[1A\x1b[3G'

function terminalOf(rows: number): Terminal {
  return new Terminal({ cols: 100, rows, scrollback: 1000, allowProposedApi: true })
}

function write(terminal: Terminal, text: string): Promise<void> {
  return new Promise((resolve) => terminal.write(text, resolve))
}

function resize(terminal: Terminal, rows: number): Promise<void> {
  return new Promise((resolve) => terminal.write('', () => {
    resizeWithCursor(terminal, 100, rows)
    resolve()
  }))
}

function shown(terminal: Terminal): string[] {
  const { active } = terminal.buffer
  return Array.from({ length: active.length }, (_each, line) => active.getLine(line)?.translateToString(true) ?? '')
    .filter((line) => line.startsWith('line'))
}

async function drawn(rows: number): Promise<Terminal> {
  const terminal = terminalOf(rows)
  await write(terminal, `${[...SIXTY, `[100x${rows}]`, '> '].join('\r\n')}\r\n`)
  return terminal
}

export function resizingChecks(): Definition[] {
  return [
    ['[R1-T87][F1-T87] before a growth with a scrollback the cursor goes to the last row', () => {
      assert.equal(beforeResize({ rows: 10, above: 5, lastText: 6 }, { rows: 20 }), 10)
    }],
    ['[R1-T88][F1-T88] before a growth without a scrollback it goes below the last text', () => {
      assert.equal(beforeResize({ rows: 10, above: 0, lastText: 3 }, { rows: 20 }), 4)
    }],
    ['[R1-T89][F1-T89] before a shrink it goes below the last text, at most to the last row', () => {
      assert.deepEqual([10, 5, 0].map((lastText) => beforeResize({ rows: 10, above: 5, lastText }, { rows: 7 })), [10, 6, 1])
    }],
    ['[R1-T90][F1-T90] after the change the cursor is back on its line, in its column', async () => {
      assert.equal(afterResize({ rows: 10, above: 9 }, 12), 4)
      const terminal = await drawn(30)
      await write(terminal, '\x1b[5;9H')
      const line = terminal.buffer.active.baseY + 4
      await resize(terminal, 28)
      const { baseY, cursorX, cursorY } = terminal.buffer.active
      assert.deepEqual([baseY + cursorY, cursorX], [line, 8])
    }],
    ['[R1-T91][F1-T91] a line that has left the screen puts it on the first row, in its column', async () => {
      assert.equal(afterResize({ rows: 10, above: 9 }, 3), 1)
      const terminal = await drawn(30)
      await write(terminal, '\x1b[2;9H')
      await resize(terminal, 7)
      assert.deepEqual([terminal.buffer.active.cursorY, terminal.buffer.active.cursorX], [0, 8])
    }],
    ['[R1-T92][F1-T92] with xterm.js itself every line stands once at every height', async () => {
      for (const cursor of ['', INTO_PROMPT]) {
        const terminal = await drawn(7)
        await write(terminal, cursor)
        for (const rows of [20, 7, 50, 12]) {
          await resize(terminal, rows)
          await write(terminal, redraw(rows) + cursor)
          assert.deepEqual(shown(terminal), SIXTY, `${rows} rows, ${cursor ? 'in' : 'below'} the prompt`)
        }
      }
    }],
    ['the cursor keeps its line when the oldest lines are dropped', async () => {
      const terminal = new Terminal({ cols: 100, rows: 30, scrollback: 10, allowProposedApi: true })
      await write(terminal, `${SIXTY.join('\r\n')}\r\nprompt\r\n\x1b[1A`)
      await resize(terminal, 12)
      const { baseY, cursorY } = terminal.buffer.active
      assert.equal(terminal.buffer.active.getLine(baseY + cursorY)?.translateToString(true), 'prompt')
    }],
    ['[R1-T93][F1-T93] two changes of size right after each other find the cursor where the last one left it', async () => {
      const terminal = await drawn(30)
      await write(terminal, INTO_PROMPT)
      await Promise.all([resize(terminal, 12), resize(terminal, 20), write(terminal, redraw(20))])
      assert.deepEqual(shown(terminal), SIXTY)
    }],
    ['[R1-T94][F1-T94] a size that comes after the history does as well as one before it', async () => {
      // 17 lines, the size and the prompt stand on the 20 rows; the others are finished.
      const pushed = (rows: number): string => `${SIXTY.slice(0, 43).join('\r\n')}\r\n\x1b[${rows};1H${'\n'.repeat(rows - 1)}`
      const [before, after] = [terminalOf(30), terminalOf(30)]
      await Promise.all([resize(before, 20), write(before, pushed(20)), write(before, redraw(20))])
      await Promise.all([write(after, pushed(30)), resize(after, 20), write(after, redraw(20))])
      for (const terminal of [before, after]) assert.deepEqual(shown(terminal), SIXTY)
    }],
    ['[R1-T95][F1-T95] a plain shell keeps the plain change of size', () => {
      assert.deepEqual([movesCursor('helper', false), movesCursor('app', false), movesCursor('app', true)], [true, true, false])
    }]
  ]
}
