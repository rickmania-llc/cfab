// Every session the app knows, whoever holds it: the records of the helper and what `SessionRegistry` runs itself.

import { join } from 'node:path'
import type { WebContents } from 'electron'
import type {
  AgentLaunchMetadata,
  BotAnswer,
  BotLink,
  BotRun,
  BotStep,
  BotsPageNotes,
  EarlierBots,
  EndFacts,
  EndResult,
  PixelSize,
  ReopenResult,
  TerminalSize,
  SessionAttached,
  SessionInfo,
  SessionSpawnArgs,
  SessionState,
  SessionViewArgs,
  ReplayPiece,
  SessionViewRole,
  TerminalFacts,
  TouchedFiles,
  ViewSeen,
  WorkRef
} from '../../shared/ipc'
import type { ActivityCorrelationInput } from '../../shared/types/topics'
import type { Attendance } from '../../shared/bots/alerts'
import { botStatus, isAtRest, isOpenFailure, isUnseenStop, nextStatusChange, type KnownOfBot, type RecordedState, type StatusFacts } from '../../shared/bots/botStatus'
import { CONVERSATION_GONE, CONVERSATION_UNKNOWN, SESSIONS_ARE_OFF, canRest, startedAgainText, unreadableText, AWAY } from '../../shared/bots/botText'
import { byPlace, isOver } from '../../shared/bots/crew'
import { comparable, requestsFor } from '../../shared/bots/requests'
import { doingOf, stepOf, type DocumentsOfFeature } from '../../shared/bots/steps'
import type { BotRuns } from './botRuns'
import { EndBots, type EndBotsDeps } from './endBots'
import { attachmentOfWork, describeCorrelation, linkOfAttachment, matchesAttachment } from './attachmentMatch'
import type { Conversations } from './conversations'
import { cleanWork, earlierOn } from './earlierBots'
import { handOver } from './handOver'
import type { Clock } from './held/clock'
import { FolderWatch, type StartWatch } from './held/folderWatch'
import type { HeldLauncher } from './held/HeldLauncher'
import type { RunningTerminal } from './held/HiddenTerminal'
import { CHANGED_EVERY_MS, EARLIER_SHOWN, NAME_WAIT_MS } from './held/limits'
import { homeOf, type Account } from './held/places'
import { isSize } from './held/wire'
import { botOfRecord, clientOf, isNotEnded, isRecordOfProcess, statusFactsOf, textOf, timeOf, type RecordedBot, type SessionRecordFile } from './held/record'
import type { Following } from './held/following'
import type { ProcessIdentity, Processes } from './held/processes'
import type { RecordStore, StoredRecord } from './held/RecordStore'
import type { IndexProgress } from './indexProgress'
import { SettlingRunner } from './held/settling'
import { LaunchNotes } from './launchNotes'
import type { SeenStops } from './seenStops'
import type { AppViews, ViewGate } from './viewGate'

/** What the directory needs of `SessionRegistry`. */
export interface AppSessions extends AppViews {
  spawn(args: SessionSpawnArgs): Promise<SessionInfo>
  createAgentSession(args: CreateAgentSessionArgs): Promise<SessionInfo>
  setLaunchDefaultsSave(id: string, defaultsSave: import('../../shared/ipc').DefaultsSaveResult): void
  processOf(id: string): number | undefined
  rename(id: string, name: string | null): void
  relink(id: string, attachment: SessionInfo['attachment']): void
  list(): Promise<SessionInfo[]>
  present(): SessionInfo[]
  kill(id: string): Promise<void>
  remove(id: string): void
  getScrollback(id: string, webContents?: WebContents): ReplayPiece[]
  killAll(): Promise<void>
}

export interface CreateAgentSessionArgs {
  agentType: Exclude<SessionInfo['agentType'], 'shell'>
  attachment?: SessionInfo['attachment']
  cwd: string
  executable: string
  argv: string[]
  launchMetadata: AgentLaunchMetadata
  beforeSpawn?: () => Promise<void>
  /** The likely view that will show it. */
  view?: TerminalSize | SessionViewArgs
  running?: RunningTerminal
  notHeld?: string
  /** The name that the user chose for it. */
  name?: string
}

