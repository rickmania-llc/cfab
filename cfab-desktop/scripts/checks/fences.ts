import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { makeThrowawayAccount, reasonToStop } from '../throwawayAccount'
import type { Definition } from './runner'

const HOME = '/home/ann'
const FENCED = {
  HOME: '/tmp/cfab-h1',
  XDG_STATE_HOME: '/tmp/cfab-h1/s',
  XDG_DATA_HOME: '/tmp/cfab-h1/d',
  XDG_CONFIG_HOME: '/tmp/cfab-h1/c',
  XDG_RUNTIME_DIR: '/tmp/cfab-h1/r'
}

export function fenceChecks(): Definition[] {
  return [
    ['[R2-T1] the guard lets a harness start whose places all lie in its own temporary folder', () => {
      assert.equal(reasonToStop(FENCED, HOME), null)
    }],
    ['[R2-T2] the guard stops a harness with a place below the real home, even when HOME points elsewhere', () => {
      assert.match(reasonToStop({ ...FENCED, XDG_STATE_HOME: '/home/ann/.local/state' }, HOME) ?? '', /\/home\/ann\/\.local\/state/)
      assert.match(reasonToStop(FENCED, HOME, ['/home/ann']) ?? '', /\/home\/ann/)
    }],
    ['[R2-T3] the guard does not take a neighbouring folder for the real home', () => {
      assert.equal(reasonToStop({ ...FENCED, XDG_STATE_HOME: '/home/annex/tmp/state' }, HOME), null)
    }],
    ['[R2-T4] the guard stops for each session variable that is still passed on', () => {
      for (const name of ['CFAB_SESSION_ID', 'CLAUDE_CODE_SESSION_ID', 'ANTIGRAVITY_CONVERSATION_ID']) {
        assert.ok(reasonToStop({ ...FENCED, [name]: 'abc' }, HOME)?.includes(name), name)
      }
    }],
    ['[R2-T5] the throwaway environment inherits nothing from the process that runs the harness', () => {
      const before = { CFAB_DIR: process.env.CFAB_DIR, SENTINEL_FOR_TEST: process.env.SENTINEL_FOR_TEST }
      Object.assign(process.env, { CFAB_DIR: '/real/store', SENTINEL_FOR_TEST: '1' })
      const account = makeThrowawayAccount()
      try {
        assert.equal(account.env.CFAB_DIR, undefined)
        assert.equal(account.env.SENTINEL_FOR_TEST, undefined)
        for (const name of ['HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_RUNTIME_DIR']) {
          assert.ok(account.env[name]?.startsWith(`${account.root}/`), name)
        }
      } finally {
        account.remove()
        for (const [name, value] of Object.entries(before)) {
          if (value === undefined) delete process.env[name]
          else process.env[name] = value
        }
      }
      assert.equal(existsSync(account.root), false)
    }]
  ]
}
