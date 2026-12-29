// The sessions that a helper holds, as far as this app shows them.

import type { SessionViewPayload, SessionViewRole, TerminalFacts } from '../../../shared/ipc'
import { cleanFacts } from '../../../shared/terminalFacts'
import type { Clock } from './clock'
import { isPrivateSocket, type Connect } from './HelperConnection'
import { HeldView, type ViewSize } from './HeldView'
import { Following } from './following'
import { InputWatch } from './inputWatch'
import type { Processes } from './processes'
import { isLive, textOf, type SessionRecordFile } from './record'

/** What a view needs of the window it is in. */
export interface ViewWindow {
  readonly id: number
  isDestroyed(): boolean
  send(channel: string, payload: unknown): void
}

export interface HeldSessionsDeps {
  record: (id: string) => SessionRecordFile | undefined
  processes: Processes
  clock: Clock
  connect: Connect
  uid: number
  /** This app's version, for the helper. */
  version: string
  /** `/cfab-sessions` was typed in one of this app's views. */
  showBots: () => void
  /** A view of this session has joined or left. */
  onJoined: (id: string) => void
  /** The helper has welcomed a view of this session. */
  onOpened?: (id: string) => void
  /** Somebody typed in a stopped bot, in whatever terminal. */
  onInput?: (id: string, since: string) => void
  /** A bot's helper has told something new. */
  onFollowed?: () => void
  isPrivate?: (socket: string, uid: number) => boolean
}

export class HeldSessions {
  private readonly deps: HeldSessionsDeps
  private readonly views = new Set<HeldView>()
  private readonly input: InputWatch
  readonly following: Following
  private facts: TerminalFacts | null = null

  constructor(deps: HeldSessionsDeps) {
    this.deps = deps
    const socketOf = (id: string): string | null => {
      const socket = this.socketOf(id)
      return socket !== null && this.isPrivate(socket) ? socket : null
    }
    const { clock, connect, version } = deps
    this.following = new Following({ clock, connect, version, socketOf, onChanged: () => deps.onFollowed?.() })
    this.input = new InputWatch({
      clock,
      connect,
      version,
      socketOf,
      onInput: (id, since) => deps.onInput?.(id, since)
    })
  }

  isKnown(id: string): boolean {
    return this.deps.record(id) !== undefined
  }

  /** The session's socket while its helper runs. */
  socketOf(id: string): string | null {
    const record = this.deps.record(id)
    if (!record || record.connection !== 'held' || !isLive(record, this.deps.processes)) return null
    return textOf(record.helper?.socket)
  }

  open(id: string, window: ViewWindow, role: SessionViewRole, size?: ViewSize): HeldView {
    const send = (channel: string, payload: unknown): void => {
      if (!window.isDestroyed()) window.send(channel, payload)
    }
    const view = new HeldView({
      id,
      clock: this.deps.clock,
      connect: this.deps.connect,
      version: this.deps.version,
      socket: () => this.socketOf(id),
      isPrivate: (socket) => this.isPrivate(socket),
      facts: () => this.facts,
      showBots: this.deps.showBots,
      send: (piece) => send('session:data', { id, chunk: new Uint8Array(piece) }),
      tell: (told) => send('session:view', { id, ...told } satisfies SessionViewPayload),
      onJoined: () => this.deps.onJoined(id),
      onOpened: () => this.deps.onOpened?.(id)
    }, role, size)
    this.views.add(view)
    return view
  }

  /** Watches for typing in these stopped bots, each with the time of its stop. */
  watchInput(stops: Map<string, string>): void {
    this.input.follow(stops)
  }

  private isPrivate(socket: string): boolean {
    return (this.deps.isPrivate ?? isPrivateSocket)(socket, this.deps.uid)
  }

  knownFacts(): TerminalFacts | null {
    return this.facts
  }

  close(view: HeldView): void {
    view.leave()
    this.views.delete(view)
  }

  setFacts(given: unknown): void {
    const facts = cleanFacts(given)
    // Every view that attaches says them, and each change goes to every helper.
    if (JSON.stringify(facts) === JSON.stringify(this.facts)) return
    this.facts = facts
    for (const view of this.views) view.factsChanged()
  }
}
