// The single-sourced IPC channel + payload types (RD R2). Imported by
// main, preload, and renderer alike -- a type error on one side fails the
// build on both. Declares the FULL contract shape (handoff §4): `settings.*`
// and `windows.*` are implemented and backed by real services in this
// feature (SettingsStore / WindowManager); `store.*` (D:3), `watch.*`
// (D:4), `sessions.*` (D:6), and `cli.*` (D:5) are implemented too;
// `layout.*` (D:7, this feature) replaces its typed skeleton with the real
// surface below -- backed by `LayoutStore` (RD d7-workbench-shell R5).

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

// ---------------------------------------------------------------------
// settings.* (implemented -- backed by SettingsStore, R5)
// ---------------------------------------------------------------------

export type NotificationPolicyMode = 'all' | 'waitingOnly' | 'none'

export interface NotificationPolicy {
  mode: NotificationPolicyMode
}

export interface WaitingDetectionThresholds {
  /**
   * Milliseconds of output stall before a session is considered "waiting
   * for input" (D:6 RD R5's tunable heuristic threshold -- this is the
   * exact reserved key D:2 seeded this shape for). Default 500ms per D:6's
   * Resolved & Carried Decisions §5 (D:2's own placeholder default of
   * 2000ms is superseded -- D:6 owns and corrects this value).
   */
  idleMs: number
  /** Milliseconds after idle before a waiting notification fires (D:14/D:15 policy timing; untouched by D:6). */
  notifyAfterMs: number
  /**
   * D:6 RD R5: the waiting-for-input prompt-pattern set, as `RegExp` source
   * strings (compiled case-insensitively by `src/main/sessions/
   * stateDetect.ts`) tested against the session's last non-empty output
   * line. SettingsStore-overridable without a code change -- see
   * `DEFAULT_PROMPT_PATTERNS` below for the shipped default set.
   */
  promptPatterns: string[]
}

export interface Settings {
  /** Main-owned monotonic revision. It advances only after durable persistence. */
  settingsRevision: number
  /** Override for where `~/.cfab` lives; `null` uses the default location. */
  cfabDirOverride: string | null
  notificationPolicy: NotificationPolicy
  waitingDetectionThresholds: WaitingDetectionThresholds
  /**
   * D:6 RD R10 / Resolved & Carried Decisions §6: the scrollback ring's
   * bounded size in bytes (eviction unit is bytes, never lines -- the
   * stream is binary). Default 1 MiB (1,048,576 bytes) per session.
   */
  scrollbackRingSize: number
  /**
   * Extra CLI arguments appended to every `claude` launch (never to plain
   * `shell` sessions), as one raw string tokenized quote-aware at spawn
   * time. Stored raw (not pre-split) so the Settings dialog round-trips
   * the user's exact input, quoting included. `''` appends nothing.
   */
  claudeArgs: string
  /**
   * Where sessions start when the caller passes no `cwd`; `null` falls back
   * to the home directory. Exists chiefly because Claude Code never persists
   * folder trust for `$HOME`, so sessions rooted there re-prompt every
   * launch -- any other directory is asked once and remembered.
   */
  defaultCwd: string | null
  /** Tagged, per-client launch defaults and enabled-client policy (D:19). */
  agentLaunch: AgentLaunchSettings
  /** Local-only recovery state for legacy Claude selector ownership. */
  claudeArgsMigration: ClaudeArgsMigration
  /** Theme and font preferences, applied live in every window. */
  appearance: Appearance
  /** Main-owned field error when stored agentLaunch was malformed and defaults are in use; cleared by the next save. */
  agentLaunchIssue?: string
  // R-A2's `autoSpawnDefaultShell` toggle is RETIRED (d17-universe-tabs R5,
  // the RD's own [RESOLVED] item): it existed only to gate `TerminalPanel`'s
  // first-launch default-shell spawn, and the "the dock is never empty on
  // first launch" rationale belonged to an always-visible dock. The
  // terminal is a transient drawer now -- an empty rail with a `+` is the
  // correct idle state -- so the mechanism, its setting, and its Settings
  // control all go together rather than leaving an inert control behind. An
  // existing `settings.json` carrying the old key is harmless: the loader
  // rebuilds a fresh object from the keys it knows.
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
  waitingDetectionThresholds: Partial<WaitingDetectionThresholds>
  scrollbackRingSize: Settings['scrollbackRingSize']
  claudeArgs: Settings['claudeArgs']
  defaultCwd: Settings['defaultCwd']
  agentLaunch: AgentLaunchSettingsPatch
  appearance: AppearancePatch
  claudeArgsMigration: never
  agentLaunchIssue: never
}>

/** D:6 RD R5's shipped default prompt-pattern set (`RegExp` sources, compiled case-insensitively by `stateDetect.ts`): a trailing `(y/n)`/`(Y/n)`/`(y/N)`, a trailing `? `, a trailing `: `, a selection caret (`❯`/`›`), or a numbered-choice line (`1. Yes`). Tuned against real Claude Code prompt shapes per the RD's Testing Posture; retunable via `SettingsStore` without a code change. */
export const DEFAULT_PROMPT_PATTERNS: string[] = [
  '\\(y\\/n\\)\\s*$',
  '\\?\\s*$',
  ':\\s*$',
  '[❯›]\\s*$',
  '^\\s*\\d+\\.\\s+\\S'
]

