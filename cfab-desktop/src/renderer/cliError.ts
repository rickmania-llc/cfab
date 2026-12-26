// A failed CLI write as a thrown value that keeps its error code and structured details.
import type { CliErrorDetails } from '../shared/types/cli'

interface CliFailure {
  ok: boolean
  code?: string
  message?: string
  details?: CliErrorDetails
}

export class CliCommandError extends Error {
  readonly verb: string
  readonly code?: string
  readonly details?: CliErrorDetails

  constructor(verb: string, result: CliFailure) {
    super(result.message ?? `${verb} failed (${result.code ?? 'unknown error'})`)
    this.name = 'CliCommandError'
    this.verb = verb
    this.code = result.code
    this.details = result.details
  }
}

/** Throws a `CliCommandError` for a failed result; every renderer store unwraps through this. */
export function unwrapCliResult(result: CliFailure, verb: string): void {
  if (!result.ok) throw new CliCommandError(verb, result)
}

/** Maps any thrown value to the `{message, details}` that `toastCliError` renders. */
export function toCliToast(err: unknown): { message: string; details?: CliErrorDetails } {
  if (err instanceof CliCommandError) return { message: err.message, details: err.details }
  if (err instanceof Error) return { message: err.message }
  return { message: String(err) }
}
