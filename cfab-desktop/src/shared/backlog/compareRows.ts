// A list from somebody else beside the project's own backlog: starting it, its rows, and what a click on them does.
// What a list says is only ever text here; nothing in it is read as a link, as HTML or as Markdown.

import type { BacklogCheck, BacklogRow, CompareEntry, Comparison, Offer, ProposalSummary } from '../backlogShapes'
import { isDamaged } from '../backlogShapes'
import type { SessionInfo } from '../ipc'
import type { BacklogDecision, BacklogListSource, CliMutateArgsMap, CliResult } from '../types/cli'
import { isOver } from '../bots/crew'
import { sendForProposal } from './backlogActions'
import { itemOf } from './backlogIds'
import { capital, placeText } from './backlogRows'
import { counted } from './backlogText'

export interface ChosenFile {
  name: string
  size: number | null
  source: Exclude<BacklogListSource, { text: string }>
}

export interface CompareForm {
  text: string
  sender: string
  file: ChosenFile | null
  refused: string | null
}

export const EMPTY_FORM: CompareForm = { text: '', sender: '', file: null, refused: null }

/** The CLI takes one line of at most this many characters. */
export const LONGEST_SENDER = 80

function sizeText(bytes: number): string {
  if (bytes < 1000) return counted(bytes, 'byte')
  return bytes < 1_000_000 ? `${(bytes / 1000).toFixed(1)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`
}

/** The pasted text stays in its field while a file takes its place. */
export function compareStart({ text, sender, file }: CompareForm): { canCompare: boolean; list: BacklogListSource; name: string | undefined; fileText: string | null } {
  return {
    canCompare: sender.trim() !== '' && (file !== null || text.trim() !== ''),
    list: file ? file.source : { text },
    name: file?.name,
    fileText: file && (file.size === null ? file.name : `${file.name}, ${sizeText(file.size)}`)
  }
}

export function sendersOf(rows: readonly Pick<BacklogRow, 'senders'>[], proposals: readonly ProposalSummary[] = []): string[] {
  const names = [...rows.flatMap(({ senders }) => senders), ...proposals.flatMap((each) => (isDamaged(each) || !each.sender ? [] : [each.sender]))]
  return [...new Set(names)].sort((one, other) => one.localeCompare(other))
}

/** Sends the bot for a proposal. A new one that the user calls off is thrown away, one that waits already stays. */
export async function botForProposal(isNew: boolean, send: () => Promise<boolean>, discard: () => Promise<unknown>): Promise<boolean> {
  if (!isNew) return send()
  return (await sendForProposal(async () => ((await send()) ? true : null), discard)) !== null
}

export interface ProposalStart {
  make: () => Promise<CliResult>
  send: (id: string) => Promise<boolean>
  /** False when it is still there. */
  discard: (id: string) => Promise<boolean>
  open: (id: string) => void
  /** Names the proposal while only the launch dialog asks about it. Null as soon as it is one that stays. */
  hold: (id: string | null) => void
  /** The proposal is there, so the dialog that asked for it has done its work. */
  onMade: () => void
}

/** Makes the proposal first, because the bot's request names it. Gives the CLI's words when it was refused. */
export async function startProposal({ make, send, discard, open, hold, onMade }: ProposalStart): Promise<string | null> {
  const made = await make()
  const id = made.extra?.id
  if (!made.ok || typeof id !== 'string') return made.message ?? 'It could not be started.'
  onMade()
  if (made.extra?.needs_bot !== true) {
    open(id)
    return null
  }
  hold(id)
  let isGone = false
  if (await botForProposal(true, () => send(id), async () => { isGone = await discard(id) })) open(id)
  // The list still names a discarded one until it is read again.
  if (!isGone) hold(null)
  return null
}

const NO_CHANGE = new Set(['nothing', 'leave_out'])

const numberOf = (item: string | null | undefined): string => String(itemOf(item ?? '')?.number ?? item ?? '')

/** What would happen with an entry: the user's choice, else the one that was made for them. */
const choiceOf = ({ decision, default: usual, done }: CompareEntry): Offer | null => (done ? null : decision ?? usual)

