// Every text about bots. Time, time zone and home folder are passed in, so the words are the same everywhere.

import type { AgentClient, BotJob, BotLink, BotLook, BotNeed, BotRequest, BotStep, EndFacts, SessionInfo, SessionState } from '../ipc'
import type { RunStatus } from '../runStatus'
import type { AlertKind } from './alerts'
import { worksWithYou } from './botStatus'
import type { BotCounts } from './crew'

const SECOND = 1000
const MINUTE = 60 * SECOND
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

function days(count: number): string {
  return count === 1 ? '1 day' : `${count} days`
}

export function duration(ms: number): string {
  const length = Math.max(0, ms)
  if (length < MINUTE) return `${Math.floor(length / SECOND)} s`
  if (length < HOUR) return `${Math.floor(length / MINUTE)} min`
  return length < DAY ? `${Math.floor(length / HOUR)} h` : days(Math.floor(length / DAY))
}

/** With the next smaller unit, unless there is nothing of it. */
export function longDuration(ms: number): string {
  const length = Math.max(0, ms)
  const unit = [DAY, HOUR, MINUTE].find((each) => length >= each)
  if (!unit) return duration(length)
  const smaller = { [DAY]: HOUR, [HOUR]: MINUTE, [MINUTE]: SECOND }[unit]
  const rest = length % unit
  return rest >= smaller ? `${duration(length)} ${duration(Math.floor(rest / smaller) * smaller)}` : duration(length)
}

const BADGES: Record<BotLook, string> = {
  working: 'Working',
  waiting: 'Waiting',
  finished: 'Finished',
  resting: 'Resting',
  'not-connected': 'Not connected',
  stopped: 'Stopped',
  ended: 'Ended'
}

export function lookBadge(look: BotLook): string {
  return BADGES[look]
}

const LOOK_WORDS: Record<BotLook, string> = {
  working: 'working',
  waiting: 'waiting for you',
  finished: 'finished',
  resting: 'resting',
  'not-connected': 'not connected',
  stopped: 'stopped unexpectedly',
  ended: 'ended'
}

export function lookWords(look: BotLook): string {
  return LOOK_WORDS[look]
}

const NEEDS_IN_BAR: Record<BotNeed, string> = {
  permission: 'Asks for permission',
  question: 'Asks a question',
  auth: 'Asks you to sign in',
  'stopped-turn': 'Waiting for you',
  quiet: 'May be waiting for you',
  'stopped-unexpectedly': 'Stopped unexpectedly',
  'run-paused': 'Its run is paused',
  'run-stopped': 'Stopped before its run was finished',
  'run-failed': 'Failed'
}

export function needInBar(need: BotNeed): string {
  return NEEDS_IN_BAR[need]
}

function terminals(count: number): string {
  return count === 1 ? '1 terminal' : `${count} terminals`
}

/** `inApp`: this app shows it, which matters only when nobody else does. */
export function openWhere(elsewhere: number, inApp = false): string {
  if (elsewhere > 0) return `open in ${terminals(elsewhere)}`
  return inApp ? 'open in this app' : 'not open anywhere'
}

export function openWhereOnWall(elsewhere: number): string {
  return elsewhere > 0 ? terminals(elsewhere) : 'no window'
}

export function openWhereInBar(elsewhere: number): string {
  return elsewhere > 0 ? `Also open in ${terminals(elsewhere)}` : 'Not open anywhere else'
}

export const LEAVE_WORDS = { leave: 'Leave it running', leaveTitle: 'The same as Back: the session keeps running (Shift+Esc).' }

/** At the desk, where the bot is open in any case. */
export function openHereToo(elsewhere: number): string {
  return elsewhere > 0 ? `Here and in ${terminals(elsewhere)}` : 'Open here only'
}

/** Closing a view is one act and ending the session another, so their words have nothing in common. */
export const BAR_WORDS = { back: 'Back', backTitle: 'Back to the page (Shift+Esc). The session keeps running.', popOut: 'Pop out', end: 'End' }

const ENDS_WITH_APP = 'ends with the app'
export const SESSIONS_ARE_OFF = 'Sessions are off, so new bots end with their window.'

