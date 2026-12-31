import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { backlogLaunch } from '../../src/shared/backlog/backlogActions'
import {
  accept, answerQuestion, botForProposal, CHANGED_MEANWHILE, compareFilters, compareFoot, compareRow, compareStart, decide, decisionOf, EMPTY_FORM, proposalLine,
  readerOf, sendersOf, startProposal, writeQueue, type CompareForm, type ProposalStart
} from '../../src/shared/backlog/compareRows'
import { fillFoot, fillHead, fillOffer, fillSwitches, FIRST_SWITCHES, isKept, shownGroups, switched, tickDecisions } from '../../src/shared/backlog/firstFill'
import { asBacklogCounts, asBacklogProposals, hasProblem } from '../../src/shared/backlogShapes'
import type { CompareEntry, FillGroup, Offer, PastRuns, ProposalSummary } from '../../src/shared/backlogShapes'
import type { SessionInfo } from '../../src/shared/ipc'
import type { CliMutateArgsMap, CliResult } from '../../src/shared/types/cli'
import type { ThrowawayAccount } from '../throwawayAccount'
import { invokerLab } from './backlogCalls'
import { aRow, daysAgo } from './backlogPage'
import { cfab, fixtureStore } from './realCli'
import type { Definition } from './runner'

const ID = 'p-4be19c27'
const does = (what: string, given: Partial<Offer> = {}): Offer => ({ do: what, impact: null, item: null, reason: null, ...given })
const HERE: NonNullable<CompareEntry['here']> = { item: 'shop-api-7', title: 'The export stops', state: 'open', impact: 'high', place: null, by: 'uid' }

function anEntry(entry: number, given: Partial<CompareEntry> = {}): CompareEntry {
  return {
    entry, text: `- Problem ${entry}`, title: `Problem ${entry}`, note: null, ticked: false, their_number: entry, their_item: null, here: null, maybe: [], differs: [],
    elsewhere: null, verdict: null, new: null, remark: null, row: 'new', label: 'New', needs: [], offers: [], default: null, decision: null, done: null, ...given
  }
}
const FILE = ['high', 'critical', 'medium', 'low'].map((impact) => does('file', { impact }))
const entries = {
  file: (n: number) => anEntry(n, { offers: [...FILE, does('same_as'), does('leave_out')], default: FILE[0] }),
  close: (n: number) => anEntry(n, { row: 'fix_here', here: HERE, offers: [does('close'), does('note'), does('leave_out')], default: does('close') }),
  note: (n: number) => anEntry(n, { row: 'fix_not_found', here: HERE, offers: [does('note'), does('leave_out')], default: does('note') }),
  words: (n: number) => anEntry(n, { row: 'differs', here: HERE, offers: [does('note'), does('leave_out')], default: does('note') }),
  nothing: (n: number) => anEntry(n, { row: 'known', here: HERE, offers: [does('nothing')], default: does('nothing') }),
  open: (n: number) => anEntry(n, { row: 'new_unsure', offers: [...FILE, does('same_as'), does('leave_out')] }),
  done: (n: number) => anEntry(n, { done: { did: 'file', item: 'shop-api-9', commit: null } })
}
const footOf = (...given: CompareEntry[]): ReturnType<typeof compareFoot> => compareFoot({ entries: given })
const filterCounts = (given: CompareEntry[]): string => compareFilters(given.map((entry) => compareRow(entry, false))).map(({ label, count }) => `${label} ${count}`).join(' | ')

const aProposal = (given: object = {}): ProposalSummary => ({
  id: ID, kind: 'compare', sender: 'Lee', state: 'waiting', read_by: [], by: 'desktop', revision: 1, rows: 8, done: 0, to_decide: 6, created_at: '2026-01-15T10:00:00Z',
  updated_at: '2026-01-15T10:00:00Z', ...given
}) as ProposalSummary

function aSession(id: string, look: 'working' | 'ended', suffix?: string): SessionInfo {
  const launchMetadata = suffix === undefined ? undefined : { initialIntent: { kind: 'workflow', workflow: 'backlog', taskSuffix: suffix } }
  return { id, look, launchMetadata } as unknown as SessionInfo
}

const good = (extra: Record<string, unknown>): CliResult => ({ ok: true, verb: 'backlog', extra })
const refusal = (message: string, reason: string): CliResult => ({ ok: false, verb: 'backlog', message, details: { reason } })