export interface BotDirectoryDeps {
  records: Pick<RecordStore, 'start' | 'stop' | 'readAll' | 'all' | 'get' | 'knownIds' | 'refusedBecause' | 'unreadableCount'>
  app: AppSessions
  clock: Clock
  watch: StartWatch
  /** The folder where Claude Code keeps its running sessions; only a change in it is noticed, nothing is read. */
  namesFolder: string
  /** The app's store as it is configured. */
  store: () => Promise<string>
  epicTitle: (epic: string) => Promise<string | undefined>
  settle: () => Promise<unknown>
  /** `cfab sessions end` for held bots. */
  endSessions: EndBotsDeps['endSessions']
  /** `cfab sessions rename`; it answers with nothing or the reason. */
  renameSession: (id: string, name: string | null) => Promise<string | null>
  /** `cfab sessions link`; it answers with nothing or the reason. */
  linkSession?: (id: string, work: WorkRef | null) => Promise<string | null>
  conversations?: Pick<Conversations, 'isThere'>
  /** Whether the app's store has this work now. */
  hasWork?: (link: BotLink) => Promise<boolean>
  /** A held bot was ended from this app. */
  onEnded?: (id: string) => void
  runs: Pick<BotRuns, 'activeOf' | 'shownOf'>
  processes: Processes
  views: ViewGate
  /** How many windows of a held session are this app's own. */
  ownWindows?: (id: string) => number
  /** Left out where every agent is held by the app. */
  launcher?: Pick<HeldLauncher, 'canHold' | 'start' | 'reopen' | 'hasWindow' | 'isSwitchedOff' | 'nameOf'>
  seen: SeenStops
  /** Looks for typing in these stopped bots, each with the time of its stop. */
  watchInput?: (stops: Map<string, string>) => void
  /** Left out where every helper is too old to be followed. */
  following?: Pick<Following, 'follow' | 'of' | 'isOlder' | 'isAwaited' | 'answer' | 'reply' | 'files'>
  /** Which documents a feature of the app's store has. */
  documentsOf?: (epic: string, feature: string) => Promise<DocumentsOfFeature | undefined>
  /** Why the index of a project was given up; null when it was not. */
  indexFailure?: (project: string) => Promise<string | null>
  /** When the index of a project was completed; null while it is not. */
  indexedAt?: (project: string) => Promise<number | null>
  indexing?: Pick<IndexProgress, 'of' | 'shown' | 'changed'>
  /** Something that a screen shows is different. */
  onChanged: () => void
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function claudeSessionsFolder(account: Account): string {
  return join(account.env.CLAUDE_CONFIG_DIR || join(homeOf(account), '.claude'), 'sessions')
}

const APP_STATES: Record<SessionState, RecordedState> = {
  running: 'working',
  'waiting-for-input': 'waiting',
  idle: 'idle',
  exited: 'ended',
  'not-connected': 'unknown'
}

function factsOfApp(session: SessionInfo): StatusFacts {
  const since = new Date(session.since).toISOString()
  return {
    hold: 'app',
    job: session.job,
    state: APP_STATES[session.state],
    kind: null,
    source: 'app',
    since,
    startedAt: session.spawnedAt,
    isShell: session.agentType === 'shell',
    ended: session.state === 'exited' ? { at: since, how: 'ended', cause: 'exit' } : null
  }
}

/** The app's bot stays what it is; the record says better how it is called and what it works on. */
function withRecord(session: SessionInfo, { name, nameWithout, job, agentType, link, attachment, epicSlug }: RecordedBot): SessionInfo {
  const named = { ...session, name, nameWithout }
  if (job) Object.assign(named, { job, agentType })
  return link ? { ...named, link, attachment, epicSlug } : named
}

/** What a record says that its bot did, with the work it did it on. */
function didOf({ link }: SessionRecordFile): string {
  return Array.isArray(link?.did) && link.did.length > 0 ? JSON.stringify([link.since, link.did]) : ''
}

function runStands(run: BotRun | undefined): KnownOfBot['run'] {
  if (run?.status !== 'running') return undefined
  return run.paused ? 'paused' : 'running'
}

/** The IDs of the running bots that share agent and conversation with each other. */
function sharedConversations(live: SessionRecordFile[]): Map<string, string[]> {
  const byConversation = new Map<string, string[]>()
  for (const record of live) {
    const conversation = record.conversation?.id
    if (typeof conversation !== 'string' || !conversation) continue
    const key = JSON.stringify([record.agent?.name, conversation])
    byConversation.set(key, [...(byConversation.get(key) ?? []), record.id])
  }
  return new Map([...byConversation.values()].flatMap((ids) => ids.map((id) => [id, ids.filter((other) => other !== id)])))
}

export class BotDirectory {
  private readonly deps: BotDirectoryDeps
  private readonly settling: SettlingRunner
  private readonly names: FolderWatch
  private readonly titles = new Map<string, Promise<string | undefined>>()
  /** For each bot the start and the last beginning of work that this run of the app saw. */
  private readonly worked = new Map<string, { startedAt: number; since: number; did: string }>()
  /** When the user was last at each bot, or dealt with it. */
  private readonly attended = new Map<string, number>()
  private readonly indexed = new Map<string, Promise<number | null>>()
  private readonly activity = new Map<string, { at: number; line: string }>()
  private readonly elsewhere = new Map<string, { written: string; windows: number }>()
  /** The runs of the factory bots, read again only when one of them changed: that reads every run of the store. */
  private readonly shownRuns = new Map<string, { asked: string; run: Promise<BotRun | undefined> }>()
  private readonly documents = new Map<string, Promise<DocumentsOfFeature | undefined>>()
  private readonly found = new Map<string, Promise<boolean>>()
  private readonly indexFailures = new Map<string, Promise<string | null>>()
  /** The failures that need the user: the name under which one is put away, and when the bot stopped. */
  private failures = new Map<string, { name: string; since: string }>()
  private readonly notes: LaunchNotes
  /** The starts that are not answered yet. */
  private readonly starts = new Set<Promise<SessionInfo>>()
  private readonly endings: EndBots
  private readonly reopenings = new Map<string, Promise<ReopenResult>>()
  /** Names on their way into a record, which is shown with them until it has them itself. */
  private readonly chosen = new Map<string, string>()
  /** The app's own sessions that have a record, with its ID. */
  private readonly recordIds = new Map<string, string>()
  /** The app's own sessions whose name went to their record; from then on the record's counts. */
  private readonly passedOn = new Set<string>()
  /** The stops that nobody has seen, with their times as they are written. */
  private stops = new Map<string, string>()
  /** The same of the finished bots. */
  private finishes = new Map<string, string>()
  private isStopped = false
  /** The processes of the agents that the app holds, kept from when they ran: a number can be given again later. */
  private readonly processes = new Map<string, ProcessIdentity>()
  private lastStore = ''
  private last: { shown: SessionInfo[]; held: SessionInfo[] } = { shown: [], held: [] }
  private lastSent = ''
  private lastSentAt = -Infinity
  private stopCheck: (() => void) | null = null
  private stopNext: (() => void) | null = null

  constructor(deps: BotDirectoryDeps) {
    this.deps = deps
    deps.views.onOpened = () => this.changed()
    this.notes = new LaunchNotes(deps.clock, () => this.changed())
    this.endings = new EndBots({
      app: deps.app,
      record: (id) => deps.records.get(id),
      recordOf: (id) => deps.records.get(this.recordIds.get(id) ?? id),
      refresh: () => deps.records.readAll(),
      processes: deps.processes,
      runs: deps.runs,
      endSessions: deps.endSessions,
      onEnded: (id) => deps.onEnded?.(id)
    })
    this.settling = new SettlingRunner(() => this.settle(), deps.clock)
    this.names = new FolderWatch(deps.namesFolder, deps.watch, deps.clock, {
      onName: () => this.settling.ask(),
      onWhole: () => this.settling.ask()
    })
  }