/** What belongs to the work of a bot that this app holds; empty for any other. */
export function whereHeld({ hold, client }: Pick<SessionInfo, 'hold' | 'client'>): string {
  if (hold !== 'app') return ''
  return client === 'codex' ? `Codex, ${ENDS_WITH_APP}` : ENDS_WITH_APP
}

export function folderName(folder: string): string {
  return folder.replace(/\/+$/, '').split('/').pop() || '/'
}

const RUN_ID_SHOWN = 8

export function titleOfLink(link: BotLink): string {
  const slug = { epic: link.epic, feature: link.feature, roadmap: link.roadmap, project: link.project, run: link.feature }[link.kind]
  return link.title ?? slug ?? link.runId?.slice(0, RUN_ID_SHOWN) ?? ''
}

/** The epic and the work, or the folder of a bot that has none. */
export function workText(bot: Pick<SessionInfo, 'link' | 'cwd'>): string {
  const { link } = bot
  if (!link) return folderName(bot.cwd)
  if (link.kind === 'epic') return link.title ?? link.epicTitle ?? ''
  const title = titleOfLink(link)
  return link.kind !== 'project' && link.epicTitle ? `${link.epicTitle} / ${title}` : title
}

const WORK_KEYS = ['feature', 'roadmap', 'epic', 'project'] as const

export interface NamedWork {
  job: string | null
  agent: string | null
  link: Record<string, unknown> | null
  folder: string
}

/** The name CFAB gives a session, as the runtime's `made_name` does. */
export function makeName({ job, agent, link, folder }: NamedWork): string {
  const key = WORK_KEYS.find((each) => link?.[each])
  const work = key ? String(link?.[key]) : String(link?.run_id ?? '').slice(0, RUN_ID_SHOWN)
  return `${job || agent || 'session'}: ${work || folderName(folder)}`
}

interface CalendarDay {
  year: number
  month: number
  day: number
  time: string
  words: string
}

function inZone(at: number, timeZone: string): CalendarDay {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone, year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
  }).formatToParts(at)
  const part = (type: string): string => parts.find((each) => each.type === type)?.value ?? ''
  const month = Number(new Intl.DateTimeFormat('en-GB', { timeZone, month: 'numeric' }).format(at))
  return {
    year: Number(part('year')),
    month,
    day: Number(part('day')),
    time: `${part('hour')}:${part('minute')}`,
    words: `${part('day')} ${part('month')}`
  }
}

/** Days are counted on the calendar, because one can have 23 or 25 hours. */
export function dayAndTime(at: number, now: number, timeZone: string): string {
  const then = inZone(at, timeZone)
  const today = inZone(now, timeZone)
  const number = (each: CalendarDay): number => Date.UTC(each.year, each.month - 1, each.day) / DAY
  const ago = number(today) - number(then)
  if (ago === 0) return `today, ${then.time}`
  if (ago === 1) return `yesterday, ${then.time}`
  return then.year === today.year ? then.words : `${then.words} ${then.year}`
}

export function shortPath(path: string, home: string): string {
  const root = home.replace(/\/+$/, '')
  if (path === root) return '~'
  return root && path.startsWith(`${root}/`) ? `~${path.slice(root.length)}` : path
}

/** How a session ended, by the cause in its record. */
export function howItEnded(ended: NonNullable<SessionInfo['ended']>): string {
  switch (ended.cause) {
    case 'exit':
      return 'you left the agent'
    case 'end':
      return 'you ended it'
    case 'computer_stopped':
      return 'the computer shut down'
    case 'helper_gone':
      return 'its helper stopped'
    case 'crash':
      return `it stopped with code ${ended.exitCode ?? 'unknown'}`
    case 'signal':
      return `it was stopped by ${ended.signal ?? 'a signal'}`
    case 'gone':
      return 'it is gone; CFAB did not see how'
    default:
      return ended.how === 'ended' ? 'it ended' : 'it stopped'
  }
}

/** Why a bot stopped unexpectedly, as a sentence. */
export function stoppedReason({ ended }: Pick<SessionInfo, 'ended'>): string {
  const words = ended ? howItEnded(ended) : 'it stopped'
  return `${words[0].toUpperCase()}${words.slice(1)}.`
}

/** `isShared`: another window shows the session too, and the smallest one decides. */
export function sizeText(cols: number, rows: number, isShared: boolean): string {
  return `${cols} × ${rows}${isShared ? ', the size of the smallest open window' : ''}`
}

