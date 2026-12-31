import assert from 'node:assert/strict'
import { CliInvoker } from '../../src/main/cli/CliInvoker'
import { buildMutateArgv, buildMutateStdin, VERB_MAP } from '../../src/main/cli/verbMap'
import { backlogLaunch } from '../../src/shared/backlog/backlogActions'
import { rowAfter, shownRows, withOnTheWay } from '../../src/shared/backlog/backlogRows'
import { takeOutCall } from '../../src/shared/backlog/backlogText'
import { FIRST_VIEW } from '../../src/shared/backlog/backlogView'
import { headBox, marksAfter, marksLeft } from '../../src/shared/backlog/marks'
import { dismissContent, epicChoices, markdownCall, markdownContent, planAction, planContent, selectionText, writtenText } from '../../src/shared/backlog/several'
import { canTakeOut, featureItemsText, featureTab, NOTHING_IN_RUN, trailCount, trailSections } from '../../src/shared/backlog/trailText'
import type { BacklogChanges, BacklogRow, BacklogTrail, TrailRow } from '../../src/shared/backlogShapes'
import type { ThrowawayAccount } from '../throwawayAccount'
import { invokerLab } from './backlogCalls'
import { aRow } from './backlogPage'
import { cfab, fixtureStore } from './realCli'
import type { Definition } from './runner'

const named = (...numbers: number[]): string[] => numbers.map((number) => `shop-api-${number}`)
const rowsOf = (...numbers: number[]): BacklogRow[] => numbers.map((number) => aRow(number))

const trailRow = (item: string, given: Partial<TrailRow> = {}): TrailRow => ({
  item, title: `Problem of ${item}`, impact: 'medium', type: 'bug', state: 'open', place: null, did: 'planned', commit: null, why: null, result: null, finding: null,
  times: null, ...given
})
const aTrail = (given: Partial<BacklogTrail> = {}): BacklogTrail => ({ project_ids: ['shop-api'], planned: [], filed: [], seen: [], problem: null, ...given })

function markChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R14-T1] marks stay when the filter changes', () => {
      assert.equal(selectionText(named(1, 2, 3, 6, 7), rowsOf(1, 2, 3, 7, 9)), '5 selected, 1 not shown')
      assert.equal(selectionText(named(1, 2), rowsOf(1, 2, 3)), '2 selected')
      assert.equal(selectionText([], rowsOf(1)), null)
    }],
    ["[R14-T2] the head's box shows some, all and none", () => {
      const shown = named(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
      assert.deepEqual([0, 3, 10].map((count) => headBox(shown, shown.slice(0, count))), ['off', 'mixed', 'on'])
    }],
    ['[R14-T3] a range is marked by keys', () => {
      const shown = named(5, 6, 7, 8, 9)
      let [at, marks] = [1, [] as string[]]
      for (let press = 0; press < 2; press += 1) {
        marks = marksAfter({ key: 'ArrowDown', isShift: true, isCommand: false }, at, shown, marks) ?? marks
        at = rowAfter('ArrowDown', at, shown.length) ?? at
      }
      assert.deepEqual([marks, at], [named(6, 7, 8), 3])
      assert.equal(marksAfter({ key: 'ArrowDown', isShift: false, isCommand: false }, 1, shown, []), null)
      assert.deepEqual(marksAfter({ key: ' ', isShift: false, isCommand: false }, 0, shown, named(5)), [])
    }],
    ['[R14-T4] Ctrl+A marks what is shown', () => {
      const shown = named(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
      assert.deepEqual(marksAfter({ key: 'a', isShift: false, isCommand: true }, 0, shown, named(44)), [...named(44), ...shown])
    }],
    ['[R14-T5] a marked item that is gone from the backlog is no longer marked', () => {
      assert.deepEqual(marksLeft(named(3, 7), [aRow(2), aRow(3), aRow(7, { merged_into: 2 })]), named(3))
      assert.deepEqual(marksLeft(named(3, 7), rowsOf(2, 3)), named(3))
    }],
    ['only the open items of a selection are dismissed, and the others are named', () => {
      const rows = [aRow(1), aRow(2, { state: 'planned', plan: { epic: 'a', feature: 'x' } }), aRow(3, { state: 'fixed' }), aRow(4, { state: 'dismissed' }), aRow(5)]
      const { toDismiss, leftOut } = dismissContent(rows, named(1, 2, 3, 4))
      assert.deepEqual(toDismiss.map(({ item }) => item), named(1))
      assert.deepEqual(leftOut.map(({ row, why }) => [row.item, why]), [['shop-api-2', 'It is planned for a/x'], ['shop-api-3', 'It is fixed'], ['shop-api-4', 'It is dismissed']])
    }],
    ['[R14-T11] several items are dismissed by one call', async () => {
      const { invoker, started } = invokerLab({ stdout: '{"ok": true, "verb": "backlog dismiss", "post_cascade": {"statuses": {}, "files_touched": []}}' })
      assert.equal((await invoker.mutate('backlogDismiss', { items: named(4, 5), reason: 'Not worth fixing' })).ok, true)
      assert.equal(started.length, 1)
      assert.deepEqual(started[0].argv, ['backlog', 'dismiss', '--reason-file', '-', '--', 'shop-api-4', 'shop-api-5'])
      assert.equal(started[0].options?.stdin, 'Not worth fixing')
    }],
    ['[R14-T12] one refused item is named and nothing is taken as done', async () => {
      const store = fixtureStore(account)
      const statesOf = (): unknown => ['atlas-portal-2', 'atlas-portal-5'].map((name) => (cfab(account, store, ['backlog', 'show', name]).answer.data as { items: { state: string }[] }).items[0].state)
      const invoker = new CliInvoker({
        getCfabDir: async () => store,
        spawn: async (argv, options) => {
          const { code, answer } = cfab(account, store, argv, options?.stdin)
          return { stdout: JSON.stringify(answer), stderr: '', exitCode: code ?? -1 }
        }
      })
      const result = await invoker.mutate('backlogDismiss', { items: ['atlas-portal-2', 'atlas-portal-5'], reason: 'Not worth fixing' })
      assert.deepEqual([result.ok, result.message], [false, "atlas-portal-5: Cannot dismiss item in state 'fixed'"])
      assert.deepEqual(statesOf(), ['open', 'fixed'])
      // A dismissal is never shown before it is done, so the rows are the stored ones.
      assert.deepEqual(withOnTheWay(rowsOf(4, 5), {}).map(({ state }) => state), ['open', 'open'])
    }]
  ]
}

const changesOf = (statuses: Record<string, string>): BacklogChanges => ({
  project_id: 'shop-api', checkable: true, reason: null, commit: null,
  items: Object.entries(statuses).map(([item, status]) => ({ item, status, new_path: null, new_line: null, uncommitted: false }))
})

