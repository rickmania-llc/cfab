import assert from 'node:assert/strict'
import {
  dayAndTime, duration, howItEnded, longDuration, lookBadge, lookWords, needInBar, openWhere, openWhereInBar, openWhereOnWall,
  shortPath, workText
} from '../../src/shared/bots/botText'
import type { BotLink } from '../../src/shared/ipc'
import { DAY, HOUR, MINUTE, SECOND } from './fixtures'
import type { Definition } from './runner'

const BERLIN = 'Europe/Berlin'

function link(over: Partial<BotLink>): BotLink {
  return { kind: 'feature', epic: 'store-ops', title: null, epicTitle: 'Store Ops', here: true, ...over }
}

export function wordChecks(): Definition[] {
  return [
    ['[R2-T55] a length of time changes its unit exactly at the limit', () => {
      const lengths = [0, 59 * SECOND, 60 * SECOND, 59 * MINUTE + 59 * SECOND, HOUR, 23 * HOUR + 59 * MINUTE, DAY, 72 * HOUR]
      assert.deepEqual(lengths.map(duration), ['0 s', '59 s', '1 min', '59 min', '1 h', '23 h', '1 day', '3 days'])
    }],
    ['[R2-T56] a length of time below zero reads as no time', () => {
      assert.equal(duration(-5 * SECOND), '0 s')
    }],
    ['[R2-T57] the bottom line of an open bot has the smaller unit too', () => {
      assert.equal(longDuration(72 * MINUTE), '1 h 12 min')
      assert.deepEqual([longDuration(-1), longDuration(2 * HOUR), longDuration(26 * HOUR), longDuration(90 * SECOND)],
        ['0 s', '2 h', '1 day 2 h', '1 min 30 s'])
    }],
    ['[R2-T58] each look has its word as a badge and on a chip', () => {
      const looks = ['working', 'waiting', 'resting', 'not-connected', 'stopped'] as const
      assert.deepEqual([...looks.map(lookBadge), lookBadge('ended')],
        ['Working', 'Waiting', 'Resting', 'Not connected', 'Stopped', 'Ended'])
      assert.deepEqual(looks.map(lookWords), ['working', 'waiting for you', 'resting', 'not connected', 'stopped unexpectedly'])
    }],
    ['[R2-T59] each need has its words for the bars above a terminal', () => {
      assert.deepEqual((['permission', 'question', 'auth', 'stopped-turn', 'quiet'] as const).map(needInBar),
        ['Asks for permission', 'Asks a question', 'Asks you to sign in', 'Waiting for you', 'May be waiting for you'])
    }],
    ['[R2-T60] where a bot is open is said for one, for many and for none, in each place\'s own form', () => {
      assert.deepEqual([openWhere(1), openWhere(2), openWhere(0), openWhere(0, true)],
        ['open in 1 terminal', 'open in 2 terminals', 'not open anywhere', 'open in this app'])
      assert.deepEqual([openWhereOnWall(1), openWhereOnWall(0)], ['1 terminal', 'no window'])
      assert.deepEqual([openWhereInBar(1), openWhereInBar(0)], ['Also open in 1 terminal', 'Not open anywhere else'])
    }],
    ['[R2-T61] the work is named by epic and title, by a title alone, or by the folder', () => {
      const cwd = '/w/storefront'
      assert.deepEqual([
        workText({ cwd, link: link({ feature: 'stock-alerts', title: 'Stock Alerts' }) }),
        workText({ cwd, link: link({ kind: 'epic', title: 'Store Ops' }) }),
        workText({ cwd, link: link({ kind: 'project', epic: undefined, epicTitle: null, project: 'storefront', title: 'Storefront' }) }),
        workText({ cwd })
      ], ['Store Ops / Stock Alerts', 'Store Ops', 'Storefront', 'storefront'])
      assert.equal(workText({ cwd, link: link({ feature: 'stock-alerts' }) }), 'Store Ops / stock-alerts')
      assert.equal(workText({ cwd, link: link({ kind: 'run', epic: undefined, epicTitle: null, runId: '0a1b2c3d4e5f' }) }), '0a1b2c3d')
    }],
    ['[R2-T63] today and yesterday follow the given time zone around midnight', () => {
      const now = Date.parse('2026-12-27T07:00:00Z')
      assert.equal(dayAndTime(Date.parse('2026-12-26T23:30:00Z'), now, BERLIN), 'today, 00:30')
      assert.equal(dayAndTime(Date.parse('2026-12-26T22:59:00Z'), now, BERLIN), 'yesterday, 23:59')
    }],
    ['[R2-T64] yesterday is a day of the calendar, not 24 hours, when the clock changes', () => {
      const now = Date.parse('2026-10-26T00:10:00+01:00')
      assert.equal(dayAndTime(Date.parse('2026-10-25T00:05:00+02:00'), now, BERLIN), 'yesterday, 00:05')
    }],
    ['[R2-T65] an older day has the year only when it is not this one', () => {
      const now = Date.parse('2026-12-27T10:00:00Z')
      assert.equal(dayAndTime(Date.parse('2026-12-23T09:00:00Z'), now, 'UTC'), '23 December')
      assert.equal(dayAndTime(Date.parse('2025-12-23T09:00:00Z'), now, 'UTC'), '23 December 2025')
    }],
    ['[R2-T66] only a path below the home folder is shortened', () => {
      assert.deepEqual(['/home/ann/shop/storefront', '/home/ann', '/home/annex/storefront'].map((path) => shortPath(path, '/home/ann')),
        ['~/shop/storefront', '~', '/home/annex/storefront'])
    }],
    ['an end with a cause nobody knows still has words', () => {
      const end = { at: 0, cause: 'later', exitCode: null, signal: null }
      assert.equal(howItEnded({ ...end, how: 'ended' }), 'it ended')
      assert.equal(howItEnded({ ...end, how: 'unexpected' }), 'it stopped')
    }]
  ]
}
