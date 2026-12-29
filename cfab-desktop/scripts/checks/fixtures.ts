import { mkdirSync, readFileSync, symlinkSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { MappingContext, SessionRecordFile } from '../../src/main/sessions/held/record'
import type { StatusFacts } from '../../src/shared/bots/botStatus'
import type { BotRun, SessionInfo } from '../../src/shared/ipc'
import type { MadeUpProcess } from '../throwawayAccount'

export const DESKTOP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '../..')
export const REPO_ROOT = join(DESKTOP_ROOT, '..')
const SHARED_FIXTURES = join(REPO_ROOT, 'cfab/cfab-cli/tests/fixtures')

export const SID = '3f9a1c0b7d2e4f68'
export const STORE = '/h/.cfab'
export const SECOND = 1000
export const MINUTE = 60 * SECOND
export const HOUR = 60 * MINUTE
export const DAY = 24 * HOUR
export const T0 = Date.parse('2026-12-26T10:00:00Z')

export function stamp(ms: number): string {
  return new Date(ms).toISOString().replace(/\.\d+Z$/, 'Z')
}

export interface Rules {
  places: { case: string; env: Record<string, string>; folders: Record<string, string>; answer: Record<string, string> }[]
  privacy: { case: string; is: string; mode?: string; other_user?: boolean; answer: string | null }[]
  alive: {
    boot: string
    processes: Record<string, string>
    cases: { who: Record<string, unknown> | null; answer: boolean }[]
    records: { case: string; record: SessionRecordFile; answer: boolean }[]
  }
  records: { case: string; text: string; answer: Record<string, unknown> | null }[]
  typed: { case: string; input: string; expected?: string[]; answer: string[][] }[]
  facts: { case: string; replies: [string, string][]; answer: Record<string, unknown>; complete: boolean }[]
  ends: { end: { how: 'ended' | 'unexpected'; cause: string; exit_code: number | null; signal: string | null }; runtime: string; app: string }[]
  names: { record: SessionRecordFile; answer: string }[]
}

export const RULES = JSON.parse(readFileSync(join(SHARED_FIXTURES, 'sessions_rules_1.json'), 'utf8')) as Rules

export interface ProtocolLine { from: 'window' | 'helper'; type: string; length: number; payload: string }

export function protocolFile(): Record<string, ProtocolLine[]> {
  return JSON.parse(readFileSync(join(SHARED_FIXTURES, 'sessions_protocol_1.json'), 'utf8')) as Record<string, ProtocolLine[]>
}

/** An example of every message about requests. The runtime's tests read the same file. */
export function requestMessages(): { from: 'control' | 'helper'; message: Record<string, unknown> & { t: string } }[] {
  const file = JSON.parse(readFileSync(join(SHARED_FIXTURES, 'sessions_requests_1.json'), 'utf8')) as { messages: ReturnType<typeof requestMessages> }
  return file.messages
}

/** The welcome of a helper with everything that this app can use. */
export function requestWelcome(): { features: string[] } {
  return (JSON.parse(readFileSync(join(SHARED_FIXTURES, 'sessions_requests_1.json'), 'utf8')) as { welcome: { features: string[] } }).welcome
}

/** The record as the runtime's README shows it, with a time put in for each placeholder. */
export function readmeRecord(): Record<string, unknown> & { [key: string]: unknown } {
  const readme = readFileSync(join(REPO_ROOT, 'cfab/deploy/sessions/README.md'), 'utf8')
  const block = /```json\n(\{\n {2}"record_version"[\s\S]*?)```/.exec(readme)
  if (!block) throw new Error('the README shows no record')
  return JSON.parse(block[1].replaceAll('<time>', '2026-12-26T10:00:00Z').replaceAll('<boot id>', 'boot-a')) as Record<string, unknown>
}

export function a_link(names: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    kind: 'feature', epic: 'store-ops', feature: 'stock-alerts', title: 'Stock Alerts', store: STORE, branch: 'main',
    source: 'command', since: stamp(T0), did: [], ...names
  }
}

/** A held planner on store-ops/stock-alerts that has been idle for a while, changed by *over*. */
export function aRecord(over: Record<string, unknown> = {}): SessionRecordFile {
  return {
    record_version: 1,
    id: SID,
    revision: 1,
    name: 'planner: stock-alerts',
    given_name: null,
    agent: { name: 'claude', pid: 4242, start: 987654, boot: 'boot-a' },
    conversation: { id: 'c-1', earlier: [] },
    folder: '/w/storefront',
    start_options: { args: [], env: {} },
    type: 'planner',
    earlier_types: [],
    link: a_link(),
    earlier_links: [],
    status: { state: 'idle', kind: null, report: 'idle', source: 'agent', since: stamp(T0) },
    connection: 'held',
    helper: { pid: 4240, start: 987650, version: '1.0.3', proto: 1, socket: '/r/x.sock' },
    windows: { open: 0 },
    started_at: stamp(T0 - HOUR),
    registered_at: stamp(T0 - HOUR),
    updated_at: stamp(T0),
    ended: null,
    earlier_runs: [],
    ...over
  } as SessionRecordFile
}

export const CONTEXT: MappingContext = { store: STORE, epicTitle: (epic) => (epic === 'store-ops' ? 'Store Ops' : undefined) }

/** A held planner that stopped by its own report, an hour after it started. */
export function facts(over: Partial<StatusFacts> = {}): StatusFacts {
  return {
    hold: 'helper', job: 'planner', state: 'idle', kind: null, source: 'agent', since: stamp(T0), startedAt: T0 - HOUR,
    ended: null, ...over
  }
}

export function aBot(over: Partial<SessionInfo> = {}): SessionInfo {
  return {
    id: SID, agentType: 'planner', cwd: '/w/storefront', spawnedAt: T0 - HOUR, state: 'idle', epicSlug: null,
    lastActivity: '', name: 'planner: stock-alerts', hold: 'helper', client: 'claude', job: 'planner', look: 'resting',
    need: null, since: T0, statusFrom: 'agent', openElsewhere: 0, place: T0 - HOUR, sameConversation: [], requests: [], helpers: [], isConversationThere: null, step: null, doing: '',
    nameWithout: null, canReopen: true, ...over
  }
}

/** A run as a bot carries it. */
export function aBotsRun(over: Partial<BotRun> = {}): BotRun {
  return {
    id: 'r1', paused: false, done: 0, total: 9, steps: [], status: 'running', reason: null, pause: null, pausedAt: null, canResume: true, epic: 'store-ops', feature: 'stock-alerts',
    at: null, ...over
  }
}

export function writeProcess(folder: string, made: MadeUpProcess): void {
  const { pid, parent = 1, start = 1000, state = 'S', name = 'node' } = made
  const at = join(folder, String(pid))
  mkdirSync(at, { recursive: true })
  writeFileSync(join(at, 'stat'), `${pid} (${name}) ${state} ${parent} ${pid} ${pid} 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 ${start} 0`)
  if (made.argv) writeFileSync(join(at, 'cmdline'), `${made.argv.join('\0')}\0`)
  if (made.exe) symlinkSync(made.exe, join(at, 'exe'))
  if (made.residentKb !== undefined) writeFileSync(join(at, 'status'), `Name: x\nVmRSS:\t   ${made.residentKb} kB\n`)
  if (made.memoryKb !== undefined) writeFileSync(join(at, 'smaps_rollup'), `Rss: 1 kB\nPss:   ${made.memoryKb} kB\n`)
}
