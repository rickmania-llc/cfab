// Turns raw `cfab` output into typed results. Errors are read from stdout and classified by `error.code`,
// not by the exit code, which differs between CLI versions.

import type { SpawnResult } from './spawn'
import type {
  CliErrorCode,
  CliErrorDetails,
  CliQueryMode,
  CliResult,
  QueryResult,
  QueryResultItem,
  ValidateResult
} from '../../shared/types/cli'

interface ParsedPostCascade {
  kind: 'post_cascade'
  verb: string
  statuses: Record<string, string>
  filesTouched: string[]
  extra?: Record<string, unknown>
}

interface ParsedData {
  kind: 'data'
  verb: string
  data: unknown
}

interface ParsedResults {
  kind: 'results'
  verb: string
  query: string
  mode: string
  resultCount: number
  results: unknown[]
  degraded?: boolean
  degradedReason?: string
}

interface ParsedResult {
  kind: 'result'
  ok: boolean
  verb: string
  clean: boolean
  issues: string[]
}

interface ParsedError {
  kind: 'error'
  verb: string
  code: CliErrorCode
  message: string
  details?: CliErrorDetails
}

/** Output that is not JSON, or JSON that is none of the known envelopes. */
interface ParsedFailure {
  kind: 'parse_error'
  verb: string
}

export type ParsedEnvelope =
  | ParsedPostCascade
  | ParsedData
  | ParsedResults
  | ParsedResult
  | ParsedError
  | ParsedFailure

/** Tells the envelope shapes apart by their keys, in this order, not by formatting (only `search` is one line). */
export function parseCliOutput(stdout: string, fallbackVerb: string): ParsedEnvelope {
  const trimmed = stdout.trim()
  if (!trimmed) return { kind: 'parse_error', verb: fallbackVerb }

  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    return { kind: 'parse_error', verb: fallbackVerb }
  }
  if (typeof parsed !== 'object' || parsed === null) {
    return { kind: 'parse_error', verb: fallbackVerb }
  }

  const obj = parsed as Record<string, unknown>
  const verb = typeof obj.verb === 'string' ? obj.verb : fallbackVerb

  if (obj.post_cascade && typeof obj.post_cascade === 'object') {
    const pc = { ...(obj.post_cascade as Record<string, unknown>) }
    const statuses = (pc.statuses as Record<string, string> | undefined) ?? {}
    const filesTouched = (pc.files_touched as string[] | undefined) ?? []
    delete pc.statuses
    delete pc.files_touched
    const extra = Object.keys(pc).length > 0 ? pc : undefined
    return { kind: 'post_cascade', verb, statuses, filesTouched, extra }
  }

  if ('data' in obj) {
    return { kind: 'data', verb, data: obj.data }
  }

  if (Array.isArray(obj.results)) {
    return {
      kind: 'results',
      verb,
      query: typeof obj.query === 'string' ? obj.query : '',
      mode: typeof obj.mode === 'string' ? obj.mode : '',
      resultCount: typeof obj.result_count === 'number' ? obj.result_count : obj.results.length,
      results: obj.results,
      degraded: obj.degraded === true ? true : undefined,
      degradedReason: typeof obj.degraded_reason === 'string' ? obj.degraded_reason : undefined
    }
  }

  if (obj.result && typeof obj.result === 'object') {
    const r = obj.result as Record<string, unknown>
    return {
      kind: 'result',
      ok: obj.ok === true,
      verb,
      clean: r.clean === true,
      issues: Array.isArray(r.issues) ? (r.issues as string[]) : []
    }
  }

  if (obj.ok === false && obj.error && typeof obj.error === 'object') {
    const err = obj.error as Record<string, unknown>
    return {
      kind: 'error',
      verb,
      code: (typeof err.code === 'string' ? err.code : 'IO_ERROR') as CliErrorCode,
      message: typeof err.message === 'string' ? err.message : 'Unknown CLI error',
      details: err.details && typeof err.details === 'object' ? (err.details as CliErrorDetails) : undefined
    }
  }

  // An unknown shape is a parse error, not a guess.
  return { kind: 'parse_error', verb }
}

/**
 * For output with no envelope. A nonzero exit with text on stderr is `USAGE_ERROR`:
 * older binaries print usage errors as plain text.
 */
function classifyNonJson(raw: SpawnResult, verb: string): { code: CliErrorCode; message: string; details?: CliErrorDetails } {
  if (raw.timedOut) {
    return { code: 'SPAWN_TIMEOUT', message: `cfab ${verb} did not exit before the timeout and was killed` }
  }
  if (raw.exitCode !== 0 && raw.stderr.trim().length > 0) {
    return { code: 'USAGE_ERROR', message: raw.stderr.trim() }
  }
  return {
    code: 'PARSE_ERROR',
    message: 'cfab stdout was not the expected JSON envelope',
    details: { stdout: raw.stdout, stderr: raw.stderr, exitCode: raw.exitCode }
  }
}

