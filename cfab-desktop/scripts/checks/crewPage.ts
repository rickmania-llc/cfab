import assert from 'node:assert/strict'
import { botMenu, crewGroups, countBots, endedLine, endedPage, tableLook } from '../../src/shared/bots/crew'
import { searchBots } from '../../src/shared/bots/botSearch'
import { cardOf } from '../../src/shared/bots/botCard'
import { canRest, crewText, howItEnded, phaseWord, restingLine, runNote, workingLine } from '../../src/shared/bots/botText'
import { barColour, runSteps } from '../../src/shared/runSteps'
import { isUsableLayout, withoutOldNames } from '../../src/shared/savedLayout'
import type { BotNeed, SessionInfo } from '../../src/shared/ipc'
import type { RunStateSnapshot } from '../../src/shared/types/factory'
import { aBot, aBotsRun, DAY, HOUR, MINUTE, SECOND, T0 } from './fixtures'
import type { Definition } from './runner'

const NEEDS: BotNeed[] = ['permission', 'question', 'auth', 'stopped-turn', 'quiet', 'stopped-unexpectedly']
const FINISHED = { status: 'complete', reason: null }
const PAUSE = { step: null, stage: null, reason: null, error: null, tried: null, check: null, paused_at: null }

/** A running run of the present kind that executes, changed by *over*. */
function aRun(over: Partial<RunStateSnapshot> = {}): RunStateSnapshot {
  return {
    run_id: 'r1', status: 'running', raw_status: 'running', phase: 'executing', pipeline_version: 'v2', requirements_completed: 0,
    requirements_total: 0, test_contract: FINISHED, testing: null, testing_pause: null, test_status: null, test_status_reason: null, ...over
  } as RunStateSnapshot
}

const TESTED = { status: 'done', stage: null, step: null, rounds_used: null, placed_files: [], pauses: [], started_at: null, ended_at: null }
const toneOf = (run: Partial<RunStateSnapshot>, key: string): string | undefined => runSteps(aRun(run)).find((step) => step.key === key)?.tone
const stepOf = (run: Partial<RunStateSnapshot>, key: string): { tone?: string; note?: string; icon?: string } => runSteps(aRun(run)).find((step) => step.key === key) ?? {}
const ended = (id: string, ago: number, over: Partial<NonNullable<SessionInfo['ended']>> = {}): SessionInfo => aBot({
  id, look: 'ended', state: 'exited', since: T0 - ago, ended: { at: T0 - ago, how: 'ended', cause: 'exit', exitCode: 0, signal: null, ...over }
})
const idsOf = (groups: ReturnType<typeof crewGroups>): [string, string[]][] => groups.map(({ name, bots }) => [name, bots.map(({ id }) => id)])
const keysOf = (bot: Partial<SessionInfo>): string[] => botMenu(aBot(bot)).map(({ key }) => key)

type Json = Record<string, unknown>
const OLD = 'agents-navigator'
const tab = (panelType: string): Json => ({ id: panelType, panelType, params: {}, title: panelType })
const KNOWN = ['planning-navigator', 'planning-board', 'knowledge-board', 'run-monitor', 'bots']

function aLayout(left: string | null, agents: string[] = []): Json {
  return {
    dock: {
      grid: { root: { type: 'branch', data: [{ type: 'leaf', data: { id: 'center-group', views: ['planning-board'], activeView: 'planning-board' }, size: 800 }] } },
      panels: {
        'planning-board': { id: 'planning-board', contentComponent: 'planning-board', title: 'Planning Board', params: {} },
        ...(left ? { [left]: { id: left, contentComponent: left, title: 'Agents', params: {} } } : {})
      },
      activeGroup: 'center-group',
      ...(left ? { edgeGroups: { left: { size: 280, visible: true, group: { id: 'left-navigator-dock', views: [left], activeView: left } } } } : {})
    },
    activeUniverse: 'planning',
    universes: {
      planning: { tabs: [tab('planning-board')], activeId: 'planning-board' },
      knowledge: { tabs: [tab('knowledge-board')], activeId: 'knowledge-board' },
      factory: { tabs: [tab('run-monitor')], activeId: null },
      agents: { tabs: agents.map(tab), activeId: agents[0] ?? null },
      code: { tabs: [], activeId: null }
    },
    rightRail: { activityExpanded: true, activityWidth: 300 }
  }
}

