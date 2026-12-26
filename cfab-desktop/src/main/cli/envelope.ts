// The envelope parser + error-taxonomy classifier (RD d5-cli-invoker
// R2/R3/R7) -- the single place a raw `{stdout, stderr, exitCode}`
// (spawn.ts) becomes a typed `CliResult`/`QueryResult`/`ValidateResult`.
// This is the heart of the feature (the RD's own framing): every later step
// (queue, verb map, IPC handlers, contract harness) consumes what this
// module produces.
//
// Discriminates the four confirmed envelope payload shapes by PAYLOAD
// STRUCTURE, never whitespace (`post_cascade` / `data` / top-level
// `results[]` / `result`, in that order, under the shared `{ok,verb}`
// preamble) -- matching `envelope.py`'s exact emitted shapes. The error
// signal is read from STDOUT as `ok:false` + nonzero exit, never from
// stderr; classification keys off `error.code`/`error.details` (the real
// class), never raw exit code -- exit 2 is an overloaded catch-all until
// D:1 splits it (and, empirically against the installed binary in this
// dev sandbox, D:1's C2 split has ALREADY landed: exit 2 is IO-only today,
// with a structured `USAGE_ERROR` JSON envelope + dedicated exit 5 for a
// Click usage/parse error -- see the R3 Notes below). This read logic
// works unmodified against EITHER binary because it never depends on the
// raw exit code as the primary signal.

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

// ---------------------------------------------------------------------
// Shape discrimination (RD R2)
// ---------------------------------------------------------------------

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

/** Non-JSON stdout where JSON was expected, or JSON that matched none of the four known shapes and carried no `error` key either -- a handled class, never an unhandled throw (R2/R3). */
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

/**
 * Parses a raw stdout body into one of the four confirmed payload shapes,
 * the error envelope, or a handled parse-error class (R2/R3). Discriminates
 * by presence of `post_cascade` / `data` / top-level `results[]` / `result`
 * keys, in that order, before falling back to the `error` key -- never by
 * whitespace/formatting (`search`'s shape is compact single-line; the rest
 * are indented, and this function does not care either way).
 */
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

  // Valid JSON, but none of the four known shapes and no `error` key --
  // an unrecognized contract shift. Never guess; hand it to the same
  // handled parse-error class as non-JSON stdout.
  return { kind: 'parse_error', verb }
}

// ---------------------------------------------------------------------
// Error classification (RD R3)
// ---------------------------------------------------------------------

/**
 * The non-JSON-stdout fallback (RD R3 Notes): "nonzero exit + non-JSON/
 * empty stdout + text on stderr" is the distinct `USAGE_ERROR` mode for an
 * OLDER binary that hasn't structured its Click usage errors as JSON yet.
 * Against the binary installed in this dev sandbox, a Click usage error is
 * ALREADY a structured JSON envelope on stdout (`error.code:'USAGE_ERROR'`,
 * exit 5) -- that case never reaches this function at all, it flows
 * through the normal `kind:'error'` branch above. This fallback exists so
 * the read logic works against BOTH binaries, per the RD's explicit
 * robustness requirement (Resolved Decisions OQ1/OQ2).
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

  // `data`/`results`/`result` reaching a mutate call is a contract surprise
  // (this verb wasn't the write shape the caller expected) -- degrade to a
  // safe parse-error class rather than silently reporting success.
  const failure = classifyNonJson(raw, parsed.verb)
  return { ok: false, verb: parsed.verb, ...failure }
}

/**
 * Maps a raw spawn result to the typed `QueryResult` a `cli.query` call
 * resolves (RD R2). Mirrors `toCliResult`'s never-throw discipline.
 */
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

  // `data`/`post_cascade` reaching a query call is likewise a contract
  // surprise -- same safe-degradation discipline as `toCliResult` above.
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

// ---------------------------------------------------------------------
// Validate-diff-not-gate (RD R7) -- `validate`'s `result{issues[]}` parse,
// kept distinct from `toCliResult` so a mutation's own write-success
// classification (above) can NEVER be confused with a subsequent
// `validate` call's drift report. A CLI mutation returning `ok:true`/exit 0
// has already fsync-durably synced its write (C7); `validate` around it is
// an optional drift ADVISORY, never a write-success gate.
// ---------------------------------------------------------------------

/**
 * Maps a raw `validate` spawn result to the typed `ValidateResult` (RD R2
 * shape, R7 usage). Never a throw, same discipline as `toCliResult`/
 * `toQueryResult`.
 */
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

// ---------------------------------------------------------------------
// Generic `data`-shape parse (R-C1/R-H1, d16-desktop-punch-list) -- for
// read-only verbs that emit `{ok,verb,data:{...}}` (`context status`,
// `context overview`, `project path`, `list projects`) but have no
// dedicated `to*Result` mapper of their own. This module has no
// verb-specific schema knowledge -- callers type `T` themselves and treat
// `data` as CLI-field-name-verbatim (never pre-mapped into an app-side
// shape here); that mapping is each caller's own job (mirrors
// `toCliResult`'s `statuses`/`filesTouched` being passed through raw too).
// ---------------------------------------------------------------------

export interface DataResult<T> {
  ok: boolean
  verb: string
  data: T | null
  code?: CliErrorCode
  message?: string
  details?: CliErrorDetails
}

/**
 * Maps a raw spawn result to a typed `DataResult<T>` (R-C1/R-H1). Never a
 * throw, same discipline as every other `to*Result` in this module.
 */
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

/**
 * Diffs a before/after `validate` pair and returns only the NEW issues
 * introduced between them (RD R7: "diff `result.issues[]` before vs after
 * the write and attribute only the delta to the write"). `validate` returns
 * `ok:false`/exit 1 for ANY drift, including pre-existing drift the app did
 * not cause -- callers MUST use this delta, never `after.ok`/`after.clean`
 * alone, to decide whether the write itself introduced new drift. This is
 * an advisory computation only; it never feeds into a mutation's own
 * `CliResult.ok` (that is `toCliResult`'s job, entirely independent of any
 * validate call).
 */
export function diffValidateIssues(before: ValidateResult, after: ValidateResult): string[] {
  const beforeIssues = new Set(before.issues)
  return after.issues.filter((issue) => !beforeIssues.has(issue))
}
