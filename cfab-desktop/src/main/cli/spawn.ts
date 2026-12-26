// The low-level `cfab` spawn primitive (RD d5-cli-invoker R1) -- the
// SINGLE `child_process` call site in the app. Every later step (envelope
// parser, queue, verb map, CliInvoker, contract harness) spawns through
// `spawnCfab` exclusively; no other main-process module ever imports
// `node:child_process` to run the `cfab` binary (the "sole gateway"
// acceptance criterion). Mirrors `pathResolver.ts`'s `defaultCliPathRunner`
// leak-guard shape (single-settle race between `close`/`error`/a timeout)
// but is the general-purpose, typed-args-only replacement that primitive's
// own comment earmarks this feature to own.

import { spawn } from 'node:child_process'
import { getCliExecutable } from './cliPath'

/** `shell:false` argv-array spawn options -- typed args only, no shell string interpolation (handoff §9). */
export interface SpawnCliOptions {
  /** Sets `CFAB_DIR` for this invocation -- the same SettingsStore-resolved override D:3/D:4 honor, so the invoker always targets the same store. */
  cfabDir?: string
  /** Upper bound (ms) before the child is reaped and the promise settles to a typed timeout result -- the anti-wedge guarantee R4's queue relies on (a hung spawn always eventually resolves, never hangs the caller forever). */
  timeoutMs?: number
  /** Written to the child's stdin then the stream is closed -- only `testconfig set --config-file -` needs this today. */
  stdin?: string
  /** Merged over the inherited environment after `CFAB_DIR`; an `undefined` value removes the key. */
  env?: Record<string, string | undefined>
  /** Another `cfab` to run instead of the app's own; only used to ask a terminal's `cfab` for its version. */
  executable?: string
}

export interface SpawnResult {
  stdout: string
  stderr: string
  /** `-1` is this invoker's own sentinel for "the child never exited cleanly" (spawn error or timeout-reaped) -- never a real CLI exit code (0-5, see `envelope.py`). */
  exitCode: number
  /** `true` only when the timeout fired and the child was killed -- lets callers classify a hang distinctly from a genuine spawn failure. */
  timedOut?: boolean
}

/**
 * Generous default: well above the ~140-180ms warm-mutation profile and the
 * ~3.6s semantic/hybrid deep-search worst case (RD R6 latency profile), so
 * it only ever fires on a genuine hang, never a legitimately slow op.
 */
export const DEFAULT_SPAWN_TIMEOUT_MS = 10_000

/** The one seam every `cfab` call passes through: an argv array with no shell, and it never rejects, so a spawn failure, a bad exit or a hang becomes a typed result. */
export function spawnCfab(argv: string[], options: SpawnCliOptions = {}): Promise<SpawnResult> {
  return new Promise((resolve) => {
    const env: NodeJS.ProcessEnv = { ...process.env }
    if (options.cfabDir) env.CFAB_DIR = options.cfabDir
    for (const [key, value] of Object.entries(options.env ?? {})) {
      // Deleting rather than skipping keeps a variable inherited from the launching shell out of the child.
      if (value === undefined) delete env[key]
      else env[key] = value
    }

    let child: ReturnType<typeof spawn>
    try {
      child = spawn(options.executable ?? getCliExecutable().executable, argv, {
        shell: false,
        env,
        stdio: ['pipe', 'pipe', 'pipe']
      })
    } catch (err) {
      resolve({ stdout: '', stderr: err instanceof Error ? err.message : String(err), exitCode: -1 })
      return
    }

    let stdout = ''
    let stderr = ''
    let settled = false

    const finish = (result: SpawnResult): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve(result)
    }

    const timeoutMs = options.timeoutMs ?? DEFAULT_SPAWN_TIMEOUT_MS
    const timer = setTimeout(() => {
      child.kill()
      finish({ stdout, stderr, exitCode: -1, timedOut: true })
    }, timeoutMs)

    child.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf-8')
    })
    child.stderr?.on('data', (chunk: Buffer) => {
      stderr += chunk.toString('utf-8')
    })
    child.on('error', (err) => finish({ stdout, stderr: err.message, exitCode: -1 }))
    child.on('close', (code) => finish({ stdout, stderr, exitCode: code ?? -1 }))

    // I1: harden the stdin path (only `testconfig set --config-file -` uses
    // it today). If the child exits before consuming stdin, the `write`/`end`
    // below can surface an EPIPE as an unhandled `error` event on the stdin
    // stream. A no-op listener keeps that from becoming an unhandled
    // exception; the spawn still settles via the `close`/`error`/timeout
    // handlers as usual.
    child.stdin?.on('error', () => {})
    if (options.stdin !== undefined) {
      child.stdin?.write(options.stdin)
    }
    child.stdin?.end()
  })
}