export function crewPageChecks(): Definition[] {
  return [
    ['[R18-T1] a run in its second half has its steps done, active and still to come', () => {
      const steps = runSteps(aRun())
      assert.deepEqual(steps.map(({ key }) => key), ['init', 'stub_author', 'execute', 'qc', 'triage', 'testing'])
      assert.deepEqual(steps.map(({ tone }) => tone), ['success', 'success', 'active', 'future', 'future', 'future'])
    }],
    ['[R18-T2] a run whose test contract is not written yet stands at that step', () => {
      for (const test_contract of [null, { status: null, reason: null }]) {
        assert.deepEqual([toneOf({ test_contract }, 'stub_author'), toneOf({ test_contract }, 'execute')], ['active', 'future'])
      }
    }],
    ['[R18-T3] a step that was left out is skipped and says why', () => {
      const { tone, note } = stepOf({ phase: 'qc', test_contract: { status: 'not_applicable', reason: 'no_unit_test_plan' } }, 'stub_author')
      assert.deepEqual([tone, note], ['skipped', 'no unit test plan'])
    }],
    ['[R18-T4] a test contract that was not to be had is a warning once it is passed', () => {
      assert.equal(toneOf({ phase: 'qc', test_contract: { status: 'unavailable', reason: null } }, 'stub_author'), 'warning')
    }],
    ['[R18-T5] a run of the old kind has four steps', () => {
      const steps = runSteps(aRun({ status: 'completed', phase: 'completed', pipeline_version: null, test_contract: null }))
      assert.deepEqual(steps.map(({ key, tone }) => [key, tone]), ['init', 'execute', 'qc', 'triage'].map((key) => [key, 'success']))
    }],
    ['[R18-T6] each way a run can stop marks its present step', () => {
      const statuses = ['failed', 'cancelled', 'unknown'] as const
      const found = statuses.map((status) => stepOf({ phase: 'qc', status }, 'qc'))
      assert.deepEqual(found.map(({ tone }) => tone), ['error', 'warning', 'neutral'])
      assert.deepEqual(found.map(({ icon }) => icon), ['error', 'ban', 'circle'])
      for (const status of statuses) assert.equal(toneOf({ phase: 'qc', status }, 'triage'), 'future')
    }],
    ['[R18-T7] a paused run waits at testing', () => {
      const { tone, note } = stepOf({ phase: 'testing', testing_pause: PAUSE }, 'testing')
      assert.deepEqual([tone, note], ['waiting', 'Paused'])
    }],
    ['[R18-T8] a finished run shows the verdict of its tests', () => {
      const run = (test_status: string, over: Partial<RunStateSnapshot> = {}): Partial<RunStateSnapshot> =>
        ({ status: 'completed', phase: 'completed', test_status, testing: TESTED, ...over })
      const last = run('not_run', { testing: null, test_status_reason: 'no environment' })
      const runs = [run('pass'), run('fixed'), run('failing'), run('not_run'), last]
      assert.deepEqual(runs.map((each) => toneOf(each, 'testing')), ['success', 'success', 'error', 'warning', 'skipped'])
      assert.equal(stepOf(last, 'testing').note, 'no environment')
    }],
    ['[R18-T9] a run that ended without a word about tests says that it is not recorded', () => {
      const { tone, note } = stepOf({ status: 'completed', phase: 'completed' }, 'testing')
      assert.deepEqual([tone, note], ['neutral', 'Not recorded'])
    }],
    ['[R18-T10] findings colour the steps that are done', () => {
      const run = { status: 'completed_with_findings', phase: 'completed', test_status: 'pass', testing: TESTED } as const
      assert.deepEqual(['init', 'execute', 'qc', 'triage', 'testing'].map((key) => toneOf(run, key)),
        ['warning', 'warning', 'warning', 'warning', 'success'])
    }],
    ['[R18-T11] a phase nobody knows marks no step', () => {
      assert.deepEqual(runSteps(aRun({ phase: 'polishing' })).map(({ tone }) => tone), Array(6).fill('future'))
    }],
    ['[R18-T12] Crew has its own words for the steps', () => {
      assert.deepEqual(['init', 'stub_author', 'execute', 'qc', 'triage', 'testing'].map(phaseWord),
        ['Set up', 'Contract', 'Build', 'Check', 'Fix', 'Test'])
    }],
    ['[R18-T13] a bar has the colour of its step\'s state', () => {
      assert.deepEqual(['success', 'active', 'waiting', 'error', 'future', 'skipped'].map((tone) => barColour(tone)),
        ['green', 'blue', 'orange', 'red', 'grey', 'grey'])
    }],
    ['[R18-T17] the bots stand in five groups', () => {
      const groups = crewGroups([
        aBot({ id: 'n', look: 'not-connected', hold: 'none' }), aBot({ id: 'r' }), aBot({ id: 'f', look: 'finished' }), aBot({ id: 'w', look: 'working' }),
        aBot({ id: 'p', look: 'waiting', need: 'permission', since: T0 - 2 }), aBot({ id: 's', look: 'stopped', need: 'stopped-unexpectedly', since: T0 - 1 })
      ])
      assert.deepEqual(idsOf(groups), [['Needs you', ['p', 's']], ['Working', ['w']], ['Finished', ['f']], ['Resting', ['r']], ['Not connected', ['n']]])
      assert.deepEqual(groups.map(({ bots }) => bots.length), [2, 1, 1, 1, 1])
    }],
    ['[R18-T18] each group has its own order', () => {
      const pair = (over: Partial<SessionInfo>, key: string): SessionInfo[] =>
        [aBot({ ...over, id: `${key}10`, since: T0 }), aBot({ ...over, id: `${key}09`, since: T0 - HOUR })]
      const groups = crewGroups([
        ...pair({ look: 'waiting', need: 'question' }, 'n'), ...pair({ look: 'working' }, 'w'), ...pair({ look: 'finished' }, 'f'), ...pair({}, 'r'),
        aBot({ id: 'c08', look: 'not-connected', place: T0 - 2 * HOUR }), aBot({ id: 'c07', look: 'not-connected', place: T0 - 3 * HOUR })
      ])
      assert.deepEqual(idsOf(groups).map(([, ids]) => ids), [['n09', 'n10'], ['w09', 'w10'], ['f10', 'f09'], ['r10', 'r09'], ['c07', 'c08']])
    }],
    ['[R18-T19] an empty group is not shown', () => {
      const one = [aBot()]
      assert.deepEqual(idsOf(crewGroups(one)), [['Resting', [one[0].id]]])
      assert.equal(crewText(one, one, ''), null)
      assert.deepEqual(crewGroups([]), [])
      assert.equal(crewText([], [], ''), 'No bots yet. Send one, or start a session in a terminal.')
    }],
    ['[R18-T20] shells and ended agents of the app are in no group', () => {
      const crew = [
        aBot({ id: 'sh', agentType: 'shell', job: null, hold: 'app' }), aBot({ id: 'app', hold: 'app', look: 'ended', state: 'exited' })
      ]
      assert.deepEqual(crewGroups(crew), [])
      assert.equal(countBots(crew).bots, 0)
    }],
    ['[R18-T21] the search looks in every field a user would name', () => {
      const bot = aBot({
        name: 'Cart bot', job: 'planner', cwd: '/w/storefront',
        link: { kind: 'feature', epic: 'checkout-v2', feature: 'cart-sync', title: 'Cart sync', epicTitle: 'Checkout v2', here: true, inBranch: true }
      })
      const other = aBot({ id: 'x', name: 'other', job: 'review', cwd: '/w/x', link: undefined })
      for (const query of ['cart BOT', 'planner', 'sync', 'checkout v2', 'checkout-v2', 'storefront']) {
        assert.deepEqual(searchBots([other, bot], query), [bot], query)
      }
    }],
    ['[R18-T22] a search without a hit says so with the words that were typed', () => {
      const crew = [aBot({ id: 'a' }), aBot({ id: 'b' })]
      const found = searchBots(crew, 'cart')
      assert.deepEqual(crewGroups(found), [])
      assert.equal(crewText(crew, found, 'cart'), 'No bot fits "cart".')
    }],
    ['[R18-T23] blanks search for nothing and signs are plain text', () => {
      const crew = [aBot({ id: 'a' }), aBot({ id: 'b', name: 'fix (urgent)' })]
      assert.deepEqual(searchBots(crew, '   '), crew)
      assert.deepEqual(searchBots(crew, '('), [crew[1]])
    }],
    ['[R18-T24] each need has its headline and its line on the card', () => {
      const cards = NEEDS.map((need) => cardOf(aBot({ job: 'factory', need, look: 'waiting' })))
      assert.deepEqual(cards.map((card) => card?.headline), [
        'It needs your permission.', 'It has a question', 'It asks you to sign in', 'Waiting for you', 'It may be waiting for you', 'It stopped unexpectedly'
      ])
      assert.deepEqual(cards.slice(0, 5).map((card) => card?.lines), [
        ['Go to its desk to see what it asks.'], ['Go to its desk to read and answer it.'], ['Go to its desk to do that.'],
        ['It stopped. Go to its desk to see why.'], ["It has gone quiet, and it doesn't report whether it waits."]
      ])
    }],
    ['[R18-T25] set to resting is offered only for a stop', () => {
      assert.deepEqual(NEEDS.filter(canRest), ['stopped-turn', 'quiet'])
      assert.deepEqual((['run-paused', 'run-stopped', 'run-failed'] as const).filter(canRest), ['run-stopped'])
    }],
    ['[R18-T26] a card and a row say how long and where', () => {
      assert.equal(workingLine(aBot({ look: 'working', since: T0 - 38 * MINUTE }), T0), 'working for 38 min, not open anywhere')
      assert.match(restingLine(aBot({ since: T0 - 5 * HOUR }), T0), /idle 5 h/)
    }],
    ['[R18-T27] a resting factory bot says what is left of its run', () => {
      const run = aBotsRun({ done: 1, total: 2 })
      const notes = [{ ...run, paused: true }, run, undefined].map((each) => runNote(aBot({ job: 'factory', run: each })))
      assert.deepEqual(notes, ['its run is paused', 'its run is not finished', null])
    }],
    ['[R18-T28] the line at the bottom counts the ends of the last seven days', () => {
      const line = endedLine([ended('e20', 20 * DAY), ended('e1', DAY), ended('e6', 6 * DAY), ended('e2', 2 * DAY), ended('e3', 3 * DAY)], T0)
      assert.deepEqual([line?.text, line?.link], ['4 bots ended this week.', 'Find one and reopen it'])
      assert.deepEqual(line?.faces.map(({ id }) => id), ['e1', 'e2', 'e3'])
    }],
    ['[R18-T29] the line at the bottom changes when nothing or only older ends are there', () => {
      assert.equal(endedLine([], T0), null)
      assert.equal(endedLine([ended('a', 7 * DAY)], T0)?.text, '1 bot ended this week.')
      const older = endedLine([ended('a', 7 * DAY + SECOND)], T0)
      assert.deepEqual([older?.text, older?.link], ['No bot ended this week.', 'Find an older one'])
    }],
    ['[R18-T30] each cause has its words in the table of ended bots', () => {
      const words = (cause: string, exitCode: number | null = null, signal: string | null = null): string =>
        howItEnded({ at: T0, how: 'unexpected', cause, exitCode, signal })
      assert.deepEqual([
        words('exit'), words('end'), words('computer_stopped'), words('helper_gone'), words('crash', 1), words('signal', null, 'SIGKILL'), words('gone')
      ], [
        'you left the agent', 'you ended it', 'the computer shut down', 'its helper stopped', 'it stopped with code 1', 'it was stopped by SIGKILL',
        'it is gone; CFAB did not see how'
      ])
    }],
    ['[R18-T31] a bot that stopped unexpectedly keeps its face in the table after it was dismissed', () => {
      const looks = [
        ended('a', 0, { how: 'unexpected', cause: 'crash' }), ended('b', 0, { how: 'unexpected', cause: 'helper_gone' }),
        ended('c', 0), ended('d', 0, { how: 'unexpected', cause: 'gone' })
      ].map(tableLook)
      assert.deepEqual(looks, ['stopped', 'stopped', 'ended', 'ended'])
    }],
    ['[R18-T32] the table shows a hundred bots at a time', () => {
      const all = Array.from({ length: 101 }, (_, index) => ended(`e${index}`, index * MINUTE))
      const first = endedPage(all, 1)
      assert.deepEqual([first.bots, first.hasMore], [all.slice(0, 100), true])
      assert.deepEqual(endedPage(all, 2), { bots: all, hasMore: false })
    }],
    ['[R18-T33] the menu of a running bot has everything that fits it', () => {
      const link = { kind: 'feature', epic: 'checkout-v2', feature: 'cart-sync', title: 'Cart sync', epicTitle: 'Checkout v2', here: true, inBranch: true } as const
      const [waiting, working] = [keysOf({ link, look: 'waiting', need: 'stopped-turn' }), keysOf({ link, look: 'working' })]
      for (const keys of [waiting, working]) for (const key of ['open', 'pop-out', 'work', 'end']) assert.ok(keys.includes(key), key)
      assert.deepEqual([waiting.includes('rest'), working.includes('rest')], [true, false])
      assert.deepEqual([keysOf({ look: 'finished' }).includes('rest'), keysOf({}).includes('rest')], [true, false])
      assert.deepEqual(botMenu(aBot({ link, need: 'stopped-turn', look: 'waiting' })).map(({ label }) => label),
        ['Open', 'Pop out', 'Go to its work', 'Change its work', 'Rename', 'Set to resting', 'End'])
    }],
    ['[R18-T34] the menu of an ended bot offers to reopen it only when that is possible', () => {
      const link = { kind: 'epic', epic: 'checkout-v2', title: 'Checkout v2', epicTitle: 'Checkout v2', here: true, inBranch: true } as const
      const menus = [true, false].map((canReopen) => keysOf({ link, look: 'ended', state: 'exited', canReopen }))
      for (const keys of menus) {
        assert.ok(keys.includes('work'))
        assert.deepEqual(keys.filter((key) => ['open', 'pop-out', 'end'].includes(key)), [])
      }
      assert.deepEqual(menus.map((keys) => keys.includes('reopen')), [true, false])
    }],
    ['[R18-T35] a saved layout with the old list in the dock keeps everything else', () => {
      const before = aLayout(OLD)
      const after = withoutOldNames(before) as { dock: Json; universes: Json }
      const { panels, edgeGroups } = after.dock as { panels: Record<string, Json>; edgeGroups: { left: { group: Json } } }
      const panel = panels['planning-navigator']
      assert.deepEqual([panel?.id, panel?.contentComponent], ['planning-navigator', 'planning-navigator'])
      assert.deepEqual([edgeGroups.left.group.views, edgeGroups.left.group.activeView], [['planning-navigator'], 'planning-navigator'])
      assert.ok(!JSON.stringify(after).includes(OLD))
      assert.deepEqual(after.universes, before.universes)
    }],
    ['[R18-T36] the old name among the tabs of a section is replaced too', () => {
      for (const layout of [aLayout('planning-navigator', [OLD]), aLayout(OLD, [OLD, 'run-monitor'])]) {
        const after = withoutOldNames(layout)
        assert.ok(!JSON.stringify(after).includes(OLD))
        assert.equal(isUsableLayout(after, (name) => KNOWN.includes(name)), true)
      }
    }],
    ['among the tabs of a section the new name stands in the place of the old one', () => {
      const after = withoutOldNames(aLayout('planning-navigator', [OLD, 'run-monitor'])) as { universes: { agents: Json } }
      assert.deepEqual([(after.universes.agents.tabs as Json[]).map(({ id }) => id), after.universes.agents.activeId], [['planning-navigator', 'run-monitor'], 'planning-navigator'])
    }],
    ['[R18-T37] a layout without the old name is not changed', () => {
      for (const left of ['planning-navigator', null]) assert.deepEqual(withoutOldNames(aLayout(left)), aLayout(left))
    }],
    ['[R18-T38] a stored state that is no layout is passed on without an error', () => {
      for (const state of [null, 'x', {}, { dock: { panels: null } }]) {
        assert.equal(isUsableLayout(withoutOldNames(state), () => true), false, JSON.stringify(state))
      }
    }]
  ]
}