const keyOf = (offer: Offer): string => [offer.do, offer.impact ?? '', offer.item ?? ''].join(' ')

function offerText(offer: Offer, entry: CompareEntry): string {
  switch (offer.do) {
    case 'file': return `File it${entry.row === 'maybe' ? ' as new' : ''}, ${offer.impact ?? ''}`
    case 'same_as': return offer.item ? `The same as ${numberOf(offer.item)}` : 'The same as…'
    case 'close': return `Close ${numberOf(entry.here?.item)} as fixed`
    case 'note': return entry.row === 'differs' ? 'Keep their text with it' : 'Keep open, add a note'
    case 'dismiss': return 'Dismiss it here too'
    case 'leave_out': return 'Leave it out'
    default: return 'Nothing to do'
  }
}

function doneText({ done, row }: CompareEntry): string {
  const number = numberOf(done?.item)
  switch (done?.did) {
    case 'file': return `Filed as ${number}`
    case 'same_as': return `Kept with ${number}`
    case 'close': return `Closed ${number} as fixed`
    case 'note': return row === 'differs' ? `Their text is kept with ${number}` : `A note was added to ${number}`
    case 'dismiss': return `Dismissed ${number}`
    case 'leave_out': return 'Left out'
    default: return 'Nothing to do'
  }
}

const FOUND: Record<string, string> = { still_there: 'it is there', gone: 'not found', unclear: 'not clear' }

/** A bot's own words may end with a full stop already. */
const sentences = (parts: readonly (string | null | undefined)[]): string =>
  parts.filter(Boolean).reduce<string>((text, part) => (text ? `${text}${/[.!?…]\s*$/.test(text) ? ' ' : '. '}${part}` : `${part}`), '')

function checkText(check: BacklogCheck | null | undefined): string | null {
  if (!check) return null
  const seen = check.evidence.map(({ ref, note }) => [ref, note].filter(Boolean).join(' ')).filter(Boolean).join('; ')
  return sentences([`Checked: ${FOUND[check.result] ?? check.result}`, seen, check.note])
}

function fixText({ verdict }: CompareEntry): string | null {
  const fix = verdict?.fix
  if (!fix) return null
  if (fix.result !== 'there') return sentences(['No fix found in your code', fix.note])
  return `The fix is in your code${fix.fixed_in ?? fix.commit ? `, commit ${(fix.fixed_in ?? fix.commit ?? '').slice(0, 8)}` : ''}`
}

export interface HereWords {
  item: string
  number: string
  title: string
  state: string
  place: { text: string; path: string; line: number | null } | null
}

function hereWords(item: Pick<NonNullable<CompareEntry['here']>, 'item' | 'title' | 'state' | 'place'>): HereWords {
  const text = placeText(item.place)
  const path = item.place?.path
  return { item: item.item, number: numberOf(item.item), title: item.title, state: capital(item.state), place: text && path ? { text, path, line: item.place?.line ?? null } : null }
}

export interface RowChoice {
  value: string
  text: string
  offer: Offer
}

export interface CompareRow {
  entry: number
  title: string
  /** Everything that the sender wrote about it. */
  text: string
  isTicked: boolean
  theirs: string
  row: string
  label: string
  here: HereWords[]
  /** Stands where no item does. */
  notHere: string | null
  why: string | null
  /** What was done, or what a bot is still doing; there is no choice then. */
  said: string | null
  choices: RowChoice[]
  /** Empty while nothing is chosen. */
  value: string
  canTakeBack: boolean
  isToChoose: boolean
  isToDecide: boolean
  remark: string | null
}

