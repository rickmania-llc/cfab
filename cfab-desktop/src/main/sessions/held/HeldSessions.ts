// The sessions that a helper holds, as far as this app shows them.

import type { SessionViewPayload, SessionViewRole, TerminalFacts } from '../../../shared/ipc'
import { cleanFacts } from '../../../shared/terminalFacts'
import type { Clock } from './clock'
import { isPrivateSocket, type Connect } from './HelperConnection'
import { HeldView, type ViewSize } from './HeldView'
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
  isPrivate?: (socket: string, uid: number) => boolean
}

export class HeldSessions {
  private readonly deps: HeldSessionsDeps
  private readonly views = new Set<HeldView>()
  private facts: TerminalFacts | null = null

  constructor(deps: HeldSessionsDeps) {
    this.deps = deps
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
      isPrivate: (socket) => (this.deps.isPrivate ?? isPrivateSocket)(socket, this.deps.uid),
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

  knownFacts(): TerminalFacts | null {
    return this.facts
  }

  close(view: HeldView): void {
    view.leave()
    this.views.delete(view)
  }

  setFacts(given: unknown): void {
    this.facts = cleanFacts(given)
    for (const view of this.views) view.factsChanged()
  }
}