/** D:6 RD Resolved & Carried Decisions §6: 1 MiB (1,048,576 bytes) per session. */
export const DEFAULT_SCROLLBACK_RING_BYTES = 1_048_576

export const DEFAULT_SETTINGS: Settings = {
  settingsRevision: 0,
  cfabDirOverride: null,
  notificationPolicy: { mode: 'waitingOnly' },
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
  appearance: DEFAULT_APPEARANCE
}

// ---------------------------------------------------------------------
// windows.* (implemented -- backed by WindowManager, R4; the optional
// `sessionRef` arg is D:14 R3's additive extension -- Coordination Pin A).
// ---------------------------------------------------------------------

export interface WindowsApi {
  /**
   * Opens/focuses the Command Center (W2). D:7's own no-arg launcher
   * (`ActivityRail`/`CommandCenterButton`) is unaffected by this extension.
   * `sessionRef` (D:14 R3) targets a `SessionInfo.id` -- the notification
   * click-through's sender half (Coordination Pin A): pre-D:15 (no W2 zoom
   * receiver yet), passing `sessionRef` degrades to focusing the W1
   * workbench and routing to that session's terminal-dock tab instead of
   * opening W2 at all (`WindowManager.focusWorkbenchAndNavigate`).
   */
  openCommandCenter(sessionRef?: string): Promise<void>
  /**
   * Opens a pop-out OS window hosting `sessionId`'s interactive terminal, or
   * focuses the one already open for it. Rejects for an unknown or exited
   * session -- main validates before any window opens, so renderer-side
   * disabled buttons are UX, never the gate.
   */
  openTerminalWindow(sessionId: string): Promise<void>
}

// ---------------------------------------------------------------------
// app.* (R-A1, d16-desktop-punch-list) -- the quit-confirm round-trip.
// `main/index.ts`'s `before-quit` handler `preventDefault()`s while any
// session is alive and pushes `quit:requested` to the workbench renderer;
// the renderer's `ConfirmDialog` (D:8) calls `app.confirmQuit()` on
// confirm, which kills every session then re-issues `app.quit()` from
// main (by which point `hasAliveSessions()` is false, so the second
// `before-quit` proceeds).
// ---------------------------------------------------------------------

/** `quit:requested`'s push payload -- how many sessions are alive at the moment quit was blocked, for the confirm dialog's message. */
export interface QuitRequestedPayload {
  aliveSessionCount: number
}

export interface SystemApi {
  getInfo(): Promise<SystemInfo>
  recheck(): Promise<SystemInfo>
  runSetup(options?: RunSetupOptions): Promise<RunSetupResult>
}

export interface AppApi {
  /** Kills every live session (`sessions.killAll`) then re-issues `app.quit()` from main. Resolves once the quit has been re-issued -- the process may exit before the renderer observes the resolution. */
  confirmQuit(): Promise<void>
}

// ---------------------------------------------------------------------
// notifications.* (implemented -- backed by NotificationService, RD
// d14-ambient-layer R3). D:14's ONE owned IPC surface -- everything else in
// this module is consumed, not implemented, by this feature.
// ---------------------------------------------------------------------

/**
 * The bell-history + click-through record (R3 Models & Data). Owned by
 * `NotificationService` (main), read by the bell (renderer) via
 * `notifications.list()`, pushed live via `notification:fired`.
 * `sessionRef` targets `SessionInfo.id` for a `'waiting'` record (Pin A);
 * for a `'run-lifecycle'` record it carries the `runId` instead (there is
 * no session necessarily attached to a factory run) -- `entityRef` is what
 * a bell-row click actually opens either way, so this distinction only
 * matters to the OS-notification click-through's own routing decision
 * (`NotificationService`'s `kind` switch).
 */
export interface NotificationRecord {
  id: string
  sessionRef: string
  agentType: SessionAgentType
  /** Human-readable line, e.g. `"planner needs input — atlas-portal/checkout-v2"` (sheet-4g) or `"run-0142 completed with findings"`. */
  classification: string
  entityRef?: EntityRef
  timestamp: number
  kind: 'waiting' | 'run-lifecycle'
  seen: boolean
}

/** `notification:navigate`'s payload (R3 Coordination Pin A / Plan-time confirmation 2) -- the pre-D:15 degraded click-through's main→renderer focus channel. Exactly one of `sessionRef`/`entityRef` is populated per event. */
export interface NotificationNavigatePayload {
  /** Set for a `'waiting'` record -- the renderer resumes/focuses this session's terminal-dock tab (D:9). */
  sessionRef?: string
  /** Set for a `'run-lifecycle'` record (or any future non-session target) -- the renderer opens this entity via the shared `openEntity` dispatcher. */
  entityRef?: EntityRef
}

