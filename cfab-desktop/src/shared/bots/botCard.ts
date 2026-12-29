// What the card of a bot says and which buttons it has. Where nothing here gives an answer, it leads to the desk.

import type { BotRequest, BotStep, SessionInfo } from '../ipc'
import { REPLIES, type RunReply } from '../runStatus'
import { worksWithYou } from './botStatus'
import { CONVERSATION_GONE, CONVERSATION_UNKNOWN, NOT_CONNECTED, canRest, stoppedReason } from './botText'
import { editOf, visibleText, type ShownEdit } from './shownText'

export type CardButton = 'desk' | 'open' | 'reopen' | 'resume-run' | 'dismiss' | 'rest'

/** One request on a card. */
export interface CardBlock {
  id: string
  headline: string
  /** The command or whatever else is asked, with everything in it made visible. */
  text: string | null
  edit: ShownEdit | null
  questions: BotRequest['questions']
  /** Which buttons it gets; null where it can only be answered at the desk. */
  way: 'permission' | 'question' | null
  denyTooltip: string | undefined
}

export interface BotCard {
  headline: string
  lines: string[]
  blocks: CardBlock[]
  /** What a paused run says besides its reason. */
  pause: { label: string; text: string }[]
  replies: readonly RunReply[]
  buttons: CardButton[]
}

/** What came back from the last answer or reply of a card, in words. */
export interface Refusals {
  answer?: string | null
  reply?: string | null
}

const MAKING: Record<BotStep, string> = {
  frd: 'writing the FRD', rd: 'writing the RD', plan: 'writing the plan', factory: 'building', review: 'reviewing',
  document: 'writing down what it learned', index: 'mapping folders'
}

export function stoppedWhile(step: BotStep | null): string {
  return `It stopped${step ? ` while ${MAKING[step]}` : ''}.`
}

const PERMISSIONS: Record<NonNullable<BotRequest['about']>, string> = {
  command: 'It wants to run a command that needs your permission.',
  edit: 'It wants to change a file and needs your permission.',
  plan: 'It has a plan for you to approve.',
  other: 'It needs your permission.'
}

function headlineOf({ kind, about, ofHelper }: BotRequest): string {
  if (kind === 'question') return 'It has a question'
  return ofHelper ? 'One of its helpers needs your permission.' : PERMISSIONS[about ?? 'other']
}

function blockOf(request: BotRequest, { client }: Pick<SessionInfo, 'client'>): CardBlock {
  const { id, kind, about, text, questions } = request
  const isAnswerable = request.canAnswer && about !== 'plan'
  return {
    id,
    headline: headlineOf(request),
    text: kind === 'permission' && text ? visibleText(text) : null,
    edit: about === 'edit' && text ? editOf(text) : null,
    questions: kind === 'question' ? questions : [],
    way: isAnswerable ? kind : null,
    denyTooltip: client === 'agy' && kind === 'permission' ? 'This also stops what it is doing.' : undefined
  }
}

const EMPTY: BotCard = { headline: '', lines: [], blocks: [], pause: [], replies: [], buttons: ['desk'] }

/** A run that was cut off, by a bot that is gone or in another state than it. */
function canResumeRun({ job, run }: Pick<SessionInfo, 'job' | 'run'>): boolean {
  return job === 'factory' && run?.status === 'running' && run.canResume
}

function requestCard(bot: SessionInfo, { answer }: Refusals): BotCard {
  const blocks = [...bot.requests].sort((one, other) => one.since - other.since).map((request) => blockOf(request, bot))
  const isTooLong = bot.requests.some(({ why }) => why === 'too_long')
  const isAtDesk = worksWithYou(bot.job) || blocks.some(({ way }) => way === null)
  return {
    ...EMPTY,
    headline: blocks.length === 1 ? blocks[0].headline : `${blocks.length} requests wait for you`,
    lines: [...(answer ? [answer] : []), ...(isTooLong ? ['It is too long to be shown here.'] : [])],
    blocks,
    buttons: [isAtDesk ? 'desk' : 'open']
  }
}

