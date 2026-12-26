// The node-pty spawn discipline (RD d6-session-core R1/R8) -- the ONE place
// this feature calls `node-pty`'s `spawn()`. `SessionRegistry.ts` is the
// only caller; no other main-process module ever imports `node-pty`
// directly (the "sole owner" acceptance criterion).
//
// Corrects the `terminal_service.py` port's anti-patterns this RD retires:
// `encoding:null` (bytes stay bytes -- `pty.onData` yields a `Buffer`, never
// a decoded string the port's `_read_nonblocking` produced per-4096-byte
// chunk) and a real TUI environment (`name:'xterm-256color'`, initial
// `cols`/`rows`, `cwd`, `env`) so Claude Code renders at full fidelity.

import { spawn as spawnPty, type IPty } from 'node-pty'
import type { SessionAgentType } from '../../shared/ipc'
import { getCliExecutable, sessionEnvironment } from '../cli/cliPath'

/** Initial pty geometry -- the caller resizes via `sessions.resize` once a real viewport exists (xterm's own "fit on mount" pattern); the RD's spawn-args table has no cols/rows field, so these are not caller-configurable at spawn time. */
const INITIAL_COLS = 80
const INITIAL_ROWS = 24

export interface SpawnSessionPtyOptions {
  agentType: SessionAgentType
  /** Always resolved by the caller (`SessionRegistry`, defaulting to `homedir()`) before reaching here, so `SessionInfo.cwd` and the pty's actual `cwd` can never disagree. */
  cwd: string
  /** The `Settings.claudeArgs` raw string -- tokenized here, appended to `claude` launches only (a plain `shell` session never receives it). */
  claudeArgs?: string
  /** Main-validated D:19 command. Ignored for shell sessions. */
  launchCommand?: { file: string; args: string[] }
}

/**
 * Quote-aware tokenizer for the user's `claudeArgs` setting. There is no
 * shell between us and the binary (node-pty execs `claude` directly), so
 * splitting is our job: single/double quotes group, everything else splits
 * on whitespace. No escape sequences -- quotes cover the realistic cases
 * (paths with spaces) without inviting shell-grammar ambiguity.
 */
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
 * Resolves the file+args to launch for a given `agentType` (RD R1's
 * "agent type (planner/knowledge/factory/shell)"). The RD does not spell
 * out a binary-selection table explicitly; this is the RD-consistent
 * inference: `shell` launches the user's own shell (a bare terminal, the
 * capability the port never had), the three Claude-Code-driving types all
 * launch the `claude` binary itself -- the actual `/cfab-planner`/
 * `/cfab-knowledge`/`/cfab-factory` invocation is the caller-supplied
 * `stagedCommand` (R8), typed at the Claude Code prompt, not baked in here.
 *
 * Claude launches append the user's `claudeArgs` setting. This supersedes
 * the original hard refusal of `--dangerously-skip-permissions` (the port's
 * `CLAUDE_COMMAND`): the flag is now reachable, but only as an explicit
 * user-configured value -- the shipped default is still no args, so normal
 * Claude Code permission prompts apply out of the box.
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

/**
 * Spawns a `node-pty` session with `encoding:null` (RD R1) -- `pty.onData`
 * yields a `Buffer`, never a decoded string. `name:'xterm-256color'` gives
 * node-pty's own `$TERM` plumbing (its `name` option IS the `$TERM` value,
 * per its typings -- no redundant manual env var needed).
 */
export function spawnSessionPty(options: SpawnSessionPtyOptions): IPty {
  const { file, args } =
    options.agentType !== 'shell' && options.launchCommand
      ? options.launchCommand
      : resolveLaunchCommand(options.agentType, options.claudeArgs)
  return spawnPty(file, args, {
    name: 'xterm-256color',
    cols: INITIAL_COLS,
    rows: INITIAL_ROWS,
    cwd: options.cwd,
    env: sessionEnvironment(getCliExecutable(), { ...process.env }),
    encoding: null
  })
}
