// How much of a subscription is left: what the two programs answer, and the words for it. Pure.

import type { AgentClient } from './agentLaunch'

/** The programs that can say it without a session. */
export const USAGE_CLIENTS = ['claude', 'agy'] as const satisfies readonly AgentClient[]
export type UsageClient = (typeof USAGE_CLIENTS)[number]

export const USAGE_NAMES: Record<UsageClient, { short: string; long: string }> = {
  claude: { short: 'Claude', long: 'Claude Code' },
  agy: { short: 'Antigravity', long: 'Antigravity' }
}

export interface UsageLimit {
  /** The same in every answer, so that a limit can be hidden for good. */
  id: string
  label: string
  /** Percent, 0 to 100. */
  left: number
  /** The time, or the program's own words where they could not be read as one. */
  resets: number | string | null
}

/** `none`: it answered, and the account has no such limits. `unknown` has a reason and never old numbers. */
export type UsageState = 'checking' | 'known' | 'none' | 'unknown' | 'absent'

export interface UsageReading {
  client: UsageClient
  state: UsageState
  limits: UsageLimit[]
  reason: string | null
  checkedAt: number | null
}

export interface UsageView {
  readings: UsageReading[]
  isChecking: boolean
}

export interface UsageSettings {
  claude: boolean
  agy: boolean
  /** IDs of limits that are not shown. */
  hidden: string[]
}

export type UsageAnswer = Pick<UsageReading, 'state' | 'limits' | 'reason'>

export const DEFAULT_USAGE_SETTINGS: UsageSettings = { claude: true, agy: true, hidden: [] }

/** A stored value that is damaged falls back piece by piece. */
export function normalizeUsageSettings(value: unknown): UsageSettings {
  const stored = isObject(value) ? value : {}
  return {
    claude: typeof stored.claude === 'boolean' ? stored.claude : DEFAULT_USAGE_SETTINGS.claude,
    agy: typeof stored.agy === 'boolean' ? stored.agy : DEFAULT_USAGE_SETTINGS.agy,
    hidden: Array.isArray(stored.hidden) ? [...new Set(stored.hidden.filter((id): id is string => typeof id === 'string'))].sort() : []
  }
}

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

const unknown = (reason: string): UsageAnswer => ({ state: 'unknown', limits: [], reason })
const UNREADABLE = 'Its answer could not be read. Another version may be needed.'
const NO_LIMITS = 'It has no subscription limits to show. The account pays for each use, or is signed out.'

function answerOf(limits: UsageLimit[]): UsageAnswer {
  return limits.length > 0 ? { state: 'known', limits, reason: null } : { state: 'none', limits, reason: NO_LIMITS }
}

/** An error that only says there is no account to ask about is an answer. */
export function refusedUsage(output: string): UsageAnswer {
  return /\b(sign|log) ?in\b/i.test(output) ? answerOf([]) : unknown('It ended with an error.')
}

function parseObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text)
    return isObject(value) ? value : null
  } catch {
    return null
  }
}

const CLAUDE_LIMIT = /^Current (.+?): (\d+(?:\.\d+)?)% used(.*)$/
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
const CLAUDE_TIME = /^(?:([a-z]{3})[a-z]* (\d{1,2})(?:,? (\d{4}))?(?:,| at)? )?(\d{1,2})(?::(\d{2}))? ?(am|pm)$/i
const HALF_YEAR_MS = 183 * 86_400_000

/** Reads a time only when it is told in this computer's own time zone; else its words are shown as they are. */
export function claudeReset(text: string, now: number, timeZone: string): number | string {
  const zone = /\s*\(([^)]+)\)$/.exec(text)
  const words = zone ? text.slice(0, zone.index) : text
  const match = zone?.[1] === timeZone ? CLAUDE_TIME.exec(words) : null
  if (!match) return text
  const [, month, day, year, hour, minute, half] = match
  const today = new Date(now)
  const hours = Number(hour) % 12 + (half.toLowerCase() === 'pm' ? 12 : 0)
  if (!month) {
    const at = new Date(today.getFullYear(), today.getMonth(), today.getDate(), hours, Number(minute ?? 0))
    if (at.getTime() <= now) at.setDate(at.getDate() + 1)
    return at.getTime()
  }
  const index = MONTHS.indexOf(month.toLowerCase())
  if (index < 0) return text
  const at = new Date(year ? Number(year) : today.getFullYear(), index, Number(day), hours, Number(minute ?? 0))
  if (!year && at.getTime() < now - HALF_YEAR_MS) at.setFullYear(at.getFullYear() + 1)
  return at.getTime()
}

function claudeLabel(what: string): string {
  // Its name for the limit of five hours, which not every plan has.
  if (what === 'session') return '5 hours'
  const week = /^week(?: \((.+)\))?$/.exec(what)
  return week ? (week[1] ? `Week, ${week[1]}` : 'Week') : what[0].toUpperCase() + what.slice(1)
}

