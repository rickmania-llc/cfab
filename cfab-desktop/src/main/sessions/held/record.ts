// Reads session records by the rules of the runtime's `records.py`, and says them in the app's own words.

import type { AgentClient } from '../../../shared/agentLaunch'
import type { BotJob, BotLink, SessionAttachment, SessionHold, SessionInfo, SessionState } from '../../../shared/ipc'
import type { RecordedState, StatusFacts, StatusSource } from '../../../shared/bots/botStatus'
import { makeName } from '../../../shared/bots/botText'
import { deriveEpicSlug } from '../attachmentMatch'
import { HELPER_RECORD_VERSION } from './limits'
import { isSameStore } from './places'
import type { ProcessIdentity, Processes } from './processes'

type Json = Record<string, unknown>

/** What a record may hold. Values the runtime does not check are `unknown` here, so each use has to look. */
export interface SessionRecordFile {
  id: string
  record_version?: unknown
  revision?: unknown
  name?: unknown
  given_name?: string | null
  cfab_name?: { name?: string | null; over?: string | null } | null
  agent?: (ProcessIdentity & { name?: unknown }) | null
  helper?: (ProcessIdentity & { version?: unknown; socket?: unknown }) | null
  conversation?: { id?: unknown; earlier?: unknown[] | null } | null
  start_options?: { args?: unknown[] | null; env?: Json | null } | null
  status?: { state?: string | null; kind?: string | null; report?: unknown; source?: unknown; since?: unknown } | null
  windows?: { open?: unknown } | null
  ended?: { at?: unknown; how?: unknown; cause?: unknown; exit_code?: unknown; signal?: unknown } | null
  link?: (Json & { did?: unknown[] | null }) | null
  earlier_types?: unknown[] | null
  earlier_links?: unknown[] | null
  earlier_runs?: unknown[] | null
  type?: unknown
  folder?: unknown
  connection?: unknown
  started_at?: unknown
  registered_at?: unknown
}

type Kind = 'text' | 'object' | 'list'

/** The runtime's `SHAPES`: the outer places before the inner ones. */
const SHAPES: [path: string[], kind: Kind][] = [
  [['given_name'], 'text'],
  [['cfab_name'], 'object'],
  [['cfab_name', 'name'], 'text'],
  [['cfab_name', 'over'], 'text'],
  [['agent'], 'object'],
  [['helper'], 'object'],
  [['conversation'], 'object'],
  [['conversation', 'earlier'], 'list'],
  [['start_options'], 'object'],
  [['start_options', 'args'], 'list'],
  [['start_options', 'env'], 'object'],
  [['status'], 'object'],
  [['status', 'state'], 'text'],
  [['status', 'kind'], 'text'],
  [['windows'], 'object'],
  [['ended'], 'object'],
  [['link'], 'object'],
  [['link', 'did'], 'list'],
  [['earlier_types'], 'list'],
  [['earlier_links'], 'list'],
  [['earlier_runs'], 'list']
]

