/** A made-up account for the session harnesses, and the guard that stops one that could reach the real account. */

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir, userInfo } from 'node:os'
import { isAbsolute, join, relative, resolve } from 'node:path'

export type Environment = Record<string, string | undefined>

export interface ThrowawayAccount {
  root: string
  env: Environment
  /** A made-up process folder, in place of `/proc`. */
  proc: string
  remove(): void
}

const PLACE_VARIABLES = ['HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_RUNTIME_DIR', 'CFAB_DIR', 'CLAUDE_CONFIG_DIR']
const SESSION_VARIABLES = ['CFAB_SESSION_ID', 'CLAUDE_CODE_SESSION_ID', 'ANTIGRAVITY_CONVERSATION_ID']

/** The account's own entry, because `homedir()` follows `HOME`. */
export function realHome(): string {
  return userInfo().homedir
}

/** Why a harness must not start, or null. */
export function reasonToStop(env: Environment, home: string, places: string[] = []): string | null {
  const named = PLACE_VARIABLES.flatMap((name) => (env[name] ? [env[name]] : []))
  for (const place of [...named, ...places]) {
    const below = relative(resolve(home), resolve(place))
    if (below === '' || !(below === '..' || below.startsWith('../') || isAbsolute(below))) {
      return `${place} lies in the real home folder`
    }
  }
  const variable = SESSION_VARIABLES.find((name) => env[name] !== undefined)
  return variable ? `${variable} is still in the environment` : null
}

/** Short names, because a socket's path may have only about a hundred bytes. */
export function makeThrowawayAccount(): ThrowawayAccount {
  const root = mkdtempSync(join(tmpdir(), 'cfab-h'))
  const env: Environment = {
    HOME: join(root, 'h'),
    XDG_STATE_HOME: join(root, 's'),
    XDG_DATA_HOME: join(root, 'd'),
    XDG_CONFIG_HOME: join(root, 'c'),
    XDG_RUNTIME_DIR: join(root, 'r'),
    PATH: '/usr/bin:/bin'
  }
  for (const name of ['HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_RUNTIME_DIR']) {
    mkdirSync(env[name] as string, { mode: 0o700 })
  }
  const proc = join(root, 'p')
  mkdirSync(join(proc, 'sys/kernel/random'), { recursive: true })
  writeFileSync(join(proc, 'sys/kernel/random/boot_id'), 'boot-a\n')
  return { root, env, proc, remove: () => rmSync(root, { recursive: true, force: true }) }
}

/** Called before the first check; a harness that could touch the real account ends here. */
export function guardHarness(account: ThrowawayAccount): void {
  const reason = reasonToStop(account.env, realHome(), [account.root, account.proc])
  if (reason === null) return
  account.remove()
  console.error(`harness stopped before its first check: ${reason}`)
  process.exit(1)
}

export interface MadeUpProcess {
  pid: number
  parent?: number
  start?: number
  state?: string
  name?: string
  exe?: string
  argv?: string[]
  memoryKb?: number
  /** Its share cannot be read then, only this. */
  residentKb?: number
}