/** What starting a comparison does, in order. */
async function startOf(made: CliResult, isSent = true, isDiscarded = true): Promise<{ steps: string[]; held: (string | null)[]; said: string | null }> {
  const steps: string[] = []
  const held: (string | null)[] = []
  const note = (step: string): number => steps.push(step)
  const start: ProposalStart = {
    make: async () => { note('compare'); return made },
    send: async (id) => { note(`launch ${id}`); return isSent },
    discard: async (id) => { note(`discard ${id}`); return isDiscarded },
    open: (id) => note(`open ${id}`), hold: (id) => held.push(id), onMade: () => note('made')
  }
  const said = await startProposal(start)
  return { steps, held, said }
}

function startChecks(): Definition[] {
  const filled: CompareForm = { ...EMPTY_FORM, text: '- a problem', sender: 'Lee' }
  return [
    ['[R15-T1] a comparison can begin when text and sender are there', () => {
      const forms = [{ ...filled, text: '' }, { ...filled, sender: '' }, { ...filled, sender: '  ' }, filled]
      assert.deepEqual(forms.map((form) => compareStart(form).canCompare), [false, false, false, true])
    }],
    ['[R15-T2] a file takes the place of the pasted text', () => {
      const withFile: CompareForm = { ...filled, file: { name: 'shop-findings.md', size: 1200, source: { path: '/made-up/shop-findings.md' } } }
      const { list, name, fileText } = compareStart(withFile)
      assert.deepEqual([list, name, fileText], [{ path: '/made-up/shop-findings.md' }, 'shop-findings.md', 'shop-findings.md, 1.2 KB'])
      const without = compareStart({ ...withFile, file: null })
      assert.deepEqual([without.list, without.name, without.fileText], [{ text: '- a problem' }, undefined, null])
    }],
    ['[R15-T3] a refusal keeps what was typed', async () => {
      for (const reason of ['too_large', 'not_utf8', 'no_entries']) {
        const { steps, said } = await startOf(refusal(`Words of the CLI: ${reason}`, reason))
        // Only a proposal that was made closes the dialog, and the refusal goes beside what it holds.
        assert.deepEqual([steps, said], [['compare'], `Words of the CLI: ${reason}`])
        const { canCompare, list } = compareStart({ ...filled, refused: said })
        assert.deepEqual([canCompare, list], [true, { text: '- a problem' }])
      }
    }],
    ['[R15-T4] earlier senders of the project are offered', () => {
      assert.deepEqual(sendersOf([aRow(1, { senders: ['Lee'] }), aRow(2, { senders: ['Lee', 'Kim'] }), aRow(3)]), ['Kim', 'Lee'])
    }],
    ['[R15-T5] no bot is started when none is needed', async () => {
      assert.deepEqual((await startOf(good({ id: ID, needs_bot: false }))).steps, ['compare', 'made', `open ${ID}`])
    }],
    ['[R15-T6] the proposal is made before the launch', async () => {
      assert.deepEqual((await startOf(good({ id: ID, needs_bot: true }))).steps, ['compare', 'made', `launch ${ID}`, `open ${ID}`])
      assert.deepEqual((await startOf(good({ id: ID, needs_bot: true }), false)).steps, ['compare', 'made', `launch ${ID}`, `discard ${ID}`])
      const intent = backlogLaunch({ kind: 'compare', project: 'shop-api', proposal: ID })?.intent
      assert.deepEqual(intent, { kind: 'workflow', workflow: 'backlog', taskSuffix: ` compare shop-api proposal ${ID}` })
    }],
    ['a proposal is held back until its bot is sent, and for good when it is called off', async () => {
      const heldOf = async (...given: Parameters<typeof startOf>): Promise<(string | null)[]> => (await startOf(...given)).held
      const made = good({ id: ID, needs_bot: true })
      assert.deepEqual([await heldOf(made), await heldOf(made, false), await heldOf(good({ id: ID, needs_bot: false }))], [[ID, null], [ID], []])
      // One that could not be discarded still waits, so it has to be seen.
      assert.deepEqual(await heldOf(made, false, false), [ID, null])
    }],
    ['[R15-T7] a second bot that is cancelled leaves the proposal', async () => {
      let discards = 0
      const discard = async (): Promise<void> => { discards += 1 }
      assert.equal(await botForProposal(false, async () => false, discard), false)
      assert.equal(discards, 0)
      await botForProposal(true, async () => false, discard)
      assert.equal(discards, 1)
    }]
  ]
}