export const CONNECTION_LOST = 'The connection to this bot was lost.'
export const HELPER_STOPPED = 'Its helper stopped, and the bot with it.'
export const CONNECTION_NOT_PRIVATE = "This bot can't be opened here: its connection is open to other users."

const PLAIN_LINE = /[^\p{L}\p{N}\p{P}\p{S}\p{Zs}]/gu

/** One line of a text that another program made, without what could steer a terminal or break the line. */
export function plainLine(text: unknown): string {
  return typeof text === 'string' ? text.replace(PLAIN_LINE, '').trim() : ''
}

export function refusedText(id: string, message: unknown): string {
  const words = plainLine(message).replace(/\.$/, '')
  return `This bot can't be opened here${words ? `: ${words}` : ''}. In a terminal: cfab sessions open ${id}`
}

export function parkedText(cols: number, rows: number): string {
  return `This session is ${cols}×${rows} in another window.`
}

export const STARTED_WITH = 'Started again with:'

/** So that a bot which skips permission prompts never comes back unannounced. */
export function startedAgainText(options: { args?: unknown[] | null; env?: Record<string, unknown> | null } | null | undefined): string | null {
  const said = [...Object.entries(options?.env ?? {}).map(([name, value]) => `${name}=${String(value)}`), ...(options?.args ?? []).map(String)]
  return said.length > 0 ? `${STARTED_WITH} ${plainLine(said.join(' '))}` : null
}

export function notStartedAgainText(lastLine: string): string {
  return lastLine ? `The agent did not start again: ${lastLine}` : 'The agent did not start again.'
}

export const CONVERSATION_UNKNOWN = "CFAB does not know its conversation, so it can't be reopened."

/** The phases of a factory run in Crew's words, by the names that a run's state may hold. */
const PHASE_WORDS: Record<string, string> = {
  init: 'Set up',
  initialized: 'Set up',
  stub_author: 'Contract',
  execute: 'Build',
  executing: 'Build',
  qc: 'Check',
  triage: 'Fix',
  triaging: 'Fix',
  testing: 'Test'
}

export function phaseWord(phase: string): string {
  return Object.hasOwn(PHASE_WORDS, phase) ? PHASE_WORDS[phase] : phase
}

const WAITS_FOR: Partial<Record<BotNeed, string>> = {
  permission: 'It is waiting for permission.',
  question: 'It is waiting for an answer.',
  auth: 'It is waiting for a sign-in.',
  'stopped-turn': 'It is waiting for you.',
  quiet: 'It may be waiting for you.',
  'run-stopped': 'It is waiting for you.'
}

function runSentence({ phase, isPaused, done, total }: EndFacts['runs'][number]): string {
  if (isPaused) return 'Its factory run is paused and waits for you.'
  const isBuilding = phaseWord(phase) === 'Build' && total > 0
  const where = isBuilding ? `at step ${Math.min(done + 1, total)} of ${total}` : `in the phase ${phaseWord(phase)}`
  return `Its factory run is still going${phase ? `, ${where}` : ''}.`
}

/** Only what is true, in this order. */
function endSentences(facts: EndFacts): string[] {
  if (facts.agentType === 'shell') return ['The shell and everything running in it end.']
  return [
    ...(facts.look === 'working' ? ["It is working right now. Helpers inside the agent can't be seen from here."] : []),
    ...(facts.look === 'waiting' && facts.need ? [WAITS_FOR[facts.need] ?? ''] : []),
    ...facts.runs.map(runSentence),
    ...(facts.runs.length > 0 ? ["Ending the bot stops the work, but it doesn't cancel the run. You can resume the run later."] : []),
    ...(facts.programs.length > 0 ? [`Still running in it: ${facts.programs.map(plainLine).join(', ')}.`] : []),
    ...(facts.isConversationKnown ? ['The conversation is kept, so you can also reopen the bot.'] : []),
    ...(facts.hold === 'app' ? ["It is held by this app, so it can't be reopened here."] : [])
  ].filter((sentence) => sentence !== '')
}

export interface EndQuestion {
  title: string
  button: string
  bots: { id: string; name: string; sentences: string[] }[]
}

