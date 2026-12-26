// The one place the app spawns git. Read-only by construction: only allowlisted subcommands run, and
// GIT_OPTIONAL_LOCKS=0 stops `status` from refreshing the index, which is both a write and a trigger for our own
// `.git` watcher.
import { spawn } from 'node:child_process'

export type GitSubcommand =
  | 'rev-parse'
  | 'status'
  | 'for-each-ref'
  | 'rev-list'
  | 'merge-base'
  | 'diff'
  | 'ls-tree'
  | 'ls-files'
  | 'cat-file'
  | 'version'

const ALLOWED_SUBCOMMANDS: ReadonlySet<string> = new Set<GitSubcommand>([
  'rev-parse',
  'status',
  'for-each-ref',
  'rev-list',
  'merge-base',
  'diff',
  'ls-tree',
  'ls-files',
  'cat-file',
  'version'
])

/** Inherited from a parent shell or hook, these would point git at some other repository or index. */
const STRIPPED_ENV = ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_PREFIX', 'GIT_OBJECT_DIRECTORY']

const GLOBAL_ARGS = ['--no-pager', '-c', 'core.quotePath=false', '-c', 'color.ui=false']
const MAX_CONCURRENT = 4
export const DEFAULT_GIT_TIMEOUT_MS = 15_000
const DEFAULT_MAX_BYTES = 16 * 1024 * 1024

export interface GitRunOptions {
  cwd: string
  timeoutMs?: number
  maxBytes?: number
}

export interface GitRunResult {
  ok: boolean
  stdout: Buffer
  stderr: string
  exitCode: number
  timedOut: boolean
  truncated: boolean
  /** git itself could not be started. */
  spawnFailed: boolean
}

let running = 0
const waiting: Array<() => void> = []

async function acquireSlot(): Promise<void> {
  if (running < MAX_CONCURRENT) {
    running += 1
    return
  }
  await new Promise<void>((resolve) => waiting.push(resolve))
}

function releaseSlot(): void {
  const next = waiting.shift()
  if (next) next()
  else running -= 1
}

function gitEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env }
  for (const key of STRIPPED_ENV) delete env[key]
  env.GIT_OPTIONAL_LOCKS = '0'
  env.GIT_LITERAL_PATHSPECS = '1'
  env.GIT_TERMINAL_PROMPT = '0'
  env.LC_ALL = 'C'
  return env
}

// Never rejects: a spawn failure, a timeout or an oversized output all settle to a typed result.
export async function runGit(subcommand: GitSubcommand, args: readonly string[], options: GitRunOptions): Promise<GitRunResult> {
  if (!ALLOWED_SUBCOMMANDS.has(subcommand)) throw new Error(`git ${subcommand} is not allowed`)
  await acquireSlot()
  try {
    return await spawnGit([...GLOBAL_ARGS, subcommand, ...args], options)
  } finally {
    releaseSlot()
  }
}

function spawnGit(argv: string[], options: GitRunOptions): Promise<GitRunResult> {
  const maxBytes = options.maxBytes ?? DEFAULT_MAX_BYTES
  return new Promise((resolve) => {
    let child: ReturnType<typeof spawn>
    try {
      child = spawn('git', argv, { cwd: options.cwd, shell: false, env: gitEnv(), stdio: ['ignore', 'pipe', 'pipe'] })
    } catch (err) {
      resolve(failure(err instanceof Error ? err.message : String(err)))
      return
    }

    const chunks: Buffer[] = []
    let size = 0
    let stderr = ''
    let truncated = false
    let timedOut = false
    let settled = false

    const finish = (exitCode: number, spawnFailed = false): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      const stdout = Buffer.concat(chunks, Math.min(size, maxBytes))
      resolve({ ok: exitCode === 0 && !timedOut, stdout, stderr, exitCode, timedOut, truncated, spawnFailed })
    }

    const timer = setTimeout(() => {
      timedOut = true
      child.kill()
      finish(-1)
    }, options.timeoutMs ?? DEFAULT_GIT_TIMEOUT_MS)

    child.stdout?.on('data', (chunk: Buffer) => {
      if (truncated) return
      const room = maxBytes - size
      if (chunk.length > room) {
        chunks.push(chunk.subarray(0, room))
        size = maxBytes
        truncated = true
        child.kill()
        return
      }
      chunks.push(chunk)
      size += chunk.length
    })
    child.stderr?.on('data', (chunk: Buffer) => {
      if (stderr.length < 4096) stderr += chunk.toString('utf-8')
    })
    child.on('error', (err) => {
      stderr = err.message
      finish(-1, true)
    })
    // A capped read kills git on purpose; what was read so far is still a usable, flagged-partial result.
    child.on('close', (code) => finish(truncated ? 0 : (code ?? -1)))
  })
}

function failure(message: string): GitRunResult {
  return { ok: false, stdout: Buffer.alloc(0), stderr: message, exitCode: -1, timedOut: false, truncated: false, spawnFailed: true }
}