function resultChecks(): Definition[] {
  return [
    ['[R15-T8] the foot counts what would happen', () => {
      const foot = footOf(entries.file(1), entries.file(2), entries.close(3), entries.note(4), entries.words(5), entries.words(6), entries.nothing(7), entries.open(8))
      assert.equal(foot.toChoose, '1 still to choose, and it can wait.')
      assert.equal(foot.text, 'The rest: 2 filed, 1 closed, 1 note, words kept with 2 known ones. Nothing has changed yet.')
      assert.equal(foot.button, 'Accept 4 changes')
    }],
    ['[R15-T9] a dismissal counts as a change', () => {
      const dismissed = anEntry(1, { row: 'they_dismissed', here: HERE, offers: [does('dismiss'), does('nothing')], decision: does('dismiss', { reason: 'Not worth fixing' }) })
      assert.equal(footOf(dismissed, { ...entries.open(2), decision: does('same_as', { item: 'shop-api-7' }) }).changes, 1)
    }],
    ['[R15-T10] done rows are not counted again', () => {
      assert.equal(footOf(entries.done(1), entries.done(2), entries.done(3), entries.file(4)).button, 'Accept 1 change')
      const { choices, said, value } = compareRow(entries.done(1), false)
      assert.deepEqual([choices, said, value], [[], 'Filed as 9', ''])
    }],
    ['[R15-T11] with nothing to carry out accept cannot be used', () => {
      assert.equal(footOf(entries.open(1), entries.open(2)).canAccept, false)
      assert.equal(footOf(entries.open(1), entries.file(2)).canAccept, true)
    }],
    ['[R15-T12] the filter of the page', () => {
      const rows = [entries.file(1), entries.file(2), entries.close(3), entries.note(4), entries.words(5), entries.open(6), entries.nothing(7), entries.nothing(8)]
      assert.equal(filterCounts(rows), 'All 8 | To decide 6 | Nothing to do 2')
    }],
    ['[R15-T13] the question before an answer', () => {
      const open = [1, 2, 3, 4].map(entries.file)
      assert.equal(answerQuestion({ entries: [...open, entries.done(5)] }), "4 entries would say 'not decided yet'.")
      assert.equal(answerQuestion({ entries: [entries.done(1)] }), null)
    }],
    ['[R15-T14] a click is one decision with the revision shown', async () => {
      const { invoker, started } = invokerLab({ stdout: '{"ok": true, "verb": "backlog decide", "post_cascade": {"statuses": {}, "files_touched": [], "revision": 8}}' })
      const call = <Verb extends 'backlogDecide' | 'backlogAccept'>(verb: Verb, args: CliMutateArgsMap[Verb]): Promise<CliResult> => invoker.mutate(verb, args)
      await decide({ project: 'shop-api', proposal: ID, revision: 7 }, [decisionOf(3, does('file', { impact: 'high' }))], call, () => {})
      assert.deepEqual(started.map(({ argv }) => argv), [['backlog', 'decide', '--input', '-', '--revision', '7', '--', 'shop-api', ID]])
      assert.deepEqual(JSON.parse(String(started[0].options?.stdin)), { decisions: [{ entry: 3, do: 'file', impact: 'high' }] })
    }],
    ['[R15-T15] a stale click is not repeated', async () => {
      const [calls, reads] = [[] as string[], [] as number[]]
      const written = await decide({ project: 'shop-api', proposal: ID, revision: 7 }, [decisionOf(3, does('leave_out'))], async (verb) => {
        calls.push(verb)
        return refusal('The proposal has another revision', 'stale_proposal')
      }, () => reads.push(1))
      assert.deepEqual([calls, reads.length, written.said], [['backlogDecide'], 1, CHANGED_MEANWHILE])
    }],
    ['[R15-T16] accept names the revision shown', async () => {
      const calls: unknown[] = []
      await accept({ project: 'shop-api', proposal: ID, revision: 8 }, async (verb, args) => { calls.push([verb, args]); return good({ revision: 9 }) }, () => {})
      assert.deepEqual(calls, [['backlogAccept', { project: 'shop-api', proposal: ID, revision: 8 }]])
    }],
    ['a second click goes on from the first one, and not from what somebody else wrote', async () => {
      const inTurn = writeQueue()
      const seen: number[] = []
      const write = (said: string | null) => async (revision: number) => { seen.push(revision); return { revision: revision + 1, said } }
      await Promise.all([inTurn(7, write(null)), inTurn(7, write('refused')), inTurn(7, write(null))])
      assert.deepEqual(seen, [7, 8, 7])
    }]
  ]
}