function isObject(value: unknown): value is Json {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isKind(value: unknown, kind: Kind): boolean {
  if (kind === 'text') return typeof value === 'string'
  return kind === 'list' ? Array.isArray(value) : isObject(value)
}

/** The places with a value of another kind, the inner ones first. */
function misshapen(record: Json): string[][] {
  return [...SHAPES].reverse().flatMap(([path, kind]) => {
    const value = path.reduce<unknown>((holder, key) => (isObject(holder) ? holder[key] : undefined), record)
    return value === undefined || value === null || isKind(value, kind) ? [] : [path]
  })
}

export function isNewerRecord(record: { record_version?: unknown }): boolean {
  const version = record.record_version
  return typeof version !== 'number' || !Number.isInteger(version) || version > HELPER_RECORD_VERSION
}

/** The record in *text*, or null when it cannot be read. A later version only loses what it states differently. */
export function parseRecord(text: string, id: string): SessionRecordFile | null {
  let found: unknown
  try {
    found = JSON.parse(text)
  } catch {
    return null
  }
  if (!isObject(found) || found.id !== id) return null
  const wrong = misshapen(found)
  if (wrong.length > 0 && !isNewerRecord(found)) return null
  for (const path of wrong) {
    const holder = path.length > 1 ? (found[path[0]] as Json) : found
    delete holder[path[path.length - 1]]
  }
  return found as unknown as SessionRecordFile
}

/** A held session lives by its helper, another by its agent. */
export function isLive(record: SessionRecordFile, processes: Processes): boolean {
  if (record.ended) return false
  if (record.connection !== 'held') return processes.isAlive(record.agent)
  return processes.isAlive({ pid: record.helper?.pid, start: record.helper?.start, boot: record.agent?.boot })
}

export function textOf(value: unknown): string | null {
  return typeof value === 'string' && value !== '' ? value : null
}

/** A record's time in milliseconds, or 0 for one that is none. */
export function timeOf(stamp: unknown): number {
  const at = typeof stamp === 'string' ? Date.parse(stamp) : NaN
  return Number.isNaN(at) ? 0 : at
}

const JOBS: BotJob[] = ['planner', 'knowledge', 'index', 'factory', 'review']
const LINK_KINDS: BotLink['kind'][] = ['epic', 'feature', 'roadmap', 'project', 'run']
const STATES: Record<RecordedState, SessionState> = {
  working: 'running',
  waiting: 'waiting-for-input',
  idle: 'idle',
  ended: 'exited',
  unknown: 'idle'
}

export function jobOf(record: SessionRecordFile): BotJob | null {
  return JOBS.find((job) => job === record.type) ?? null
}

export function clientOf(record: SessionRecordFile): AgentClient | undefined {
  const name = record.agent?.name
  return name === 'claude' || name === 'agy' ? name : undefined
}

function recordedState(record: SessionRecordFile): RecordedState {
  if (record.ended) return 'ended'
  const state = record.status?.state
  return state === 'working' || state === 'waiting' || state === 'idle' ? state : 'unknown'
}

function sourceOf(record: SessionRecordFile): StatusSource {
  const source = record.status?.source
  return source === 'agent' || source === 'screen' ? source : 'none'
}

export function isNotEnded(record: SessionRecordFile): boolean {
  return !record.ended
}

/** An agent that this app started itself, seen by its own first command. */
export function isRecordOfProcess(record: SessionRecordFile, who: ProcessIdentity): boolean {
  const { agent } = record
  return record.connection !== 'held' && agent?.pid === who.pid && agent?.start === who.start && agent?.boot === who.boot
}

/** What `botStatus` needs to know of a record. */
export function statusFactsOf(record: SessionRecordFile): StatusFacts {
  const kind = record.status?.kind
  return {
    hold: holdOf(record),
    job: jobOf(record),
    state: recordedState(record),
    kind: kind === 'permission' || kind === 'question' || kind === 'auth' ? kind : null,
    source: sourceOf(record),
    since: textOf(record.status?.since) ?? '',
    startedAt: timeOf(record.started_at),
    ended: record.ended
      ? {
          at: textOf(record.ended.at) ?? '',
          how: record.ended.how === 'unexpected' ? 'unexpected' : 'ended',
          cause: textOf(record.ended.cause) ?? ''
        }
      : null
  }
}

export function holdOf(record: SessionRecordFile): SessionHold {
  return record.connection === 'held' ? 'helper' : 'none'
}

export interface MappingContext {
  /** The app's store as it is configured. */
  store: string
  epicTitle: (epic: string) => string | undefined
}

function linkOf(record: SessionRecordFile, context: MappingContext): BotLink | undefined {
  const link = record.link
  const kind = LINK_KINDS.find((each) => each === link?.kind)
  if (!link || !kind) return undefined
  const epic = textOf(link.epic) ?? undefined
  const store = textOf(link.store)
  return {
    kind,
    epic,
    feature: textOf(link.feature) ?? undefined,
    roadmap: textOf(link.roadmap) ?? undefined,
    project: textOf(link.project) ?? undefined,
    runId: textOf(link.run_id) ?? undefined,
    title: textOf(link.title),
    epicTitle: epic ? (context.epicTitle(epic) ?? epic) : null,
    here: store !== null && isSameStore(store, context.store),
    inBranch: store !== null && isSameStore(store, context.store),
    ...(Array.isArray(link.did) ? { did: link.did.filter((verb): verb is string => typeof verb === 'string') } : {})
  }
}

function attachmentOf(link: BotLink | undefined): SessionAttachment | undefined {
  if (!link?.here) return undefined
  if (link.kind === 'project') return link.project ? { type: 'project', ref: link.project } : undefined
  if (!link.epic) return undefined
  if (link.kind === 'epic') return { type: 'epic', ref: link.epic }
  if (link.kind === 'roadmap') return link.roadmap ? { type: 'roadmap', ref: `${link.epic}/${link.roadmap}` } : undefined
  return link.feature ? { type: 'feature', ref: `${link.epic}/${link.feature}` } : undefined
}

export type RecordedBot = Pick<SessionInfo,
  | 'id' | 'name' | 'cwd' | 'spawnedAt' | 'place' | 'hold' | 'client' | 'job' | 'agentType' | 'report' | 'state'
  | 'statusFrom' | 'link' | 'attachment' | 'epicSlug' | 'canReopen' | 'nameWithout' | 'ended'>

/** The name CFAB makes from a record's job, agent, work and folder. */
export function madeNameOf(record: SessionRecordFile): string {
  return makeName({
    job: textOf(record.type),
    agent: textOf(record.agent?.name),
    link: record.link ?? null,
    folder: textOf(record.folder) ?? ''
  })
}

/** What the bot would be called without its name from CFAB; null when that name does not count. */
function nameWithoutOf(record: SessionRecordFile): string | null {
  const { cfab_name: own, given_name: given } = record
  if (!own?.name || (given && given !== own.over)) return null
  return given || madeNameOf(record)
}

/** Everything of a bot that its record alone decides. */
export function botOfRecord(record: SessionRecordFile, context: MappingContext): RecordedBot {
  const link = linkOf(record, context)
  const attachment = attachmentOf(link)
  const job = jobOf(record)
  const state = recordedState(record)
  const hold = holdOf(record)
  const ended = record.ended
  return {
    id: record.id,
    name: textOf(record.name) ?? record.given_name ?? madeNameOf(record),
    cwd: textOf(record.folder) ?? '',
    spawnedAt: timeOf(record.started_at),
    place: timeOf(record.registered_at),
    hold,
    client: clientOf(record),
    job,
    agentType: job ?? 'agent',
    report: textOf(record.status?.report),
    state: hold === 'none' && state !== 'ended' ? 'not-connected' : STATES[state],
    statusFrom: sourceOf(record),
    link,
    attachment,
    epicSlug: deriveEpicSlug(attachment) ?? (link?.here ? (link.epic ?? null) : null),
    canReopen: textOf(record.conversation?.id) !== null,
    nameWithout: nameWithoutOf(record),
    ended: ended
      ? {
          at: timeOf(ended.at),
          how: ended.how === 'unexpected' ? 'unexpected' : 'ended',
          cause: textOf(ended.cause) ?? '',
          exitCode: typeof ended.exit_code === 'number' ? ended.exit_code : null,
          signal: textOf(ended.signal)
        }
      : undefined
  }
}
