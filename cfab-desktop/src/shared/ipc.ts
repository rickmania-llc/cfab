// IPC channel names and payload types, shared by main, preload and renderer.

import type { FloorData } from './bots/columns'
import type { ChangedKnowledge } from './bots/desk'
import type {
  CodeMapTreeResponse,
  DocumentResponse,
  IntegrationDetail,
  IntegrationListResponse,
  Project,
  ProjectListResponse,
  ProjectPathResolution,
  StalenessResponse,
  SystemDocument,
  TestConfig,
  TestConfigView
} from './types/knowledge'
import type {
  DocumentContent,
  Epic,
  EpicListResponse,
  EpicSelectionData,
  EpicsFilter,
  Feature,
  GrailDocument,
  Quest,
  ReportType,
  RunMirrorEntry,
  RunRecord,
  ShardDocument
} from './types/planning'
import type { FactoryRunListResponse, RunsFilter, RunStateSnapshot } from './types/factory'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from './types/roadmap'
import type { ActivityEntry, TopicEvent, WatcherStatus } from './types/topics'
import type { CliApi } from './types/cli'
import type { RunSetupOptions, RunSetupResult, SystemInfo } from './types/system'
import type { DiffFileReconstruction, DiffLoadResult, SourceEntry, SourceFileReadResult } from './types/code'
import type {
  GitBlob,
  GitBranchList,
  GitChangeList,
  GitDrift,
  GitFileComparison,
  GitFileList,
  GitLineChangeResult,
  GitLineChangeTarget,
  GitPatch,
  GitRepoInfo
} from './types/git'
import type { EntityRef } from './entity'
import {
  DEFAULT_AGENT_LAUNCH_SETTINGS,
  type AgentClient,
  type AgentCapabilityResponse,
  type AgentLaunchCommitArgs,
  type AgentLaunchCommitResult,
  type AgentLaunchMetadata,
  type AgentLaunchPreparation,
  type AgentLaunchPrepareArgs,
  type AgentLaunchRequestResult,
  type AgentLaunchStartupState,
  type AgentLaunchSettings,
  type AgentLaunchSettingsPatch
} from './agentLaunch'
import type { BacklogApi } from './backlogShapes'
import { DEFAULT_USAGE_SETTINGS, type UsageSettings, type UsageView } from './usage'
import { DEFAULT_APPEARANCE, type Appearance, type AppearancePatch, type AppearanceSnapshot } from './appearance'

export type {
  AgentChoices,
  AgentCapabilityResponse,
  AgentLaunchCommitArgs,
  AgentLaunchCommitResult,
  DefaultsSaveResult,
  AgentLaunchMetadata,
  AgentLaunchPreparation,
  AgentLaunchPrepareArgs,
  AgentLaunchRequestResult,
  AgentLaunchSource,
  AgentLaunchStartupState,
  AgentModelCapability,
  AgentClient,
  AgentLaunchSettings,
  CapabilityScope,
  EnabledAgentClients,
  InitialIntent,
  LaunchChoice,
  WorkflowName
} from './agentLaunch'

export type NotificationPolicyMode = 'all' | 'waitingOnly' | 'none'

export interface NotificationPolicy {
  mode: NotificationPolicyMode
}

export interface WaitingDetectionThresholds {
  /** Output silence before a session counts as waiting for input. */
  idleMs: number
  /** Time after going idle before a waiting notification fires. */
  notifyAfterMs: number
  /** `RegExp` sources, matched case-insensitively against the session's last non-empty output line. */
  promptPatterns: string[]
}

export interface Settings {
  /** Advances only after the settings are persisted. */
  settingsRevision: number
  /** Override for where `~/.cfab` lives; `null` uses the default location. */
  cfabDirOverride: string | null
  notificationPolicy: NotificationPolicy
  /** The number of the defaults that this file has been brought to. */
  notificationDefaults: 2
  /** The user has not yet read that he is told about more than before. */
  notificationNotice: boolean
  waitingDetectionThresholds: WaitingDetectionThresholds
  /** Size of each session's scrollback ring, in bytes because the stream is binary. */
  scrollbackRingSize: number
  /**
   * Extra arguments for every `claude` launch (never shell sessions), as one raw string so the Settings dialog
   * shows exactly what was typed. It is tokenized, quotes included, at spawn time.
   */
  claudeArgs: string
  /**
   * Where sessions start when no `cwd` is given; null means the home directory. Claude Code never persists
   * folder trust for `$HOME`, so sessions started there ask again every time.
   */
  defaultCwd: string | null
  /** Per-client launch defaults and which clients are enabled. */
  agentLaunch: AgentLaunchSettings
  /** State of moving the model and effort flags that older `claudeArgs` held into `agentLaunch`. */
  claudeArgsMigration: ClaudeArgsMigration
  /** Theme and font preferences, applied live in every window. */
  appearance: Appearance
  /** Which subscriptions are asked how much is left, and which of their limits are not shown. */
  usage: UsageSettings
  /** Main-owned field error when stored agentLaunch was malformed and defaults are in use; cleared by the next save. */
  agentLaunchIssue?: string
}

export interface ClaudeArgsMigration {
  version: 1
  status: 'notRequired' | 'migrated' | 'blocked' | 'pendingPersistence'
  /** Preserved locally for correction; never copied into session metadata or logs. */
  originalRaw: string
  reasonCodes?: string[]
}

export type SettingsPatch = Partial<{
  cfabDirOverride: Settings['cfabDirOverride']
  notificationPolicy: Partial<NotificationPolicy>
  /** Only taken away, never put up. */
  notificationNotice: false
  waitingDetectionThresholds: Partial<WaitingDetectionThresholds>
  scrollbackRingSize: Settings['scrollbackRingSize']
  claudeArgs: Settings['claudeArgs']
  defaultCwd: Settings['defaultCwd']
  agentLaunch: AgentLaunchSettingsPatch
  appearance: AppearancePatch
  usage: Partial<UsageSettings>
  claudeArgsMigration: never
  agentLaunchIssue: never
}>