function planChecks(): Definition[] {
  const mixed = [
    aRow(1), aRow(6, { state: 'planned', plan: { epic: 'shop-upkeep', feature: 'export-fixes' } }), aRow(8, { state: 'fixed' }), aRow(9, { state: 'dismissed' })
  ]
  return [
    ['[R14-T6] the plan dialog leaves out what cannot be planned', () => {
      const { toPlan, leftOut } = planContent(mixed, named(1, 6, 8, 9), undefined)
      assert.deepEqual(toPlan.map(({ row }) => row.number), [1])
      assert.deepEqual(leftOut.map(({ row, why }) => [row.number, why]), [
        [6, 'It is planned for shop-upkeep/export-fixes'], [8, 'It is fixed'], [9, 'It is dismissed']
      ])
    }],
    ['[R14-T7] with nothing to plan the planner cannot be sent', () => {
      assert.equal(planAction('shop-api', planContent(mixed, named(6), undefined), '', 'one'), null)
    }],
    ['[R14-T8] the plan dialog tells of changed files', () => {
      const last_check = { result: 'still_there', commit: null, at: null, by: null, note: null, fixed_in: null, evidence: [] }
      const rows = [aRow(1, { last_check }), aRow(2, { last_check }), aRow(3)]
      const changes = changesOf({ 'shop-api-1': 'changed', 'shop-api-2': 'unchanged', 'shop-api-3': 'unknown' })
      assert.deepEqual(planContent(rows, named(1, 2, 3), changes).toPlan.map(({ notice }) => notice), ['file changed', null, 'not checked yet'])
    }],
    ['[R14-T9] the epics to choose from', () => {
      const epics = [
        { slug: 'shop-upkeep', name: 'Shop upkeep', status: 'active' as const }, { slug: 'old-shop', name: 'Old shop', status: 'archived' as const },
        { slug: 'cart-v2', name: 'Cart v2', status: 'active' as const }
      ]
      assert.deepEqual(epicChoices(epics).map(({ label }) => label), ['Let the planner ask', 'Shop upkeep', 'Cart v2'])
    }],
    ['[R14-T10] sending the planner plans nothing', () => {
      const action = planAction('shop-api', planContent(rowsOf(1, 2), named(1, 2), undefined), 'shop-upkeep', 'groups')
      assert.ok(action)
      assert.deepEqual(action, { kind: 'plan', project: 'shop-api', items: named(1, 2), epic: 'shop-upkeep', as: 'groups' })
      // All that comes of it is a launch, and the app knows no write that plans an item.
      assert.equal(backlogLaunch(action)?.agentType, 'planner')
      assert.deepEqual(VERB_MAP.filter(({ argvBase }) => argvBase[0] === 'backlog' && argvBase[1] === 'plan'), [])
    }],
    ['[R14-T13] the Markdown dialog says what is left out', () => {
      const rows = [aRow(1), aRow(2), aRow(7, { type: 'vulnerability' })]
      const [without, withAll] = [false, true].map((isWithAll) => markdownContent(rows, rows, named(1, 2, 7), isWithAll))
      assert.deepEqual([without.text, without.leftOut], ['2 items will be written.', '1 is left out because it is a vulnerability.'])
      assert.deepEqual([withAll.text, withAll.leftOut], ['3 items will be written.', null])
    }],
    ['[R14-T14] marked items are written by name', () => {
      const rows = [aRow(1), aRow(2), aRow(3, { impact: 'high' }), aRow(4, { impact: 'high' })]
      const shown = shownRows(rows, { ...FIRST_VIEW, filter: { state: 'open', type: null, impact: 'high' } })
      const argvOf = (marks: string[]): string[] => buildMutateArgv('backlogMarkdown', markdownCall('shop-api', markdownContent(rows, shown, marks, false), '/made-up/list.md', false))
      assert.deepEqual(argvOf(named(1, 2)), ['backlog', 'markdown', '--out', '/made-up/list.md', '--force', '--items', 'shop-api-1,shop-api-2', '--', 'shop-api'])
      assert.deepEqual(argvOf([]), ['backlog', 'markdown', '--out', '/made-up/list.md', '--force', '--items', 'shop-api-3,shop-api-4', '--', 'shop-api'])
    }],
    ['[R14-T15] after the writing the replaced texts are listed', () => {
      const data = {
        path: '/made-up/list.md', items: 2, vulnerabilities_left_out: 1, unsure_type_left_out: 0,
        warnings: [{ item: 'shop-api-1', field: 'title', found: [{ kind: 'home', text: '/home/lee' }] }]
      }
      const text = writtenText({ data })
      for (const part of ['/made-up/list.md', 'shop-api-1, title: /home/lee', '1 is left out because it is a vulnerability']) assert.ok(text.includes(part), text)
    }]
  ]
}

