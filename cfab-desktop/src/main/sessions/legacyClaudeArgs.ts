export type ClaudeOptionArity = 'zero' | 'required' | 'optional' | 'variadic'
export type ClaudeOptionTopology = 'safe' | 'model' | 'effort' | 'print' | 'resume' | 'cwd'

export interface ClaudeOptionSpec {
  aliases: readonly string[]
  arity: ClaudeOptionArity
  equals: boolean
  topology: ClaudeOptionTopology
}

/**
 * Claude Code 2.1.269 option topology captured by the matching committed
 * fixture. Keep this table version-pinned: unknown options fail closed.
 */
export const CLAUDE_2_1_269_OPTIONS: readonly ClaudeOptionSpec[] = [
  { aliases: ['--add-dir'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--agent'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--agents'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--allow-dangerously-skip-permissions'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--allowedTools'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--append-system-prompt'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--betas'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--chrome'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['-c', '--continue'], arity: 'zero', equals: false, topology: 'resume' },
  { aliases: ['--dangerously-skip-permissions'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['-d', '--debug'], arity: 'optional', equals: true, topology: 'safe' },
  { aliases: ['--debug-file'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--disable-slash-commands'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--disallowedTools'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--effort'], arity: 'required', equals: true, topology: 'effort' },
  { aliases: ['--fallback-model'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--fork-session'], arity: 'zero', equals: false, topology: 'resume' },
  { aliases: ['--from-pr'], arity: 'optional', equals: true, topology: 'resume' },
  { aliases: ['--ide'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--include-partial-messages'], arity: 'zero', equals: false, topology: 'print' },
  { aliases: ['--input-format'], arity: 'required', equals: true, topology: 'print' },
  { aliases: ['--json-schema'], arity: 'required', equals: true, topology: 'print' },
  { aliases: ['--max-budget-usd'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--mcp-config'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--model'], arity: 'required', equals: true, topology: 'model' },
  { aliases: ['--no-chrome'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--no-session-persistence'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--output-format'], arity: 'required', equals: true, topology: 'print' },
  { aliases: ['--permission-mode'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--permission-prompt-tool'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--plugin-dir'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['-p', '--print'], arity: 'zero', equals: false, topology: 'print' },
  { aliases: ['--remote-control'], arity: 'zero', equals: false, topology: 'resume' },
  { aliases: ['-r', '--resume'], arity: 'optional', equals: true, topology: 'resume' },
  { aliases: ['--session-id'], arity: 'required', equals: true, topology: 'resume' },
  { aliases: ['--setting-sources'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--settings'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--strict-mcp-config'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['--system-prompt'], arity: 'required', equals: true, topology: 'safe' },
  { aliases: ['--teleport'], arity: 'optional', equals: true, topology: 'resume' },
  { aliases: ['--tools'], arity: 'variadic', equals: true, topology: 'safe' },
  { aliases: ['--verbose'], arity: 'zero', equals: false, topology: 'safe' },
  { aliases: ['-v', '--version'], arity: 'zero', equals: false, topology: 'print' },
  { aliases: ['-w', '--worktree'], arity: 'optional', equals: true, topology: 'cwd' }
]

export interface RawToken {
  value: string
  start: number
  end: number
}

export function tokenizeLegacyClaudeArgs(raw: string): RawToken[] {
  if (Buffer.byteLength(raw, 'utf8') > 65_536) throw new Error('Claude arguments must be at most 64 KiB')
  if (raw.includes('\0')) throw new Error('Claude arguments cannot contain NUL')
  const tokens: RawToken[] = []
  let value = ''
  let start = -1
  let quote: '"' | "'" | null = null
  let inToken = false
  for (let index = 0; index < raw.length; index += 1) {
    const character = raw[index]
    if (quote) {
      if (character === quote) quote = null
      else value += character
      continue
    }
    if (character === '"' || character === "'") {
      if (!inToken) start = index
      quote = character
      inToken = true
    } else if (/\s/.test(character)) {
      if (inToken) tokens.push({ value, start, end: index })
      value = ''
      start = -1
      inToken = false
    } else {
      if (!inToken) start = index
      value += character
      inToken = true
    }
  }
  if (quote) throw new Error('Claude arguments contain an unmatched quote')
  if (inToken) tokens.push({ value, start, end: raw.length })
  return tokens
}

export interface LegacyClaudeNormalization {
  argv: string[]
  cleanedRaw: string
  model?: string
  effort?: string
  migrated: boolean
  reasonCodes: string[]
  /** The kept argv ends with an option that would consume a following positional prompt. */
  endsWithOpenOption: boolean
}

function findOption(token: string): { spec: ClaudeOptionSpec; inlineValue?: string } | undefined {
  for (const spec of CLAUDE_2_1_269_OPTIONS) {
    for (const alias of spec.aliases) {
      if (token === alias) return { spec }
      if (spec.equals && token.startsWith(`${alias}=`)) return { spec, inlineValue: token.slice(alias.length + 1) }
    }
  }
  return undefined
}

function removeRawRanges(raw: string, ranges: Array<{ start: number; end: number }>): string {
  if (ranges.length === 0) return raw
  let cursor = 0
  let result = ''
  for (const range of ranges.sort((a, b) => a.start - b.start)) {
    result += raw.slice(cursor, range.start)
    cursor = range.end
  }
  result += raw.slice(cursor)
  return result.trim()
}

export function normalizeLegacyClaudeArgs(raw: string): LegacyClaudeNormalization {
  const tokens = tokenizeLegacyClaudeArgs(raw)
  const kept: string[] = []
  const removals: Array<{ start: number; end: number }> = []
  const selectors: { model: string[]; effort: string[] } = { model: [], effort: [] }
  const reasonCodes: string[] = []
  let endsWithOpenOption = false

  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index]
    if (token.value === '--') {
      reasonCodes.push('bare-end-of-options')
      continue
    }
    if (!token.value.startsWith('-')) {
      reasonCodes.push('positional-prompt')
      kept.push(token.value)
      endsWithOpenOption = false
      continue
    }
    const match = findOption(token.value)
    if (!match) {
      reasonCodes.push('unsupported-option')
      kept.push(token.value)
      endsWithOpenOption = false
      continue
    }
    const { spec, inlineValue } = match
    let endIndex = index
    const values: string[] = []
    if (inlineValue !== undefined) values.push(inlineValue)
    else if (spec.arity === 'required') {
      const next = tokens[index + 1]
      if (!next) reasonCodes.push('missing-option-value')
      else {
        values.push(next.value)
        endIndex = index + 1
      }
    } else if (spec.arity === 'optional') {
      const next = tokens[index + 1]
      if (next && !next.value.startsWith('-')) {
        values.push(next.value)
        endIndex = index + 1
      }
    } else if (spec.arity === 'variadic') {
      while (tokens[endIndex + 1] && !tokens[endIndex + 1].value.startsWith('-')) {
        endIndex += 1
        values.push(tokens[endIndex].value)
      }
      if (values.length === 0) reasonCodes.push('missing-option-value')
    }

    if (spec.topology === 'model' || spec.topology === 'effort') {
      const value = values[0]
      if (!value) reasonCodes.push(`empty-${spec.topology}`)
      else selectors[spec.topology].push(value)
      removals.push({ start: token.start, end: tokens[endIndex].end })
    } else {
      if (spec.topology !== 'safe') reasonCodes.push(`forbidden-${spec.topology}`)
      for (let current = index; current <= endIndex; current += 1) kept.push(tokens[current].value)
      endsWithOpenOption = spec.arity === 'variadic' || (spec.arity === 'optional' && values.length === 0)
    }
    index = endIndex
  }

  for (const selector of ['model', 'effort'] as const) {
    if (new Set(selectors[selector]).size > 1) reasonCodes.push(`conflicting-${selector}`)
  }
  return {
    argv: kept,
    cleanedRaw: removeRawRanges(raw, removals),
    model: selectors.model[0],
    effort: selectors.effort[0],
    migrated: selectors.model.length > 0 || selectors.effort.length > 0,
    reasonCodes: [...new Set(reasonCodes)],
    endsWithOpenOption
  }
}
