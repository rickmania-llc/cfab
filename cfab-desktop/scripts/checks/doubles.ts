import { existsSync, mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'
import { BotDirectory, type AppSessions, type BotDirectoryDeps } from '../../src/main/sessions/BotDirectory'
import type { Clock } from '../../src/main/sessions/held/clock'
import type { StartWatch } from '../../src/main/sessions/held/folderWatch'
import type { HeldLauncher } from '../../src/main/sessions/held/HeldLauncher'
import { Processes } from '../../src/main/sessions/held/processes'
import { RecordStore, type RecordStoreDeps } from '../../src/main/sessions/held/RecordStore'
import { HeldSessions, type HeldSessionsDeps } from '../../src/main/sessions/held/HeldSessions'
import { SeenStops } from '../../src/main/sessions/seenStops'
import { ViewGate, type GateWindow } from '../../src/main/sessions/viewGate'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { aRecord, STORE, T0, writeProcess } from './fixtures'
import { MadeUpHelper } from './madeUpHelper'

/** Lets everything that waits for a promise go on. */
export async function settled(): Promise<void> {
  for (let turn = 0; turn < 8; turn += 1) await new Promise((resolve) => setImmediate(resolve))
}

/** Also lets the file system answer. */
export async function wait(): Promise<void> {
  for (let turn = 0; turn < 10; turn += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1))
    await settled()
  }
}

/** A clock that stands still until it is moved. */
export class HandClock implements Clock {
  private time: number
  private readonly waiting = new Set<{ at: number; act: () => void }>()

  constructor(time = T0) {
    this.time = time
  }

  now(): number {
    return this.time
  }

  after(ms: number, act: () => void): () => void {
    const entry = { at: this.time + ms, act }
    this.waiting.add(entry)
    return () => void this.waiting.delete(entry)
  }

  pending(): number {
    return this.waiting.size
  }

  async advance(ms: number): Promise<void> {
    const end = this.time + ms
    await settled()
    for (;;) {
      const [next] = [...this.waiting].filter((entry) => entry.at <= end).sort((one, other) => one.at - other.at)
      if (!next) break
      this.waiting.delete(next)
      this.time = Math.max(this.time, next.at)
      next.act()
      await settled()
    }
    this.time = end
  }
}

/** Watches nothing by itself: a check says when something happened. */
export class HandWatch {
  private readonly open = new Map<string, Set<{ onEvent: (name: string | null) => void; onError: () => void }>>()

  readonly start: StartWatch = (folder, onEvent, onError) => {
    if (!existsSync(folder)) throw new Error('missing')
    const entry = { onEvent, onError }
    this.open.set(folder, (this.open.get(folder) ?? new Set()).add(entry))
    return { close: () => void this.open.get(folder)?.delete(entry) }
  }

  watched(): string[] {
    return [...this.open].filter(([, entries]) => entries.size > 0).map(([folder]) => folder)
  }

  /** As the system would tell it: to the watch of the folder that the path is in. */
  tell(path: string): void {
    for (const entry of [...(this.open.get(dirname(path)) ?? [])]) entry.onEvent(basename(path))
  }

  /** A removed folder reports itself by its own name. */
  tellRemoved(folder: string): void {
    for (const entry of [...(this.open.get(folder) ?? [])]) entry.onEvent(basename(folder))
  }

  fail(folder: string): void {
    for (const entry of [...(this.open.get(folder) ?? [])]) entry.onError()
  }
}

export function appSessions(sessions: SessionInfo[] = [], over: Partial<AppSessions> = {}): AppSessions {
  const refuse = (): never => { throw new Error('not expected here') }
  return {
    spawn: refuse, createAgentSession: refuse, setLaunchDefaultsSave: refuse, write: refuse, resize: refuse, kill: refuse, rename: refuse, relink: refuse,
    remove: refuse, getScrollback: refuse, attachView: refuse, detachView: refuse, recordAck: refuse, killAll: refuse,
    processOf: () => undefined,
    has: (id) => sessions.some((session) => session.id === id),
    list: async () => structuredClone(sessions), present: () => structuredClone(sessions), ...over
  }
}

export class CountedProcesses extends Processes {
  looks = 0

  override facts(pid: number): ReturnType<Processes['facts']> {
    this.looks += 1
    return super.facts(pid)
  }
}

export interface LabOptions extends Omit<Partial<BotDirectoryDeps>, 'launcher' | 'clock'> {
  clock?: HandClock
  launcher?: (lab: Lab) => HeldLauncher
  sessions?: SessionInfo[]
  files?: RecordStoreDeps['files']
  uid?: number
  /** The files and helpers of an earlier start of the app. */
  after?: Lab
  /** Leaves the folders of the records out. */
  bare?: boolean
  held?: Partial<HeldSessionsDeps>
  /** The window of the workbench, or null while it is closed. */
  workbench?: GateWindow | null
  /** Asks the helpers of stopped bots for typing. Left out where a check counts the connections of its views. */
  looksForInput?: boolean
  /** Follows the bots whose helpers know requests. Left out where a check counts the connections of its views. */
  follows?: boolean
  /** What `bots.json` holds when the app starts. */
  seenText?: string
  /** Stands in for the rename of `bots.json`. */
  rename?: (from: string, to: string) => void
}

/** A directory on a records folder of its own, with a clock and a watch that are moved by hand. */
export class Lab {
  readonly root: string
  readonly records: string
  readonly proc: string
  readonly names: string
  readonly clock: HandClock
  readonly watch = new HandWatch()
  readonly processes: CountedProcesses
  readonly store: RecordStore
  readonly directory: BotDirectory
  readonly held: HeldSessions
  readonly seenFile: string
  readonly seen: SeenStops
  readonly gate: ViewGate
  readonly launcher: HeldLauncher | undefined
  readonly helpers = new Map<string, MadeUpHelper>()
  readonly sentAt: number[] = []
  /** How often the app was asked to show its bots. */
  shows = 0
  settles = 0
  private nextPid = 5000