export function endQuestion(facts: EndFacts[]): EndQuestion {
  const [only] = facts
  const bots = facts.map((each) => ({ id: each.id, name: each.name, sentences: endSentences(each) }))
  if (facts.length !== 1) return { title: `End ${facts.length} bots?`, button: `End ${facts.length} bots`, bots }
  return { title: `End ${only.name}?`, button: only.agentType === 'shell' ? 'End shell' : 'End bot', bots }
}

/** What a view says below the last picture when the agent is gone. */
export function endOfView({ how, code, signal }: { how: 'ended' | 'unexpected'; code: number | null; signal: string | null }): string {
  if (how === 'ended') return 'This bot ended.'
  const cause = signal === null ? 'crash' : 'signal'
  return `This bot stopped unexpectedly: ${howItEnded({ at: 0, how, cause, exitCode: code, signal })}.`
}

export function countsText({ bots, needYou }: BotCounts): string {
  const all = `${bots} ${bots === 1 ? 'bot' : 'bots'}`
  return needYou > 0 ? `${all}, ${needYou} ${needYou === 1 ? 'needs' : 'need'} you` : all
}

export function needYouText(count: number): string {
  return `${count} ${count === 1 ? 'bot needs' : 'bots need'} you`
}

export function unreadableText(count: number): string {
  return `${count} session ${count === 1 ? 'record' : 'records'} could not be read. cfab doctor says more.`
}

const JOB_BOTS: Record<BotJob, string> = {
  planner: 'Planner bot',
  knowledge: 'Knowledge bot',
  index: 'Index bot',
  factory: 'Factory bot',
  review: 'Review bot'
}

/** Only what the look does not say already. */
const REASONS: Partial<Record<BotNeed, string>> = {
  permission: 'permission',
  question: 'question',
  auth: 'sign-in',
  quiet: 'it may have stopped',
  'run-paused': 'its run is paused',
  'run-stopped': 'its run is not finished',
  'run-failed': 'it failed'
}

/** What a screen reader says for a face. */
export function faceLabel(job: BotJob | null, look: BotLook, need: BotNeed | null = null): string {
  const reason = need && REASONS[need]
  return `${job ? JOB_BOTS[job] : 'Bot without a job yet'}, ${lookWords(look)}${reason ? `: ${reason}` : ''}`
}

/** A dashed frame says it in the right bar. */
export function windowWords({ inOtherWindow }: Pick<SessionInfo, 'inOtherWindow'>): string {
  return inOtherWindow ? ', open in its own window' : ''
}

/** What a screen reader says for a button that opens a bot or a shell. */
export function stripLabel(session: Pick<SessionInfo, 'name' | 'agentType' | 'job' | 'look' | 'need' | 'inOtherWindow'>): string {
  const { name, agentType, job, look, need } = session
  const ofShell = look === 'waiting' ? `, ${lookWords(look)}` : ''
  return `${name}${agentType === 'shell' ? ofShell : `, ${faceLabel(job, look, need)}`}${windowWords(session)}`
}

export function helpersText(count: number): string {
  return count === 0 ? '' : count === 1 ? '1 helper' : `${count} helpers`
}

/** The job of a bot, and for a planner what it writes. */
export function jobWithStep({ job, step }: Pick<SessionInfo, 'job' | 'step'>): string {
  if (!job) return 'Bot'
  const making = job === 'planner' && step && MAKING[step]
  return making ? `${JOB_NAMES[job]}, ${making}` : JOB_NAMES[job]
}

/** What it is doing just now, for a sentence. */
export const MAKING: Record<BotStep, string> = {
  frd: 'writing the FRD', rd: 'writing the RD', plan: 'writing the plan', factory: 'building', review: 'reviewing',
  document: 'writing down what it learned', index: 'mapping folders'
}

export const NO_EARLIER_BOTS = 'No earlier bots on this computer. Bots are only known where they ran.'

/** One bot is told by what it did, when that is known. */
export function earlierText(count: number, did = ''): string {
  return count === 0 ? '' : count === 1 ? did || '1 earlier bot' : `${count} earlier bots`
}

export const NO_WORK_YET = 'No work yet'

const PERMISSIONS: Record<NonNullable<BotRequest['about']>, string> = {
  command: 'It wants to run a command that needs your permission.',
  edit: 'It wants to change a file and needs your permission.',
  plan: 'It has a plan for you to approve.',
  other: 'It needs your permission.'
}

