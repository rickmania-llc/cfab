// The one way in which a bot is started from a screen: the question about a second bot, the launch dialog, the end of
// the bot that hands over, and the new desk.

import type { AgentClient, AgentLaunchSource, BotJob, InitialIntent, SessionAttachment, SessionInfo, SessionSpawnArgs } from '../ipc'
import { isInTheMiddle } from './crew'
import { handOverBox, handedOver, requestOf, secondBot, stepTitle, whoHandsOver, type HandedOver, type NextStep, type SecondBot, type StepFacts } from './nextStep'

/** A bot for any work, or a plain shell. */
export type BotToStart =
  | { agentType: 'shell'; cwd?: string }
  | { agentType: BotJob; intent: InitialIntent; attachment?: SessionAttachment; cwd?: string; client?: AgentClient; /** A name to begin with. */ name?: string; /** What its feature is called. */ on?: string }
  | { restart: string }

/** The bot that a feature needs next, asked for on the feature or on the card of *from*. */
export interface StepToStart {
  step: NextStep
  facts: StepFacts
  on: string
  from?: SessionInfo
}

/** What the launch dialog shows and asks besides its own fields. */
export interface LaunchOptions {
  title: string
  job: BotJob
  handedOver: HandedOver
  /** The bot that hands over. */
  oldId: string | null
  /** Asked at the click when the old bot is to stay. False keeps the dialog open, null gives the start up. */
  whenItStays?: () => Promise<boolean | null>
}

export type Launched = { kind: 'created'; session: SessionInfo; /** The box was ticked at the click. */ endsOld?: boolean } | { kind: 'cancelled' }

/** What the click on the dialog's button means: a start, or that the dialog stays open or goes away. */
export type Click = { endsOld: boolean } | 'stay' | 'leave'

/** *old* is the bot as it is at the click; the box may show how it was a moment ago. */
export async function clicked(options: LaunchOptions | undefined, old: SessionInfo | undefined, isWanted: boolean): Promise<Click> {
  const endsOld = options ? (handOverBox(old, options.job, isWanted)?.isTicked ?? false) : false
  if (endsOld || !options?.oldId || !options.whenItStays) return { endsOld }
  const mayStart = await options.whenItStays()
  return mayStart === null ? 'leave' : mayStart ? { endsOld } : 'stay'
}

export interface SendBotDeps {
  bots: () => readonly SessionInfo[]
  ask: (second: SecondBot) => Promise<'open' | 'send' | 'cancel'>
  launch: (source: AgentLaunchSource, options?: LaunchOptions) => Promise<Launched>
  spawnShell: (args: SessionSpawnArgs) => Promise<SessionInfo>
  open: (id: string) => void
  handOver: (oldId: string, newId: string) => Promise<string | null>
  tell: (text: string) => void
}

const OLD_NOT_ENDED = 'It is not known whether the old bot was ended.'

function featureOf(attachment: SessionAttachment | undefined): { epic: string; feature: string } | null {
  const [epic, feature] = attachment?.type === 'feature' ? attachment.ref.split('/') : []
  return epic && feature ? { epic, feature } : null
}

/** The new bot, or null when the user thought better of it. */
export async function sendBot(deps: SendBotDeps, wanted: BotToStart | StepToStart): Promise<SessionInfo | null> {
  if ('restart' in wanted) {
    const result = await deps.launch({ kind: 'restart', sessionId: wanted.restart })
    return result.kind === 'created' ? result.session : null
  }
  if ('step' in wanted) return sendForStep(deps, wanted)
  if (wanted.agentType === 'shell') {
    const session = await deps.spawnShell(wanted)
    deps.open(session.id)
    return session
  }
  const { on, ...bot } = wanted
  const feature = featureOf(bot.attachment)
  const second = feature && secondBot(bot.agentType, feature, on ?? feature.feature, deps.bots(), null)
  if (second && !(await mayStart(deps, second))) return null
  return start(deps, { kind: 'new', ...bot })
}

async function mayStart({ ask, open }: SendBotDeps, second: SecondBot): Promise<boolean> {
  const answer = await ask(second)
  if (answer === 'open') open(second.bot.id)
  return answer === 'send'
}

async function sendForStep(deps: SendBotDeps, { step, facts, on, from }: StepToStart): Promise<SessionInfo | null> {
  const work = { epic: facts.epic, feature: facts.feature.slug }
  const old = whoHandsOver(step, work, deps.bots(), from)
  // One that is about to end is no second bot. It becomes one when its box is off at the click.
  const leaving = old && !isInTheMiddle(old) ? old.id : null
  const second = secondBot(step.job, work, on, deps.bots(), leaving)
  if (second && !(await mayStart(deps, second))) return null
  const whenItStays = async (): Promise<boolean | null> => {
    const stays = secondBot(step.job, work, on, deps.bots(), null)
    if (!stays) return true
    const answer = await deps.ask(stays)
    if (answer === 'open') deps.open(stays.bot.id)
    return answer === 'send' ? true : answer === 'open' ? null : false
  }
  return start(deps, { kind: 'new', ...requestOf(step, facts) }, {
    title: stepTitle(step, on),
    job: step.job,
    handedOver: handedOver(step, on),
    oldId: old?.id ?? null,
    whenItStays: second ? undefined : whenItStays
  })
}

async function start(deps: SendBotDeps, source: AgentLaunchSource, options?: LaunchOptions): Promise<SessionInfo | null> {
  const result = await deps.launch(source, options)
  if (result.kind === 'cancelled') return null
  deps.open(result.session.id)
  if (result.endsOld && options?.oldId) {
    void deps.handOver(options.oldId, result.session.id).catch(() => OLD_NOT_ENDED).then((reason) => reason && deps.tell(reason))
  }
  return result.session
}
