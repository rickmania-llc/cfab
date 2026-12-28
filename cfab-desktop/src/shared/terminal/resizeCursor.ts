// Where the cursor must stand while xterm.js changes its size, so that no earlier line is lost or comes twice.

/** The facts of a terminal's buffer. Lines count from 0 in the whole buffer, rows from 1 on the screen. */
export interface BufferFacts {
  rows: number
  /** How many lines stand above the screen. */
  above: number
  /** The last row of the screen with text, or 0. */
  lastText: number
}

/** The row for the cursor before the change: a growth takes lines back only from the last row, a shrink drops what is below. */
export function beforeResize({ rows, above, lastText }: BufferFacts, to: { rows: number }): number {
  return to.rows > rows && above > 0 ? rows : Math.min(rows, lastText + 1)
}

/** The row for the cursor after the change: the one its line is on now, or the first when that has left the screen. */
export function afterResize({ rows, above }: Pick<BufferFacts, 'rows' | 'above'>, line: number): number {
  return Math.max(1, Math.min(rows, line - above + 1))
}

/** A shell draws only its own prompt again, and does that from where the cursor stands. */
export function movesCursor(by: 'helper' | 'app', isShell: boolean): boolean {
  return by === 'helper' || !isShell
}

/** What this needs of xterm.js. Its interface cannot move the cursor without output, so its own buffer is written to. */
export interface ResizableTerminal {
  readonly cols: number
  readonly rows: number
  readonly buffer: { readonly active: { readonly baseY: number; readonly cursorX: number; readonly cursorY: number; getLine(line: number): { translateToString(trim?: boolean): string } | undefined } }
  registerMarker(offset?: number): { readonly line: number; dispose(): void } | undefined
  resize(cols: number, rows: number): void
}

function lastTextRow({ rows, buffer: { active } }: ResizableTerminal): number {
  let row = rows
  while (row > 0 && !active.getLine(active.baseY + row - 1)?.translateToString(true).trim()) row -= 1
  return row
}

/** To be called in the callback of a write, where no output can come in between. */
export function resizeWithCursor(terminal: ResizableTerminal, cols: number, rows: number): void {
  if (cols === terminal.cols && rows === terminal.rows) return
  const cursor = (terminal as unknown as { _core?: { buffer?: { x: number; y: number } } })._core?.buffer
  if (!cursor) return terminal.resize(cols, rows)
  const { baseY, cursorX, cursorY } = terminal.buffer.active
  // The marker goes with its line when the oldest lines are dropped or a new width wraps some.
  const marker = terminal.registerMarker(0)
  cursor.y = beforeResize({ rows: terminal.rows, above: baseY, lastText: lastTextRow(terminal) }, { rows }) - 1
  terminal.resize(cols, rows)
  const line = marker ? marker.line : baseY + cursorY
  marker?.dispose()
  cursor.y = afterResize({ rows: terminal.rows, above: terminal.buffer.active.baseY }, line) - 1
  cursor.x = Math.min(cursorX, cols - 1)
}