export function permissionHeadline({ about, ofHelper }: Pick<BotRequest, 'about' | 'ofHelper'>): string {
  return ofHelper ? 'One of its helpers needs your permission.' : PERMISSIONS[about ?? 'other']
}

/** Antigravity ends the turn of a request that is denied. */
export function denyTooltip(client: SessionInfo['client']): string | undefined {
  return client === 'agy' ? 'This also stops what it is doing.' : undefined
}

export const REQUEST_BUTTONS = { allow: 'Allow once', deny: 'Deny', answer: 'Answer' }

export const CARD_BUTTONS = { desk: 'Go to its desk', open: 'Open', rest: 'Set to resting', reopen: 'Reopen', dismiss: 'Dismiss' }

export const CARD_HEADLINES = {
  waiting: 'Waiting for you',
  question: 'It has a question',
  paused: 'The run is paused',
  runStopped: 'It stopped before its run was finished',
  runFailed: 'The run failed',
  indexFailed: 'The index failed'
}

/** What a bot that waits for its user was doing when it began to wait. */
export function waitedWhile(need: BotNeed | null, step: BotStep | null): string {
  const what = need === 'question' ? CARD_HEADLINES.question : need === 'auth' ? 'It asks you to sign in' : 'It stopped'
  return `${what}${step ? ` while ${MAKING[step]}` : ''}.`
}

/** Why an ended bot has no button to come back; null when it has one. */
export function whyNoReopen({ canReopen, isConversationThere }: Pick<SessionInfo, 'canReopen' | 'isConversationThere'>): string | null {
  return isConversationThere === false ? CONVERSATION_GONE : canReopen ? null : 'conversation unknown'
}

const TEST_RESULTS: Readonly<Record<string, string>> = {
  pass: 'All its test cases passed.', fixed: 'Its test cases passed after repairs.', failing: 'Some of its test cases fail.',
  not_run: 'Its test cases were not run.', 'n/a': 'It had no test cases to run.'
}

/** Empty for a result that nobody recorded or that this app does not know. */
export function testResultText(status: string | null): string {
  return status !== null && Object.hasOwn(TEST_RESULTS, status) ? TEST_RESULTS[status] : ''
}

/** The words of `cfab sessions`, so that the two can be compared. */
const RECORDED: Record<SessionState, string> = {
  running: 'working',
  'waiting-for-input': 'waiting',
  idle: 'idle',
  exited: 'ended',
  'not-connected': 'not connected'
}

function sinceText(at: number, now: number, timeZone: string): string {
  return dayAndTime(at, now, timeZone).replace(/^today, /, '')
}

type Hovered = Pick<SessionInfo, 'name' | 'state' | 'since'> & Partial<Pick<SessionInfo, 'look' | 'need' | 'step'>>

export function botTooltip({ name, state, since, look, need, step = null }: Hovered, now: number, timeZone: string): string {
  const at = `since ${sinceText(since, now, timeZone)}`
  if (look !== 'waiting' || !need) return `${name}, ${RECORDED[state]} ${at}`
  if (need === 'quiet') return `${name}: ${needInBar(need)} ${at}`
  const isTalk = need === 'question' || need === 'auth' || need === 'stopped-turn'
  return `${name}: ${CARD_HEADLINES.waiting} ${at}. ${isTalk ? waitedWhile(need, step) : `${needInBar(need)}.`}`
}

/** A stop can be put aside; a question has to be answered. */
export function canRest(need: BotNeed | null): boolean {
  return need === 'stopped-turn' || need === 'quiet' || need === 'run-stopped'
}

type Timed = Pick<SessionInfo, 'since' | 'openElsewhere' | 'openHere' | 'hold' | 'client'>

export function whereText(bot: Omit<Timed, 'since'>): string {
  return whereHeld(bot) || openWhere(bot.openElsewhere, bot.openHere)
}

export function workingLine(bot: Timed, now: number): string {
  return `working for ${duration(now - bot.since)}, ${whereText(bot)}`
}

export function restingLine({ since }: Pick<SessionInfo, 'since'>, now: number): string {
  return `idle ${duration(now - since)}`
}

