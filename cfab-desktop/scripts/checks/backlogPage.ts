import assert from 'node:assert/strict'
import {
  actsOf, changeAtOnce, drawnRows, emptyResult, neighbours, rowAfter, shownRows, sortAfter, stateChoices, statesAfter, withOnTheWay, type OnTheWay
} from '../../src/shared/backlog/backlogRows'
import {
  addOutcome, backlogTabLabel, cardWords, decisionDot, decisionLine, dismissReason, featureSection, historyLines, NEEDS_NEWER, newDecisionsText, pairText, rowNumber, rowWords, sourceWords, tabNotice,
  whereSection
} from '../../src/shared/backlog/backlogText'
import { BACKLOG_COLUMNS, FIRST_VIEW, savedPage, type BacklogFilter } from '../../src/shared/backlog/backlogView'
import { differentChanges, joinOf, pairsOf, partnersOf, whyNotOne } from '../../src/shared/backlog/sameProblem'
import type { BacklogItem, BacklogRow, BacklogSighting, GoodCounts, ProjectCounts } from '../../src/shared/backlogShapes'
import { tabAfter } from '../../src/shared/tabKeys'
import type { Definition } from './runner'

export const NOW = new Date(2026, 0, 20, 12)
export const daysAgo = (days: number): string => new Date(2026, 0, 20 - days, 9).toISOString()

export function aRow(number: number, given: Partial<BacklogRow> = {}): BacklogRow {
  return {
    item: `shop-api-${number}`, project_id: 'shop-api', number, type: 'bug', type_sure: true, impact: 'medium', title: `Problem ${number}`, description: '', senders: [], state: 'open',
    place: null, plan: null, reopened: false, feature_missing: false, maybe_same_as: [], merged_into: null, last_check: null, sighting_count: 1, run_count: 0,
    created_at: daysAgo(3), updated_at: daysAgo(3), ...given
  }
}

const aCheck = (at: string): BacklogRow['last_check'] => ({ result: 'still_there', commit: null, at, by: null, note: null, fixed_in: null, evidence: [] })

const NO_SOURCE = { run_id: null, finding: null, name: null, their_number: null, their_item: null, epic: null, feature: null, roadmap: null, item: null }
export function aSighting(source: Partial<BacklogSighting['source']>, how = 'known'): BacklogSighting {
  return { at: daysAgo(3), source: { ...NO_SOURCE, kind: 'person', ...source }, how, title: null, description: null, impact: null }
}

export function anItem(number: number, given: Partial<BacklogItem> = {}): BacklogItem {
  return { ...aRow(number), consequence: '', resolution: null, merged_from: [], sightings: [aSighting({}, 'filed')], history: [], ...given } as BacklogItem
}

const step = (action: string, day: number, given: Partial<BacklogItem['history'][number]> = {}): BacklogItem['history'][number] =>
  ({ at: daysAgo(day), by: 'user', action, from: null, to: null, note: null, prior_resolution: null, ...given })

export function theCounts(given: Partial<Omit<GoodCounts, 'open_by_impact'>> & { bad?: Partial<GoodCounts['open_by_impact']> } = {}): GoodCounts {
  const { bad, ...counts } = given
  return {
    project_id: 'shop-api', open: 0, planned: 0, fixed: 0, dismissed: 0, all: counts.open ?? 0, maybe_pairs: 0, proposals: [], ...counts,
    open_by_impact: { critical: 0, high: 0, medium: 0, low: 0, ...bad }
  }
}

const numbers = (rows: readonly BacklogRow[]): number[] => rows.map(({ number }) => number)
const all = (given: Partial<BacklogFilter> = {}): BacklogFilter => ({ state: 'all', type: null, impact: null, ...given })
const times = <T>(count: number, make: (index: number) => T): T[] => Array.from({ length: count }, (_, index) => make(index))