/** `(y/n)`, a trailing `?` or `:`, a selection caret, or a numbered choice such as `1. Yes`. */
export const DEFAULT_PROMPT_PATTERNS: string[] = [
  '\\(y\\/n\\)\\s*$',
  '\\?\\s*$',
  ':\\s*$',
  '[❯›]\\s*$',
  '^\\s*\\d+\\.\\s+\\S'
]

export const DEFAULT_SCROLLBACK_RING_BYTES = 1_048_576

export const DEFAULT_SETTINGS: Settings = {
  settingsRevision: 0,
  cfabDirOverride: null,
  notificationPolicy: { mode: 'all' },
  notificationDefaults: 2,
  notificationNotice: false,
  waitingDetectionThresholds: {
    idleMs: 500,
    notifyAfterMs: 10000,
    promptPatterns: DEFAULT_PROMPT_PATTERNS
  },
  scrollbackRingSize: DEFAULT_SCROLLBACK_RING_BYTES,
  claudeArgs: '',
  defaultCwd: null,
  agentLaunch: DEFAULT_AGENT_LAUNCH_SETTINGS,
  claudeArgsMigration: { version: 1, status: 'notRequired', originalRaw: '' },
  appearance: DEFAULT_APPEARANCE,
  usage: DEFAULT_USAGE_SETTINGS
}

/** The views of the page Bots. */
export type BotsView = 'crew' | 'floor' | 'wall' | 'ended'

/** A file of a known project; with *changed* it is shown as the difference between the two. */
export interface ProjectFile {
  root: string
  relPath: string
  project: string
  changed?: { base: string; head: string; oldRelPath?: string }
}

export interface WindowsApi {
  /** Shows the page Bots in the workbench, which is opened when there is none. */
  showBots(view?: BotsView, id?: string): Promise<void>
  /** Opens the page of a piece of work in the workbench, for windows that have no pages. */
  showWork(work: EntityRef): Promise<void>
  /** The same for a file. */
  showFile(file: ProjectFile): Promise<void>
  /** Opens or focuses the Wall in a window of its own. */
  openCommandCenter(): Promise<void>
  /**
   * Opens or focuses the pop-out terminal window of `sessionId`. Main rejects an unknown or exited session, so a
   * disabled button in a renderer is only UX.
   */
  openTerminalWindow(sessionId: string): Promise<void>
}

/** Payload of `quit:requested`: main holds the quit back until `app.confirmQuit` or `app.cancelQuit`. */
export interface QuitRequestedPayload {
  /** What ends with the app; *what* says what it is. */
  ending: { id: string; name: string; what: string; job: BotJob | null }[]
  /** How many held bots go on. */
  staying: number
}

export interface UsageApi {
  get(): Promise<UsageView>
  /** Asks again, unless an answer has just come. */
  refresh(): Promise<UsageView>
}

export interface SystemApi {
  getInfo(): Promise<SystemInfo>
  recheck(): Promise<SystemInfo>
  runSetup(options?: RunSetupOptions): Promise<RunSetupResult>
}

export type StartupLineState = 'present' | 'missing' | 'changed' | 'damaged' | 'no_line_for_shell'

/** What `cfab sessions config --json` says of the account the app works for. */
export interface SessionSetup {
  helper: 'on' | 'off'
  isSetUp: boolean
  /** Why it is not set up. */
  reason: string | null
  /** `file` is as a person writes it: `~/.bashrc`. Both are null for a shell without a line. */
  startupLine: { state: StartupLineState; file: string | null; lines: string[] | null }
  leaveKey: string
  leaveKeys: string[]
}

/** The state as it was read after the call, and why the call or the reading failed. */
export interface SessionSetupAnswer {
  setup: SessionSetup | null
  error: string | null
}

/** The switch of the Settings section Sessions. Every change goes through the CLI, and none of these rejects. */
export interface SessionSetupApi {
  get(): Promise<SessionSetupAnswer>
  /** Also puts the start-up line in or right, without a question of its own. */
  turnOn(): Promise<SessionSetupAnswer>
  turnOff(): Promise<SessionSetupAnswer>
  setLeaveKey(key: string): Promise<SessionSetupAnswer>
}

export interface AppApi {
  /** Ends what the app holds, then quits. The process may exit before the caller sees this resolve. */
  confirmQuit(): Promise<void>
  cancelQuit(): Promise<void>
}

/**
 * One notification, for the bell history and click-through. `sessionRef` is a `SessionInfo.id`, except for a run
 * that no bot here drives: then it is the ID of the run.
 */
export interface NotificationRecord {
  id: string
  sessionRef: string
  agentType: SessionAgentType
  /** Human-readable line, e.g. `"Factory: Session limits needs your permission"`. */
  classification: string
  entityRef?: EntityRef
  timestamp: number
  kind: 'waiting' | 'run-lifecycle'
  seen: boolean
  /** The bot no longer waits. */
  isOver?: true
}

/** Payload of `notification:navigate`: what a clicked notification should show. One of the fields is set. */
export interface NotificationNavigatePayload {
  /** The session to show. */
  sessionRef?: string
  /** The entity to open, for a target that is not a session. */
  entityRef?: EntityRef
  /** A file of a project, or what a branch changed in it. */
  file?: ProjectFile
  /** A view of the page Bots, and a bot to lead to. */
  bots?: { view: BotsView; id?: string }
}

export interface NotificationClearedPayload {
  id: string
}

export interface NotificationsApi {
  /** The bounded history, newest first. */
  list(): Promise<NotificationRecord[]>
  /** Resets the unseen count. */
  markSeen(): Promise<void>
}

/** A missing file is `exists:false`, not a throw; empty states depend on it. */
export interface ReadArtifactResult {
  path: string
  content: string
  exists: boolean
  mtime?: number
}

/** How the app classified the store's `manifest.json`. */
export type ManifestState = 'supported' | 'unsupported' | 'absent'

/** `manifest.json`, which the CLI writes atomically. */
export interface StoreManifest {
  store_schema_version: number
  cli_version?: string
  active_branch?: string
  generation?: number
}