export function finishedLine({ since }: Pick<SessionInfo, 'since'>, now: number): string {
  return `finished ${duration(now - since)} ago`
}

/** What is left of the run of a factory bot that has nothing to do. */
export function runNote({ run }: Pick<SessionInfo, 'run'>): string | null {
  if (run?.status !== 'running') return null
  return run.paused ? 'its run is paused' : 'its run is not finished'
}

/** What stands in place of the groups when there is none to show. */
export function crewText(all: readonly unknown[], found: readonly unknown[], query: string): string | null {
  if (all.length === 0) return 'No bots yet. Send one, or start a session in a terminal.'
  return found.length === 0 ? `No bot fits "${query.trim()}".` : null
}

export function memoryText(bytes: number): string {
  const mega = bytes / (1024 * 1024)
  return mega < 1000 ? `${Math.round(mega)} MB` : `${(mega / 1024).toFixed(1)} GB`
}

export const NOT_CONNECTED =
  "It was started without the session helper, so it can't be opened here. Exit it in its terminal, then reopen it from the ended bots."

export type RenameStep = { do: 'close' | 'take-away' | 'nothing' } | { do: 'rename'; name: string }

/** What the button of the dialog `Rename bot` does; a name that CFAB made must not become a given one by Enter alone. */
export function renameStep({ name, nameWithout }: Pick<SessionInfo, 'name' | 'nameWithout'>, typed: string): RenameStep {
  const wanted = typed.trim()
  if (wanted === name) return { do: 'close' }
  if (wanted) return { do: 'rename', name: wanted }
  return { do: nameWithout === null ? 'nothing' : 'take-away' }
}

/** The line below the field for a new name. */
export function goBackLine({ nameWithout }: Pick<SessionInfo, 'nameWithout'>): string | null {
  return nameWithout === null ? null : `Leave it empty to go back to ${nameWithout}.`
}

export function tileTime(bot: Pick<SessionInfo, 'look' | 'since'>, now: number): string {
  if (bot.look === 'finished') return finishedLine(bot, now)
  return bot.look === 'resting' ? restingLine(bot, now) : duration(now - bot.since)
}

export function tileWhere(bot: Omit<Timed, 'since'>): string {
  return whereHeld(bot) || openWhereOnWall(bot.openElsewhere)
}

/** What a helper holds says itself that it waits, and its question belongs to nobody but the user. */
export function tileGuess({ hold, guessedWords }: Pick<SessionInfo, 'hold' | 'guessedWords'>): string | null {
  return hold === 'app' ? (guessedWords ?? null) : null
}

export const JOB_NAMES: Record<BotJob, string> = { planner: 'Planner', knowledge: 'Knowledge', index: 'Index', factory: 'Factory', review: 'Review' }

/** What a bot of this job is called in a sentence. */
export function botOfJob(job: BotJob | null): string {
  return job === null ? 'bot' : job === 'planner' ? 'planner' : `${JOB_NAMES[job].toLowerCase()} bot`
}

/** What a bot does and on what, or the name that the user gave it. */
function calledInAlert({ name, nameWithout, job, link }: Pick<SessionInfo, 'name' | 'nameWithout' | 'job' | 'link'>): string {
  const what = nameWithout === null && link ? titleOfLink(link) : name
  return job && (link || nameWithout !== null) ? `${JOB_NAMES[job]}: ${what}` : name
}

const CALLS: Partial<Record<AlertKind, string>> = {
  permission: 'needs your permission',
  auth: 'asks you to sign in',
  'run-paused': 'is paused and waits for you',
  'run-stopped': 'stopped before its run was finished',
  'stopped-unexpectedly': 'stopped unexpectedly'
}

export type AlertedBot = Pick<SessionInfo, 'name' | 'nameWithout' | 'agentType' | 'job' | 'link' | 'hold' | 'guessedWords' | 'run'>