function trailChecks(): Definition[] {
  return [
    ["[R14-T16] before the sign-off the run's page says who decides", () => {
      const planned = [1, 2, 3, 4, 5].map((number) => trailRow(`shop-api-${number}`, { state: 'planned' }))
      const [section] = trailSections(aTrail({ planned: [trailRow('shop-api-6', { state: 'planned', result: 'gone' }), ...planned] }))
      assert.deepEqual([section.title, section.text, section.lines.length], ['Planned in this run', 'The review decides about these', 6])
      assert.deepEqual(section.lines.slice(0, 2).map(({ did }) => did), ['Checked: gone', 'Not checked yet'])
    }],
    ["[R14-T17] after the sign-off the run's page counts", () => {
      const planned = [
        ...[1, 2, 3].map((number) => trailRow(`shop-api-${number}`, { did: 'fixed', state: 'fixed', commit: '4be19c27aa' })),
        ...[4, 5].map((number) => trailRow(`shop-api-${number}`, { did: 'not_confirmed', why: 'still slow' }))
      ]
      const [section] = trailSections(aTrail({ planned }))
      assert.equal(section.text, '3 fixed, 2 open again')
      assert.deepEqual([section.lines[0].did, section.lines[4].did], ['Fixed in 4be19c27', 'Not confirmed: still slow'])
    }],
    ['[R14-T18] empty sections are left out', () => {
      const sections = trailSections(aTrail({ filed: [trailRow('shop-api-7', { did: 'filed', finding: 'F-6', times: 1 })] }))
      assert.deepEqual(sections.map(({ title }) => title), ['New in the backlog'])
      assert.equal(sections[0].lines[0].did, 'Filed from F-6')
    }],
    ['[R14-T19] a run without items has one sentence', () => {
      assert.deepEqual([trailCount(aTrail()), trailSections(aTrail())], [0, []])
      assert.equal(NOTHING_IN_RUN, 'This run neither fixed nor found an item of a backlog.')
    }],
    ['[R14-T20] items of several projects are told apart', () => {
      const numbersOf = (...items: string[]): string[] => trailSections(aTrail({ seen: items.map((item) => trailRow(item, { did: 'seen' })) }))[0].lines.map(({ number }) => number)
      assert.deepEqual(numbersOf('shop-api-1', 'cart-web-1'), ['shop-api 1', 'cart-web 1'])
      assert.deepEqual(numbersOf('shop-api-1', 'shop-api-2'), ['1', '2'])
    }],
    ["[R14-T21] the feature's tab is there when it has or had items", () => {
      // The tab stands where a saved choice of it holds.
      const isShown = (rows: TrailRow[]): boolean => featureTab('backlog', { plans: 1, quests: 0, reports: 0, items: rows.length }) === 'backlog'
      const kinds = [[trailRow('shop-api-1', { state: 'planned' })], [trailRow('shop-api-2', { did: 'fixed', state: 'fixed' })], []]
      assert.deepEqual(kinds.map(isShown), [true, true, false])
    }],
    ['[R14-T22] a saved tab that is hidden now falls back', () => {
      const has = { plans: 0, quests: 0, reports: 0, items: 0 }
      assert.equal(featureTab('backlog', has), 'frd')
      assert.equal(featureTab('backlog', { ...has, plans: 2 }), 'plans')
      assert.equal(featureTab('quests', { ...has, plans: 2 }), 'plans')
      assert.equal(featureTab('backlog', { ...has, items: undefined }), 'backlog')
    }],
    ['[R14-T23] only planned items can be taken out', () => {
      const rows = [trailRow('shop-api-1', { did: 'fixed', state: 'fixed' }), trailRow('shop-api-6', { state: 'planned' })]
      assert.deepEqual(rows.map(canTakeOut), [false, true])
    }],
    ['[R14-T24] taking out is a reopening with a note', () => {
      const call = takeOutCall('shop-api-6', 'Export fixes')
      assert.deepEqual(buildMutateArgv('backlogReopen', call), ['backlog', 'reopen', '--note-file', '-', '--', 'shop-api-6'])
      assert.equal(buildMutateStdin('backlogReopen', call), 'Taken out of Export fixes')
    }],
    ["[R14-T25] the sentence above the feature's items", () => {
      const planned = named(1, 2, 3, 4, 5).map((item) => trailRow(item, { state: 'planned' }))
      assert.equal(featureItemsText(planned), 'This feature fixes five items of shop-api. When its run is approved, the ones it fixed are closed.')
      assert.equal(featureItemsText(planned.slice(0, 1)), 'This feature fixes one item of shop-api. When its run is approved, it is closed if it was fixed.')
    }]
  ]
}

export function backlogSeveralChecks(account: ThrowawayAccount): Definition[] {
  return [...markChecks(account), ...planChecks(), ...trailChecks()]
}