/** *isBeingRead* is true while a bot works on the list: what it has not judged yet is left alone until then. */
export function compareRow(entry: CompareEntry, isBeingRead: boolean): CompareRow {
  const isWaiting = isBeingRead && !entry.done && entry.needs.length > 0
  const choice = choiceOf(entry)
  const choices = entry.offers.map((offer) => ({ value: keyOf(offer), text: offerText(offer, entry), offer }))
  if (choice && !choices.some(({ value }) => value === keyOf(choice))) choices.unshift({ value: keyOf(choice), text: offerText(choice, entry), offer: choice })
  const isOnlyNothing = entry.offers.every((offer) => offer.do === 'nothing')
  const their = entry.their_number === null ? [] : [`their no. ${entry.their_number}`]
  const here = [...(entry.here ? [entry.here] : []), ...entry.maybe].map(hereWords)
  const { verdict } = entry
  return {
    entry: entry.entry, title: entry.title, text: entry.text, isTicked: entry.ticked, theirs: [...their, ...(entry.ticked ? ['ticked'] : [])].join(', '),
    row: entry.row, label: entry.label, here,
    notHere: here.length > 0 || entry.row === 'no_entry' ? (entry.elsewhere ? `Item of ${itemOf(entry.elsewhere)?.project ?? entry.elsewhere}` : null) : 'Not in your backlog',
    why: sentences([verdict?.match?.why, fixText(entry), checkText(verdict?.check), entry.differs.length > 0 ? `Other ${entry.differs.join(', ')}` : null]) || null,
    said: entry.done ? doneText(entry) : isWaiting ? 'being looked at' : isOnlyNothing ? 'Nothing to do' : null,
    choices: entry.done || isWaiting ? [] : choices, value: choice && !isWaiting ? keyOf(choice) : '',
    canTakeBack: entry.decision !== null && entry.default === null,
    isToChoose: !entry.done && !isWaiting && choice === null, isToDecide: !entry.done && !isOnlyNothing, remark: entry.remark
  }
}

export type CompareFilter = 'all' | 'to_decide' | 'nothing'

export function compareFilters(rows: readonly CompareRow[]): { filter: CompareFilter; label: string; count: number }[] {
  const open = rows.filter(({ isToDecide }) => isToDecide).length
  return [
    { filter: 'all', label: 'All', count: rows.length }, { filter: 'to_decide', label: 'To decide', count: open },
    { filter: 'nothing', label: 'Nothing to do', count: rows.length - open }
  ]
}

export function filteredRows(rows: readonly CompareRow[], filter: CompareFilter): CompareRow[] {
  return rows.filter(({ isToDecide }) => filter === 'all' || isToDecide === (filter === 'to_decide'))
}

export interface CompareFoot {
  toChoose: string | null
  text: string
  changes: number
  button: string
  canAccept: boolean
}

/** What accepting would do. Their words at a known item are named and not counted: the item stays what it is. */
export function compareFoot({ entries }: Pick<Comparison, 'entries'>): CompareFoot {
  const open = entries.filter(({ done }) => !done)
  const chosen = open.flatMap((entry) => {
    const choice = choiceOf(entry)
    return choice ? [choice.do === 'same_as' || (choice.do === 'note' && entry.row === 'differs') ? 'words' : choice.do] : []
  })
  const count = (what: string): number => chosen.filter((each) => each === what).length
  const parts = [
    [count('file'), 'filed'], [count('close'), 'closed'], [count('dismiss'), 'dismissed'], [count('note'), count('note') === 1 ? 'note' : 'notes']
  ].filter(([number]) => number !== 0).map(([number, word]) => `${number} ${word}`)
  if (count('words') > 0) parts.push(`words kept with ${counted(count('words'), 'known one')}`)
  const changes = chosen.filter((each) => !NO_CHANGE.has(each) && each !== 'words').length
  const [toChoose, isStarted] = [open.length - chosen.length, open.length < entries.length]
  return {
    toChoose: toChoose > 0 ? `${toChoose} still to choose, and it can wait.` : null,
    text: [
      parts.length > 0 ? `${toChoose > 0 ? 'The rest: ' : ''}${parts.join(', ')}.` : null, open.length === 0 ? 'Everything is done.' : isStarted ? null : 'Nothing has changed yet.'
    ].filter(Boolean).join(' '),
    changes, button: changes > 0 ? `Accept ${counted(changes, 'change')}` : 'Accept', canAccept: chosen.length > 0
  }
}

/** Asked before an answer is written, or null when it would be complete. An item of another project is answered as that. */
export function answerQuestion({ entries }: Pick<Comparison, 'entries'>): string | null {
  const open = entries.filter(({ done, elsewhere }) => !done && !elsewhere).length
  return open === 0 ? null : `${counted(open, 'entry', 'entries')} would say 'not decided yet'.`
}