/** `store.getStoreStatus`'s result, for degraded-mode UI. */
export interface ManifestCheckResult {
  state: ManifestState
  manifest: StoreManifest | null
}

export interface StoreApi {
  getProjects(): Promise<ProjectListResponse>
  getProject(id: string): Promise<Project | null>
  getCodeMapTree(projectId: string): Promise<CodeMapTreeResponse | null>
  getDocument(projectId: string, docPath: string): Promise<DocumentResponse>
  getSystemDocument(projectId: string, slug: string): Promise<SystemDocument | null>
  /** Every feature with its column and what it needs next, in one read. */
  getFloor(): Promise<FloorData>
  /** When each document of a project's systems and integrations was last written. */
  getKnowledgeChanges(projectId: string): Promise<ChangedKnowledge[]>
  getIntegrations(): Promise<IntegrationListResponse>
  getIntegration(id: string): Promise<IntegrationDetail | null>
  getTestConfig(projectId: string): Promise<TestConfig | null>
  getTestConfigView(projectId: string): Promise<TestConfigView>
  getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>>
  getRoadmap(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>>
  getRoadmapLog(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>>
  getFeatureRoadmapItems(epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>>
  /** Not for polling: re-read it on the project's knowledge topic. */
  getStaleness(projectId: string): Promise<StalenessResponse | null>
  getEpics(filter?: EpicsFilter): Promise<EpicListResponse>
  getEpic(slug: string): Promise<Epic | null>
  getEpicExportData(slug: string): Promise<EpicSelectionData | null>
  getQuest(epicSlug: string, questSlug: string): Promise<Quest | null>
  getGrail(epicSlug: string, questSlug: string): Promise<GrailDocument>
  getShard(epicSlug: string, questSlug: string, shardSlug: string): Promise<ShardDocument | null>
  getFeature(epicSlug: string, featureSlug: string): Promise<Feature | null>
  getRD(epicSlug: string, featureSlug: string, rdSlug: string): Promise<DocumentContent>
  getPlan(epicSlug: string, featureSlug: string, planSlug: string): Promise<DocumentContent>
  getReport(
    epicSlug: string,
    featureSlug: string,
    runId: string,
    reportType: ReportType
  ): Promise<DocumentContent>
  getRuns(filter?: RunsFilter): Promise<FactoryRunListResponse>
  getRun(runId: string): Promise<RunStateSnapshot | null>
  readArtifact(path: string): Promise<ReadArtifactResult>
  resolveSourceRoot(projectId: string): Promise<ProjectPathResolution>
  getRunRecord(runId: string): Promise<RunRecord | null>
  /** The file names of a run's mirror in a feature, plus `evidence/` when it is a folder; `[]` when there is none. */
  listRunMirror(epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]>
  /** Never throws; runs the manifest check on first call. */
  getStoreStatus(): Promise<ManifestCheckResult>
}

export type { CliApi } from './types/cli'

type RunStatus = import('./runStatus').RunStatus

export type BotJob = 'planner' | 'knowledge' | 'index' | 'factory' | 'review'
/** `finished` has done something since the user last put it to rest; only he makes it `resting`. */
export type BotLook = 'working' | 'waiting' | 'finished' | 'resting' | 'stopped' | 'ended' | 'not-connected'
/** Why a bot needs the user. */
export type BotNeed =
  | 'permission' | 'question' | 'auth' | 'stopped-turn' | 'quiet' | 'stopped-unexpectedly'
  | 'run-paused' | 'run-stopped' | 'run-failed'
/** What a bot is making. */
export type BotStep = 'frd' | 'rd' | 'plan' | 'factory' | 'review' | 'document' | 'index'
/** Who keeps the session running; `none` for one that was started without the helper and is not connected. */
export type SessionHold = 'helper' | 'app' | 'none'

/** The work a bot is linked to. */
export interface BotLink {
  kind: 'epic' | 'feature' | 'roadmap' | 'project' | 'run'
  epic?: string
  feature?: string
  roadmap?: string
  project?: string
  runId?: string
  title: string | null
  epicTitle: string | null
  /** The work is in the store the app shows. */
  here: boolean
  /** The store has it now, in the branch that is open. */
  inBranch: boolean
  /** The verbs that it has used on this work, each once. */
  did?: string[]
}

/** Work that a bot can be put on by hand. */
export type WorkRef =
  | { kind: 'epic'; epic: string }
  | { kind: 'feature'; epic: string; feature: string }
  | { kind: 'roadmap'; epic: string; roadmap: string }
  | { kind: 'project'; project: string }

/** How a bot left a work; `moved` has gone on to another one. */
export type EarlierEnd = 'ended' | 'unexpected' | 'moved'

export interface EarlierBot {
  bot: SessionInfo
  /** What it did on this work, in words, or nothing. */
  did: string
  at: number
  how: EarlierEnd
}

export interface EarlierBots {
  bots: EarlierBot[]
  hasMore: boolean
}

/** What kind of process a session runs; `agent` has no job yet. */
export type SessionAgentType = BotJob | 'agent' | 'shell'

/** The kind of store entity a session may be attached to. */
export type SessionAttachmentType = 'epic' | 'quest' | 'feature' | 'project' | 'roadmap'

/**
 * `ref` is `epic` for an epic, `epic/slug` for a quest or feature (e.g. `checkout-v2/cart-sync`), and a bare
 * knowledge project id for a project.
 */
export interface SessionAttachment {
  type: SessionAttachmentType
  ref: string
}

export type SessionState = 'running' | 'waiting-for-input' | 'idle' | 'exited' | 'not-connected'

/** Extra data of a state change: the prompt when waiting, the exit code when exited, or an error. */
export interface SessionStateMeta {
  promptExcerpt?: string
  exitCode?: number
  error?: { message: string }
}

/** The record of one session, as `sessions.spawn` and `sessions.list` return it. */
export interface SessionInfo {
  /** Assigned by main, never by a renderer. */
  id: string
  agentType: SessionAgentType
  attachment?: SessionAttachment
  cwd: string
  /** `Date.now()` at spawn. */
  spawnedAt: number
  state: SessionState
  /** A command typed at the prompt but not run. */
  stagedCommand?: string
  /** From `attachment.ref`; null when there is no attachment or it is not under an epic. */
  epicSlug: string | null
  /** The latest terminal output, or a store change under the attached entity. */
  lastActivity: string
  /** For a session the app holds that seems to wait: the last words on its screen. Never known of any other. */
  guessedWords?: string
  /** The launch choices of an agent session; set by main and never changed. */
  launchMetadata?: AgentLaunchMetadata
  /** What is known about delivery of the initial prompt, separate from `state`. */
  launchStartup?: AgentLaunchStartupState
  /** Whether saving the launch defaults worked; independent of the launch itself. */
  defaultsSave?: import('./agentLaunch').DefaultsSaveResult
  /** Recoverable problems found after the process had started. */
  launchWarnings?: string[]
  /** Why the app holds an agent itself. */
  notHeld?: string
  /** What every screen calls it. */
  name: string
  hold: SessionHold
  client?: AgentClient
  job: BotJob | null
  look: BotLook
  need: BotNeed | null
  /** The time the look counts from. */
  since: number
  statusFrom: 'agent' | 'screen' | 'none' | 'app'
  /** The agent's own word for its status. */
  report?: string | null
  link?: BotLink
  /** How many windows outside this app show it. */
  openElsewhere: number
  /** A view of this app that takes typing shows it. Only for a session that a helper holds. */
  openHere?: boolean
  /** A view that takes typing shows it in a window of the app other than the workbench, also while that is minimised. */
  inOtherWindow?: true
  /** Never changes for a bot, so that it orders most groups of the right bar. */
  place: number
  /** The IDs of other running bots with the same conversation. */
  sameConversation: string[]
  /** The name it goes back to when the one given in CFAB is taken away; null when it has none. */
  nameWithout: string | null
  /** What it asks and this app may show. */
  requests: BotRequest[]
  helpers: BotHelper[]
  /** Its helper takes answers and replies. */
  isFollowed?: true
  /** Since when a helper agent writes the document of its step. */
  makingSince?: number
  /** Whether its agent still has the conversation of an ended bot; null where nobody knows. */
  isConversationThere: boolean | null
  /** What it is making, or null where nothing says it. */
  step: BotStep | null
  /** One line on what it is doing now, or what it did last. */
  doing: string
  /** Its latest run since the bot last started, a finished one too. */
  run?: BotRun
  /** The index it makes; the counts are known only while a screen asks for them. */
  index?: {
    mapped: number
    total: number | null
    reason: string | null
    units?: { done: number; total: number }
    files?: number
    /** The documents at its end that are there. */
    finished?: string[]
  }
  /** The index, or the turn that changed the knowledge, that it has finished, by a name for it. */
  finished?: string
  ended?: BotEnd
  canReopen: boolean
}

export interface BotQuestion {
  header: string
  text: string
  choices: { label: string; about: string }[]
  several: boolean
}

export interface BotRequest {
  id: string
  kind: 'permission' | 'question'
  /** Null when it is too long to be shown whole. */
  text: string | null
  /** What a permission is about; null for a question. */
  about: 'command' | 'edit' | 'plan' | 'other' | null
  questions: BotQuestion[]
  /** A helper agent asks, not the bot itself. */
  ofHelper: boolean
  since: number
  canAnswer: boolean
  /** Why it cannot be answered here, in the runtime's word. */
  why: string | null
}

/** For each question the numbers of its choices, or words of one's own. */
export type BotAnswer = { allow: boolean } | { questions: { choices: number[]; own: string | null }[] }

/** A helper agent that runs in a bot. */
export interface BotHelper {
  id: string
  title: string
  since: number
}

export interface BotRun {
  id: string
  paused: boolean
  done: number
  total: number
  steps: { key: string; tone: string; note?: string }[]
  status: RunStatus
  /** Why it is paused or failed, as the run recorded it. */
  reason: string | null
  pause: { step: string | null; check: string | null } | null
  pausedAt: string | null
  /** A new bot can take it up. */
  canResume: boolean
  epic: string | null
  feature: string | null
  /** Where it is, while it builds or tests. */
  at: string | null
}

export interface BotEnd {
  at: number
  how: 'ended' | 'unexpected'
  cause: string
  exitCode: number | null
  signal: string | null
}

export interface SessionLaunchStatePayload {
  id: string
  launchStartup?: AgentLaunchStartupState
}

export interface SessionSpawnArgs {
  agentType: SessionAgentType
  attachment?: SessionAttachment
  cwd?: string
  /** Written at the prompt without a newline, so it is visible but not run. */
  stagedCommand?: string
}

/** Only an `interactive` view's input and resize are honored, and only its acks can pause the pty. */
export type SessionViewRole = 'interactive' | 'passive'

/** What a terminal answered to the questions of `terminalFacts.ts`, each text as it came. */
export interface TerminalFacts {
  background?: string
  foreground?: string
  cursor_colour?: string
  attributes?: string
  secondary?: string
  version?: string
  keyboard?: true
  status?: true
  modes?: number[]
}

export type PixelSize = [width: number, height: number]

/** What only the page knows about whether somebody can see a view; the window's own state is main's. */
export interface ViewSeen {
  isShown: boolean
  /** Its page is the one that is shown in its group. */
  isPageShown: boolean
  isDocumentVisible: boolean
}

/** What a view says about itself when it attaches. */
export interface SessionViewArgs {
  /** Made by the view for itself, so that its late clean-up cannot take away the view that came after it. */
  key: string
  cols: number
  rows: number
  px: PixelSize
  /** Null while the window does not know them yet. */
  facts: TerminalFacts | null
  /** Left out by a view that is on the screen. */
  seen?: ViewSeen
}

/** Kept output of one size. A terminal of another size would draw it wrong and keep lines more than once. */
export interface ReplayPiece {
  cols: number
  rows: number
  bytes: Uint8Array
  /** A typing view had this already and answered what the agent asks in it. */
  isAnswered: boolean
}

export interface SessionAttached {
  /** Who holds the terminal. The helper's output starts by itself; for the app's, `getScrollback` starts it. */
  by: 'helper' | 'app'
  /** The app holds it for an agent and not for a plain shell. Said here because a window's list can be older than the session. */
  isAgent?: true
}

/** What is true of a session at the moment somebody wants to end it. */
export interface EndFacts {
  id: string
  name: string
  agentType: SessionAgentType
  hold: SessionHold
  look: BotLook
  need: BotNeed | null
  /** Its factory runs that go on, with the phase as the run writes it. */
  runs: { id: string; phase: string; isPaused: boolean; done: number; total: number }[]
  /** Other programs below the agent, by name only. */
  programs: string[]
  isConversationKnown: boolean
}

/** `reason` says why it still runs; null when it is gone. */
export interface EndResult {
  id: string
  reason: string | null
}

/** Either the session that runs again or why it does not. */
export interface ReopenResult {
  id: string
  session?: SessionInfo
  /** With which options it was started again, when there are some. */
  note?: string
  reason?: string
}

/** What the page Bots says about all of them, above and below the bots. */
export interface BotsPageNotes {
  top: string | null
  bottom: string | null
}

export interface TerminalSize {
  cols: number
  rows: number
}

/** The files a bot has written since it started, the latest last. */
export interface TouchedFiles {
  since: number
  files: { path: string; count: number; at: number }[]
}

export interface SessionsApi {
  spawn(args: SessionSpawnArgs): Promise<SessionInfo>
  list(): Promise<SessionInfo[]>
  /** Ended sessions that `list` leaves out, the latest first. */
  listEnded(): Promise<SessionInfo[]>
  /** What was typed; rejected from a passive view. */
  write(id: string, data: string): Promise<void>
  /**
   * Takes `(cols, rows)`; swapped values silently transpose the terminal. Interactive views only. To a helper this is
   * an offer: `session:view` says what size the session has. `key` says which view of the window it is of.
   */
  resize(id: string, cols: number, rows: number, px?: PixelSize, key?: string): Promise<void>
  /** A helper is asked for output only while the view can be seen; main joins and leaves by itself. */
  show(id: string, key: string, seen: ViewSeen): Promise<void>
  /** The terminal of the view has gained or lost the focus. */
  focus(id: string, focused: boolean): Promise<void>
  /** Makes the view's size the session's, also when another window is smaller. */
  takeControl(id: string): Promise<void>
  /** What this window's terminals can do, for the views that are open. */
  setFacts(facts: TerminalFacts): Promise<void>
  /** What the question before an end has to say. Ends nothing. */
  endFacts(ids: string[]): Promise<EndFacts[]>
  /** Ends sessions, whoever holds them; `session:removed` follows for each that is gone. */
  end(ids: string[]): Promise<EndResult[]>
  /** Starts ended bots again; `view` is the likely view that will show one. */
  reopen(ids: string[], view?: SessionViewArgs): Promise<ReopenResult[]>
  /** Null takes the name given in CFAB away. Answers with nothing or the reason. */
  rename(id: string, name: string | null): Promise<string | null>
  /** Takes unexpected ends out of what needs the user, for good. */
  dismiss(ids: string[]): Promise<void>
  /** The user has dealt with these stops and finished bots; a bot that waits for an answer still waits. */
  rest(ids: string[]): Promise<void>
  /** Answers one open request. Null when the answer went to it, or why not. */
  answer(id: string, requestId: string, answer: BotAnswer): Promise<string | null>
  /** Text for a bot that waits at its prompt. Null when it was sent, or why not. */
  reply(id: string, text: string): Promise<string | null>
  /** Null when nobody can say which. */
  files(id: string): Promise<TouchedFiles | null>
  /** A screen shows how far this index bot is. It says so again and again, and the count comes with the list. */
  indexShown(id: string): Promise<void>
  /** Puts a bot on another work, or on none. Null when it is done, or why not. */
  relink(id: string, work: WorkRef | null): Promise<string | null>
  /** The bots that were on this work, for an epic also on anything in it; the latest first, a page at a time. */
  earlier(work: WorkRef, page?: number): Promise<EarlierBots>
  /** Ends the old bot once the new one runs. Null when it is so, or why the old one was left. Starts nothing. */
  handOver(oldId: string, newId: string): Promise<string | null>
  pageNotes(): Promise<BotsPageNotes>
  /** The memory of each bot's agent and everything below it, in bytes. */
  memory(): Promise<Record<string, number>>
  /** Rejects for a session that is still alive. An unknown id is no error: a second window may remove it too. */
  remove(id: string): Promise<void>
  /** The scrollback ring's contents, oldest first, to replay into a view that just attached. */
  getScrollback(id: string): Promise<ReplayPiece[]>
  /** Registers this view for output. Listen for it before the call: a helper's output comes right after the answer. */
  attach(id: string, role: SessionViewRole, view?: SessionViewArgs): Promise<SessionAttached>
  /** Without a key it takes every view of this window away. A view is also detached when its webContents is destroyed. */
  detach(id: string, key?: string): Promise<void>
  /** Backpressure: how many characters were processed since the last ack, in steps of `CHAR_COUNT_ACK_SIZE`. */
  ack(id: string, n: number): Promise<void>
}

export interface AgentLaunchApi {
  prepare(args: AgentLaunchPrepareArgs): Promise<AgentLaunchPreparation>
  capabilities(args: {
    scope: import('./agentLaunch').CapabilityScope
    client: import('./agentLaunch').AgentClient
    refresh?: boolean
  }): Promise<AgentCapabilityResponse>
  commit(args: AgentLaunchCommitArgs): Promise<AgentLaunchCommitResult<SessionInfo>>
  result(launchRequestId: string): Promise<AgentLaunchRequestResult<SessionInfo>>
  cancel(launchRequestId: string): Promise<boolean>
  retryDefaultsSave(args: {
    launchRequestId: string
    expectedSettingsRevision: number
  }): Promise<{ status: 'saved'; settingsRevision: number }>
}

// `SerializedDockview` is imported as a type only, so main and preload never bundle the docking library.

import type { SerializedDockview } from 'dockview-react'

/**
 * The version of the stored layout. Raise it when the shape changes incompatibly or a panel type is removed: a stored
 * layout of another version is discarded for the default, with no migration.
 */
export const LAYOUT_SCHEMA_VERSION = 3

/** The one stored layout: saved as the user changes it, loaded at startup. */
export const CURRENT_SESSION_LAYOUT_NAME = '__current-session__'

/** A universe is one rail icon, its left-dock navigator and its own set of center tabs. */
export type UniverseKey = 'knowledge' | 'planning' | 'factory' | 'agents' | 'code'

/**
 * One remembered center tab: its panel id, registry name and current params. Never fetched data, so the panel
 * reads fresh data when the tab is recreated.
 */
export interface UniverseTabRecord {
  id: string
  panelType: string
  params: Record<string, unknown>
  title: string
}

export interface UniverseRecord {
  tabs: UniverseTabRecord[]
  activeId: string | null
}

/**
 * The stored workbench session. `dock` holds only the active universe; the others live in `universes`. The
 * rail's size is separate because that chrome is outside dockview.
 */
export interface WorkbenchSessionState {
  dock: SerializedDockview
  universes: Record<UniverseKey, UniverseRecord>
  activeUniverse: UniverseKey
  rightRail: { activityExpanded: boolean; activityWidth: number }
  /** Optional: a layout saved without it opens with the default graph geometry. */
  knowledgeGraph?: KnowledgeGraphGeometry
}

/** React Flow's `XYPosition`, restated so `shared/` imports no renderer library. */
export interface GraphNodePosition {
  x: number
  y: number
}

/** React Flow's `Viewport`, restated for the same reason. */
export interface GraphViewport {
  x: number
  y: number
  zoom: number
}

/** Node positions (none = next grid slot) and pan/zoom (null = fit on open), shared by both graph views. */
export interface KnowledgeGraphGeometry {
  positions: Record<string, GraphNodePosition>
  viewport: GraphViewport | null
}

/** The stored form; `schemaVersion` is checked before `layout` is trusted. */
export interface VersionedLayoutBlob {
  schemaVersion: number
  savedAt: number
  layout: WorkbenchSessionState
}

export interface LayoutApi {
  /** Saves `state` under `name`, replacing what was there. */
  save(name: string, state: WorkbenchSessionState): Promise<void>
  /**
   * Never rejects: a missing, unreadable or other-version file gives the shipped default. The renderer checks
   * the panel names itself (`layoutPersistence.ts`), as only it knows the registry.
   */
  load(name: string): Promise<WorkbenchSessionState>
}

/**
 * Progress of a long operation. `opId` ties it to its `cli.mutate` call; a branch switch noticed by the
 * watcher has none.
 */
export interface CliProgressPayload {
  opId?: string
  phase: string
  message?: string
}

/** Options for `watch.subscribe`. */
export interface SourceSubscribeOptions {
  /** The project's absolute source root; required for a `source:{projectId}` topic. */
  root?: string
  /** Keeps a run-topic subscription alive after the run turns terminal; it ends only when its owner disposes it. */
  holdAfterTerminal?: boolean
}

export interface WatchApi {
  /** Returns the id to pass to `unsubscribe`. */
  subscribe(topic: string, opts?: SourceSubscribeOptions): Promise<string>
  /** Subscriptions are also dropped when their window goes away. */
  unsubscribe(subscriptionId: string): Promise<void>
  status(): Promise<WatcherStatus>
  /** A manual refresh for when live updates are down. */
  refresh(): Promise<void>
}

// Reads inside project source roots only, never the store.

export interface SourceApi {
  /** One directory level; null when outside the root or unreadable. Never throws. */
  listDir(root: string, relPath: string): Promise<SourceEntry[] | null>
  /** Reads a file, refusing paths that leave `root`. Never throws. */
  readFile(root: string, relPath: string): Promise<SourceFileReadResult>
}

// `diffArtifactPath` is relative to the cfab dir. `runRef` is only a fallback run id for an artifact that
// names none.

export interface DiffApi {
  /** Paths, statuses and metadata only; no file text is rebuilt and no git is run. */
  loadArtifact(diffArtifactPath: string, runRef?: string): Promise<DiffLoadResult>
  /** Rebuilds the two sides of one file, found by its summary `path`. */
  reconstructFile(diffArtifactPath: string, filePath: string, runRef?: string): Promise<DiffFileReconstruction>
}

// Read-only git views of a project source root. Refs are `HEAD`, a local branch name or a commit id;
// paths are root-relative. Every call degrades to a typed error result rather than throwing.
export interface GitApi {
  repoInfo(root: string): Promise<GitRepoInfo>
  /** The working tree against HEAD, untracked files included. */
  status(root: string): Promise<GitChangeList>
  /** Local branches, with ahead/behind counts against `base` (default HEAD). */
  listBranches(root: string, base?: string): Promise<GitBranchList>
  /** What `head` changed since it forked from `base`. */
  compare(root: string, base: string, head: string): Promise<GitChangeList>
  compareFile(root: string, base: string, head: string, relPath: string, oldRelPath?: string): Promise<GitFileComparison>
  readBlob(root: string, ref: string, relPath: string): Promise<GitBlob>
  listTreeDir(root: string, ref: string, relPath: string): Promise<SourceEntry[] | null>
  /** Every file in the working tree (tracked and untracked, not ignored), or in `ref`'s tree. */
  listFiles(root: string, ref?: string): Promise<GitFileList>
  patch(root: string, base: string, head: string): Promise<GitPatch>
  lineChanges(root: string, relPath: string, target?: GitLineChangeTarget): Promise<GitLineChangeResult>
  /** How far `branch` has moved since `commit`. */
  drift(root: string, commit: string, branch: string): Promise<GitDrift>
}

/**
 * Coalesced pty output for an attached view. `chunk` stays raw bytes end to end: no decoding in main, no
 * JSON or base64.
 */
export interface SessionDataPayload {
  id: string
  chunk: Uint8Array
}

/** Payload of `session:state`. */
export interface SessionStatePayload {
  id: string
  state: SessionState
  meta?: SessionStateMeta
}

/** Payload of `session:view`: what a helper says about the view, in order with its output. */
export interface SessionViewPayload {
  id: string
  /** `opening` is a fresh start: the kept output follows. */
  what: 'opening' | 'size' | 'parked' | 'unparked' | 'notice' | 'ended' | 'lost' | 'refused'
  cols?: number
  rows?: number
  text?: string
}

/** Sent once, after every view is detached, so no data or state for this id can follow. */
export interface SessionRemovedPayload {
  id: string
}

/**
 * Payload of `store:reloaded`. `branchChanged` tells a switch of the store's active branch from a reload of the
 * same branch after a CLI write.
 */
export interface StoreReloadedPayload {
  branchChanged: boolean
}

/** Every channel main pushes events on. */
export type CfabEventChannel =
  | 'settings:changed'
  | 'store:reloaded'
  /** Without content: read again what is shown of the bots, of the runs to review and of what is new. */
  | 'sessions:changed'
  | 'session:data'
  | 'session:view'
  | 'session:state'
  | 'session:launch-state'
  | 'session:removed'
  | 'activity:entry'
  | 'cli:progress'
  | 'notification:fired'
  /** With the ID of the entry whose wait is over. */
  | 'notification:cleared'
  | 'notification:navigate'
  | 'quit:requested'
  | 'system:changed'
  | 'usage:changed'
  | `topic:${string}`

/** The payload type of each event channel. */
export type CfabEventPayload<Channel extends CfabEventChannel> = Channel extends `topic:${string}`
  ? TopicEvent
  : Channel extends 'settings:changed'
    ? Settings
  : Channel extends 'store:reloaded'
    ? StoreReloadedPayload
    : Channel extends 'activity:entry'
      ? ActivityEntry
      : Channel extends 'cli:progress'
        ? CliProgressPayload
        : Channel extends 'sessions:changed'
        ? undefined
        : Channel extends 'session:data'
        ? SessionDataPayload
        : Channel extends 'session:view'
        ? SessionViewPayload
          : Channel extends 'session:state'
            ? SessionStatePayload
            : Channel extends 'session:launch-state'
              ? SessionLaunchStatePayload
            : Channel extends 'session:removed'
              ? SessionRemovedPayload
              : Channel extends 'notification:fired'
                ? NotificationRecord
                : Channel extends 'notification:cleared'
                ? NotificationClearedPayload
                : Channel extends 'notification:navigate'
                  ? NotificationNavigatePayload
                  : Channel extends 'quit:requested'
                    ? QuitRequestedPayload
                    : Channel extends 'system:changed'
                      ? SystemInfo
                      : Channel extends 'usage:changed'
                        ? UsageView
                        : unknown

export interface CfabEventsApi {
  /** Returns an unsubscribe function. */
  on<Channel extends CfabEventChannel>(
    channel: Channel,
    listener: (payload: CfabEventPayload<Channel>) => void
  ): () => void
}

// The bridge: `window.cfab`, the one global the preload exposes.

export interface SettingsApi {
  get(): Promise<Settings>
  set(patch: SettingsPatch): Promise<Settings>
}

export interface AppearanceBridge {
  /** The appearance main gave this window at creation; the preload has already applied it as startup CSS. */
  initial: AppearanceSnapshot
}

/** A run that finished and waits for a review; one for each feature. */
export interface RunToReview {
  epic: string
  feature: string
  name: string
  runId: string
  testStatus: string | null
  /** The bot that ran it, when that is known. */
  bot: string | null
}

export interface BotsApi {
  /** Those that finished since this version was first started, the oldest first. */
  runsToReview(): Promise<RunToReview[]>
  /** Takes one of them away for good. */
  dismissRun(runId: string): Promise<void>
  /** What happened since Crew was last left, in one sentence, or nothing. */
  sinceLast(): Promise<string | null>
  /** The user has left Crew, or has read the line. */
  clearSince(): Promise<void>
}

export interface CfabBridge {
  /** The home folder, for paths as a person writes them. */
  home: string
  settings: SettingsApi
  appearance: AppearanceBridge
  agentLaunch: AgentLaunchApi
  windows: WindowsApi
  store: StoreApi
  watch: WatchApi
  cli: CliApi
  sessions: SessionsApi
  bots: BotsApi
  layout: LayoutApi
  events: CfabEventsApi
  source: SourceApi
  diff: DiffApi
  git: GitApi
  notifications: NotificationsApi
  app: AppApi
  sessionSetup: SessionSetupApi
  system: SystemApi
  usage: UsageApi
  backlog: BacklogApi
}

// Backpressure constants from VS Code's terminal. `CHAR_COUNT_ACK_SIZE <= LOW_WATERMARK_CHARS` must hold;
// `main/sessions/backpressure.ts` asserts it.
export const HIGH_WATERMARK_CHARS = 100_000
export const LOW_WATERMARK_CHARS = 5_000
export const CHAR_COUNT_ACK_SIZE = 5_000

// Invoke channel names, shared so preload and the handlers cannot drift apart on a typo.
export const IPC_CHANNELS = {
  settingsGet: 'settings.get',
  settingsSet: 'settings.set',
  agentLaunchPrepare: 'agentLaunch.prepare',
  agentLaunchCapabilities: 'agentLaunch.capabilities',
  agentLaunchCommit: 'agentLaunch.commit',
  agentLaunchResult: 'agentLaunch.result',
  agentLaunchCancel: 'agentLaunch.cancel',
  agentLaunchRetryDefaultsSave: 'agentLaunch.retryDefaultsSave',
  windowsOpenCommandCenter: 'windows.openCommandCenter',
  windowsOpenTerminalWindow: 'windows.openTerminalWindow',
  windowsShowBots: 'windows.showBots',
  windowsShowWork: 'windows.showWork',
  windowsShowFile: 'windows.showFile',
  storeGetProjects: 'store.getProjects',
  storeGetProject: 'store.getProject',
  storeGetEpics: 'store.getEpics',
  storeGetEpic: 'store.getEpic',
  storeGetEpicExportData: 'store.getEpicExportData',
  storeGetQuest: 'store.getQuest',
  storeGetGrail: 'store.getGrail',
  storeGetShard: 'store.getShard',
  storeGetFeature: 'store.getFeature',
  storeGetRD: 'store.getRD',
  storeGetPlan: 'store.getPlan',
  storeGetReport: 'store.getReport',
  storeGetRuns: 'store.getRuns',
  storeGetRun: 'store.getRun',
  storeReadArtifact: 'store.readArtifact',
  storeListRunMirror: 'store.listRunMirror',
  storeGetRunRecord: 'store.getRunRecord',
  storeResolveSourceRoot: 'store.resolveSourceRoot',
  storeGetStoreStatus: 'store.getStoreStatus',
  storeGetCodeMapTree: 'store.getCodeMapTree',
  storeGetDocument: 'store.getDocument',
  storeGetSystemDocument: 'store.getSystemDocument',
  storeGetFloor: 'store.getFloor',
  storeGetKnowledgeChanges: 'store.getKnowledgeChanges',
  storeGetIntegrations: 'store.getIntegrations',
  storeGetIntegration: 'store.getIntegration',
  storeGetTestConfig: 'store.getTestConfig',
  storeGetTestConfigView: 'store.getTestConfigView',
  storeGetRoadmaps: 'store.getRoadmaps',
  storeGetRoadmap: 'store.getRoadmap',
  storeGetRoadmapLog: 'store.getRoadmapLog',
  storeGetFeatureRoadmapItems: 'store.getFeatureRoadmapItems',
  storeGetStaleness: 'store.getStaleness',
  watchSubscribe: 'watch.subscribe',
  watchUnsubscribe: 'watch.unsubscribe',
  watchStatus: 'watch.status',
  watchRefresh: 'watch.refresh',
  sourceListDir: 'source.listDir',
  sourceReadFile: 'source.readFile',
  diffLoadArtifact: 'diff.loadArtifact',
  diffReconstructFile: 'diff.reconstructFile',
  gitRepoInfo: 'git.repoInfo',
  gitStatus: 'git.status',
  gitListBranches: 'git.listBranches',
  gitCompare: 'git.compare',
  gitCompareFile: 'git.compareFile',
  gitReadBlob: 'git.readBlob',
  gitListTreeDir: 'git.listTreeDir',
  gitListFiles: 'git.listFiles',
  gitPatch: 'git.patch',
  gitLineChanges: 'git.lineChanges',
  gitDrift: 'git.drift',
  cliMutate: 'cli.mutate',
  cliQuery: 'cli.query',
  cliListBranches: 'cli.listBranches',
  cliCapabilities: 'cli.capabilities',
  cliPickDirectory: 'cli.pickDirectory',
  cliPickSaveFile: 'cli.pickSaveFile',
  cliPickOpenFile: 'cli.pickOpenFile',
  cliFileSize: 'cli.fileSize',
  cliConfigShow: 'cli.configShow',
  cliConfigSetRoots: 'cli.configSetRoots',
  cliConfigSetOverride: 'cli.configSetOverride',
  sessionsSpawn: 'sessions.spawn',
  sessionsList: 'sessions.list',
  sessionsListEnded: 'sessions.listEnded',
  sessionsWrite: 'sessions.write',
  sessionsResize: 'sessions.resize',
  sessionsEndFacts: 'sessions.endFacts',
  sessionsEnd: 'sessions.end',
  sessionsReopen: 'sessions.reopen',
  sessionsRest: 'sessions.rest',
  sessionsAnswer: 'sessions.answer',
  sessionsReply: 'sessions.reply',
  sessionsFiles: 'sessions.files',
  sessionsIndexShown: 'sessions.indexShown',
  sessionsRelink: 'sessions.relink',
  sessionsEarlier: 'sessions.earlier',
  sessionsHandOver: 'sessions.handOver',
  botsRunsToReview: 'bots.runsToReview',
  botsDismissRun: 'bots.dismissRun',
  botsSinceLast: 'bots.sinceLast',
  botsClearSince: 'bots.clearSince',
  sessionsDismiss: 'sessions.dismiss',
  sessionsRename: 'sessions.rename',
  sessionsMemory: 'sessions.memory',
  sessionsPageNotes: 'sessions.pageNotes',
  sessionsRemove: 'sessions.remove',
  sessionsGetScrollback: 'sessions.getScrollback',
  sessionsAttach: 'sessions.attach',
  sessionsDetach: 'sessions.detach',
  sessionsShow: 'sessions.show',
  sessionsFocus: 'sessions.focus',
  sessionsTakeControl: 'sessions.takeControl',
  sessionsSetFacts: 'sessions.setFacts',
  /** Spelled with a colon, unlike the other invoke channels. */
  sessionAck: 'session:ack',
  layoutSave: 'layout.save',
  layoutLoad: 'layout.load',
  notificationsList: 'notifications.list',
  notificationsMarkSeen: 'notifications.markSeen',
  appConfirmQuit: 'app.confirmQuit',
  appCancelQuit: 'app.cancelQuit',
  sessionSetupGet: 'sessionSetup.get',
  sessionSetupTurnOn: 'sessionSetup.turnOn',
  sessionSetupTurnOff: 'sessionSetup.turnOff',
  sessionSetupSetLeaveKey: 'sessionSetup.setLeaveKey',
  systemGetInfo: 'system.getInfo',
  systemRecheck: 'system.recheck',
  systemRunSetup: 'system.runSetup',
  backlogCounts: 'backlog.counts',
  backlogList: 'backlog.list',
  backlogItem: 'backlog.item',
  backlogChanges: 'backlog.changes',
  backlogTrail: 'backlog.trail',
  backlogProposals: 'backlog.proposals',
  backlogProposal: 'backlog.proposal',
  backlogPastRuns: 'backlog.pastRuns',
  usageGet: 'usage.get',
  usageRefresh: 'usage.refresh'
} as const