function pausedCard(bot: SessionInfo, { reply }: Refusals): BotCard {
  const { run, state, requests, isFollowed, look } = bot
  const pause = [
    ...(run?.pause?.step ? [{ label: 'Step', text: run.pause.step }] : []),
    ...(run?.pause?.check ? [{ label: 'To check', text: run.pause.check }] : [])
  ]
  const card: BotCard = { ...EMPTY, headline: 'The run is paused', lines: run?.reason ? [run.reason] : [], pause }
  if (look === 'ended' || look === 'stopped') return { ...card, buttons: run?.canResume ? ['resume-run'] : [] }
  const why = reply ?? (requests.length > 0 || state === 'waiting-for-input' ? 'It is asking something, so no reply can be sent from here.'
    : !isFollowed ? 'Its session helper is older than this app, so no reply can be sent from here.' : null)
  return why === null ? { ...card, replies: REPLIES, buttons: ['open'] } : { ...card, lines: [...card.lines, why] }
}

function stoppedCard(bot: SessionInfo): BotCard {
  const { canReopen, isConversationThere } = bot
  const buttons: CardButton[] = [...(canReopen ? ['reopen' as const] : []), ...(canResumeRun(bot) ? ['resume-run' as const] : []), 'dismiss']
  const why = canReopen ? [] : [isConversationThere === false ? `${CONVERSATION_GONE}.` : CONVERSATION_UNKNOWN]
  return { ...EMPTY, headline: 'It stopped unexpectedly', lines: [stoppedReason(bot), ...why], buttons }
}

/** The card of a bot that needs the user, or null for one that does not. */
export function cardOf(bot: SessionInfo, refused: Refusals = {}): BotCard | null {
  const { need, look, run, job, index, step } = bot
  if (look === 'not-connected') return { ...EMPTY, lines: [NOT_CONNECTED], buttons: [] }
  if (need === 'run-paused' || (look === 'ended' && run?.paused)) return pausedCard(bot, refused)
  if (need === null) return null
  if (need === 'stopped-unexpectedly') return stoppedCard(bot)
  if (bot.requests.length > 0) return requestCard(bot, refused)
  const said = refused.answer ? [refused.answer] : []
  const rest: CardButton[] = canRest(need) ? ['desk', 'rest'] : ['desk']
  if (need === 'run-stopped') return { ...EMPTY, headline: 'It stopped before its run was finished', lines: ['Go to its desk to see why.'], buttons: rest }
  if (need === 'run-failed') {
    const reason = job === 'index' ? index?.reason : run?.reason
    return { ...EMPTY, headline: job === 'index' ? 'The index failed' : 'The run failed', lines: reason ? [reason] : [], buttons: ['desk', 'dismiss'] }
  }
  if (need === 'quiet') {
    return { ...EMPTY, headline: 'It may be waiting for you', lines: ["It has gone quiet, and it doesn't report whether it waits."], buttons: rest }
  }
  if (need === 'permission') return { ...EMPTY, headline: PERMISSIONS.other, lines: [...said, 'Go to its desk to see what it asks.'] }
  if (worksWithYou(job)) {
    const line = need === 'auth' ? 'It asks you to sign in. Go to its desk to do that.'
      : need === 'question' ? 'It has a question. Go to its desk to talk it through.' : `${stoppedWhile(step)} Go to its desk to talk it through.`
    return { ...EMPTY, headline: 'Waiting for you', lines: [line], buttons: rest }
  }
  if (need === 'auth') return { ...EMPTY, headline: 'It asks you to sign in', lines: ['Go to its desk to do that.'] }
  if (need === 'question') return { ...EMPTY, headline: 'It has a question', lines: [...said, 'Go to its desk to read and answer it.'] }
  return { ...EMPTY, headline: 'Waiting for you', lines: [`${stoppedWhile(step)} Go to its desk to see why.`], buttons: rest }
}