export interface NotificationsApi {
  /** The bounded history ring's current contents, most-recent-first. */
  list(): Promise<NotificationRecord[]>
  /** Resets the unseen-count indicator (R3) -- called on bell-popover open. */
  markSeen(): Promise<void>
}

// ---------------------------------------------------------------------
// store.* (implemented -- backed by StoreReader, RD R1-R8). The IPC-only
// payload shapes below (not domain vocabulary, so they don't belong in
// `types/*.ts`) live here, single-sourced for main/preload/renderer alike.
// ---------------------------------------------------------------------

/**
 * `store.readArtifact`'s return shape (RD R3, resolving ui-port grail
 * OQ2). `exists:false` (never a throw) is load-bearing -- it gates the
 * ported empty states. `mtime` is optional (D:8's LiveReloadBar/de-dupe
 * path), `exists` is not.
 */
export interface ReadArtifactResult {
  path: string
  content: string
  exists: boolean
  mtime?: number
}

/** `manifest.json`'s classification (RD R5; cli-contract-audit grail C9). */
export type ManifestState = 'supported' | 'unsupported' | 'absent'

/** `manifest.json` shape: `{store_schema_version, cli_version,
 * active_branch, generation}`, written atomically by D:1. */
export interface StoreManifest {
  store_schema_version: number
  cli_version?: string
  active_branch?: string
  generation?: number
}

/** The typed store-status/degraded-mode shape the shell can render (RD
 * R5) -- `store.getStoreStatus`'s return value. */
export interface ManifestCheckResult {
  state: ManifestState
  manifest: StoreManifest | null
}