  start(): void {
    this.names.refresh()
    this.deps.seen.load()
    this.deps.records.start()
    this.deps.seen.keepOnly(this.deps.records.knownIds())
    this.settling.ask()
  }

  stop(): void {
    this.isStopped = true
    this.names.close()
    this.deps.records.stop()
    this.settling.stop()
    this.stopCheck?.()
    this.stopNext?.()
    this.deps.watchInput?.(new Map())
    this.deps.following?.follow(new Map())
  }

  /** The Bots page was opened. */
  pageOpened(): void {
    this.settling.ask()
  }

  /** Takes these ends and failures out of what needs the user. A later end of the same bot shows again. */
  async dismiss(ids: string[]): Promise<void> {
    for (const id of ids) {
      const ended = this.deps.records.get(id)?.ended
      const failure = this.failures.get(id)
      if (ended?.how === 'unexpected' && typeof ended.at === 'string') this.deps.seen.dismiss(id, ended.at)
      else if (failure !== undefined) {
        this.deps.seen.dismiss(id, failure.name)
        this.deps.seen.rest(id, failure.since)
      }
    }
    this.changed()
  }

  /** The user has dealt with these stops and finished bots; one that waits for an answer still waits. */
  async rest(ids: string[]): Promise<void> {
    await this.all()
    for (const id of ids) {
      const since = this.stops.get(id) ?? this.finishes.get(id)
      if (since === undefined) continue
      this.deps.seen.rest(id, since)
      this.sawStop(id, since)
    }
  }

  /** The stop of this time is dealt with. */
  sawStop(id: string, since: string): void {
    this.attended.set(id, this.deps.clock.now())
    this.stops.delete(id)
    this.deps.seen.see(id, since)
    this.changed()
  }

  /** Whether the user is at it: in a terminal, which only its helper knows, or in a view of this app. */
  isAttended(id: string): boolean {
    return this.deps.following?.of(id)?.at === true || this.deps.views.isInFront(id)
  }

  /** Whether the user is at the bot, and when he last was. Typing somewhere else counts as being there. */
  attendance(id: string): Attendance {
    const now = this.deps.clock.now()
    if (this.isAttended(id)) this.attended.set(id, now)
    const typed = Date.parse(this.deps.following?.of(id)?.lastInputAt ?? '') || 0
    const isAt = this.isAttended(id)
    const isUnsure = !isAt && this.deps.following?.isAwaited(id) === true
    return { isAt, last: Math.max(this.attended.get(id) ?? 0, typed) || null, ...(isUnsure ? { isUnsure } : {}) }
  }

  async answer(id: string, requestId: string, answer: BotAnswer): Promise<string | null> {
    return this.dealtWith(id, await (this.deps.following?.answer(id, requestId, answer) ?? AWAY))
  }

  async reply(id: string, text: string): Promise<string | null> {
    return this.dealtWith(id, await (this.deps.following?.reply(id, text) ?? AWAY))
  }

  private dealtWith(id: string, refusal: string | null): string | null {
    if (refusal === null) this.attended.set(id, this.deps.clock.now())
    return refusal
  }

  private noteAttended(): void {
    for (const { id } of [...this.last.shown, ...this.last.held]) this.attendance(id)
  }

  /** Only an index that goes on is counted. */
  async indexShown(id: string): Promise<void> {
    const bot = this.last.shown.find((session) => session.id === id)
    if (bot?.job === 'index' && bot.look === 'working' && bot.link?.project) this.deps.indexing?.shown(bot.link.project)
  }

  async files(id: string): Promise<TouchedFiles | null> {
    return this.deps.following?.files(id) ?? null
  }

  windowBlurred(): void {
    this.noteAttended()
    this.deps.views.focusMoved(null)
  }

  windowFocused(window: WebContents): void {
    this.noteAttended()
    this.deps.views.focusMoved(window)
    this.noteAttended()
    this.deps.records.readAll()
    this.settling.ask()
  }

  /** A process was found gone. */
  processGone(): void {
    this.settling.ask()
  }

  /** Something that a bot is made of has changed. */
  changed(): void {
    this.noteWork()
    this.noteAttended()
    for (const { record } of this.deps.records.all()) this.notes.see(record)
    this.checkAfter(Math.max(CHANGED_EVERY_MS / 2, this.lastSentAt + CHANGED_EVERY_MS - this.deps.clock.now()))
  }

  /** A title may be another one now, or the store another store. */
  storeChanged(): void {
    this.titles.clear()
    this.documents.clear()
    this.found.clear()
    this.indexFailures.clear()
    this.indexed.clear()
    this.shownRuns.clear()
    this.changed()
  }

  /** Something in the knowledge of a project, or in their list, is different. */
  knowledgeChanged(project: string | null): void {
    this.indexFailures.clear()
    this.indexed.clear()
    for (const key of this.found.keys()) if (key.startsWith('project ')) this.found.delete(key)
    if (project) this.deps.indexing?.changed(project)
    this.changed()
  }

  /** Something in a factory run of the app's store is different. */
  runsChanged(): void {
    this.shownRuns.clear()
    this.changed()
  }

  correlateActivity(input: ActivityCorrelationInput): void {
    const line = describeCorrelation(input)
    for (const { record } of this.running()) {
      const bot = botOfRecord(record, { store: this.lastStore, epicTitle: () => undefined })
      if (matchesAttachment(bot.attachment, input.entityRef)) this.activity.set(record.id, { at: this.deps.clock.now(), line })
    }
    this.changed()
  }

  /** Everything that runs, what the app still holds, and what stopped unexpectedly and still needs the user. */
  async list(): Promise<SessionInfo[]> {
    const { shown, held } = await this.all()
    return this.withConversations([...shown, ...held].sort(byPlace))
  }

