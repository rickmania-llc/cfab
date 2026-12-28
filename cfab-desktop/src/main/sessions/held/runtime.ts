// Whether this account can hold a new session, and the line that starts one.

import { accessSync, constants, existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { AgentClient, AgentLaunchAttachment } from '../../../shared/agentLaunch'
import { HELPER_LEAST_VERSION } from './limits'
import { resolvePlaces, type Account } from './places'

export interface HeldRuntime {
  interpreter: string
  /** The entry of the runtime files. */
  entry: string
}

export type CanHold = { runtime: HeldRuntime; reason: null } | { runtime: null; reason: string }

function firstLine(path: string): string {
  try {
    return readFileSync(path, 'utf8').split('\n')[0].trim()
  } catch {
    return ''
  }
}

function mayUse(path: string, mode: number): boolean {
  try {
    accessSync(path, mode)
    return true
  } catch {
    return false
  }
}

/** A development version is `0.0.0` with something behind it, and always counts as new enough. */
function isNewEnough(version: string): boolean {
  const numbers = /^(\d+)\.(\d+)\.(\d+)/.exec(version)?.slice(1).map(Number)
  if (!numbers) return false
  if (numbers.every((number) => number === 0)) return true
  const at = numbers.findIndex((number, index) => number !== HELPER_LEAST_VERSION[index])
  return at < 0 || numbers[at] > HELPER_LEAST_VERSION[at]
}

export function isSwitchedOff(account: Account): boolean {
  return existsSync(resolvePlaces(account).off) || account.env.CFAB_SESSIONS === 'off'
}

/** Asked before each start, because setup and the switch can change at any time. */
export function canHold(platform: string, client: AgentClient, account: Account): CanHold {
  const no = (reason: string): CanHold => ({ runtime: null, reason })
  if (platform !== 'linux') return no('sessions are held only on Linux')
  if (client === 'codex') return no('Codex has no held sessions')
  const { data, off } = resolvePlaces(account)
  if (existsSync(off)) return no('sessions are off')
  if (account.env.CFAB_SESSIONS === 'off') return no('CFAB_SESSIONS is off in the environment of this app')
  const entry = join(data, 'run.py')
  if (!mayUse(entry, constants.R_OK)) return no('the session helper is not set up')
  const interpreter = firstLine(join(data, 'interpreter'))
  if (!interpreter.startsWith('/') || !mayUse(interpreter, constants.X_OK)) return no('the Python of the session helper cannot be run')
  if (!isNewEnough(firstLine(join(data, 'version')))) return no(`the session helper is older than ${HELPER_LEAST_VERSION.join('.')}`)
  return { runtime: { interpreter, entry }, reason: null }
}

/** A link cannot name a quest, so that is registered as its epic. */
function workOptions(work: AgentLaunchAttachment | undefined): string[] {
  if (!work) return []
  return work.type === 'quest' ? ['--epic', work.ref.split('/')[0]] : [`--${work.type}`, work.ref]
}

/** The agent goes in by its own name: the launcher knows an agent by that, not by the file it was found in. */
export function heldStartLine(
  { interpreter, entry }: HeldRuntime,
  start: { job: string; work?: AgentLaunchAttachment; client: AgentClient; argv: string[] }
): string[] {
  return [interpreter, '-I', '-S', entry, 'start', '--register', start.job, ...workOptions(start.work), start.client, ...start.argv]
}
