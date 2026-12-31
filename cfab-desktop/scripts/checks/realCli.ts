import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { setCliExecutable } from '../../src/main/cli/cliPath'
import { realHome, type ThrowawayAccount } from '../throwawayAccount'
import { putFile } from './startLab'
import { DESKTOP_ROOT, REPO_ROOT } from './fixtures'

const CLI = join(REPO_ROOT, 'cfab/cfab-cli/.venv/bin/cfab')

export interface Answered {
  code: number | null
  answer: { ok: boolean; data?: unknown; error?: { code: string; message: string }; result?: { clean: boolean; issues: string[] } }
}

/** This repository's own `cfab` on a store made for the checks, with no place of the real account in its environment. */
export function cfab(account: ThrowawayAccount, store: string, words: string[], input?: string | Uint8Array): Answered {
  if (!existsSync(CLI)) throw new Error('there is no virtual environment in cfab/cfab-cli')
  // Python's own modules may be installed for the user, and are only read there.
  const env = { ...account.env, CFAB_DIR: store, CFAB_SESSIONS_RECORD: 'off', PYTHONUSERBASE: join(realHome(), '.local'), PYTHONDONTWRITEBYTECODE: '1' }
  const { status, stdout, stderr } = spawnSync(CLI, words, { env, input, encoding: 'utf8' })
  if (!stdout.trim()) throw new Error(`cfab ${words.join(' ')} gave no answer: ${stderr.trim().split('\n').at(-1)}`)
  return { code: status, answer: JSON.parse(stdout) as Answered['answer'] }
}

const stores = new Map<string, string>()

/** The store that `gen-fixture-store.ts` makes, once for each run of the harness. */
export function fixtureStore(account: ThrowawayAccount): string {
  const made = stores.get(account.root)
  if (made) return made
  const store = join(account.root, 'fixture-store')
  const { status, stderr } = spawnSync(join(DESKTOP_ROOT, 'node_modules/.bin/tsx'), ['scripts/gen-fixture-store.ts', '--out', store], {
    cwd: DESKTOP_ROOT, env: { ...account.env, PATH: process.env.PATH }, encoding: 'utf8'
  })
  if (status !== 0) throw new Error(`the fixture store was not made: ${stderr}`)
  stores.set(account.root, store)
  return store
}

/** Puts a script in the place of the app's `cfab` while *act* runs. It notes its arguments, input and environment. */
export async function withStandIn<T>(account: ThrowawayAccount, script: string, act: (noted: (name: string) => string) => Promise<T>): Promise<T> {
  const path = join(account.root, 'stand-in', 'cfab')
  putFile(path, `#!/bin/sh\nhere=$(dirname "$0")\n${script}\n`)
  chmodSync(path, 0o755)
  setCliExecutable({ executable: path, bundled: true })
  try {
    return await act((name) => readFileSync(join(account.root, 'stand-in', name), 'latin1'))
  } finally {
    setCliExecutable({ executable: 'cfab', bundled: false })
  }
}