  /** Asked only for ended bots that are about to be shown. */
  private withConversations(bots: SessionInfo[]): Promise<SessionInfo[]> {
    return Promise.all(bots.map(async (bot) => {
      if (!isOver(bot)) return bot
      const isConversationThere = await this.isConversationThere(bot.id)
      return { ...bot, isConversationThere, canReopen: bot.canReopen && isConversationThere !== false }
    }))
  }

  private async isConversationThere(id: string, isFresh = false): Promise<boolean | null> {
    const record = this.deps.records.get(id)
    if (!record) return null
    return this.deps.conversations?.isThere(clientOf(record), textOf(record.conversation?.id), isFresh) ?? null
  }

  /** For when `list` does not come in time: what the app holds now, and the other bots as they were last listed. */
  lastKnown(): SessionInfo[] {
    const now = this.deps.clock.now()
    const own = this.deps.app.present().map((session) => {
      const name = this.last.held.find(({ id }) => id === session.id)?.name ?? session.name
      return { ...session, name, ...botStatus(factsOfApp(session), this.knownOfApp(session), now) }
    })
    return [...this.last.shown, ...own]
  }

  /** The ended records that `list` leaves out, the latest first. */
  async listEnded(): Promise<SessionInfo[]> {
    const { ended } = await this.all()
    return this.withConversations(ended.sort((one, other) => (other.ended?.at ?? 0) - (one.ended?.at ?? 0) || byPlace(one, other)))
  }

  async earlier(given: WorkRef, page = 0): Promise<EarlierBots> {
    const work = cleanWork(given)
    if (!work) return { bots: [], hasMore: false }
    const { shown, ended } = await this.all()
    const bots = new Map([...shown, ...ended].map((bot) => [bot.id, bot]))
    const places = this.deps.records.all().flatMap(({ record }) => (bots.has(record.id) ? (earlierOn(record, work, this.lastStore) ?? []) : []))
      .sort((one, other) => other.at - one.at || (one.id < other.id ? -1 : 1))
    const from = Math.max(0, page) * EARLIER_SHOWN
    const wanted = places.slice(from, from + EARLIER_SHOWN)
    const found = await this.withConversations(wanted.flatMap(({ id }) => bots.get(id) ?? []))
    return {
      bots: wanted.map(({ did, at, how }, index) => ({ bot: found[index], did, at, how })),
      hasMore: places.length > from + EARLIER_SHOWN
    }
  }

  /** Null takes the work away. Answers with nothing or the reason. */
  async relink(id: string, given: WorkRef | null): Promise<string | null> {
    const work = given === null ? null : cleanWork(given)
    if (given !== null && !work) return 'This is no work that a bot can be put on.'
    await this.all()
    const isOwn = this.deps.app.has(id)
    const recorded = this.recordIds.get(id) ?? (this.deps.records.get(id) ? id : undefined)
    if (recorded === undefined && !isOwn) return 'This bot is not known any more.'
    if (recorded !== undefined) {
      const reason = await (this.deps.linkSession?.(recorded, work) ?? Promise.resolve('It cannot be changed here.')).catch(messageOf)
      if (reason !== null) return reason
      this.deps.records.readAll()
    }
    if (isOwn) this.deps.app.relink(id, work ? attachmentOfWork(work) : undefined)
    this.changed()
    return null
  }

  /** Ends *oldId* once *newId* runs. The user has said so before, so it asks nothing. */
  handOver(oldId: string, newId: string): Promise<string | null> {
    return handOver({
      clock: this.deps.clock,
      lifeOf: (id) => this.lifeOf(id),
      look: async (id) => {
        this.deps.records.readAll()
        return (await this.list()).find((bot) => bot.id === id)
      },
      end: (id) => this.end([id])
    }, oldId, newId)
  }

  private lifeOf(id: string): { isLive: boolean; hasReported: boolean } {
    const own = this.deps.app.present().find((session) => session.id === id)
    if (own) return { isLive: own.state !== 'exited', hasReported: false }
    const found = this.running().find(({ record }) => record.id === id)?.record
    return { isLive: found !== undefined, hasReported: found?.status?.source === 'agent' }
  }

  record(id: string): SessionRecordFile | undefined {
    return this.deps.records.get(id)
  }

  async spawn(args: SessionSpawnArgs): Promise<SessionInfo> {
    return this.fromApp(await this.deps.app.spawn(args))
  }

  /** Resolves when it is known of every start and reopening what became of it. */
  async startsDecided(): Promise<void> {
    await Promise.allSettled([...this.starts, ...this.reopenings.values()])
  }

  async createAgentSession(args: CreateAgentSessionArgs): Promise<SessionInfo> {
    const { view } = args
    if (view && 'facts' in view && view.facts) this.deps.views.setFacts(view.facts)
    const start = this.create(args)
    this.starts.add(start)
    try {
      return await start
    } finally {
      this.starts.delete(start)
    }
  }

  private async create(args: CreateAgentSessionArgs): Promise<SessionInfo> {
    const { launcher } = this.deps
    const { client } = args.launchMetadata
    if (!launcher || args.agentType === 'agent') return this.fromApp(await this.deps.app.createAgentSession(args))
    const { runtime, reason } = launcher.canHold(client)
    if (!runtime) return this.fromApp(await this.deps.app.createAgentSession({ ...args, notHeld: reason }))
    const { agentType: job, argv, cwd, attachment: work, view: size, beforeSpawn, name } = args
    const onHeld = (id: string): void => { if (name) this.chosen.set(id, name) }
    const started = await launcher.start(runtime, { job, client, argv, cwd, work, size, beforeSpawn, name, onHeld })
    if (started.by === 'app') {
      const { terminal: running, reason: notHeld } = started
      return this.fromApp(await this.deps.app.createAgentSession({ ...args, running, notHeld }))
    }
    this.notes.started(started.id, args.launchMetadata)
    this.changed()
    const refusal = name ? await this.giveName(started.id, name) : null
    if (refusal !== null) this.notes.warn(started.id, `The name could not be given: ${refusal}`)
    const { shown, ended } = await this.all()
    const bot = [...shown, ...ended].find(({ id }) => id === started.id)
    if (!bot) throw new Error('The agent stopped as soon as it had started.')
    return bot
  }

