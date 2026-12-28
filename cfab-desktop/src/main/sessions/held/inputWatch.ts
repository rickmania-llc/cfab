// Learns that the user typed in a stopped bot in some terminal: only the helper knows, and only when it is asked.

import { asObject } from '../../../shared/guards'
import type { Clock } from './clock'
import { HelperConnection, type Connect } from './HelperConnection'
import { HELPER_MIN_PROTO, HELPER_PROTO, INPUT_LOOK_EVERY_MS } from './limits'
import { message, type Message } from './wire'

export interface InputWatchDeps {
  clock: Clock
  connect: Connect
  version: string
  /** The session's socket while its helper runs, and nobody else can have made it. */
  socketOf: (id: string) => string | null
  /** Something was typed after the stop, whose time is given as the record has it. */
  onInput: (id: string, since: string) => void
}

interface Look {
  since: string
  connection: HelperConnection | null
  isWelcome: boolean
  stopNext: () => void
}

/** Both times are cut to the second in the record and in the answer. */
const secondOf = (time: string): number => Math.floor(Date.parse(time) / 1000)

export class InputWatch {
  private readonly deps: InputWatchDeps
  private readonly looks = new Map<string, Look>()

  constructor(deps: InputWatchDeps) {
    this.deps = deps
  }

  /** Looks at these stopped bots and at no other; each comes with the time of its stop. */
  follow(stops: Map<string, string>): void {
    for (const [id, look] of this.looks) {
      if (stops.has(id)) continue
      this.looks.delete(id)
      look.stopNext()
      look.connection?.leave()
    }
    for (const [id, since] of stops) {
      const look = this.looks.get(id)
      if (look) look.since = since
      else this.begin(id, since)
    }
  }

  private begin(id: string, since: string): void {
    const look: Look = { since, connection: null, isWelcome: false, stopNext: () => {} }
    this.looks.set(id, look)
    this.ask(id, look)
  }

  /** A connection that broke is made again at the next turn, never sooner. */
  private ask(id: string, look: Look): void {
    this.askLater(id, look)
    if (look.isWelcome) look.connection?.say('info')
    else if (!look.connection) this.connect(id, look)
  }

  private askLater(id: string, look: Look): void {
    look.stopNext()
    look.stopNext = this.deps.clock.after(INPUT_LOOK_EVERY_MS, () => this.ask(id, look))
  }

  private connect(id: string, look: Look): void {
    const socket = this.deps.socketOf(id)
    if (socket === null) return
    const hello = message('hello', {
      proto: HELPER_PROTO, min_proto: HELPER_MIN_PROTO, client: 'desktop', version: this.deps.version, role: 'control'
    })
    look.connection = new HelperConnection(this.deps.connect, socket, hello, this.deps.clock, {
      welcome: () => {
        look.isWelcome = true
        look.connection?.say('info')
        this.askLater(id, look)
      },
      // It would refuse again, so it is not asked again while this stop lasts.
      refused: () => {},
      told: (told) => this.heard(id, look, told),
      output: () => {},
      broken: () => {
        look.connection = null
        look.isWelcome = false
      }
    })
  }

  private heard(id: string, { since }: Look, told: Message): void {
    if (told.t !== 'info') return
    const last = asObject(told.windows)?.last_input_at
    if (typeof last === 'string' && secondOf(last) > secondOf(since)) this.deps.onInput(id, since)
  }
}