/** Every spawn outcome, a parse failure or contract surprise included, becomes a `CliResult` and never a throw. */
export function toCliResult(
  raw: SpawnResult,
  expectedVerb: string,
  options: { acceptData?: boolean } = {}
): CliResult {
  const parsed = parseCliOutput(raw.stdout, expectedVerb)

  if (options.acceptData) {
    if (parsed.kind === 'data') return { ok: true, verb: parsed.verb, data: parsed.data }
    if (parsed.kind === 'post_cascade') {
      const failure = classifyNonJson(raw, parsed.verb)
      return { ok: false, verb: parsed.verb, ...failure }
    }
  }

  if (parsed.kind === 'post_cascade') {
    return {
      ok: true,
      verb: parsed.verb,
      statuses: parsed.statuses,
      filesTouched: parsed.filesTouched,
      extra: parsed.extra
    }
  }

  if (parsed.kind === 'error') {
    return {
      ok: false,
      verb: parsed.verb,
      code: parsed.code,
      message: parsed.message,
      details: parsed.details,
      unavailable: parsed.code === 'UNKNOWN_VERB' ? true : undefined
    }
  }

  if (parsed.kind === 'parse_error') {
    const failure = classifyNonJson(raw, parsed.verb)
    return { ok: false, verb: parsed.verb, ...failure }
  }

  // Any other shape means the verb is not the write the caller expected: report failure, not success.
  const failure = classifyNonJson(raw, parsed.verb)
  return { ok: false, verb: parsed.verb, ...failure }
}

/** `toCliResult` for a `cli.query` call; it never throws either. */
export function toQueryResult(raw: SpawnResult, expectedVerb: string): QueryResult {
  const parsed = parseCliOutput(raw.stdout, expectedVerb)

  if (parsed.kind === 'results') {
    return {
      ok: true,
      verb: parsed.verb,
      query: parsed.query,
      mode: (parsed.mode || 'keyword') as CliQueryMode,
      result_count: parsed.resultCount,
      results: parsed.results as QueryResultItem[],
      degraded: parsed.degraded,
      degraded_reason: parsed.degradedReason
    }
  }

  if (parsed.kind === 'error') {
    return {
      ok: false,
      verb: parsed.verb,
      query: '',
      mode: 'keyword',
      result_count: 0,
      results: [],
      code: parsed.code,
      message: parsed.message,
      details: parsed.details
    }
  }

  const failure = classifyNonJson(raw, parsed.verb)
  return {
    ok: false,
    verb: parsed.verb,
    query: '',
    mode: 'keyword',
    result_count: 0,
    results: [],
    ...failure
  }
}

/** Separate from `toCliResult`: drift that `validate` reports says nothing about whether a write succeeded. */
export function toValidateResult(raw: SpawnResult, expectedVerb: string): ValidateResult {
  const parsed = parseCliOutput(raw.stdout, expectedVerb)

  if (parsed.kind === 'result') {
    return { ok: parsed.ok, verb: parsed.verb, clean: parsed.clean, issues: parsed.issues }
  }

  if (parsed.kind === 'error') {
    return {
      ok: false,
      verb: parsed.verb,
      clean: false,
      issues: [],
      code: parsed.code,
      message: parsed.message
    }
  }

  const failure = classifyNonJson(raw, parsed.verb)
  return { ok: false, verb: parsed.verb, clean: false, issues: [], code: failure.code, message: failure.message }
}

/** For read verbs that answer `{ok,verb,data}`. `data` keeps the CLI's field names; each caller types and maps it. */
export interface DataResult<T> {
  ok: boolean
  verb: string
  data: T | null
  code?: CliErrorCode
  message?: string
  details?: CliErrorDetails
}

export function toDataResult<T>(raw: SpawnResult, expectedVerb: string): DataResult<T> {
  const parsed = parseCliOutput(raw.stdout, expectedVerb)

  if (parsed.kind === 'data') {
    return { ok: true, verb: parsed.verb, data: parsed.data as T }
  }

  if (parsed.kind === 'error') {
    return { ok: false, verb: parsed.verb, data: null, code: parsed.code, message: parsed.message, details: parsed.details }
  }

  const failure = classifyNonJson(raw, parsed.verb)
  return { ok: false, verb: parsed.verb, data: null, code: failure.code, message: failure.message, details: failure.details }
}

/** `toDataResult` for a roadmap read: a plain-text failure counts as a missing verb only at Click's usage exit 2. */
export function toRoadmapDataResult<T>(raw: SpawnResult, expectedVerb: string): DataResult<T> {
  const result = toDataResult<T>(raw, expectedVerb)
  // A crash's traceback or a failed spawn must stay a retryable error, or it would latch roadmaps off for the store.
  if (result.code !== 'USAGE_ERROR' || raw.exitCode === 2 || parseCliOutput(raw.stdout, expectedVerb).kind === 'error') return result
  return { ...result, code: 'IO_ERROR', details: { stderr: raw.stderr, exitCode: raw.exitCode } }
}

/** The issues new in `after`. `validate` fails on old drift too, so only these are what a write introduced. */
export function diffValidateIssues(before: ValidateResult, after: ValidateResult): string[] {
  const beforeIssues = new Set(before.issues)
  return after.issues.filter((issue) => !beforeIssues.has(issue))
}