  /** What the page of the bots says about all of them. */
  pageNote(): string | null {
    return this.deps.launcher?.isSwitchedOff() ? SESSIONS_ARE_OFF : null
  }

  /** Read when the page opens, so the records are settled then as well. */
  pageNotes(): BotsPageNotes {
    this.pageOpened()
    const { records } = this.deps
    const refusal = records.refusedBecause()
    const count = records.unreadableCount()
    const bottom = refusal ? `The session records are not read: ${refusal}.` : count > 0 ? unreadableText(count) : null
    return { top: this.pageNote(), bottom }
  }

  async endFacts(ids: string[]): Promise<EndFacts[]> {
    const sessions = await this.list()
    return this.endings.facts(ids.flatMap((id) => sessions.find((session) => session.id === id) ?? []))
  }

  async end(ids: string[]): Promise<EndResult[]> {
    const results = await this.endings.end(ids)
    this.changed()
    return results
  }

  async memory(): Promise<Record<string, number>> {
    const bots = (await this.list()).flatMap(({ id, look, agentType }) => {
      const pid = this.deps.app.processOf(id) ?? this.deps.records.get(id)?.agent?.pid
      return typeof pid === 'number' && look !== 'ended' && look !== 'stopped' && agentType !== 'shell' ? [{ id, pid }] : []
    })
    const sizes = this.deps.processes.memoryOf(bots.map(({ pid }) => pid))
    return Object.fromEntries(bots.map(({ id }, index) => [id, sizes[index]]))
  }

  /** One after the other: after a restart of the computer there can be many. */
  async reopen(ids: string[], given?: SessionViewArgs): Promise<ReopenResult[]> {
    const view = given && isSize(given.cols, given.rows) ? given : undefined
    if (given?.facts) this.deps.views.setFacts(given.facts)
    const results: ReopenResult[] = []
    for (const id of new Set(ids)) results.push(await this.reopenOnce(id, view))
    return results
  }

  /** Asked for twice, a bot is started once. */
  private reopenOnce(id: string, view?: TerminalSize): Promise<ReopenResult> {
    const running = this.reopenings.get(id) ?? this.reopenOne(id, view).finally(() => this.reopenings.delete(id))
    this.reopenings.set(id, running)
    return running
  }

  private async reopenOne(id: string, view?: TerminalSize): Promise<ReopenResult> {
    const record = this.deps.records.get(id)
    const { launcher } = this.deps
    if (!record || !launcher) return { id, reason: 'This bot is not known any more.' }
    if (!record.conversation?.id) return { id, reason: CONVERSATION_UNKNOWN }
    if ((await this.isConversationThere(id, true)) === false) return { id, reason: CONVERSATION_GONE }
    try {
      const reason = await launcher.reopen(record, view)
      if (reason !== null) {
        const end = this.deps.records.get(id)?.ended?.at
        if (typeof end === 'string' && end !== record.ended?.at) this.deps.seen.dismiss(id, end)
        return { id, reason }
      }
      const session = (await this.list()).find((each) => each.id === id)
      return { id, session, note: startedAgainText(record.start_options) ?? undefined }
    } catch (error) {
      return { id, reason: messageOf(error) }
    } finally {
      this.changed()
    }
  }

  /** Null takes the name from CFAB away. Answers with nothing or the reason. */
  async rename(id: string, name: string | null): Promise<string | null> {
    await this.all()
    const recorded = this.recordIds.get(id) ?? (this.deps.records.get(id) ? id : undefined)
    if (recorded === undefined) {
      if (!this.deps.app.has(id)) return 'This bot is not known any more.'
      this.deps.app.rename(id, name)
      this.changed()
      return null
    }
    const reason = await this.deps.renameSession(recorded, name).catch(messageOf)
    if (reason === null) this.deps.records.readAll()
    return reason
  }

  /** Waits only so long: a name that comes later is right all the same and arrives with its record. */
  private async giveName(id: string, name: string): Promise<string | null> {
    this.chosen.set(id, name)
    let stop = (): void => {}
    const late = new Promise<string>((resolve) => {
      stop = this.deps.clock.after(NAME_WAIT_MS, () => resolve('it took too long. It may still arrive.'))
    })
    const reason = await Promise.race([this.deps.renameSession(id, name).catch(messageOf), late])
    stop()
    if (reason === null) this.deps.records.readAll()
    this.chosen.delete(id)
    this.changed()
    return reason
  }

  /** An agent that the app holds and the user named has got a record. */
  private passNameOn(session: SessionInfo, record: SessionRecordFile): void {
    this.recordIds.set(session.id, record.id)
    if (session.nameWithout === null || this.passedOn.has(session.id)) return
    this.passedOn.add(session.id)
    void this.giveName(record.id, session.name).then((reason) => {
      if (reason !== null) console.warn(`[sessions] the name could not be given: ${reason}`)
    })
  }

  private botOf(record: SessionRecordFile, titles: Map<string, string | undefined>): RecordedBot {
    const bot = botOfRecord(record, { store: this.lastStore, epicTitle: (epic) => titles.get(epic) })
    const name = this.chosen.get(record.id) ?? this.deps.launcher?.nameOf(record.id)
    return name === undefined ? bot : { ...bot, name }
  }

  setLaunchDefaultsSave(id: string, defaultsSave: import('../../shared/ipc').DefaultsSaveResult): void {
    if (!this.notes.has(id)) return this.deps.app.setLaunchDefaultsSave(id, defaultsSave)
    this.notes.saved(id, defaultsSave)
    this.changed()
  }