export const decisionOf = (entry: number, offer: Offer | null, given: { item?: string; reason?: string } = {}): BacklogDecision => ({
  entry, do: offer?.do ?? null, impact: offer?.impact ?? undefined, item: given.item ?? offer?.item ?? undefined, reason: given.reason
})

export const CHANGED_MEANWHILE = 'The list changed since you saw it. It is shown again as it is now.'

export interface Written {
  revision: number
  said: string | null
}

/**
 * One write with the revision that the user saw. When another one came first it is not repeated, because the user has
 * not seen what they would decide about now.
 */
async function writeOnce(revision: number, write: () => Promise<CliResult>, readAgain: () => void): Promise<Written> {
  const result = await write()
  readAgain()
  if (result.ok) return { revision: typeof result.extra?.revision === 'number' ? result.extra.revision : revision, said: null }
  return { revision, said: result.details?.reason === 'stale_proposal' ? CHANGED_MEANWHILE : result.message ?? 'The change was refused.' }
}

type Call = <Verb extends 'backlogDecide' | 'backlogAccept'>(verb: Verb, args: CliMutateArgsMap[Verb]) => Promise<CliResult>

export function decide(at: { project: string; proposal: string; revision: number }, decisions: BacklogDecision[], call: Call, readAgain: () => void): Promise<Written> {
  return writeOnce(at.revision, () => call('backlogDecide', { ...at, decisions }), readAgain)
}

export function accept(at: { project: string; proposal: string; revision: number }, call: Call, readAgain: () => void): Promise<Written> {
  return writeOnce(at.revision, () => call('backlogAccept', at), readAgain)
}

/** One write after the other: an own click before this one is part of what the user sees, somebody else's change is not. */
export function writeQueue(): (shown: number, write: (revision: number) => Promise<Written>) => Promise<Written> {
  let last: Promise<unknown> = Promise.resolve()
  let answered = 0
  return (shown, write) => {
    const written = last.then(() => write(Math.max(shown, answered))).then((result) => {
      answered = result.said ? 0 : result.revision
      return result
    })
    last = written
    return written
  }
}

/** The session that reads the text of a proposal, or that was sent for it and has not read it yet. */
export function readerOf(proposal: { id: string; read_by: readonly string[] }, sessions: readonly SessionInfo[]): string | null {
  const live = sessions.filter((session) => !isOver(session))
  const isSentFor = ({ launchMetadata }: SessionInfo): boolean => {
    const intent = launchMetadata?.initialIntent
    return intent?.kind === 'workflow' && intent.workflow === 'backlog' && intent.taskSuffix.trim().split(/\s+/).includes(proposal.id)
  }
  return (live.find(({ id }) => proposal.read_by.includes(id)) ?? live.find(isSentFor))?.id ?? null
}

export interface ProposalLine {
  text: string
  /** The bot to open. */
  reader: string | null
  acts: ('look' | 'open_bot' | 'send_bot' | 'discard')[]
}

/** The line above the table for a proposal, or null when it is done. */
export function proposalLine(proposal: ProposalSummary, sessions: readonly SessionInfo[]): ProposalLine | null {
  if (isDamaged(proposal)) return { text: `A comparison cannot be read: ${proposal.problem}`, reader: null, acts: ['discard'] }
  if (proposal.state === 'settled') return null
  const isFill = proposal.kind === 'fill'
  const list = `the list from ${proposal.sender ?? ''}`
  if (proposal.state === 'ready') {
    const left = isFill ? `${counted(proposal.to_decide, 'problem')} to look at.` : `${counted(proposal.to_decide, 'entry', 'entries')} to decide.`
    return { text: `${isFill ? 'What past runs left behind is checked' : `${capital(list)} is compared`}. ${left}`, reader: null, acts: ['look'] }
  }
  const reader = readerOf(proposal, sessions)
  if (reader) return { text: isFill ? 'A bot looks at what past runs left behind.' : `A bot reads ${list}.`, reader, acts: ['open_bot', 'look'] }
  return { text: isFill ? 'What past runs left behind waits for a bot.' : `${capital(list)} waits for a bot.`, reader: null, acts: ['send_bot', 'discard', 'look'] }
}
