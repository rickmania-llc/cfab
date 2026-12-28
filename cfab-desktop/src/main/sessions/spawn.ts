// The one place that spawns a pty. `encoding: null` keeps output as bytes, so no chunk boundary can split a
// multi-byte character.

import { spawn as spawnPty, type IPty } from 'node-pty'
import type { SessionAgentType } from '../../shared/ipc'
import { getCliExecutable, startedSessionEnvironment } from '../cli/cliPath'

/** For a start without a view; a view resizes the pty once it has a real viewport. */
const INITIAL_COLS = 80
const INITIAL_ROWS = 24

export interface SpawnSessionPtyOptions {
  agentType: SessionAgentType
  /** Resolved by the caller, so `SessionInfo.cwd` and the pty's cwd cannot disagree. */
  cwd: string
  /** The raw `Settings.claudeArgs` string, used for `claude` launches only. */
  claudeArgs?: string
  /** A command the main process has already validated. Ignored for shell sessions. */
  launchCommand?: { file: string; args: string[] }
  /** The data folder named in Settings, or null for the usual one. */
  store: string | null
  size?: { cols: number; rows: number }
  /** A stand-in, where no process may be started. */
  start?: StartTerminal
}

export type StartTerminal = typeof spawnPty

/** No shell sits between us and the binary, so arguments are split here: quotes group, and there are no escapes. */
export function tokenizeClaudeArgs(raw: string): string[] {
  const tokens: string[] = []
  let current = ''
  let quote: '"' | "'" | null = null
  let inToken = false
  for (const ch of raw) {
    if (quote) {
      if (ch === quote) quote = null
      else current += ch
    } else if (ch === '"' || ch === "'") {
      quote = ch
      inToken = true
    } else if (/\s/.test(ch)) {
      if (inToken) tokens.push(current)
      current = ''
      inToken = false
    } else {
      current += ch
      inToken = true
    }
  }
  if (inToken) tokens.push(current)
  return tokens
}

/**
 * Used when no launch command is given: `shell` runs the user's shell, every other type runs `claude` with the
 * user's `claudeArgs`. That setting is empty by default, so the normal permission prompts apply.
 */
function resolveLaunchCommand(
  agentType: SessionAgentType,
  claudeArgs: string | undefined
): { file: string; args: string[] } {
  if (agentType === 'shell') {
    const shell = process.env.SHELL || (process.platform === 'win32' ? 'powershell.exe' : '/bin/bash')
    return { file: shell, args: [] }
  }
  return { file: 'claude', args: claudeArgs ? tokenizeClaudeArgs(claudeArgs) : [] }
}

/** node-pty's `name` option is the `$TERM` value. */
export function spawnSessionPty(options: SpawnSessionPtyOptions): IPty {
  const { file, args } =
    options.agentType !== 'shell' && options.launchCommand
      ? options.launchCommand
      : resolveLaunchCommand(options.agentType, options.claudeArgs)
  const start: StartTerminal = options.start ?? ((...given) => spawnPty(...given))
  return start(file, args, {
    name: 'xterm-256color',
    cols: options.size?.cols ?? INITIAL_COLS,
    rows: options.size?.rows ?? INITIAL_ROWS,
    cwd: options.cwd,
    env: startedSessionEnvironment(getCliExecutable(), process.env, options.store),
    encoding: null
  })
}