  write(id: string, webContents: WebContents, data: string): void {
    this.deps.views.write(id, webContents, data)
    const since = this.deps.app.has(id) ? this.stops.get(id) : undefined
    if (since !== undefined) this.sawStop(id, since)
  }

  resize(id: string, webContents: WebContents, cols: number, rows: number, px?: PixelSize, key?: string): void {
    this.deps.views.resize(id, webContents, cols, rows, px, key)
  }

  show(id: string, webContents: WebContents, key: string, seen: ViewSeen): void {
    this.deps.views.show(id, webContents, key, seen)
    this.changed()
  }

  focus(id: string, webContents: WebContents, isFocused: boolean): void {
    this.attendance(id)
    this.deps.views.focus(id, webContents, isFocused)
    this.attendance(id)
  }

  takeControl(id: string, webContents: WebContents): void {
    this.deps.views.takeControl(id, webContents)
  }

  setFacts(facts: TerminalFacts): void {
    this.deps.views.setFacts(facts)
  }

  remove(id: string): void {
    this.deps.app.remove(id)
    this.processes.delete(id)
    this.recordIds.delete(id)
    this.passedOn.delete(id)
  }

  getScrollback(id: string, webContents?: WebContents): ReplayPiece[] {
    return this.deps.app.getScrollback(id, webContents)
  }

  attachView(id: string, webContents: WebContents, role: SessionViewRole, view?: SessionViewArgs): SessionAttached {
    const attached = this.deps.views.attach(id, webContents, role, view)
    this.changed()
    const isAgent = attached.by === 'app' && this.deps.app.present().some((session) => session.id === id && session.agentType !== 'shell')
    return isAgent ? { ...attached, isAgent } : attached
  }

  detachView(id: string, webContents: WebContents, key?: string): void {
    this.deps.views.detach(id, webContents, key)
  }

  recordAck(id: string, webContents: WebContents, n: number): void {
    this.deps.views.drawn(id, webContents, n)
  }

  killAll(): Promise<void> {
    return this.deps.app.killAll()
  }

  private async settle(): Promise<unknown> {
    // The folder may have been missing before; without this look a new name would wait for the next start of the app.
    this.names.refresh()
    return this.deps.settle()
  }

  private running(): StoredRecord[] {
    return this.deps.records.all().filter((entry) => entry.live && isNotEnded(entry.record))
  }

  /** Kept at each change, because a bot can work and stop between two looks of a screen. */
  private noteWork(): void {
    for (const { record } of this.running()) {
      if (record.status?.state === 'working') {
        const known = this.worked.get(record.id)
        const since = timeOf(record.status.since)
        // What it had done when the turn began: whatever comes on top was done in this turn.
        const did = known?.since === since ? known.did : didOf(record)
        this.worked.set(record.id, { startedAt: timeOf(record.started_at), since, did })
      }
    }
  }

  private async titleOf(epic: string): Promise<string | undefined> {
    let title = this.titles.get(epic)
    if (!title) {
      title = this.deps.epicTitle(epic).catch(() => undefined)
      this.titles.set(epic, title)
    }
    return title
  }

  private async all(): Promise<{ shown: SessionInfo[]; held: SessionInfo[]; ended: SessionInfo[] }> {
    this.lastStore = await this.deps.store()
    const entries = this.deps.records.all()
    const titles = new Map<string, string | undefined>()
    for (const epic of new Set(entries.map((entry) => entry.record.link?.epic))) {
      if (typeof epic === 'string' && epic) titles.set(epic, await this.titleOf(epic))
    }
    const stops = new Map<string, string>()
    const heldStops = new Map<string, string>()
    const finishes = new Map<string, string>()
    const failures: typeof this.failures = new Map()
    const held: SessionInfo[] = []
    const merged = new Map<string, string>()
    for (const session of await this.deps.app.list()) {
      const own = this.recordOfApp(session, entries)
      if (own) {
        merged.set(own.id, session.id)
        this.passNameOn(session, own)
      }
      const bot = own && this.botOf(own, titles)
      const known = await this.withLink(session)
      const whole = bot ? withRecord(known, bot) : known
      const run = own && whole.state !== 'exited' ? await this.runOf(own, whole) : undefined
      const failed = own && whole.state !== 'exited' ? await this.failureOf(own, whole, run) : null
      const failure = failed && own ? { worked: this.knownOf(own).worked, ...failed.known } : {}
      const before = { ...this.knownOfApp(session), run: runStands(run), ...failure }
      const info = { ...this.shownOfApp(whole, stops, this.putAway(session.id, factsOfApp(whole), before, failures)), run }
      if (info.look === 'finished') finishes.set(session.id, factsOfApp(whole).since)
      held.push({ ...info, ...this.otherWindowOf(session.id), ...await this.workOf(info, own, null, failed?.reason ?? null) })
    }
    const shared = sharedConversations(entries.filter((entry) => entry.live).map((entry) => entry.record))
    const shown: SessionInfo[] = []
    const ended: SessionInfo[] = []
    let next: number | null = null
    const helpers = new Map<string, string>()
    for (const { record: written, live } of entries) {
      const told = this.deps.following?.of(written.id)
      const record = told?.status && !written.ended ? { ...written, status: told.status } : written
      if ((!live && isNotEnded(record)) || merged.has(record.id)) continue
      if (live && record.connection === 'held') helpers.set(record.id, `${String(record.helper?.pid)}:${String(record.helper?.start)}`)
      const bot = this.botOf(record, titles)
      const facts = statusFactsOf(record)
      const isPast = botStatus(facts, this.knownOf(record), this.deps.clock.now()).look === 'ended'
      const run = isPast ? undefined : await this.runOf(record, bot)
      const failed = isPast ? null : await this.failureOf(record, bot, run)
      const before = { ...this.knownOf(record), run: runStands(run), ...failed?.known }
      const known = this.look(record.id, facts, this.putAway(record.id, facts, before, failures), stops)
      const now = this.deps.clock.now()
      const status = botStatus(facts, known, now)
      const change = nextStatusChange(facts, known, now)
      if (change !== null) next = Math.min(next ?? change, change)
      if (status.look === 'finished') finishes.set(record.id, facts.since)
      const isAsked = !this.deps.following || this.deps.following.isOlder(record.id)
      if (isAsked && canRest(status.need)) heldStops.set(record.id, facts.since)
      const info: SessionInfo = {
        ...bot,
        ...status,
        isConversationThere: null,
        step: null,
        doing: '',
        requests: requestsFor(bot.job, told?.requests ?? []),
        helpers: told?.helpers ?? [],
        ...(told ? { isFollowed: true } as const : {}),
        makingSince: told?.makingSince,
        run: status.look === 'ended' ? undefined : run,
        openElsewhere: this.openElsewhere(record, bot),
        openHere: this.deps.views.isOpenHere(record.id) || undefined,
        ...this.otherWindowOf(record.id),
        sameConversation: (shared.get(record.id) ?? []).map((id) => merged.get(id) ?? id),
        lastActivity: this.activityOf(record),
        ...this.notes.of(record.id)
      }
      if (info.link) info.link = await this.inBranch(info.link)
      Object.assign(info, await this.workOf(info, record, told?.making ?? null, failed?.reason ?? null), { finished: await this.finishedOf(info, record) })
      ;(status.look === 'ended' ? ended : shown).push(info)
    }
    for (const session of held) {
      const change = nextStatusChange(factsOfApp(session), this.knownOfApp(session), this.deps.clock.now())
      if (session.job !== null && change !== null) next = Math.min(next ?? change, change)
    }
    this.checkAt(next)
    this.stops = stops
    this.finishes = finishes
    this.failures = failures
    this.last = { shown, held }
    if (!this.isStopped) {
      this.deps.watchInput?.(heldStops)
      this.deps.following?.follow(helpers)
    }
    return { shown, held, ended }
  }