function tableChecks(): Definition[] {
  return [
    ['[R13-T1] open items are shown at first, the worst and oldest first', () => {
      const rows = [
        aRow(1, { created_at: daysAgo(1) }), aRow(2, { impact: 'high', created_at: daysAgo(2) }), aRow(3, { impact: 'high', created_at: daysAgo(3) }),
        aRow(4, { impact: 'critical', created_at: daysAgo(0) }), aRow(5, { impact: 'critical', state: 'fixed' })
      ]
      assert.deepEqual(numbers(shownRows(rows, FIRST_VIEW)), [4, 3, 2, 1])
    }],
    ['[R13-T2] equal rows have a fixed order', () => {
      for (const order of [[9, 4], [4, 9]]) {
        const rows = order.map((number) => aRow(number))
        assert.deepEqual(numbers(shownRows(rows, FIRST_VIEW)), [4, 9])
        assert.deepEqual(numbers(shownRows(rows, { filter: all(), sort: { column: 'impact', isDown: true } })), [4, 9])
      }
    }],
    ['[R13-T3] each column sorts both ways', () => {
      const rows = [
        aRow(1, { title: 'B', type: 'fix', impact: 'low', state: 'fixed', sighting_count: 3, created_at: daysAgo(5), last_check: aCheck(daysAgo(1)) }),
        aRow(2, { title: 'C', type: 'bug', impact: 'high', state: 'open', sighting_count: 1, created_at: daysAgo(9), last_check: aCheck(daysAgo(4)) }),
        aRow(3, { title: 'A', type: 'vulnerability', impact: 'medium', state: 'planned', sighting_count: 2, created_at: daysAgo(1), last_check: null })
      ]
      const up = {
        number: [1, 2, 3], title: [3, 1, 2], type: [2, 1, 3], impact: [2, 3, 1], state: [2, 3, 1], seen: [2, 3, 1], age: [3, 1, 2], checked: [1, 2, 3]
      }
      for (const column of BACKLOG_COLUMNS) {
        const [first, second] = [false, true].map((isDown) => numbers(shownRows(rows, { filter: all(), sort: { column, isDown } })))
        assert.deepEqual(first, up[column], column)
        assert.deepEqual(second, [...first].reverse(), column)
      }
      assert.deepEqual(sortAfter(sortAfter(null, 'age'), 'age'), { column: 'age', isDown: true })
      assert.equal(sortAfter({ column: 'age', isDown: true }, 'age'), null)
    }],
    ['[R13-T4] numbers are sorted as numbers', () => {
      assert.deepEqual(numbers(shownRows([2, 10, 1].map((number) => aRow(number)), { filter: all(), sort: { column: 'number', isDown: false } })), [1, 2, 10])
    }],
    ['[R13-T5] an item that was never checked has its place', () => {
      const rows = [aRow(1, { last_check: aCheck(daysAgo(0)) }), aRow(2), aRow(3, { last_check: aCheck(daysAgo(6)) })]
      const order = (isDown: boolean): number[] => numbers(shownRows(rows, { filter: all(), sort: { column: 'checked', isDown } }))
      assert.deepEqual([order(false), order(true)], [[1, 3, 2], [2, 3, 1]])
    }],
    ['[R13-T6] the state filter carries its counts', () => {
      const of = { open: 14, planned: 3, fixed: 21, dismissed: 6 }
      const rows = Object.entries(of).flatMap(([state, count]) => times(count, () => state)).map((state, index) => aRow(index + 1, { state }))
      assert.deepEqual(stateChoices(rows).map(({ label, count }) => `${label} ${count}`), ['Open 14', 'Planned 3', 'Fixed 21', 'Dismissed 6', 'All 44'])
    }],
    ['[R13-T7] the search finds number, title, text and place', () => {
      const rows = [aRow(12, { title: 'Prices', description: 'The currency is lost', place: { path: 'src/shop.py', line: 4, symbol: null, commit: null } }), aRow(7)]
      for (const words of ['12', 'prices', 'CURRENCY', 'shop.py']) assert.deepEqual(numbers(shownRows(rows, { filter: all(), sort: null }, words)), [12], words)
    }],
    ['[R13-T8] 500 rows are filtered without a call', () => {
      const three = (number: number): string => String(number).padStart(3, '0')
      const rows = times(500, (index) => aRow(index + 1, { title: `Case ${three(index + 1)}: part ${three(index + 1)} of the shop` }))
      // Nothing here could call the CLI: the rule is a function of the rows alone, and it is not asynchronous.
      assert.deepEqual(numbers(shownRows(rows, FIRST_VIEW, 'part 25')), times(10, (index) => 250 + index))
    }],
    ['[R13-T9] filters work together', () => {
      const wanted = { type: 'bug', impact: 'high', title: 'Prices are wrong' }
      const rows = [
        aRow(1, wanted), aRow(2, { ...wanted, type: 'fix' }), aRow(3, { ...wanted, impact: 'low' }), aRow(4, { ...wanted, state: 'fixed' }), aRow(5, { ...wanted, title: 'Other' })
      ]
      assert.deepEqual(numbers(shownRows(rows, { filter: { state: 'open', type: 'bug', impact: 'high' }, sort: null }, 'prices')), [1])
    }],
    ['[R13-T10] an empty result says what to take off', () => {
      const rows = times(6, (index) => aRow(index + 1))
      const { text, takeOff } = emptyResult(rows, { state: 'open', type: null, impact: 'critical' }, '')
      assert.equal(text, 'No item fits. Take off the impact “Critical”.')
      assert.deepEqual(takeOff, ['impact'])
    }],
    ['[R13-T11] joined items are no rows of their own', () => {
      assert.deepEqual(numbers(shownRows([aRow(7, { merged_into: 2 }), aRow(2)], { filter: all(), sort: null })), [2])
    }],
    ['[R13-T12] a row says that it is maybe the same', () => {
      const rows = [aRow(34, { maybe_same_as: [18] }), aRow(18)]
      assert.equal(rowWords(rows[0], partnersOf(rows[0], pairsOf(rows)), NOW).maybe, 'maybe the same as 18')
      assert.equal(rowWords(rows[1], partnersOf(rows[1], pairsOf(rows)), NOW).maybe, 'maybe the same as 34')
    }],
    ['[R13-T13] an unsure type and a reopened item say so', () => {
      assert.equal(rowWords(aRow(1, { type_sure: false }), [], NOW).unsure, 'Nobody has checked this type')
      assert.equal(rowWords(aRow(2), [], NOW).unsure, null)
      assert.equal(rowWords(aRow(3, { reopened: true }), [], NOW).isOpenAgain, true)
      assert.equal(rowWords(aRow(3, { reopened: true, state: 'fixed' }), [], NOW).isOpenAgain, false)
    }],
    ['[R13-T14] the words of the last check', () => {
      const words = [aCheck(daysAgo(0)), aCheck(daysAgo(6)), null].map((last_check) => rowWords(aRow(1, { last_check }), [], NOW).checked)
      assert.deepEqual(words, ['today', '6 d ago', 'never'])
    }],
    ['[R13-T15] a row is named for the screen reader', () => {
      assert.equal(rowWords(aRow(12, { impact: 'high', title: 'Stock goes below zero' }), [], NOW).name, 'Item 12, High, Open, Stock goes below zero')
    }],
    ['[R13-T16] only rows in the window are drawn and all are counted', () => {
      const [height, count] = [55, 500]
      for (const top of [0, 240 * height, (count - 20) * height]) {
        const { first, last } = drawnRows(count, height, top, 20 * height)
        assert.ok(first >= 0 && last <= count && first <= top / height && last >= Math.min(count, top / height + 20), `${first} to ${last} at ${top}`)
        assert.ok(last - first < 60, `${last - first} rows are drawn`)
      }
      // A list that became shorter leaves the window past its end for a moment.
      assert.deepEqual(drawnRows(3, height, 9000, 20 * height), { first: 0, last: 3 })
    }],
    ['[R13-T17] keys move through all rows', () => {
      assert.deepEqual(['ArrowDown', 'End', 'Home'].map((key) => rowAfter(key, 19, 500)), [20, 499, 0])
    }],
    ['[R13-T18] keys stop at the ends', () => {
      assert.deepEqual([rowAfter('ArrowUp', 0, 500), rowAfter('ArrowDown', 499, 500)], [0, 499])
      assert.equal(rowAfter('ArrowDown', 0, 0), null)
    }],
    ['[R13-T19] the tab bar is moved by keys', () => {
      let at = 'A'
      const went = ['ArrowRight', 'ArrowLeft', 'ArrowLeft', 'Home', 'End'].map((key) => (at = tabAfter(key, at, ['A', 'B', 'C']) ?? at))
      assert.deepEqual(went, ['B', 'A', 'C', 'A', 'C'])
      assert.equal(tabAfter('Enter', 'A', ['A', 'B', 'C']), null)
    }],
    ['[R13-T43] an older cfab is said to be one', () => {
      assert.equal(tabNotice({ state: 'unavailable' }), 'This needs a newer CFAB')
      assert.equal(NEEDS_NEWER, 'This needs a newer CFAB')
      assert.deepEqual([cardWords(undefined).text, rowNumber(undefined), decisionDot(undefined)], [null, null, null])
    }]
  ]
}