/** An alert can be read by whoever looks at the screen, so of a held bot it never has what it asks. */
export function alertWords(bot: AlertedBot, kind: AlertKind): { title: string; body: string } {
  if (kind === 'shell') return { title: `${bot.name} needs you`, body: tileGuess(bot) ?? 'It waits for input.' }
  const { job, link, run } = bot
  const called = calledInAlert(bot)
  const place = link?.kind !== 'epic' && link?.epicTitle ? link.epicTitle : ''
  const body = kind === 'question' ? (tileGuess(bot) ?? place) : place
  if (kind === 'finished' || kind === 'run-failed') {
    const what = link ? titleOfLink(link) : bot.name
    if (run) return { title: runWords(workOfRunBy(bot) ?? run.feature ?? what, run.status), body }
    if (job === 'index') return { title: `The index of ${what} ${kind === 'finished' ? 'is finished' : 'failed'}`, body }
    return { title: `${called} has finished`, body }
  }
  const call = kind === 'question' && !worksWithYou(job) ? 'has a question' : (CALLS[kind] ?? 'is waiting for you')
  return { title: `${called} ${call}`, body }
}

/** What the feature of a bot's run is called, when the bot is on that feature and its name is known. */
export function workOfRunBy({ link, run }: Pick<SessionInfo, 'link' | 'run'>): string | null {
  return link?.title && link.feature && (!run?.feature || run.feature === link.feature) ? link.title : null
}

const RUN_ENDS: Partial<Record<RunStatus, string>> = { completed_with_findings: 'finished with findings', failed: 'failed', cancelled: 'was cancelled' }

/** The title for a run whose end or pause is told. */
export function runWords(called: string, status: RunStatus | 'paused'): string {
  return `The run for ${called} ${status === 'paused' ? 'is paused and waits for you' : (RUN_ENDS[status] ?? 'finished')}`
}

const NUMBERS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten']

/** The words around the list of what ends with the app. */
export function quitWords({ ending, staying }: { ending: readonly unknown[]; staying: number }): { lead: string; staying: string | null; button: string } {
  const count = ending.length
  return {
    lead: count === 1 ? 'One thing ends with the app:' : `${NUMBERS[count] ?? count} things end with the app:`,
    staying: staying === 0 ? null : staying === 1 ? 'Your other bot keeps running.' : `Your other ${staying} bots keep running.`,
    button: `Quit and end ${count}`
  }
}

export function quitNotice(staying: number): { title: string; body: string } {
  return {
    title: `CFAB is closed. ${staying === 1 ? '1 bot keeps' : `${staying} bots keep`} running.`,
    body: 'They are here when you open the app again. In a terminal, type cfab sessions.'
  }
}

export const CONVERSATION_GONE = 'Its conversation is gone'
export const NEW_BOT_NEVER_RAN = 'The new bot did not keep running, so the old one was left as it is.'

/** Why a bot that handed its work over was not ended. */
export function keptRunningText({ job, look }: Pick<SessionInfo, 'job' | 'look'>): string {
  return `The ${job ? JOB_NAMES[job].toLowerCase() : 'old'}${job === 'planner' ? '' : ' bot'} ${look === 'working' ? 'is working again' : 'is asking something'}, so it was left running.`
}

export const GONE_BEFORE = 'It was answered elsewhere.'
export const REPLACED = 'It was replaced by another question.'
export const UNKNOWN_WHETHER = 'It is not known whether the answer arrived.'
export const AWAY = 'It cannot be reached from here at the moment, so nothing was sent. Go to its desk.'
export const BUSY_ANSWERING = 'An answer to it is on its way.'

const NOT_SENT: Record<string, string> = {
  over: GONE_BEFORE,
  typed: 'Someone typed in it, so nothing was sent.',
  not_shown: 'Its screen shows something else, so nothing was sent. Go to its desk.',
  busy: 'It is busy with something else, so nothing was sent. Go to its desk.'
}

/** Why an answer or a reply did not get to its bot, from the helper's word for it. */
export function notSentText(why: string, what: 'answer' | 'reply'): string {
  if (Object.hasOwn(NOT_SENT, why)) return NOT_SENT[why]
  if (why !== 'unclear') return 'It was not sent. Go to its desk.'
  return what === 'reply'
    ? 'It was typed but not sent, because the prompt held something else. Go to its desk.'
    : 'The answer does not fit the question, so nothing was sent. Go to its desk.'
}

export const CLIENT_NAMES: Record<AgentClient, string> = { claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' }

export function whatEnds({ agentType, client }: Pick<SessionInfo, 'agentType' | 'client'>): string {
  return agentType === 'shell' || !client ? 'plain shell' : CLIENT_NAMES[client]
}
