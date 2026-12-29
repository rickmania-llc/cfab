// What a bot wants to run or to write, made so that nothing in it can hide or look like something else.

/** Control characters except tab and line end, marks that turn the direction of a text, and what has no width. */
// eslint-disable-next-line no-control-regex
const HIDDEN = /\r\n|[\0-\x08\v-\x1f\x7f-\x9f\xad\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff]|[\u{e0000}-\u{e007f}]/gu

function named(sign: string): string {
  if (sign === '\r\n') return sign
  const code = sign.codePointAt(0) ?? 0
  if (code > 0xffff) return `\\u{${code.toString(16)}}`
  return code <= 0xff ? `\\x${code.toString(16).padStart(2, '0')}` : `\\u${code.toString(16).padStart(4, '0')}`
}

/** The same text, with a name in place of each character that nobody would see. */
export function visibleText(text: string): string {
  return text.replace(HIDDEN, named)
}

export interface ShownEdit {
  path: string
  /** Null for a file that is new. */
  before: string | null
  after: string
  /** All of it in its order; a note says which of several places the next lines are about. */
  rows: { kind: 'gone' | 'new' | 'note'; text: string }[]
  /** Nothing goes and nothing is noted, so the new text stands for itself. */
  isPlain: boolean
}

const ROW_KINDS: Record<string, ShownEdit['rows'][number]['kind']> = { '-': 'gone', '+': 'new', '@': 'note' }

/** A change as the runtime writes it: the path, then lines behind `-` and `+`. Null for a text of another form. */
export function editOf(text: string): ShownEdit | null {
  const [path, ...lines] = text.split('\n').map(visibleText)
  if (!path || lines.some((line) => !Object.hasOwn(ROW_KINDS, line[0] ?? ''))) return null
  const rows = lines.map((line) => ({ kind: ROW_KINDS[line[0]], text: line[0] === '@' ? line : line.slice(1) }))
  const textOf = (wanted: string): string[] => rows.filter(({ kind }) => kind === wanted).map((row) => row.text)
  const before = textOf('gone')
  return { path, before: before.length > 0 ? before.join('\n') : null, after: textOf('new').join('\n'), rows, isPlain: rows.every(({ kind }) => kind === 'new') }
}