/** The answer to `claude -p /usage`: a text for people, whose lines about limits all have one form. */
export function parseClaudeUsage(stdout: string, now: number, timeZone: string): UsageAnswer {
  const answer = parseObject(stdout)
  if (typeof answer?.result !== 'string' || answer.is_error === true) return unknown(UNREADABLE)
  const limits: UsageLimit[] = []
  for (const line of answer.result.split('\n')) {
    if (/last-known usage|couldn't refresh/i.test(line)) return unknown('Claude Code could not get new numbers.')
    const match = CLAUDE_LIMIT.exec(line.trim())
    if (!match) continue
    const resets = / resets (.+)$/.exec(match[3])
    limits.push({
      id: `claude:${match[1].toLowerCase()}`,
      label: claudeLabel(match[1]),
      left: Math.max(0, 100 - Number(match[2])),
      resets: resets ? claudeReset(resets[1], now, timeZone) : null
    })
  }
  return answerOf(limits)
}

const AGY_WINDOWS: Record<string, string> = { '5h': '5 hours', weekly: 'week' }

/** The answer to `agy usage --json`. A limit without a share is left out: a count says nothing about how much is left. */
export function parseAgyUsage(stdout: string): UsageAnswer {
  const answer = parseObject(stdout)
  const command = isObject(answer?.command) ? answer.command : null
  const groups = isObject(command?.data) ? command.data.groups : null
  if (answer?.status !== 'SUCCESS' || !Array.isArray(groups)) return unknown(UNREADABLE)
  const limits: UsageLimit[] = []
  for (const group of groups.filter(isObject)) {
    const name = typeof group.name === 'string' ? group.name.replace(/ models$/i, '') : ''
    for (const bucket of Array.isArray(group.buckets) ? group.buckets.filter(isObject) : []) {
      const { id, window, remaining_fraction: fraction, reset_time: reset } = bucket
      if (typeof id !== 'string' || typeof fraction !== 'number' || !Number.isFinite(fraction) || bucket.disabled === true) continue
      const span = typeof window === 'string' ? AGY_WINDOWS[window] ?? window : 'limit'
      limits.push({
        id: `agy:${id}`,
        label: name ? `${name}, ${span}` : span,
        left: Math.min(100, Math.max(0, fraction * 100)),
        resets: typeof reset === 'string' ? Date.parse(reset) || null : null
      })
    }
  }
  return answerOf(limits)
}

/** Never says "0" while something is left, nor "100" once something was used. */
export function wholePercent(left: number): number {
  if (left <= 0) return 0
  if (left >= 100) return 100
  return Math.min(99, Math.max(1, Math.round(left)))
}

export type UsageLevel = 'fine' | 'low' | 'veryLow'

export function levelOf(left: number): UsageLevel {
  const shown = wholePercent(left)
  return shown <= 10 ? 'veryLow' : shown <= 25 ? 'low' : 'fine'
}

export const shownLimits = (reading: UsageReading, hidden: readonly string[]): UsageLimit[] => reading.limits.filter(({ id }) => !hidden.includes(id))

export function tightest(limits: readonly UsageLimit[]): UsageLimit | null {
  return limits.reduce<UsageLimit | null>((least, limit) => (least === null || limit.left < least.left ? limit : least), null)
}

const DAY_MS = 86_400_000

export function resetWords(resets: UsageLimit['resets'], now: number): string | null {
  if (resets === null) return null
  if (typeof resets === 'string') return `resets ${resets}`
  if (resets <= now) return 'resets now'
  const at = new Date(resets)
  const time = at.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  if (at.toDateString() === new Date(now).toDateString()) return `resets ${time}`
  const day = resets - now < 6 * DAY_MS ? { weekday: 'short' } as const : { month: 'short', day: 'numeric' } as const
  return `resets ${at.toLocaleDateString('en-US', day)} ${time}`
}

export interface UsageMark {
  client: UsageClient
  text: string
  level: UsageLevel
  title: string
}

/** One mark in the status bar for each program that has something to say. */
export function usageMarks({ readings }: UsageView, hidden: readonly string[], now: number): UsageMark[] {
  return readings.flatMap((reading): UsageMark[] => {
    const { client } = reading
    const { short, long } = USAGE_NAMES[client]
    if (reading.state === 'checking') return [{ client, text: `${short} …`, level: 'fine', title: `${long}: checking` }]
    if (reading.state === 'unknown') return [{ client, text: `${short} ?`, level: 'fine', title: `${long}: unknown. ${reading.reason ?? ''}`.replace(/\.? *$/, '') }]
    const limit = tightest(shownLimits(reading, hidden))
    if (!limit) return []
    return [{ client, text: `${short} ${wholePercent(limit.left)}%`, level: levelOf(limit.left), title: `${long}: ${leftWords(limit, now)}` }]
  })
}

function leftWords(limit: UsageLimit, now: number): string {
  return [`${wholePercent(limit.left)}% left (${limit.label})`, resetWords(limit.resets, now)].filter(Boolean).join(', ')
}

/** Said before a bot is started, and only when its program is low. */
export function lowWarning(view: UsageView, hidden: readonly string[], client: AgentClient, now: number): string | null {
  const reading = view.readings.find((each) => each.client === client)
  const limit = reading && tightest(shownLimits(reading, hidden))
  return reading && limit && levelOf(limit.left) !== 'fine' ? `${USAGE_NAMES[reading.client].long} has ${leftWords(limit, now)}.` : null
}
