// What changed between two lists of the bots: which alerts it raises, and which waits are over.
import type { SessionInfo } from '../../shared/ipc'
import { alertFor, NOTHING_KNOWN, reasonsOf, whenSure, type AlertMemory, type AlertReason, type Attendance } from '../../shared/bots/alerts'
import { stoppedTogether } from '../../shared/bots/stoppedTogether'
import { ALERT_WAITS_MS } from '../../shared/sessionLimits'

export interface WaitsChange {
  began: { bot: SessionInfo; reason: AlertReason }[]
  /** Bots that stopped together, which share one alert. */
  stopped: SessionInfo[][]
  /** When to look again although nothing has changed. */
  next: number | null
}

const endKey = ({ id, ended, since }: SessionInfo): string => `${id} ${ended?.at ?? since}`

export class Waits {
  private before: Map<string, SessionInfo> | null = null
  private begunAt = 0
  private readonly memories = new Map<string, AlertMemory>()
  /** Since when nobody can say who is at a bot. */
  private readonly unsure = new Map<string, number>()
  /** Every end that needed the user, with the time it was first seen; null once it is alerted. */
  private readonly ends = new Map<string, number | null>()

  /** The first list is what was there before the app, and nothing in it is new. */
  next(sessions: readonly SessionInfo[], at: (id: string) => Attendance, now: number): WaitsChange {
    const { before } = this
    if (!before) this.begunAt = now
    this.before = new Map(sessions.map((bot) => [bot.id, bot]))
    const began = sessions.flatMap((bot) => {
      const last = before?.get(bot.id) ?? null
      const attendance = at(bot.id)
      const known = this.memoryOf(bot, last)
      this.noteUnsure(bot.id, attendance, now)
      if (before && this.unsureUntil(bot.id, now) !== null) {
        this.memories.set(bot.id, known)
        return []
      }
      const { raised, memory } = alertFor(last, bot, attendance, known, now)
      this.memories.set(bot.id, before ? memory : { known: new Set([...memory.known, ...reasonsOf(bot, Infinity).map(({ key }) => key)]), alertedAt: null })
      return before ? raised.filter(({ key }) => !this.isOlder(bot, key)).map((reason) => ({ bot, reason })) : []
    })
    const { stopped, next } = this.stoppedNow(sessions, now, before === null)
    const later = sessions.flatMap((bot) => [whenSure(bot, now), this.unsureUntil(bot.id, now)].filter((time) => time !== null))
    return { began, stopped, next: [...later, ...(next === null ? [] : [next])].sort((one, other) => one - other)[0] ?? null }
  }

  /** A helper tells its requests a moment after the first list, those from before the app too. */
  private isOlder({ requests }: SessionInfo, key: string): boolean {
    return requests.some(({ kind, id, since }) => key === `${kind} ${id}` && since < this.begunAt)
  }

  private noteUnsure(id: string, { isUnsure }: Attendance, now: number): void {
    if (!isUnsure) this.unsure.delete(id)
    else if (!this.unsure.has(id)) this.unsure.set(id, now)
  }

  /** Until when an alert waits for the helper to say whether the user is there; a silent helper holds it back no longer. */
  private unsureUntil(id: string, now: number): number | null {
    const until = (this.unsure.get(id) ?? -Infinity) + ALERT_WAITS_MS
    return now < until ? until : null
  }

  /** Nothing was shown for it, so the next call of this bot is its first. */
  wasSilent(id: string, alertedAt: number | null): void {
    const memory = this.memories.get(id)
    if (memory) this.memories.set(id, { ...memory, alertedAt })
  }

  alertedAt(id: string): number | null {
    return this.memories.get(id)?.alertedAt ?? null
  }

  /** A bot that was started again has not called yet. */
  private memoryOf(bot: SessionInfo, before: SessionInfo | null): AlertMemory {
    const memory = this.memories.get(bot.id) ?? NOTHING_KNOWN
    return before && before.spawnedAt !== bot.spawnedAt ? { ...memory, alertedAt: null } : memory
  }

  private stoppedNow(sessions: readonly SessionInfo[], now: number, isFirst: boolean): { stopped: SessionInfo[][]; next: number | null } {
    const need = sessions.filter((bot) => bot.need === 'stopped-unexpectedly')
    for (const key of need.map(endKey)) if (!this.ends.has(key)) this.ends.set(key, isFirst ? null : now)
    const seenAt = (bot: SessionInfo): number | null => this.ends.get(endKey(bot)) ?? null
    const cards = stoppedTogether(need.filter((bot) => seenAt(bot) !== null)).map(({ bots }) => ({
      bots, due: Math.min(...bots.map((bot) => seenAt(bot) ?? Infinity)) + ALERT_WAITS_MS
    }))
    const stopped = cards.filter(({ due }) => due <= now).map(({ bots }) => bots)
    for (const bot of stopped.flat()) this.ends.set(endKey(bot), null)
    const waiting = cards.filter(({ due }) => due > now).map(({ due }) => due)
    return { stopped, next: waiting.length > 0 ? Math.min(...waiting) : null }
  }
}