  /** What it makes and does, from its record, its run and what a helper agent of it writes. */
  private async workOf(info: SessionInfo, record: SessionRecordFile | undefined, making: BotStep | null, failure: string | null = null): Promise<Pick<SessionInfo, 'step' | 'doing' | 'index'>> {
    const { job, link, look, run, helpers, lastActivity } = info
    const isWritten = job === 'planner' && making === null && link?.here && link.epic && link.feature
    const documents = isWritten ? await this.documentsOf(String(link?.epic), String(link?.feature)) : undefined
    const count = job === 'index' && link?.project && look !== 'ended' ? this.deps.indexing?.of(link.project) : null
    const index = count || failure !== null && job === 'index' ? { mapped: 0, total: null, ...count, reason: failure } : undefined
    const did = Array.isArray(record?.link?.did) ? record.link.did.filter((verb): verb is string => typeof verb === 'string') : []
    return { step: stepOf(job, making, documents), doing: doingOf({ look, run, index, making, helpers, lastActivity: record ? lastActivity : '', did }), index }
  }

  /** What it has finished besides a run, which says so itself. */
  private async finishedOf({ job, link, look, lastActivity }: SessionInfo, record: SessionRecordFile): Promise<string | undefined> {
    if (!isAtRest({ look })) return undefined
    if (job === 'knowledge') {
      const turn = this.worked.get(record.id)
      const hasChanged = turn !== undefined && (lastActivity !== '' || didOf(record) !== turn.did)
      return hasChanged ? `turn since ${turn.since}` : undefined
    }
    if (job !== 'index' || !link?.here || !link.project) return undefined
    const { project } = link
    const known = this.indexed.get(project) ?? this.deps.indexedAt?.(project).catch(() => null) ?? Promise.resolve(null)
    this.indexed.set(project, known)
    const at = await known
    return at !== null && at >= timeOf(record.started_at) ? `index ${project} ${at}` : undefined
  }

  private documentsOf(epic: string, feature: string): Promise<DocumentsOfFeature | undefined> {
    const key = `${epic}/${feature}`
    const known = this.documents.get(key) ?? this.deps.documentsOf?.(epic, feature).catch(() => undefined) ?? Promise.resolve(undefined)
    this.documents.set(key, known)
    return known
  }

  /** The name of an index's failure holds until the bot has worked again, since its project keeps no time of it. */
  private async failureOf(record: SessionRecordFile, { job, link }: Pick<SessionInfo, 'job' | 'link'>, run: BotRun | undefined): Promise<{ known: Pick<KnownOfBot, 'failure' | 'worked'>; reason: string | null } | null> {
    // A run that failed since the bot started is work, however short the bot has been there.
    if (run?.status === 'failed') return { known: { failure: `run ${run.id}`, worked: true }, reason: null }
    if (job !== 'index' || !link?.here || !link.project) return null
    const { project } = link
    const known = this.indexFailures.get(project) ?? this.deps.indexFailure?.(project).catch(() => null) ?? Promise.resolve(null)
    this.indexFailures.set(project, known)
    const reason = await known
    return reason === null ? null : { known: { failure: `index ${project} ${String(record.status?.since)}` }, reason }
  }

  /** A failure is put away by whoever is at the bot; any other goes into *failures*. */
  private putAway(id: string, facts: StatusFacts, known: KnownOfBot, failures: typeof this.failures): KnownOfBot {
    const { failure } = known
    if (failure === undefined || !isOpenFailure(facts, known)) return known
    if (!this.isAttended(id)) {
      failures.set(id, { name: failure, since: facts.since })
      return known
    }
    this.deps.seen.dismiss(id, failure)
    return { ...known, dismissed: failure }
  }

  private otherWindowOf(id: string): Pick<SessionInfo, 'inOtherWindow'> {
    return this.deps.views.inOtherWindow(id) ? { inOtherWindow: true } : {}
  }