  constructor(account: ThrowawayAccount, options: LabOptions = {}) {
    this.clock = options.clock ?? new HandClock(T0 + 60_000)
    this.root = options.after?.root ?? mkdtempSync(join(account.root, 'l'))
    for (const [socket, helper] of options.after?.helpers ?? []) this.helpers.set(socket, helper)
    this.records = join(this.root, 's/cfab/sessions/records')
    this.names = options.namesFolder ?? join(this.root, 'cc/sessions')
    this.proc = join(this.root, 'p')
    mkdirSync(join(this.proc, 'sys/kernel/random'), { recursive: true })
    writeFileSync(join(this.proc, 'sys/kernel/random/boot_id'), 'boot-a\n')
    if (!options.bare) mkdirSync(this.records, { recursive: true, mode: 0o700 })
    this.processes = new CountedProcesses(this.proc)
    this.store = new RecordStore({
      records: this.records,
      uid: options.uid ?? process.getuid?.() ?? 0,
      processes: this.processes,
      clock: this.clock,
      watch: this.watch.start,
      files: options.files,
      onChanged: () => this.directory.changed(),
      onGone: () => this.directory.processGone()
    })
    this.seenFile = join(this.root, 'data/bots.json')
    mkdirSync(join(this.root, 'data'), { recursive: true })
    if (options.seenText !== undefined) writeFileSync(this.seenFile, options.seenText)
    this.seen = new SeenStops({ file: this.seenFile, rename: options.rename })
    this.held = new HeldSessions({
      record: (id) => this.store.get(id),
      processes: this.processes,
      clock: this.clock,
      connect: (path, events) => (this.helpers.get(path) ?? new MadeUpHelper({ takes: false })).connect(events),
      uid: options.uid ?? process.getuid?.() ?? 0,
      version: '9.9.9',
      isPrivate: () => true,
      showBots: () => { this.shows += 1 },
      onJoined: () => this.directory.changed(),
      onInput: (id, since) => this.directory.sawStop(id, since),
      onFollowed: () => this.directory.changed(),
      onOpened: (id) => this.launcher?.viewOpened(id),
      ...options.held
    })
    const app = options.app ?? appSessions(options.sessions)
    this.gate = new ViewGate(app, this.held, this.clock, () => options.workbench ?? null)
    this.launcher = options.launcher?.(this)
    this.directory = new BotDirectory({
      records: this.store,
      app,
      views: this.gate,
      ownWindows: (id) => this.gate.joined(id),
      seen: this.seen,
      watchInput: (stops) => { if (options.looksForInput) this.held.watchInput(stops) },
      following: options.follows ? this.held.following : undefined,
      watch: this.watch.start,
      store: async () => STORE,
      epicTitle: async (epic) => (epic === 'store-ops' ? 'Store Ops' : undefined),
      settle: async () => { this.settles += 1 },
      endSessions: async () => { throw new Error('not expected here') },
      renameSession: async () => { throw new Error('not expected here') },
      processes: this.processes,
      runs: { activeOf: async () => [], shownOf: async () => undefined },
      ...options,
      clock: this.clock,
      launcher: this.launcher,
      namesFolder: this.names,
      onChanged: () => {
        this.sentAt.push(this.clock.now())
        options.onChanged?.()
      }
    })
  }

  /** Starts, and lets the first event go out before a check counts. */
  async begin(): Promise<this> {
    this.directory.start()
    await this.clock.advance(200)
    this.sentAt.length = 0
    this.settles = 0
    return this
  }

  /** A running bot whose helper answers. */
  bot(id: string, over: Record<string, unknown> = {}, helper = new MadeUpHelper()): MadeUpHelper {
    const socket = `/r/${id}.sock`
    const live = this.live(over)
    this.put(id, { ...live, helper: { ...(live.helper as object), socket } })
    this.helpers.set(socket, helper)
    helper.pid = (live.helper as { pid: number }).pid
    return helper
  }

  path(id: string): string {
    return join(this.records, `${id}.json`)
  }

  process(pid: number, start = pid): void {
    writeProcess(this.proc, { pid, start })
  }

  end(pid: number): void {
    rmSync(join(this.proc, String(pid)), { recursive: true })
  }

  /** Swaps a whole file in, as the helper does, without telling anybody. */
  put(id: string, over: Record<string, unknown> | string = {}): void {
    const text = typeof over === 'string' ? over : JSON.stringify({ ...aRecord(), id, ...over })
    const temporary = join(this.records, `.${id}.json.ab12cd`)
    writeFileSync(temporary, text)
    renameSync(temporary, this.path(id))
  }

  write(id: string, over: Record<string, unknown> | string = {}): void {
    this.put(id, over)
    this.watch.tell(this.path(id))
  }

  /** What a record of a running session says about its processes; the helper gets one made up. */
  live(over: Record<string, unknown> = {}): Record<string, unknown> {
    const pid = (this.nextPid += 10)
    this.process(pid)
    this.process(pid + 1)
    return {
      helper: { pid, start: pid, version: '1.0.3', proto: 1, socket: '/r/x.sock' },
      agent: { name: 'claude', pid: pid + 1, start: pid + 1, boot: 'boot-a' },
      conversation: { id: `c-${pid}`, earlier: [] },
      ...over
    }
  }
}
