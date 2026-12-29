import assert from 'node:assert/strict'
import {
  botsForFeature, botsHere, botsInRow, botsOn, entityOfLink, facesOf, isBeingUpdated, whyNoDelete, type Work
} from '../../src/shared/bots/botWork'
import type { BotLink, SessionInfo } from '../../src/shared/ipc'
import type { Feature } from '../../src/shared/types/planning'
import { aBot, T0 } from './fixtures'
import type { Definition } from './runner'

const EPIC = 'store-ops'
const FEATURE: Work = { kind: 'feature', epic: EPIC, feature: 'stock-alerts' }
const THE_EPIC: Work = { kind: 'epic', epic: EPIC }

const on = (link: Partial<BotLink> & Pick<BotLink, 'kind'>): BotLink => ({ title: null, epicTitle: null, here: true, inBranch: true, ...link })
const ON_EPIC = on({ kind: 'epic', epic: EPIC })
const ON_FEATURE = on({ kind: 'feature', epic: EPIC, feature: 'stock-alerts' })
const ON_ROADMAP = on({ kind: 'roadmap', epic: EPIC, roadmap: 'launch' })
const ON_PROJECT = on({ kind: 'project', project: 'storefront' })
const ON_RUN = on({ kind: 'run', runId: 'r1' })

const bot = (id: string, link: BotLink | undefined, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, link, ...over })
const ids = (bots: readonly SessionInfo[]): string[] => bots.map(({ id }) => id)
const some = (count: number): SessionInfo[] => Array.from({ length: count }, (_, index) => bot(`b${index}`, ON_FEATURE, { place: T0 + index }))
const FRESH: Pick<Feature, 'slug' | 'type' | 'status' | 'plans' | 'factory_runs'> = { slug: 'stock-alerts', type: 'standard', status: 'draft', plans: [], factory_runs: [] }

