import { spawn } from 'node:child_process'
import { getCliExecutable } from './cliPath'

export interface SpawnCliOptions {
  /** Sets `CFAB_DIR`, so the CLI works on the same store the app reads. */
  cfabDir?: string
  /** Milliseconds until the child is killed and the call times out, so a hang cannot block the mutation queue. */
  timeoutMs?: number
  /** Written to the child's stdin, which is then closed. */
  stdin?: string | Uint8Array
  /** Merged over the inherited environment after `CFAB_DIR`; an `undefined` value removes the key. */
  env?: Record<string, string | undefined>
  /** Another `cfab` to run instead of the app's own; only used to ask a terminal's `cfab` for its version. */
  executable?: string
}

/** What every `cfab` of the app runs with. Its own calls are no sessions, whatever the app was started with. */
export function callEnvironment(
  env: Record<string, string | undefined>,
  options: Pick<SpawnCliOptions, 'cfabDir' | 'env'> = {}
): Record<string, string | undefined> {
  const made: Record<string, string | undefined> = { ...env }
  if (options.cfabDir) made.CFAB_DIR = options.cfabDir
  for (const [key, value] of Object.entries(options.env ?? {})) {
    // Deleting rather than skipping keeps a variable inherited from the launching shell out of the child.
    if (value === undefined) delete made[key]
    else made[key] = value
  }
  // What the user clicks in the app is not said by the session that the app may have been started from.
  delete made.CFAB_SESSION_ID
  return { ...made, CFAB_SESSIONS_RECORD: 'off' }
}

export interface SpawnResult {
  stdout: string
  stderr: string
  /** `-1` when the child did not exit by itself: a spawn error, a signal or the timeout. */
  exitCode: number
  /** The timeout fired and the child was killed; tells a hang from a spawn failure. */
  timedOut?: boolean
}

/** Well above the slowest normal call (a deep search takes a few seconds), so it only fires on a hang. */
export const DEFAULT_SPAWN_TIMEOUT_MS = 10_000

/**
 * The one place the app runs `cfab`: an argv array with no shell. It never rejects: a spawn failure,
 * a bad exit or a hang becomes a typed result.
 */
export function spawnCfab(argv: string[], options: SpawnCliOptions = {}): Promise<SpawnResult> {
  return new Promise((resolve) => {
    let child: ReturnType<typeof spawn>
    try {
      child = spawn(options.executable ?? getCliExecutable().executable, argv, {
        shell: false,
        env: callEnvironment(process.env, options),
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

    // A child that exits before reading stdin raises EPIPE here; without a listener it is an uncaught exception.
    child.stdin?.on('error', () => {})
    if (options.stdin !== undefined) {
      child.stdin?.write(options.stdin)
    }
    child.stdin?.end()
  })
}