function itemChecks(): Definition[] {
  return [
    ['[R13-T20] only allowed states are offered', () => {
      assert.deepEqual(['open', 'planned', 'fixed', 'dismissed'].map((state) => statesAfter(state)), [
        ['planned', 'fixed', 'dismissed'], ['open', 'fixed', 'dismissed'], ['open'], ['open']
      ])
    }],
    ['[R13-T21] the foot of the panel fits the state', () => {
      assert.deepEqual(['open', 'planned', 'fixed', 'dismissed'].map((state) => actsOf(state)), [['plan', 'check', 'dismiss'], ['takeOut', 'check'], ['reopen'], ['reopen']])
    }],
    ['[R13-T22] the neighbours follow the present order', () => {
      assert.deepEqual(neighbours(['4', '3', '2', '1'], '3'), { previous: '4', next: '2' })
    }],
    ['[R13-T23] there is no neighbour past the ends', () => {
      assert.equal(neighbours(['4', '3'], '3').next, null)
      assert.equal(neighbours(['4', '3'], '4').previous, null)
    }],
    ['[R13-T24] a dismissal is one reason made of two parts', () => {
      assert.equal(dismissReason('It is meant to be like this', ' See the manual '), 'It is meant to be like this. See the manual')
    }],
    ['[R13-T25] something else needs a text', () => {
      assert.deepEqual(['', '   '].map((text) => dismissReason('Something else', text)), [null, null])
      assert.equal(dismissReason('Something else', 'Twice in the list'), 'Something else. Twice in the list')
    }],
    ['a number that is not known is not named', () => {
      const none = { project_id: 'shop-api', open: 0, open_by_impact: { critical: 0, high: 0, medium: 0, low: 0 } } as unknown as ProjectCounts
      const bad = { project_id: 'shop-api', problem: 'It is damaged' } as unknown as ProjectCounts
      assert.deepEqual([undefined, [bad], [], [none]].map((counts) => backlogTabLabel(counts, 'shop-api')), ['Backlog', 'Backlog', 'Backlog, 0 open items', 'Backlog, 0 open items'])
    }],
    ['only a higher number of decisions is read aloud', () => {
      assert.deepEqual([newDecisionsText(null, 2), newDecisionsText(2, 2), newDecisionsText(2, 1), newDecisionsText(1, 2)], [null, null, null, '2 decisions for you'])
    }],
    ['[R13-T26] the planned one of a pair stays', () => {
      const [planned, open] = [aRow(8, { state: 'planned', plan: { epic: 'a', feature: 'x' } }), aRow(3)]
      assert.equal(joinOf([planned, open]).stays, 8)
      assert.deepEqual(joinOf([open, planned]), { item: 'shop-api-3', into: 'shop-api-8', stays: 8 })
    }],
    ['[R13-T27] the open one stays before a closed one, and else the lower number', () => {
      assert.equal(joinOf([aRow(7), aRow(2)]).stays, 2)
      assert.equal(joinOf([aRow(9), aRow(4, { state: 'fixed' })]).stays, 9)
    }],
    ['[R13-T28] two items planned for different features cannot be made one', () => {
      const planned = (number: number, feature: string): BacklogRow => aRow(number, { state: 'planned', plan: { epic: 'a', feature } })
      assert.equal(whyNotOne([planned(8, 'x'), planned(3, 'y')]), 'Item 8 is planned for a/x and item 3 for a/y. Take one of them out of its feature first.')
      assert.equal(whyNotOne([planned(8, 'x'), planned(3, 'x')]), null)
      assert.equal(whyNotOne([planned(8, 'x'), aRow(3)]), null)
    }],
    ['[R13-T29] "They are different" names the item that holds the pointer', () => {
      const [holder, other] = [aRow(7, { maybe_same_as: [2] }), aRow(2)]
      const wanted = [{ item: 'shop-api-7', notSameAs: ['shop-api-2'] }]
      assert.deepEqual([differentChanges([holder, other]), differentChanges([other, holder])], [wanted, wanted])
    }],
    ['[R13-T30] the line for decisions with none, one and many', () => {
      const texts = pairsOf([aRow(34, { maybe_same_as: [18] }), aRow(18, { maybe_same_as: [34] }), aRow(5, { state: 'fixed', maybe_same_as: [18] })]).map(pairText)
      assert.equal(decisionLine([]), null)
      assert.deepEqual(decisionLine(texts), { lead: '1 decision for you.', text: 'Items 34 and 18 may be the same problem.' })
      assert.deepEqual(decisionLine([...texts, 'Second', 'Third']), { lead: '3 decisions for you.', text: 'Items 34 and 18 may be the same problem.' })
      assert.equal(decisionLine([...texts, 'Second', 'Third'], 4)?.text, 'Second')
    }],
    ['[R13-T31] sources are told in words', () => {
      const run = sourceWords(aSighting({ kind: 'run', run_id: 'run-0146', finding: 'B-2', feature: 'order-history' }, 'filed'))
      assert.equal(`${run.run?.label}${run.text}`, 'Run run-0146 of order-history, filed as B-2')
      assert.equal(sourceWords(aSighting({ name: 'Lee', their_number: 7 })).text, 'List from Lee, their number 7')
      assert.equal(sourceWords(aSighting({ name: 'Kim' })).text, 'List from Kim')
      assert.equal(sourceWords(aSighting({})).text, 'By hand')
    }],
    ['[R13-T32] the history is told newest first', () => {
      const item = anItem(1, {
        state: 'fixed', resolution: { kind: 'fixed', commit: 'a81c0de9', reason: null, note: null, feature: null },
        history: [
          step('filed', 9), step('planned', 8, { note: 'shop-upkeep/export-fixes' }), step('reopened', 7, { note: 'Not confirmed by the approved run: still cut' }),
          step('closed', 6, { by: null })
        ]
      })
      const lines = historyLines(item)
      assert.deepEqual(lines.map(({ text }) => text), ['Fixed in a81c0de9', 'Opened again by hand', 'Planned for shop-upkeep/export-fixes', 'Filed by hand'])
      assert.equal(lines[1].note, 'Not confirmed by the approved run: still cut')
    }],
    ['[R13-T33] an item whose feature is gone can be put back', () => {
      const plan = { epic: 'shop-upkeep', feature: 'export-fixes' }
      assert.deepEqual(featureSection(anItem(1, { state: 'planned', plan, feature_missing: true })), { text: 'Its feature is gone', link: null, canPutBack: true })
      assert.deepEqual(featureSection(anItem(1, { state: 'planned', plan })), { text: 'shop-upkeep/export-fixes', link: plan, canPutBack: false })
      assert.equal(featureSection(anItem(1)), null)
    }],
    ['[R13-T34] the place says what became of the file', () => {
      const place = { path: 'src/shop.py', line: 2, symbol: null, commit: null }
      const file = { exists: true, content: 'one\ntwo\nthree\nfour\n' }
      const gone = whereSection(place, { exists: false, content: '' }, 'gone')
      assert.deepEqual([gone.notice, gone.isLink, gone.lines], ['The file is not there any more', false, []])
      assert.equal(whereSection(place, file, 'changed').notice, 'The file changed since the last check')
      const same = whereSection(place, file, 'unchanged')
      assert.deepEqual([same.place, same.isLink, same.notice, same.lines.map(({ text }) => text)], ['src/shop.py:2', true, null, ['one', 'two', 'three']])
    }],
    ['[R13-T35] a problem the CLI knows already is named on adding', () => {
      const answer = (summary: object): Parameters<typeof addOutcome>[0] => ({ ok: true, verb: 'backlog add', extra: { backlog: { filed: [], seen_again: [], ...summary } } })
      const known = addOutcome(answer({ seen_again: ['shop-api-3'] }))
      assert.deepEqual([known.kind, known.kind === 'known' && known.item], ['known', 'shop-api-3'])
      assert.equal(addOutcome(answer({ filed: ['shop-api-9'] })).kind, 'filed')
      assert.deepEqual(addOutcome({ ok: false, verb: 'backlog add', message: 'Title cannot be empty' }), { kind: 'refused', text: 'Title cannot be empty' })
    }],
    ['[R13-T36] a refused change goes back', async () => {
      const row = aRow(12, { impact: 'low' })
      let changes: OnTheWay = {}
      const impactNow = (): string => withOnTheWay([row], changes)[0].impact
      let refuse = (): void => {}
      const refused = changeAtOnce(
        (change) => { changes = change ? { 'shop-api-12': { change, before: row.updated_at } } : {} }, { impact: 'critical' },
        () => new Promise((resolve) => { refuse = () => resolve({ ok: false, message: 'The item is joined into shop-api-2' }) })
      )
      assert.equal(impactNow(), 'critical')
      refuse()
      assert.equal(await refused, 'The item is joined into shop-api-2')
      assert.equal(impactNow(), 'low')
    }]
  ]
}

