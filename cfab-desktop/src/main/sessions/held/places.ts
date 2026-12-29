// Where the session helper keeps its files, by the rules of the runtime's `places.py`. Creates nothing.

import { lstatSync, statSync, type Stats } from 'node:fs'
import { join, resolve } from 'node:path'

export interface Account {
  env: Record<string, string | undefined>
  uid: number
  /** The home folder when `HOME` says nothing. */
  home?: string
  /** The system's per-user runtime folders. */
  systemRuntimeRoot?: string
}

export interface Places {
  data: string
  state: string
  runtime: string
  config: string
  records: string
  off: string
}

const SYSTEM_RUNTIME_ROOT = '/run/user'

export function homeOf(account: Account): string {
  return account.env.HOME || account.home || '/'
}

/** Where setup puts the skill for the first index in Antigravity's plugin. */
export function agyIndexSkill(account: Account): string {
  return join(homeOf(account), '.gemini/config/plugins/cfab/skills/cfab-index/SKILL.md')
}

function modeOf(found: Stats): number {
  return found.mode & 0o7777
}

function isPrivateFolder(path: string, uid: number): boolean {
  try {
    const found = statSync(path)
    return found.isDirectory() && found.uid === uid && modeOf(found) === 0o700
  } catch {
    return false
  }
}

export function resolvePlaces(account: Account): Places {
  const { env, uid } = account
  const base = (name: string, fallback: string): string => env[name] || join(homeOf(account), fallback)
  const state = join(base('XDG_STATE_HOME', '.local/state'), 'cfab', 'sessions')
  const config = join(base('XDG_CONFIG_HOME', '.config'), 'cfab')
  const root = [env.XDG_RUNTIME_DIR, join(account.systemRuntimeRoot ?? SYSTEM_RUNTIME_ROOT, String(uid))]
    .find((path): path is string => Boolean(path) && isPrivateFolder(path as string, uid))
  return {
    data: join(base('XDG_DATA_HOME', '.local/share'), 'cfab', 'sessions'),
    state,
    runtime: root ? join(root, 'cfab', 'sessions') : join(state, 'live'),
    config,
    records: join(state, 'records'),
    off: join(config, 'sessions.off')
  }
}

/** What is wrong with a session folder, or null for a private or a missing one. */
export function privacyFault(path: string, uid: number): string | null {
  let found: Stats
  try {
    found = lstatSync(path)
  } catch (error) {
    const code = (error as NodeJS.ErrnoException).code
    return code === 'ENOENT' ? null : `cannot be read (${code})`
  }
  if (found.isSymbolicLink()) return 'is a symbolic link'
  if (!found.isDirectory()) return 'is not a directory'
  if (found.uid !== uid) return 'belongs to another user'
  return modeOf(found) & 0o077 ? 'is open to other users' : null
}

/** Compares stores as they are configured: the default one is a link that leads elsewhere after a branch switch. */
export function isSameStore(one: string, other: string): boolean {
  return resolve(one) === resolve(other)
}
