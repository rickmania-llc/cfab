import assert from 'node:assert/strict'
import { cardOf } from '../../src/shared/bots/botCard'
import { NO_EARLIER_BOTS, earlierText, jobWithStep, whyNoReopen } from '../../src/shared/bots/botText'
import { botsOn, botsOnCard, entityOfLink, rowsOfFeature, workTag, type Work } from '../../src/shared/bots/botWork'
import { botMenu } from '../../src/shared/bots/crew'
import { botOfCard, cardAfterClick, helperHeads, type OpenCard } from '../../src/shared/bots/smallCard'
import { changeWork, NO_WORK, searchWork, workChoices, type WorkSources } from '../../src/shared/bots/workChoice'
import type { BotLink, BotStep, SessionInfo } from '../../src/shared/ipc'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { aBot, DESKTOP_ROOT, T0 } from './fixtures'
import type { Definition } from './runner'

const ON: BotLink = { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts', title: 'Stock Alerts', epicTitle: 'Store Ops', here: true, inBranch: true }
const ALERTS: Work = { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts' }
const CART: Work = { kind: 'feature', epic: 'store-ops', feature: 'cart-sync' }
const on = (id: string, step: BotStep | null, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, link: ON, step, ...over })
const ids = (bots: readonly SessionInfo[]): string[] => bots.map(({ id }) => id)

const STORE: WorkSources = {
  epics: [{ slug: 'store-ops', name: 'Store Ops', features: [{ slug: 'stock-alerts', name: 'Stock Alerts', status: 'created' }] }],
  roadmaps: [{ epic: 'store-ops', slug: 'launch', name: 'Launch' }],
  projects: [{ id: 'storefront', name: 'storefront' }]
}
const found = (query: string): string[] => searchWork(workChoices(STORE), query).map(({ work }) => (work ? work.kind : 'none'))
const helpers = (count: number): SessionInfo['helpers'] => Array.from({ length: count }, (_, at) => ({ id: `h${at}`, title: `Reads ${at}`, since: T0 }))
const permission: SessionInfo['requests'][number] = {
  id: 'p-1', kind: 'permission', text: 'npm test', about: 'command', questions: [], ofHelper: false, since: T0, canAnswer: true, why: null
}

export function onTheWorkChecks(): Definition[] {
  return [
    ['[R12-T1] a bot stands on the row of its step', () => {
      const { rds, plans } = botsOnCard([on('1', 'rd'), on('2', 'plan'), on('3', 'factory'), on('4', 'review')])
      assert.deepEqual([ids(rds), ids(plans)], [['1'], ['2', '3', '4']])
    }],
    ['[R12-T2] a bot whose step has no row stands in the foot', () => {
      const { rds, plans, foot } = botsOnCard([on('1', 'frd'), on('2', null)])
      assert.deepEqual([ids(foot), rds.length + plans.length], [['1', '2'], 0])
    }],
    ['[R12-T3] no bot stands twice on a card', () => {
      const steps: (BotStep | null)[] = ['frd', 'rd', 'plan', 'factory', 'review', 'document', null]
      const { rds, plans, foot } = botsOnCard(steps.map((step, at) => on(String(at), step)))
      assert.deepEqual(ids([...rds, ...plans, ...foot]).sort(), ['0', '1', '2', '3', '4', '5', '6'])
    }],
    ['a feature has a row for what exists and for a bot that makes the first of it', () => {
      const bots = [on('1', 'rd'), on('2', 'plan'), on('3', 'frd')]
      const rows = (feature: Parameters<typeof rowsOfFeature>[0], own = bots): unknown[] => {
        const { rds, plans, foot } = rowsOfFeature(feature, own)
        return [...[rds, plans].map((row) => row && [row.current, row.total, ids(row.bots)]), ids(foot)]
      }
      const [done, begun] = ['complete', 'pending'].map((status) => ({ slug: status, name: status, status })) as [never, never]
      assert.deepEqual(rows({ rds: [], plans: [] }), [[0, 0, ['1']], [0, 0, ['2']], ['3']])
      assert.deepEqual(rows({ rds: [done, begun], plans: [] }, []), [[1, 2, []], null, []])
      assert.deepEqual(rows({ rd_progress: '1/2' }, []), [[1, 2, []], null, []])
      assert.deepEqual(rows({ type: 'dev_frd', rds: [], plans: [] }), [null, null, ['1', '2', '3']])
    }],
    ['bots that stopped together can be put on other work each', () => {
      assert.match(readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/StoppedTogetherCard.tsx'), 'utf8'), /<BotWork bot=\{bot\} onChange=/)
    }],
    ['[R12-T4] a bot that writes the plan after the RD moves to the other row', () => {
      const rows = (['rd', 'plan'] as const).map((step) => botsOnCard([on('1', step)]))
      assert.deepEqual(rows.map(({ rds, plans }) => [rds.length, plans.length]), [[1, 0], [0, 1]])
    }],
    ['[R12-T5] a tag shows the work, or that there is none', () => {
      assert.equal(workTag(on('1', null)).text, 'Store Ops / Stock Alerts')
      const none = workTag(aBot({ link: undefined, cwd: '/w/storefront' }))
      assert.equal(none.text, 'No work yet')
      assert.ok(none.tooltip.includes('/w/storefront'))
    }],
    ['[R12-T6] the menu lets the work be changed', () => {
      const bots = [aBot(), aBot({ look: 'ended', state: 'exited' }), aBot({ agentType: 'shell', job: null })]
      assert.deepEqual(bots.map((bot) => botMenu(bot).some(({ label }) => label === 'Change its work')), [true, true, false])
    }],
    ['[R12-T7] a tag of work that is not in the open branch is no link', () => {
      const bot = aBot({ link: { ...ON, epicTitle: null, inBranch: false } })
      assert.deepEqual([workTag(bot).text, entityOfLink(bot.link)], ['Stock Alerts', null])
      assert.ok(workTag(bot).tooltip.includes('Not in the branch that is open now'))
      assert.equal(botMenu(bot).some(({ key }) => key === 'work'), false)
    }],
    ['[R12-T8] the choice of work finds epics, features, roadmaps and projects', () => {
      assert.deepEqual(['stock', 'launch', 'storefront', 'STORE-OPS'].map(found), [['feature'], ['roadmap'], ['project'], ['epic']])
      assert.deepEqual(found(''), ['epic', 'feature', 'roadmap', 'project'])
      assert.equal(NO_WORK.work, null)
      const picker = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/WorkPicker.tsx'), 'utf8')
      assert.match(picker, /\[\.\.\.\(hasNone \? \[NO_WORK\] : \[\]\), \.\.\.searchWork\(/)
    }],
    ['[R12-T9] signs in the search are plain text', () => {
      assert.deepEqual(['.*', '('].map(found), [[], []])
    }],
    ['[R12-T10] no run is offered as work', () => {
      const kinds = new Set(workChoices(STORE).map(({ work }) => work?.kind))
      assert.deepEqual([...kinds].sort(), ['epic', 'feature', 'project', 'roadmap'])
    }],
    ['[R12-T11] choosing the feature of the bot\'s own run changes nothing', async () => {
      const calls: string[] = []
      const relink = async (id: string): Promise<null> => { calls.push(id); return null }
      const bot = aBot({ link: { ...ON, kind: 'run', runId: 'r1' } })
      assert.equal(await changeWork(relink, bot, { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts' }), null)
      assert.deepEqual(calls, [])
      for (const work of [{ kind: 'epic', epic: 'store-ops' }, { kind: 'feature', epic: 'store-ops', feature: 'cart-sync' }, null] as const) await changeWork(relink, bot, work)
      assert.equal(calls.length, 3)
    }],
    ['[R12-T12] the foot says how many earlier bots there are', () => {
      assert.deepEqual([1, 3, 0].map((count) => earlierText(count)), ['1 earlier bot', '3 earlier bots', ''])
      assert.deepEqual([1, 3].map((count) => earlierText(count, 'Wrote the RD and plan')), ['Wrote the RD and plan', '3 earlier bots'])
    }],
    ['[R12-T13] a page without earlier bots says why', () => {
      assert.equal(NO_EARLIER_BOTS, 'No earlier bots on this computer. Bots are only known where they ran.')
      assert.match(readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/EarlierBots.tsx'), 'utf8'), /length === 0 \? .*NO_EARLIER_BOTS/)
    }],
    ['[R12-T14] an earlier bot whose conversation is gone cannot be reopened', () => {
      const bots = [true, false, null].map((isConversationThere) => aBot({ look: 'ended', isConversationThere, canReopen: isConversationThere !== false }))
      assert.deepEqual(bots.map(whyNoReopen), [null, 'Its conversation is gone', null])
      assert.deepEqual(bots.map((bot) => botMenu(bot).some(({ key }) => key === 'reopen')), [true, false, true])
      for (const file of ['EarlierBots.tsx', 'EndedBots.tsx']) assert.match(readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots', file), 'utf8'), /whyNoReopen\(bot\)/)
    }],
    ['[R12-T15] a bot whose work is changed is on its new work everywhere', () => {
      const before = on('1', 'rd')
      const after = { ...before, link: { ...ON, feature: 'cart-sync', title: 'Cart sync' } }
      const places = (bot: SessionInfo): number[] => [ALERTS, CART].map((work) => botsOn([bot], work).length)
      assert.deepEqual([places(before), places(after)], [[1, 0], [0, 1]])
    }],
    ['[R12-T16] the small card stays while the bot is on the work and closes when it has left', () => {
      const card: OpenCard = { id: '1', work: ALERTS, at: { x: 1, y: 2 } }
      const gone = on('1', 'plan', { link: { ...ON, feature: 'cart-sync' } })
      const states = [on('1', 'plan'), on('1', 'plan', { look: 'waiting', need: 'stopped-turn' }), gone, on('1', 'plan', { look: 'ended', state: 'exited' })]
      assert.deepEqual(states.map((bot) => botOfCard(card, [bot]) !== undefined), [true, true, false, false])
    }],
    ['[R12-T17] only one small card is open at a time', () => {
      const [one, other] = ['1', '2'].map((id): OpenCard => ({ id, work: ALERTS, at: { x: 0, y: 0 } }))
      const next = cardAfterClick(one, other)
      assert.deepEqual([next, cardAfterClick(next, other)], [other, null])
    }],
    ['[R12-T18] the small card has the same answers as the one in Crew', () => {
      const bots = [
        aBot({ job: 'factory', look: 'waiting', need: 'permission', requests: [permission] }),
        aBot({ job: 'factory', look: 'waiting', need: 'permission', requests: [{ ...permission, canAnswer: false }] }), aBot({ look: 'waiting', need: 'stopped-turn', step: 'rd' })
      ]
      assert.deepEqual(bots.map((bot) => cardOf(bot)?.buttons[0]), ['open', 'desk', 'desk'])
      const [crew, small] = ['CrewCards.tsx', 'BotPopover.tsx'].map((file) => readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots', file), 'utf8'))
      for (const source of [crew, small]) assert.match(source, /<NeedsBody /)
    }],
    ['[R12-T19] heads of helper agents are at most four, then a number', () => {
      assert.deepEqual([0, 1, 4, 6].map((count) => { const { heads, more, text } = helperHeads(helpers(count)); return [heads.length, more, text] }),
        [[0, null, ''], [1, null, '1 helper'], [4, null, '4 helpers'], [4, '+2', '6 helpers']])
    }],
    ['[R12-T20] the job in the head names the step', () => {
      assert.deepEqual([aBot({ step: 'rd' }), aBot(), aBot({ job: 'factory', step: 'factory' })].map(jobWithStep), ['Planner, writing the RD', 'Planner', 'Factory'])
    }],
    ['[R12-T21] a refused change of work leaves the tag as it was', async () => {
      const bot = on('1', null)
      const work = { kind: 'epic', epic: 'checkout-v2' } as const
      assert.equal(await changeWork(async () => 'It is linked by hand.', bot, work), 'It is linked by hand.')
      assert.equal(await changeWork(async () => { throw new Error('No answer.') }, bot, work), 'No answer.')
      assert.equal(workTag(bot).text, 'Store Ops / Stock Alerts')
    }]
  ]
}