  /** What an agent of the app wrote about itself. One typed in a shell of the app is a bot of its own. */
  private recordOfApp(session: SessionInfo, entries: StoredRecord[]): SessionRecordFile | undefined {
    if (session.agentType === 'shell') return undefined
    let who = this.processes.get(session.id)
    const pid = this.deps.app.processOf(session.id)
    if (!who && pid !== undefined && session.state !== 'exited') {
      const start = this.deps.processes.facts(pid)?.start
      if (start === undefined) return undefined
      who = { pid, start, boot: this.deps.processes.bootId() }
      this.processes.set(session.id, who)
    }
    return who && entries.find(({ record }) => isRecordOfProcess(record, who))?.record
  }

  private knownOf(record: SessionRecordFile): KnownOfBot {
    const worked = this.worked.get(record.id)
    const live = this.deps.following?.of(record.id)
    const known: KnownOfBot = {
      ...this.deps.seen.of(record.id),
      worked: worked?.startedAt === timeOf(record.started_at),
      hasHelpers: (live?.helpers.length ?? 0) > 0
    }
    // While a bot is being reopened, how that ends is said where it was asked for.
    return this.reopenings.has(record.id) ? { ...known, dismissed: textOf(record.ended?.at) ?? known.dismissed } : known
  }

  private knownOfApp(session: SessionInfo): KnownOfBot {
    return this.deps.seen.of(session.id)
  }

  /** A stop in front of the user is seen at once; any other goes into *stops*. */
  private look(id: string, facts: StatusFacts, known: KnownOfBot, stops: Map<string, string>): KnownOfBot {
    if (!isUnseenStop(facts, known)) return known
    if (!this.deps.views.isInFront(id) && !this.wasTypedIn(id, facts.since)) {
      stops.set(id, facts.since)
      return known
    }
    this.deps.seen.see(id, facts.since)
    return { ...known, seen: facts.since }
  }

  /** Both times are cut to the second. */
  private wasTypedIn(id: string, since: string): boolean {
    const last = this.deps.following?.of(id)?.lastInputAt
    return last !== null && last !== undefined && Date.parse(last) > Date.parse(since)
  }

  private async withLink(session: SessionInfo): Promise<SessionInfo> {
    const { attachment, epicSlug } = session
    if (!attachment) return session
    return { ...session, link: await this.inBranch(linkOfAttachment(attachment, epicSlug ? await this.titleOf(epicSlug) : undefined)) }
  }

  /** What cannot be asked counts as there, so that nothing is marked for a failed read. */
  private async inBranch(link: BotLink): Promise<BotLink> {
    if (!link.here) return link
    const key = `${link.kind} ${[link.epic, link.feature, link.roadmap, link.project].join('/')}`
    const known = this.found.get(key) ?? this.deps.hasWork?.(link).catch(() => true) ?? Promise.resolve(true)
    this.found.set(key, known)
    return { ...link, inBranch: await known }
  }

  private async fromApp(session: SessionInfo): Promise<SessionInfo> {
    return this.shownOfApp(await this.withLink(session))
  }

  private shownOfApp(session: SessionInfo, stops = this.stops, more: KnownOfBot = {}): SessionInfo {
    const facts = factsOfApp(session)
    const status = botStatus(facts, this.look(session.id, facts, { ...this.knownOfApp(session), ...more }, stops), this.deps.clock.now())
    return { ...session, ...status, need: session.agentType === 'shell' ? null : status.need }
  }

  private openElsewhere(record: SessionRecordFile, bot: RecordedBot): number {
    if (bot.hold === 'none') return bot.ended ? 0 : 1
    const open = record.windows?.open
    // The record follows a view that joins or leaves a moment later, so the two are compared when it is written.
    const isStarting = this.deps.launcher?.hasWindow(record.id) ?? false
    const written = `${String(record.revision)} ${String(open)} ${isStarting}`
    const seen = this.elsewhere.get(record.id)
    if (seen?.written === written) return seen.windows
    const windows = Math.max(0, (typeof open === 'number' ? open : 0) - (this.deps.ownWindows?.(record.id) ?? 0) - (isStarting ? 1 : 0))
    this.elsewhere.set(record.id, { written, windows })
    return windows
  }

  /** Undefined where the run is not known: one that cannot be read costs the bot only its bars. */
  private async runOf(record: SessionRecordFile, { job }: Pick<SessionInfo, 'job'>): Promise<BotRun | undefined> {
    if (job !== 'factory') return undefined
    const asked = JSON.stringify([record.link, record.conversation])
    const known = this.shownRuns.get(record.id)
    if (known?.asked === asked) return known.run
    const run = this.deps.runs.shownOf(record).catch(() => undefined)
    this.shownRuns.set(record.id, { asked, run })
    return run
  }

  private activityOf(record: SessionRecordFile): string {
    const seen = this.activity.get(record.id)
    const since = record.status?.state === 'working' ? timeOf(record.status.since) : this.worked.get(record.id)?.since
    return seen && since !== undefined && seen.at >= since ? seen.line : ''
  }

  private checkAfter(ms: number): void {
    this.stopCheck ??= this.deps.clock.after(ms, () => {
      this.stopCheck = null
      void this.check()
    })
  }

  private checkAt(moment: number | null): void {
    this.stopNext?.()
    this.stopNext = moment === null ? null : this.deps.clock.after(Math.max(0, moment - this.deps.clock.now()), () => {
      this.stopNext = null
      void this.check()
    })
  }

  /** Tells the windows only when a screen would show something else than before. */
  private async check(): Promise<void> {
    const all = await this.all().catch(() => null)
    if (!all) return
    const { shown, held, ended } = all
    // The guess about an app-held session changes its recency line all the time, and has its own event.
    const now = JSON.stringify([shown.map(comparable), held.map((session) => comparable({ ...session, lastActivity: '' })), ended.map(comparable)])
    if (now === this.lastSent) return
    const wait = this.lastSentAt + CHANGED_EVERY_MS - this.deps.clock.now()
    if (wait > 0) return this.checkAfter(wait)
    this.lastSent = now
    this.lastSentAt = this.deps.clock.now()
    this.deps.onChanged()
  }
}