export function workChecks(): Definition[] {
  return [
    ['[R3-T1] each piece of work has the bots that are linked to it', () => {
      const bots = [bot('e', ON_EPIC), bot('f', ON_FEATURE), bot('m', ON_ROADMAP), bot('p', ON_PROJECT), bot('r', ON_RUN)]
      const works: Work[] = [FEATURE, { kind: 'roadmap', epic: EPIC, roadmap: 'launch' }, { kind: 'project', project: 'storefront' }, { kind: 'run', runId: 'r1', sessionId: null }]
      assert.deepEqual(works.map((work) => ids(botsOn(bots, work))), [['f'], ['m'], ['p'], ['r']])
    }],
    ['[R3-T2] an epic has the bots on everything in it', () => {
      const bots = [
        bot('1', ON_EPIC), bot('2', ON_FEATURE), bot('3', ON_ROADMAP), bot('4', { ...ON_RUN, epic: EPIC, feature: 'stock-alerts' }),
        bot('5', on({ kind: 'epic', epic: 'checkout-v2' }))
      ]
      assert.deepEqual(ids(botsOn(bots, THE_EPIC)), ['1', '2', '3', '4'])
    }],
    ['[R3-T3] a run also has the bot that it names itself', () => {
      const bots = [bot('A', ON_FEATURE), bot('B', ON_RUN), bot('C', ON_FEATURE)]
      assert.deepEqual(ids(botsOn(bots, { kind: 'run', runId: 'r1', sessionId: 'A' })), ['A', 'B'])
    }],
    ['[R3-T4] the same names in another place are other work', () => {
      const bots = [bot('1', { ...ON_FEATURE, epic: 'checkout-v2' }), bot('2', { ...ON_FEATURE, here: false })]
      assert.deepEqual(botsOn(bots, FEATURE), [])
      assert.equal(botsOn([...bots, bot('3', ON_FEATURE)], FEATURE).length, 1)
    }],
    ['[R3-T5] bots that ended normally are not on the work', () => {
      const bots = [
        bot('1', ON_FEATURE, { look: 'ended', state: 'exited' }), bot('2', ON_FEATURE, { look: 'not-connected', hold: 'none' }),
        bot('3', ON_FEATURE, { look: 'stopped', state: 'exited', need: null })
      ]
      assert.deepEqual(ids(botsOn(bots, FEATURE)), ['2', '3'])
    }],
    ['[R3-T6] the bots that need the user come first', () => {
      const bots = [
        bot('C', ON_FEATURE, { place: T0 + 2, look: 'waiting', need: 'question' }), bot('B', ON_FEATURE, { place: T0 + 1, look: 'working' }),
        bot('A', ON_FEATURE, { place: T0 })
      ]
      assert.deepEqual(ids(botsOn(bots, FEATURE)), ['C', 'A', 'B'])
    }],
    ['[R3-T7] a row shows three faces and then a number', () => {
      assert.deepEqual([3, 4, 5].map((count) => { const { faces, more } = facesOf(some(count), 3); return [faces.length, more] }), [[3, null], [3, '+1'], [3, '+2']])
    }],
    ['[R3-T8] the head of an epic shows six faces, a number and how many are here', () => {
      assert.deepEqual([1, 6, 8].map((count) => { const { faces, more } = facesOf(some(count), 6); return [faces.length, more, botsHere(count)] }),
        [[1, null, '1 bot here'], [6, null, '6 bots here'], [6, '+2', '8 bots here']])
    }],
    ['[R3-T9] an open epic shows only the bots on itself', () => {
      const bots = [bot('1', ON_EPIC), bot('2', ON_FEATURE), bot('3', { ...ON_FEATURE, feature: 'price-tags' })]
      assert.deepEqual([false, true].map((isOpen) => ids(botsInRow(bots, EPIC, isOpen))), [['1', '2', '3'], ['1']])
    }],
    ['[R3-T10] a project is being updated only while a knowledge or index bot works on it', () => {
      const at = (project: string, job: SessionInfo['job'], look: SessionInfo['look']): SessionInfo => bot(project, on({ kind: 'project', project }), { job, look, agentType: job ?? 'agent' })
      const bots = [at('a', 'knowledge', 'working'), at('b', 'index', 'working'), at('c', 'knowledge', 'resting'), at('d', 'planner', 'working')]
      assert.deepEqual(['a', 'b', 'c', 'd'].map((project) => isBeingUpdated(bots, project)), [true, true, false, false])
    }],
    ['[R3-T11] an epic cannot be deleted while a bot runs on it', () => {
      const HINT = 'End the bots on this epic first'
      const bots = [
        bot('1', on({ kind: 'epic', epic: 'rests' })), bot('2', on({ kind: 'epic', epic: 'away' }), { look: 'not-connected', hold: 'none' }),
        bot('3', on({ kind: 'epic', epic: 'stopped' }), { look: 'stopped', state: 'exited', need: 'stopped-unexpectedly' })
      ]
      assert.deepEqual(['rests', 'away', 'stopped', 'empty'].map((epic) => whyNoDelete(bots, epic)), [HINT, HINT, null, null])
    }],
    ['[R3-T12] the work of a bot is a link only when it is here', () => {
      assert.deepEqual([ON_FEATURE, { ...ON_FEATURE, here: false }, undefined].map(entityOfLink),
        [{ entityType: 'feature', ref: { epic: EPIC, feature: 'stock-alerts' } }, null, null])
    }],
    ['[R3-T13] a planner that is sent from a feature gets the feature as its work', () => {
      const planner = botsForFeature(EPIC, FRESH).find(({ label }) => label === 'Planner')
      assert.deepEqual(planner?.request.attachment, { type: 'feature', ref: 'store-ops/stock-alerts' })
      assert.ok(planner?.request.intent.kind === 'workflow' && planner.request.intent.taskSuffix.includes('store-ops/stock-alerts'))
    }],
    ['[R3-T14] a job that the feature page would not offer cannot be chosen and says why', () => {
      const [planner, factory, review] = botsForFeature(EPIC, FRESH)
      assert.deepEqual([planner?.label, factory?.label, review?.label, planner?.reason], ['Planner', 'Factory', 'Review', null])
      assert.ok(factory.reason && review.reason)
      const plans = [{ slug: 'plan-1', executed: false }] as Feature['plans']
      assert.equal(botsForFeature(EPIC, { ...FRESH, status: 'complete', plans })[1].reason, null)
    }]
  ]
}