function readerChecks(): Definition[] {
  const sent = ` compare shop-api proposal ${ID}`
  return [
    ['[R15-T17] a bot reads the list while its session lives', () => {
      const line = proposalLine(aProposal({ read_by: ['s1'] }), [aSession('s1', 'working')])
      assert.deepEqual([line?.text, line?.reader, line?.acts[0]], ['A bot reads the list from Lee.', 's1', 'open_bot'])
    }],
    ['[R15-T18] a bot that has not read yet is known by its work', () => {
      assert.equal(proposalLine(aProposal(), [aSession('s2', 'working', sent)])?.text, 'A bot reads the list from Lee.')
      assert.equal(readerOf({ id: 'p-00000000', read_by: [] }, [aSession('s2', 'working', sent)]), null)
    }],
    ['[R15-T19] without a live session a bot can be sent', () => {
      const line = proposalLine(aProposal({ read_by: ['s1'] }), [aSession('s1', 'ended', sent), aSession('s3', 'working', ' check shop-api shop-api-1')])
      assert.deepEqual([line?.reader, line?.acts.slice(0, 2)], [null, ['send_bot', 'discard']])
    }],
    ['[R15-T20] a list that is ready says how much is to be decided', () => {
      const line = proposalLine(aProposal({ state: 'ready' }), [])
      assert.deepEqual([line?.text, line?.acts], ['The list from Lee is compared. 6 entries to decide.', ['look']])
      assert.equal(proposalLine(aProposal({ state: 'settled' }), []), null)
    }],
    ['[R15-T21] rows a bot has not judged are being looked at', () => {
      const waiting = [1, 2].map((n) => ({ ...entries.open(n), needs: ['match'] }))
      const rows = [...waiting, entries.file(3), entries.close(4)].map((entry) => compareRow(entry, true))
      assert.deepEqual(rows.map(({ said }) => said), ['being looked at', 'being looked at', null, null])
      assert.deepEqual(rows.map(({ choices }) => choices.length > 0), [false, false, true, true])
    }],
    ['[R15-T22] a choice that no longer fits is said to be gone', () => {
      const { remark, value, isToChoose } = compareRow({ ...entries.open(1), remark: 'Changed since you chose' }, false)
      assert.deepEqual([remark, value, isToChoose], ['Changed since you chose', '', true])
    }],
    ['a sentence of the bot that ends with a full stop gets no second one', () => {
      const whyOf = (note: string): string | null =>
        compareRow({ ...entries.note(1), differs: ['note'], verdict: { match: null, check: null, fix: { result: 'not_found', commit: null, at: daysAgo(1), by: null, note, fixed_in: null, evidence: [] } } }, false).why
      for (const note of ['It is still applied', 'It is still applied.']) assert.equal(whyOf(note), 'No fix found in your code. It is still applied. Other note')
    }],
    ['[R15-T23] texts of a list are never made into links or HTML', () => {
      for (const text of ['<b>x</b>', '[a](https://example.com)', 'https://example.com']) {
        const entry = { ...entries.open(1), title: text, text }
        const row = compareRow(entry, false)
        assert.deepEqual([row.title, row.text], [text, text])
        assert.equal(answerQuestion({ entries: [entry] }), "1 entry would say 'not decided yet'.")
      }
      // The page gives them to React as strings; what would read them as Markdown or HTML is not on it.
      const page = readFileSync(join(import.meta.dirname, '../../src/renderer/backlog/CompareResult.tsx'), 'utf8')
      assert.doesNotMatch(page, /MarkdownViewer|dangerouslySetInnerHTML|href=/)
    }]
  ]
}

const past = (runs: number, problems: number, groups = problems): PastRuns => ({ project_id: 'shop-api', runs, problems, groups })

function aGroup(name: string, row: string, given: Partial<FillGroup> = {}): FillGroup {
  const offers = row === 'unsure' ? [does('leave_out'), does('open')] : [does(row), does('leave_out')]
  return {
    group: name, title: name, type: 'bug', impact: 'medium', place: null, description: null, consequence: null, runs: 1, problems: 1, check: null, reason: null, same_as: null,
    row, label: row, needs: [], offers, default: offers[0], decision: null, done: null, ...given
  }
}
const GROUPS = Object.entries({ open: 5, unsure: 1, fixed: 14, dismissed: 4 }).flatMap(([row, count]) => Array.from({ length: count }, (_, index) => aGroup(`${row}-${index}`, row)))

function fillChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R15-T24] the empty page tells of past runs', () => {
      assert.deepEqual(fillOffer(past(12, 41), true), { text: 'Your 12 past runs put off 41 problems.', button: 'Fill from 12 past runs', why: null })
    }],
    ['[R15-T25] without past runs there is no fill', () => {
      assert.equal(fillOffer(past(0, 0), true), null)
      assert.equal(fillOffer(undefined, true), null)
    }],
    ['[R15-T26] without the repository the fill is off', () => {
      assert.match(fillOffer(past(12, 41), false)?.why ?? '', /repository is not on this computer/)
    }],
    ['[R15-T27] the fill is grouped by four switches', () => {
      const texts = fillSwitches(GROUPS).map(({ kind, label, count }) => `${label} ${count} ${FIRST_SWITCHES.includes(kind)}`)
      assert.deepEqual(texts, ['Still there 5 true', 'Not sure 1 true', 'Already fixed 14 false', 'Not a problem 4 false'])
      assert.equal(fillHead({ groups: GROUPS, past_runs: 12 }).text, '24 problems, 24 after putting the same ones together. All were checked in the code of today.')
    }],
    ['[R15-T28] ticks at first', () => {
      assert.deepEqual(GROUPS.filter((group) => !isKept(group)).map(({ group }) => group), ['unsure-0'])
    }],
    ['[R15-T29] a switch changes no tick', () => {
      const before = GROUPS.map(isKept)
      let on = [...FIRST_SWITCHES]
      const shown: number[] = []
      for (const { kind } of fillSwitches(GROUPS)) for (const turn of [1, 2]) {
        on = switched(on, kind)
        if (turn === 1) shown.push(shownGroups(GROUPS, on).length)
      }
      assert.deepEqual(shown, [1, 5, 20, 10])
      assert.deepEqual([GROUPS.map(isKept), shownGroups(GROUPS, on).length], [before, 6])
    }],
    ['[R15-T30] a tick is a decision', () => {
      const [open, unsure] = [aGroup('G-1', 'open'), aGroup('G-2', 'unsure')]
      assert.deepEqual([...tickDecisions([unsure], true), ...tickDecisions([open], false)], [{ group: 'G-2', do: 'open' }, { group: 'G-1', do: 'leave_out' }])
      assert.deepEqual(tickDecisions([open], true), [])
    }],
    ['[R15-T31] the foot of the fill', () => {
      assert.equal(fillFoot(GROUPS), '5 are kept as open. The 14 fixed and 4 dismissed ones are kept too, so they are not filed again. 1 is left out.')
    }],
    ['[R15-T32] a Markdown file is written as HTML for a look', () => {
      const [source, target] = ['look.md', 'look.html'].map((name) => join(account.root, name))
      writeFileSync(source, '<!-- hidden words -->\n1. [x] One\n   <!-- hidden words -->\n2. [ ] Two\n')
      const ran = spawnSync('npx', ['tsx', join(import.meta.dirname, '../render-markdown.ts'), source, target], { encoding: 'utf8', cwd: join(import.meta.dirname, '../..') })
      assert.equal(ran.status, 0, ran.stderr)
      const html = readFileSync(target, 'utf8')
      assert.equal(html.match(/type="checkbox"/g)?.length, 2)
      assert.equal(html.match(/checked=""/g)?.length, 1)
      assert.ok(html.includes('<ol') && !html.includes('hidden words'))
    }]
  ]
}

function damagedCheck(account: ThrowawayAccount): Definition {
  return ['a proposal that cannot be read hides neither the others nor the counts, and can be discarded', () => {
    const store = fixtureStore(account)
    cfab(account, store, ['backlog', 'compare', 'atlas-portal', '--from', 'Lee', '--list-file', '-'], '- Prices have no currency\n')
    writeFileSync(join(store, 'backlogs/atlas-portal/proposals', `${ID}.json`), '{')
    const counts = asBacklogCounts(cfab(account, store, ['backlog', 'counts', 'atlas-portal']).answer.data)
    const proposals = asBacklogProposals(cfab(account, store, ['backlog', 'proposals', 'atlas-portal']).answer.data) ?? []
    assert.ok(counts && !hasProblem(counts[0]) && counts[0].proposals.some(({ id }) => id === ID))
    assert.ok(proposals.some(({ id }) => id !== ID))
    const damaged = proposals.find(({ id }) => id === ID)
    assert.deepEqual(damaged && proposalLine(damaged, [])?.acts, ['discard'])
  }]
}

export function backlogCompareChecks(account: ThrowawayAccount): Definition[] {
  return [...startChecks(), ...resultChecks(), ...readerChecks(), ...fillChecks(account), damagedCheck(account)]
}
