import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import {
  dayAndTime, duration, howItEnded, longDuration, lookBadge, lookWords, needInBar, openWhere, openWhereInBar, openWhereOnWall,
  shortPath, workText
} from '../../src/shared/bots/botText'
import { allDid, DID, WITHOUT_WORDS } from '../../src/shared/bots/did'
import { countedText, doingOf, madeBy, placeInRun, stepOf, type DoingFacts } from '../../src/shared/bots/steps'
import type { BotLink } from '../../src/shared/ipc'
import { aBotsRun, DAY, HOUR, MINUTE, REPO_ROOT, SECOND } from './fixtures'
import type { Definition } from './runner'

const BERLIN = 'Europe/Berlin'

function link(over: Partial<BotLink>): BotLink {
  return { kind: 'feature', epic: 'store-ops', title: null, epicTitle: 'Store Ops', here: true, inBranch: true, ...over }
}

function doing(over: Partial<DoingFacts>): string {
  return doingOf({ look: 'working', run: undefined, index: undefined, making: null, helpers: [], lastActivity: '', did: [], ...over })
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
      const looks = ['working', 'waiting', 'finished', 'resting', 'not-connected', 'stopped'] as const
      assert.deepEqual([...looks.map(lookBadge), lookBadge('ended')],
        ['Working', 'Waiting', 'Finished', 'Resting', 'Not connected', 'Stopped', 'Ended'])
      assert.deepEqual(looks.map(lookWords), ['working', 'waiting for you', 'finished', 'resting', 'not connected', 'stopped unexpectedly'])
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
    ['[R7-T17] what a planner writes is told by its helper agent', () => {
      const types = ['feature-creator', 'rd-writer', 'plan-writer', 'cfab:plan-writer']
      assert.deepEqual(types.map((type) => stepOf('planner', madeBy([type]))), ['frd', 'rd', 'plan', 'plan'])
      assert.deepEqual([madeBy(['rd-writer', 'Explore']), madeBy(['constructor']), madeBy([])], ['rd', null, null])
    }],
    ['[R7-T18] without a helper agent the first missing document is the step', () => {
      const has = [[false, false, false], [true, false, false], [true, true, false], [true, true, true]]
      assert.deepEqual(has.map(([hasFrd, hasRd, hasPlan]) => stepOf('planner', null, { hasFrd, hasRd, hasPlan })), ['frd', 'rd', 'plan', null])
      assert.equal(stepOf('planner', null), null)
    }],
    ['[R7-T19] every other job has its own step', () => {
      assert.deepEqual((['factory', 'review', 'knowledge', 'index', null] as const).map((job) => stepOf(job, null)),
        ['factory', 'review', 'document', 'index', null])
    }],
    ['[R7-T20] what a factory bot does is the requirement or the test case it is at', () => {
      const requirements = Array.from({ length: 12 }, (_, at) => ({ id: at + 1, title: at === 6 ? 'Cart totals' : `r${at}`, status: at < 6 ? 'complete' as const : 'pending' as const }))
      const at = [
        placeInRun({ phase: 'executing', requirements, test_cases: null }),
        placeInRun({ phase: 'testing', requirements, test_cases: { at: 3, total: 8 } }),
        placeInRun({ phase: 'qc', requirements, test_cases: null }),
        placeInRun({ phase: 'executing', requirements: requirements.map((each) => ({ ...each, title: '' })), test_cases: null }),
        placeInRun({ phase: 'executing', requirements: [], test_cases: null })
      ]
      assert.deepEqual(at, ['Requirement 7 of 12: Cart totals', 'Test case 3 of 8', null, 'Requirement 7 of 12', null])
      assert.equal(doing({ run: aBotsRun({ at: at[0] }) }), at[0])
    }],
    ['[R7-T21] what an index bot does is its count', () => {
      assert.equal(doing({ index: { mapped: 34, total: 52, reason: null } }), '34 of 52 folders mapped')
      assert.equal(countedText({ mapped: 3, total: null, reason: null }), null)
      assert.equal(countedText({ mapped: 0, total: 0, reason: null }), null)
    }],
    ['[R7-T22] the first source that is known gives the line', () => {
      const helpers = (title: string): DoingFacts['helpers'] => [{ id: 'h-1', title, since: 1 }]
      const lastActivity = 'stock-alerts.md changed'
      assert.deepEqual([
        doing({ making: 'rd', helpers: helpers('Draft'), lastActivity }), doing({ helpers: helpers('Reads the cart code'), lastActivity }), doing({ lastActivity }),
        doing({ run: aBotsRun({ at: 'Requirement 1 of 2' }), helpers: helpers('Draft') }), doing({ helpers: [...helpers('Draft'), ...helpers('')] })
      ], ['Writing the RD', 'Reads the cart code', lastActivity, 'Requirement 1 of 2', 'Draft'])
    }],
    ['[R7-T24] what a bot did last is said in words', () => {
      const verbs = ['create-feature', 'refine-frd', 'create-rd', 'refine-rd', 'create-plan', 'refine-plan', 'run', 'record-sign-off', 'mark-hand-off-handled']
      assert.deepEqual(verbs.map((verb) => doing({ look: 'resting', did: [verb] })), [
        'Wrote the FRD', 'Wrote the FRD', 'Wrote the RD', 'Wrote the RD', 'Wrote the plan', 'Wrote the plan', 'Built it', 'Reviewed it',
        "Handled the review's follow-up"
      ])
      assert.deepEqual([doing({ look: 'resting', did: ['create-rd', 'status-set'] }), doing({ look: 'resting' })], ['Wrote the RD', ''])
    }],
    ['[R7-T25] an RD and its plan are said together', () => {
      assert.equal(doing({ look: 'resting', did: ['create-rd', 'create-plan'] }), 'Wrote the RD and plan')
      assert.deepEqual(allDid(['create-rd', 'refine-rd', 'status-set', 'create-plan']), ['Wrote the RD', 'Wrote the plan'])
    }],
    ['[R7-T26] a finished run is what a factory bot did last', () => {
      for (const status of ['completed', 'completed_with_findings'] as const) {
        assert.equal(doing({ look: 'resting', run: aBotsRun({ status }), did: ['run'] }), 'Finished the run')
      }
      assert.equal(doing({ look: 'resting', run: aBotsRun({ status: 'failed' }), did: ['run'] }), 'Built it')
    }],
    ['[R7-T27] every verb of the runtime has words or is named as having none', () => {
      const isKnownOnce = (verb: string): boolean => Object.hasOwn(DID, verb) !== WITHOUT_WORDS.includes(verb)
      const table = readFileSync(join(REPO_ROOT, 'cfab/deploy/sessions/cfab_sessions/work.py'), 'utf8')
      const verbs = [...table.matchAll(/^_fill\("\w+", "\w+", ([^)]*)\)/gm)].flatMap(([, given]) => {
        const texts = [...given.replace(/"\s*\n\s*"/g, '').matchAll(/"([^"]*)"/g)].map(([, text]) => text)
        return texts[0].split(' ').filter(Boolean).map((name) => (texts[1] ? `${texts[1]} ${name}` : name))
      })
      assert.ok(verbs.length > 50 && verbs.includes('system add') && verbs.includes('mark-hand-off-handled'), String(verbs.length))
      assert.deepEqual(verbs.filter((verb) => !isKnownOnce(verb)), [])
      assert.deepEqual([...Object.keys(DID), ...WITHOUT_WORDS].filter((verb) => verb !== 'run' && !verbs.includes(verb)), [])
      assert.equal(isKnownOnce('paint-epic'), false)
    }],
    ['an end with a cause nobody knows still has words', () => {
      const end = { at: 0, cause: 'later', exitCode: null, signal: null }
      assert.equal(howItEnded({ ...end, how: 'ended' }), 'it ended')
      assert.equal(howItEnded({ ...end, how: 'unexpected' }), 'it stopped')
    }]
  ]
}