function countChecks(): Definition[] {
  return [
    ['[R13-T37] a card says what is open', () => {
      const { text, pills } = cardWords(theCounts({ open: 14, bad: { critical: 1, high: 3 } }))
      assert.deepEqual([text, ...pills.map((pill) => pill.text)], ['14 open', 'Critical 1', 'High 3'])
    }],
    ['[R13-T38] a card without bad items, an empty one and a broken one', () => {
      assert.deepEqual(cardWords(theCounts({ open: 1, bad: { low: 1 } })), { text: '1 open', pills: [], tooltip: null })
      assert.equal(cardWords(theCounts()).text, 'Backlog is empty')
      assert.deepEqual(cardWords({ project_id: 'shop-api', problem: 'Item 3 cannot be read' }), { text: null, pills: [], tooltip: 'Item 3 cannot be read' })
    }],
    ['[R13-T39] a backlog whose items are all closed is not empty', () => {
      assert.equal(cardWords(theCounts({ open: 0, fixed: 5, all: 5 })).text, '0 open')
    }],
    ['[R13-T40] the list of projects marks bad items', () => {
      assert.deepEqual(rowNumber(theCounts({ open: 6, bad: { critical: 1, high: 2 } })), { count: 6, isBad: true, label: '6 open items, 3 critical or high' })
      assert.equal(rowNumber(theCounts({ open: 0, all: 4 })), null)
    }],
    ['[R13-T41] a dot tells of decisions', () => {
      assert.equal(decisionDot(theCounts({ maybe_pairs: 1 })), '1 decision')
      assert.equal(decisionDot(theCounts()), null)
    }],
    ['[R13-T42] a saved page without the backlog opens as before', () => {
      assert.deepEqual(savedPage({ tab: 'systems' }), { tab: 'systems', item: null, proposal: null })
      assert.deepEqual(savedPage({}), { tab: 'overview', item: null, proposal: null })
      const saved = { tab: 'backlog', backlogItem: 'shop-api-12', backlogProposal: 'p-4be19c27' }
      assert.deepEqual(savedPage(saved), { tab: 'backlog', item: 'shop-api-12', proposal: 'p-4be19c27' })
    }]
  ]
}

export function backlogPageChecks(): Definition[] {
  return [...tableChecks(), ...itemChecks(), ...countChecks()]
}