export interface StoreApi {
  getProjects(): Promise<ProjectListResponse>
  getProject(id: string): Promise<Project | null>
  /**
   * D:10 finding: `StoreReader`/`loaders/knowledge.ts` already implemented
   * this read (RD d3-store-read-layer's own R1-R6 surface) but this channel
   * was never wired through `storeHandlers.ts`/preload -- `getProjects`/
   * `getProject`/`readArtifact`/`resolveSourceRoot` were the only knowledge
   * channels exposed. Added here (+ the five siblings below) as the narrow,
   * mechanical completion of that wiring D:10's frozen hook surface (R6)
   * needs to function at all -- same shape as the 13 channels already
   * present, no new read logic invented.
   */
  getCodeMapTree(projectId: string): Promise<CodeMapTreeResponse | null>
  getDocument(projectId: string, docPath: string): Promise<DocumentResponse>
  getSystemDocument(projectId: string, slug: string): Promise<SystemDocument | null>
  getIntegrations(): Promise<IntegrationListResponse>
  getIntegration(id: string): Promise<IntegrationDetail | null>
  getTestConfig(projectId: string): Promise<TestConfig | null>
  /** The CLI's view of the project's test config: state, base token, config, testing summary and parse error. */
  getTestConfigView(projectId: string): Promise<TestConfigView>
  getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>>
  getRoadmap(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>>
  getRoadmapLog(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>>
  getFeatureRoadmapItems(epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>>
  /**
   * D:10 addition (no D:3 RD row exists for this today -- flagged as a gap,
   * see `StoreReader.getStaleness`'s own doc comment). Never a poll source;
   * `useStaleness` (R6) re-backs onto this read + a `knowledge/{project}`
   * `useTopic` subscription per the D:4 binding table.
   */
  getStaleness(projectId: string): Promise<StalenessResponse | null>
  getEpics(filter?: EpicsFilter): Promise<EpicListResponse>
  getEpic(slug: string): Promise<Epic | null>
  getEpicExportData(slug: string): Promise<EpicSelectionData | null>
  getQuest(epicSlug: string, questSlug: string): Promise<Quest | null>
  /**
   * D:11 finding (mirrors the D:10 addition documented above): `StoreReader`
   * already implements `getGrail`/`getShard` (RD d3-store-read-layer's own
   * R1-R6 surface -- see `StoreReader.ts`) but neither channel was ever wired
   * through `storeHandlers.ts`/preload. Added here as the narrow, mechanical
   * completion the frozen planning hook surface (d11-planning-panels R7)
   * needs -- `getGrail`/`getShard` already correctly compose the quest's
   * `shard_map` metadata with a `readArtifact` body main-side; re-deriving
   * that composition renderer-side via a raw `readArtifact` call would only
   * duplicate it.
   */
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
  /** The run's recorded entry, found through its run-state slugs or plan path; `null` when nothing records it. */
  getRunRecord(runId: string): Promise<RunRecord | null>
  /** The file names of a run's mirror in a feature, plus `evidence/` when it is a folder; `[]` when there is none. */
  listRunMirror(epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]>
  /**
   * Additive convenience channel beyond the RD's enumerated 13 (R5's own
   * "typed store-status/degraded-mode shape the shell can render" ask has
   * no other transport) -- never a throw; runs the manifest check lazily
   * on first call if nothing has yet.
   */
  getStoreStatus(): Promise<ManifestCheckResult>
}

/** The `cli.*` surface (RD d5-cli-invoker R5) -- re-exported here so `CliApi` stays importable from this single-sourced module; its real definition lives in `src/shared/types/cli.ts` alongside the rest of this feature's domain types. */
export type { CliApi } from './types/cli'

// ---------------------------------------------------------------------
// sessions.* (implemented -- backed by SessionRegistry, RD d6-session-core
// R1-R10). The headless PTY engine's IPC surface -- see handoff §4 / the
// RD's API Surface table for the six invoke channels the RD itself
// enumerates (`spawn`/`list`/`write`/`resize`/`kill`/`getScrollback`) and
// the `session:data`/`session:state` push events + the `session:ack`
// renderer->main backpressure signal. `attach`/`detach`/`killAll` are
// ADDITIVE convenience channels beyond the RD's enumerated six (mirroring
// `store.getStoreStatus`'s own "additive convenience channel" precedent):
// the RD's fan-out model ("any number of views may attach to one session
// ... attach/detach are explicit registry operations", R2) has no other
// transport for a view to register itself + its role, and `killAll` is the
// clean-teardown path R10's quit-lifecycle signal needs a caller to invoke.
// ---------------------------------------------------------------------

/** `SessionInfo.agentType` -- what kind of process a session runs (RD R1). */
export type SessionAgentType = 'planner' | 'knowledge' | 'factory' | 'review' | 'shell'

/** `SessionInfo.attachment.type` -- the store-entity kind a session may be attached to (RD R7). */
export type SessionAttachmentType = 'epic' | 'quest' | 'feature' | 'project' | 'roadmap'

/**
 * A session's optional attachment to a store entity (RD R1/R7). `ref` is a
 * slash-joined slug path anchored at the epic for `quest`/`feature` (e.g.
 * `checkout-v2/cart-sync` for a feature under epic `checkout-v2` -- ui-port
 * OQ7's own worked example), the epic slug alone for `type:'epic'`, or a
 * bare knowledge-project id for `type:'project'` (not under any epic, so it
 * yields no epic-slug equivalent -- R7).
 */
export interface SessionAttachment {
  type: SessionAttachmentType
  ref: string
}

/** The four session states (RD R5). */
export type SessionState = 'running' | 'waiting-for-input' | 'idle' | 'exited'

/** `session:state`'s transition payload (RD R5) -- carries the matched prompt excerpt on `waiting-for-input`, the exit code on `exited`, or a structured error (Contract B `exit`/`error` -> `session:state`). */
export interface SessionStateMeta {
  promptExcerpt?: string
  exitCode?: number
  error?: { message: string }
}

/**
 * The typed per-session record (RD R1) -- the return shape of
 * `sessions.spawn`/`sessions.list()`. Supersedes the port's
 * `TerminalSession{session_id,created_at,is_alive,initial_prompt}`
 * (`types/terminal.ts`): `is_alive` becomes the `state` enum, and this adds
 * attachment/epic-slug/last-activity/staged-command, none of which the
 * port tracked.
 */
export interface SessionInfo {
  /** Main-owned (RD R1) -- never renderer-generated, unlike the port's `crypto.randomUUID()` client-side id. */
  id: string
  agentType: SessionAgentType
  attachment?: SessionAttachment
  cwd: string
  /** `Date.now()` at spawn. */
  spawnedAt: number
  state: SessionState
  /** The staged-but-not-yet-executed command, if any (RD R8). */
  stagedCommand?: string
  /** The epic-slug equivalent derived from `attachment.ref` (RD R7) -- `null` when the attachment isn't under an epic, or there is no attachment. Resolves ui-port OQ7. */
  epicSlug: string | null
  /** Human-readable last-activity line (RD R6) -- PTY-output-recency by default, enriched by a correlated D:4 watcher event under this session's attachment when available. */
  lastActivity: string
  /** Immutable, main-owned launch choices for D:19 agent sessions. */
  launchMetadata?: AgentLaunchMetadata
  /** Mutable conservative delivery projection, separate from process activity. */
  launchStartup?: AgentLaunchStartupState
  /** Independent preference persistence outcome for this created request. */
  defaultsSave?: import('./agentLaunch').DefaultsSaveResult
  /** Recoverable warnings raised only after the PTY creation boundary. */
  launchWarnings?: string[]
}

export interface SessionLaunchStatePayload {
  id: string
  launchStartup?: AgentLaunchStartupState
}

/** `sessions.spawn`'s invoke argument (RD R1/R7/R8). */
export interface SessionSpawnArgs {
  agentType: SessionAgentType
  attachment?: SessionAttachment
  cwd?: string
  /** Written visibly at the prompt, NOT executed -- no trailing newline (RD R8, resolves ui-port OQ10). */
  stagedCommand?: string
}

/** A view's role for a session's fan-out + backpressure model (RD R2/R3/R4/R9, locked D10): only an `interactive` view's input/resize are honored, and only its acks can pause the pty; `passive` views are display-only and never gate. */
export type SessionViewRole = 'interactive' | 'passive'

export interface SessionsApi {
  spawn(args: SessionSpawnArgs): Promise<SessionInfo>
  list(): Promise<SessionInfo[]>
  /** Forward input to the pty. Interactive views only (D10) -- rejected from passive views. */
  write(id: string, data: string): Promise<void>
  /** ⚠ ARG ORDER PINNED: `(cols, rows)` -- the wire/UI event is `{rows, cols}`; the adapter flips exactly once, upstream of this call (not re-flipped here). Interactive/zoomed view owns resize (D10). */
  resize(id: string, cols: number, rows: number): Promise<void>
  /** Terminates the pty, then removes the record inside main -- every roster drops the id on the resulting `session:removed` push. Removes an already-exited session outright. */
  kill(id: string): Promise<void>
  /** Removes an already-exited session's record and announces it via `session:removed`. Rejects for a non-exited session; a no-op for an unknown id (a second window's stale Close must never error). */
  remove(id: string): Promise<void>
  /** The bounded scrollback ring's current contents, for replay-on-attach (RD R2/R10). */
  getScrollback(id: string): Promise<Uint8Array>
  /** ADDITIVE (see module-header note): registers this view against a session for fan-out + `session:data`/`session:state` push (RD R2). Late-joiner replay-then-live: call `getScrollback` after `attach` to consume the replay boundary and start live delivery. */
  attach(id: string, role: SessionViewRole): Promise<void>
  /** ADDITIVE: explicit teardown, in addition to the automatic cleanup on webContents destroy. */
  detach(id: string): Promise<void>
  /** Renderer -> main backpressure ACK (RD R3) -- the char-count the renderer has processed since its last ack, at >= `CharCountAckSize` granularity. Modeled as an invoke (not a raw `ipcRenderer.send`) for symmetry with the rest of this bridge; the channel name keeps the RD-pinned `session:ack` spelling regardless. */
  ack(id: string, n: number): Promise<void>
  /** ADDITIVE: the clean-teardown path RD R10's quit-lifecycle signal needs (kills every pty). The ConfirmDialog itself is D:8; `main/index.ts`'s `before-quit` handler uses this feature's `SessionRegistry.hasAliveSessions()` directly (no IPC round-trip needed from main), and a future D:8 dialog calls this channel on user confirmation. */
  killAll(): Promise<void>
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

// ---------------------------------------------------------------------
// layout.* (implemented -- backed by LayoutStore, RD d7-workbench-shell
// R5). The invoke surface is `layout.save/load` only -- the session
// auto-save slot is the ONLY stored layout now that the perspective
// system (named user saves, canned alternates, `list`/`delete`) is gone.
// `SerializedDockview` is `dockview-react`'s own blob shape -- imported
// `type`-only (erased at compile time, `verbatimModuleSyntax`) so
// main/preload never pull the renderer-only docking library into their
// runtime bundle merely by importing this shared schema module.
// ---------------------------------------------------------------------

import type { SerializedDockview } from 'dockview-react'

/**
 * The version tag every stored/canned layout blob carries (grail
 * Recommendation 3's resilience keystone). Bumped in lockstep with
 * `panelRegistry.ts`'s `PANEL_REGISTRY_SCHEMA_VERSION` by convention --
 * whenever a registry change would break an old blob's `contentComponent`
 * references, bump both together.
 *
 * v2: the perspective system was removed in favor of one fixed standard
 * layout. The bump deliberately discards every v1 session blob (which may
 * be shaped like any of the four retired perspectives) so each install
 * boots the standard layout exactly once, then persists sizing from there.
 *
 * v3 (d17-universe-tabs R6): the persisted payload widens from a bare
 * `SerializedDockview` to the whole `WorkbenchSessionState` below -- every
 * universe's center tab set, the active universe, and the plain-chrome
 * right-rail/drawer geometry that used to ride along inside the retired
 * edge docks' own serialization. The bump deliberately DISCARDS every v2
 * blob exactly once (LayoutStore's existing version check falls back to the
 * shipped default): there is no migration code, and none is wanted -- a v2
 * blob describes a three-dock topology that no longer exists.
 */
export const LAYOUT_SCHEMA_VERSION = 3

/**
 * The reserved layout name auto-saved on every `origin:'user'` mutation and
 * auto-loaded at startup (R5) -- the only layout ever persisted (sash
 * sizes, edge-dock collapse state, open center tabs).
 */
export const CURRENT_SESSION_LAYOUT_NAME = '__current-session__'

/**
 * The five universes (d17-universe-tabs) -- a rail icon IS a universe IS
 * the left dock's navigator IS a scoped center tab set.
 *
 * SINGLE-SOURCED here, in the shared schema, rather than in the renderer:
 * it is part of the persisted v3 payload below, so main and renderer must
 * agree on it by construction. `workbench/workbenchStore.ts` re-exports
 * this exact type for renderer consumers.
 */
export type UniverseKey = 'knowledge' | 'planning' | 'factory' | 'agents' | 'code'

/**
 * One remembered center tab.
 *
 * `id` is the stable identity-derived panel id `openDocument` mints
 * (`epic-detail:cfab-v2`, `run-monitor:<run_id>`); `panelType` is the
 * registry `contentComponent` name; `params` are the panel's LIVE dockview
 * params at capture time (panels write their view state back through
 * `api.updateParameters`, so this is always current). NEVER fetched data --
 * the D:7 `params`=identity/store=truth rule is what makes a record
 * recreate losslessly and re-fetch fresh on mount.
 */
export interface UniverseTabRecord {
  id: string
  panelType: string
  params: Record<string, unknown>
  title: string
}

/** One universe's remembered center tab set, in tab-bar order, plus which tab was active. */
export interface UniverseRecord {
  tabs: UniverseTabRecord[]
  activeId: string | null
}

/**
 * The v3 persisted payload -- the whole workbench session, not just a dock
 * blob (d17-universe-tabs R6).
 *
 * `dock` covers ONLY the active universe's materialization (the left
 * navigator dock + the center group); every inactive universe lives solely
 * in `universes`. The right rail and drawer geometry are carried
 * explicitly because that chrome left dockview -- their sizes used to ride
 * along inside the retired right/bottom edge groups' own serialization.
 */
export interface WorkbenchSessionState {
  dock: SerializedDockview
  universes: Record<UniverseKey, UniverseRecord>
  activeUniverse: UniverseKey
  rightRail: { activityExpanded: boolean; activityWidth: number }
  drawer: { height: number }
  /** Additive and optional (no schema bump): a v3 blob saved before this field existed restores with default geometry. */
  knowledgeGraph?: KnowledgeGraphGeometry
}

/** A saved node position -- React Flow's `XYPosition`, restated so `shared/` never imports a renderer library. */
export interface GraphNodePosition {
  x: number
  y: number
}

/** A saved pan/zoom -- React Flow's `Viewport`, restated for the same reason. */
export interface GraphViewport {
  x: number
  y: number
  zoom: number
}

/** The knowledge graph's remembered geometry: per-project node positions (absent = next grid slot) and the last pan/zoom (`null` = fit on open). One memory shared by the standalone `knowledge-graph` panel and the board's graph view. */
export interface KnowledgeGraphGeometry {
  positions: Record<string, GraphNodePosition>
  viewport: GraphViewport | null
}

/** The on-disk/IPC wire shape for every layout blob (R5) -- the version-tag + try/catch fallback mechanism reads `schemaVersion` before trusting `layout`. */
export interface VersionedLayoutBlob {
  schemaVersion: number
  savedAt: number
  layout: WorkbenchSessionState
}

export interface LayoutApi {
  /** Persists `state` under `name` (overwriting any prior blob of the same name), version-tagged. */
  save(name: string, state: WorkbenchSessionState): Promise<void>
  /**
   * Loads the named blob. Never rejects on a missing/corrupt/version-
   * mismatched blob -- LayoutStore's own try/catch falls back to its
   * shipped default in every one of those cases (grail Recommendation 3),
   * so the return value here is always a valid, restorable
   * `WorkbenchSessionState`. The renderer's own registry-compatibility
   * check (`layoutPersistence.ts`) is an ADDITIONAL guard `layout.load`
   * cannot perform itself -- the panel registry is a renderer-only concept
   * -- and since v3 it spans every `panelType` in every universe record,
   * not just the dock blob.
   */
  load(name: string): Promise<WorkbenchSessionState>
}

// ---------------------------------------------------------------------
// watch.* (implemented -- backed by WatcherService, RD d4-watcher-topics
// R1-R9). Replaces the D:2 typed skeleton for `topic:<name>`/
// `store:reloaded`/`activity:entry`/`cli:progress` with full definitions
// referencing `src/shared/types/topics.ts`, and adds the `watch.*` invoke
// surface (subscribe/unsubscribe/status/refresh).
// ---------------------------------------------------------------------

/**
 * `cli:progress`'s payload -- a long-op progress signal (RD R3: the
 * branch-switch StatusBar spinner). `opId` (RD d5-cli-invoker R9) keys a
 * `CliInvoker`-driven emission to its own `cli.mutate` invocation lifecycle
 * -- it is `undefined` for D:4's file-watch-detected branch-switch signal
 * (`branchWatcher.ts`), which observes the manifest flip directly and has
 * no invoking call of its own to key against.
 */
export interface CliProgressPayload {
  opId?: string
  phase: string
  message?: string
}

/** Options for `watch.subscribe` -- `root` is required (and only meaningful) for a `source:{projectId}` topic (RD R1/R4). */
export interface SourceSubscribeOptions {
  /** The CLI-resolved absolute project source root. */
  root?: string
  /** Keeps a run-topic subscription alive after the run turns terminal; it ends only when its owner disposes it. */
  holdAfterTerminal?: boolean
}

export interface WatchApi {
  /** Registers a subscription to a classified topic (incl. `file:{path}` and `source:{projectId}`); returns a subscriptionId for `unsubscribe`. */
  subscribe(topic: string, opts?: SourceSubscribeOptions): Promise<string>
  /** Explicit teardown -- in addition to the automatic lifecycle cleanup on panel close / navigation / window destroy (R4). */
  unsubscribe(subscriptionId: string): Promise<void>
  /** Current watcher health (`ok` / `degraded` / `manifest-absent`) for the StatusBar (R8). */
  status(): Promise<WatcherStatus>
  /** Manual-refresh affordance while live updates are down (R8 / R3 absent-manifest). */
  refresh(): Promise<void>
}

// ---------------------------------------------------------------------
// source.* (RD d13-code-panels R1/R2 seam) -- backed by `SourceRootReader`
// (`src/main/code/sourceRootReader.ts`), scoped strictly to CLI-resolved
// project source roots (never the cfab-dir store).
// ---------------------------------------------------------------------

export interface SourceApi {
  /** One directory level -- entries directly under `{root}/{relPath}`, resolved-root-scoped. `null` for an out-of-scope path or a listing failure. Never throws. */
  listDir(root: string, relPath: string): Promise<SourceEntry[] | null>
  /** `{root}` + a root-relative path -> `{content, exists}`, scoped to `root` (resolved-root-only, path-containment guarded). Never throws. */
  readFile(root: string, relPath: string): Promise<SourceFileReadResult>
}

// ---------------------------------------------------------------------
// diff.* (RD d13-code-panels R4) -- backed by `diffArtifactLoader.ts`'s
// `loadDiffArtifact`. `diffArtifactPath` is cfab-dir-relative (the same
// convention every other `store.*` path argument uses); `runRef` is an
// OPTIONAL fallback for `meta.run` only (see that module's own doc comment
// for why it is never used to resolve `project` by id).
// ---------------------------------------------------------------------

export interface DiffApi {
  /** Parse-only per-file SUMMARY list (`path` + `status`) + metadata for the artifact -- no `(original, modified)` reconstruction, no `git show`. */
  loadArtifact(diffArtifactPath: string, runRef?: string): Promise<DiffLoadResult>
  /** On-demand reconstruction of ONE file's `(original, modified)` pair, looked up by `filePath` (the summary's `path`). Lazy counterpart to `loadArtifact` -- reconstructs only the selected file, never the whole artifact. */
  reconstructFile(diffArtifactPath: string, filePath: string, runRef?: string): Promise<DiffFileReconstruction>
}

// Read-only git views of a project source root (`GitService`). Refs are `HEAD`, a local branch name or a commit id;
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
 * `session:data`'s push payload (RD R2/R4) -- the coalesced PTY output
 * stream, per attached view. **Raw bytes, no JSON envelope, no main-side
 * UTF-8 decode, no base64.** The RD's own wire notation is the two
 * positional args `(id, chunk: Uint8Array)`; this feature carries both
 * inside one payload object instead, to fit the single-payload
 * `CfabEventsApi.on` mechanism D:2 already established for every other
 * push channel (`activity:entry`, `cli:progress`) -- structured-clone still
 * transmits `chunk` as raw binary (never JSON-stringified), so "bytes stay
 * bytes end to end" holds regardless of this wrapping.
 */
export interface SessionDataPayload {
  id: string
  chunk: Uint8Array
}

/** `session:state`'s push payload (RD R5) -- same one-payload-object adaptation as `SessionDataPayload` above, wrapping the RD's `(id, state, meta)` wire notation. */
export interface SessionStatePayload {
  id: string
  state: SessionState
  meta?: SessionStateMeta
}

/** `session:removed`'s push payload -- fired exactly once per removal, after every attached view has been torn down, so no `session:data`/`session:state` for this id can follow it. */
export interface SessionRemovedPayload {
  id: string
}

/**
 * `store:reloaded`'s payload (D:14). The reload boundary carries whether the
 * store's `active_branch` actually changed (`branchChanged: true`) versus a
 * same-branch reload driven by a `generation` bump (a routine CLI write). Every
 * pre-D:14 consumer subscribes with a zero-arg callback and ignores this, so
 * adding the payload is backward-compatible; only the activity feed reads it,
 * to label the divider "branch switched" vs "store reloaded".
 */
export interface StoreReloadedPayload {
  branchChanged: boolean
}

/**
 * Every main-process event channel this feature drives, each with its own
 * typed payload -- `topic:<name>` events all carry a `TopicEvent`;
 * `session:data`/`session:state` are now typed against D:6's real payload
 * shapes above (superseding the D:2 skeleton's `unknown` placeholder).
 */
export type CfabEventChannel =
  | 'settings:changed'
  | 'store:reloaded'
  | 'session:data'
  | 'session:state'
  | 'session:launch-state'
  | 'session:removed'
  | 'activity:entry'
  | 'cli:progress'
  | 'notification:fired'
  | 'notification:navigate'
  | 'quit:requested'
  | 'system:changed'
  | `topic:${string}`

/** Maps a concrete event channel to its payload type (`store:reloaded` carries a `StoreReloadedPayload`, D:14). */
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
        : Channel extends 'session:data'
        ? SessionDataPayload
          : Channel extends 'session:state'
            ? SessionStatePayload
            : Channel extends 'session:launch-state'
              ? SessionLaunchStatePayload
            : Channel extends 'session:removed'
              ? SessionRemovedPayload
              : Channel extends 'notification:fired'
                ? NotificationRecord
                : Channel extends 'notification:navigate'
                  ? NotificationNavigatePayload
                  : Channel extends 'quit:requested'
                    ? QuitRequestedPayload
                    : Channel extends 'system:changed'
                      ? SystemInfo
                      : unknown

export interface CfabEventsApi {
  /** Subscribe to a main-process event channel; returns an unsubscribe function. */
  on<Channel extends CfabEventChannel>(
    channel: Channel,
    listener: (payload: CfabEventPayload<Channel>) => void
  ): () => void
}

// ---------------------------------------------------------------------
// The bridge -- window.cfab's exact shape (RD R2). Exactly one global,
// exposed by the single bundled preload via
// `contextBridge.exposeInMainWorld('cfab', ...)`.
// ---------------------------------------------------------------------

export interface SettingsApi {
  get(): Promise<Settings>
  set(patch: SettingsPatch): Promise<Settings>
}

export interface AppearanceBridge {
  /** The appearance main handed this window at creation; the preload has already applied it as startup CSS. */
  initial: AppearanceSnapshot
}

export interface CfabBridge {
  settings: SettingsApi
  appearance: AppearanceBridge
  agentLaunch: AgentLaunchApi
  windows: WindowsApi
  store: StoreApi
  watch: WatchApi
  cli: CliApi
  sessions: SessionsApi
  layout: LayoutApi
  events: CfabEventsApi
  source: SourceApi
  diff: DiffApi
  git: GitApi
  notifications: NotificationsApi
  app: AppApi
  system: SystemApi
}

// ---------------------------------------------------------------------
// VS Code ACK-backpressure constants (RD R3, plan pin 8) -- pinned
// verbatim, never re-derived. The hard invariant `CharCountAckSize <=
// LowWatermarkChars` is asserted at construction in
// `src/main/sessions/backpressure.ts`, not just documented here.
// ---------------------------------------------------------------------
export const HIGH_WATERMARK_CHARS = 100_000
export const LOW_WATERMARK_CHARS = 5_000
export const CHAR_COUNT_ACK_SIZE = 5_000

// invoke channel names -- single-sourced so preload and registerHandlers
// can never drift apart on a typo.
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
  storeGetProjects: 'store.getProjects',
  storeGetProject: 'store.getProject',
  storeGetEpics: 'store.getEpics',
  storeGetEpic: 'store.getEpic',
  storeGetEpicExportData: 'store.getEpicExportData',
  storeGetQuest: 'store.getQuest',
  // D:11 addition -- see `StoreApi`'s doc comment above.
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
  // D:10 addition -- the knowledge-domain channels StoreReader already
  // implemented but this app never wired through IPC (see StoreApi's doc
  // comment above).
  storeGetCodeMapTree: 'store.getCodeMapTree',
  storeGetDocument: 'store.getDocument',
  storeGetSystemDocument: 'store.getSystemDocument',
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
  // D:13 addition -- see `SourceApi`'s doc comment above.
  sourceListDir: 'source.listDir',
  sourceReadFile: 'source.readFile',
  // D:13 addition -- see `DiffApi`'s doc comment above.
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
  cliConfigShow: 'cli.configShow',
  cliConfigSetRoots: 'cli.configSetRoots',
  cliConfigSetOverride: 'cli.configSetOverride',
  sessionsSpawn: 'sessions.spawn',
  sessionsList: 'sessions.list',
  sessionsWrite: 'sessions.write',
  sessionsResize: 'sessions.resize',
  sessionsKill: 'sessions.kill',
  sessionsRemove: 'sessions.remove',
  sessionsGetScrollback: 'sessions.getScrollback',
  sessionsAttach: 'sessions.attach',
  sessionsDetach: 'sessions.detach',
  sessionsKillAll: 'sessions.killAll',
  /** Wire-pinned exception to the dot-invoke/colon-event naming split (RD API Surface table) -- kept as `session:ack` verbatim rather than renamed `sessions.ack`. */
  sessionAck: 'session:ack',
  layoutSave: 'layout.save',
  layoutLoad: 'layout.load',
  // D:14 addition -- see `NotificationsApi`'s doc comment above.
  notificationsList: 'notifications.list',
  notificationsMarkSeen: 'notifications.markSeen',
  // R-A1 addition -- see `AppApi`'s doc comment above.
  appConfirmQuit: 'app.confirmQuit',
  systemGetInfo: 'system.getInfo',
  systemRecheck: 'system.recheck',
  systemRunSetup: 'system.runSetup'
} as const
