// Main-process notifications: what `alerts.ts` says of each bot, and the ends and pauses of runs that no bot here
// drives. Each is raised once and kept in a bounded history for the bell, as long as the settings allow it.
import { randomUUID } from 'node:crypto'
import type { NotificationNavigatePayload, NotificationRecord, SessionInfo, Settings } from '../../shared/ipc'
import type { RunStatus } from '../../shared/runStatus'
import type { TestingPause } from '../../shared/types/factory'
import { failureKey, finishKey, pauseKey, reasonsOf, targetOf, type AlertReason, type Attendance } from '../../shared/bots/alerts'
import { botRule } from '../../shared/bots/botStatus'
import { alertWords, runWords, workOfRunBy } from '../../shared/bots/botText'
import type { Clock } from '../sessions/held/clock'
import { shouldNotify } from './policy'
import { Waits } from './waits'
import { attachmentToEntityRef } from './attachmentEntityRef'
import type { WindowManager } from '../WindowManager'

/** History is bounded so that a long-running app does not grow without limit. */
const MAX_HISTORY = 50

export interface NotificationServiceDeps {
  /** Read on every event, so a policy change applies at once. */
  getSettings: () => Promise<Settings>
  windowManager: Pick<WindowManager, 'focusWorkbenchAndNavigate'>
  /** The list of bots, read again after every change of it. */
  bots: () => Promise<readonly SessionInfo[]>
  attendance: (id: string) => Attendance
  clock: Clock
  /** Null where the system shows no notifications. */
  make: (words: { title: string; body: string }) => SystemNotification | null
}

/** What is used of Electron's own, so that plain Node can load this file. */
export interface SystemNotification {
  on(event: 'click' | 'close', listener: () => void): unknown
  show(): void
  close(): void
}

interface Raised {
  record: NotificationRecord
  /** Held until the wait is over, or its click could get lost. */
  notification: SystemNotification | null
  isOver: (sessions: readonly SessionInfo[]) => boolean
}

interface Words {
  title: string
  body: string
}

export class NotificationService {
  private readonly deps: NotificationServiceDeps
  private readonly history: NotificationRecord[] = []
  private unseenCount = 0
  private readonly waits = new Waits()
  private open: Raised[] = []
  private reading: Promise<void> | null = null
  private isAskedAgain = false
  private hasRead = false
  private stopNext: (() => void) | null = null
  /** What was told or seen of runs, which change together with their bots. */
  private readonly toldOfRuns = new Set<string>()
  private onFired?: (record: NotificationRecord) => void
  private onCleared?: (id: string) => void

  constructor(deps: NotificationServiceDeps) {
    this.deps = deps
  }

  /** Set once by `main/index.ts`; this class does not reach into windows itself. */
  onRecordFired(listener: (record: NotificationRecord) => void): void {
    this.onFired = listener
  }

  onRecordCleared(listener: (id: string) => void): void {
    this.onCleared = listener
  }

  /** One reading at a time and in order, so that a wait that ended meanwhile is still cleared after it was raised. */
  botsChanged(): Promise<void> {
    this.isAskedAgain = true
    this.reading ??= this.readBots().finally(() => { this.reading = null })
    return this.reading
  }

  private async readBots(): Promise<void> {
    let isFirst = !this.hasRead
    while (this.isAskedAgain) {
      this.isAskedAgain = false
      try {
        const sessions = await this.deps.bots()
        // Settings that cannot be read now leave the change to the next reading, except for what was there before the app.
        const mode = isFirst ? 'none' : (await this.deps.getSettings()).notificationPolicy.mode
        this.tell(sessions, mode, isFirst)
        this.hasRead = true
        isFirst = false
      } catch (error) {
        console.error('[notifications] the bots could not be looked at:', error)
      }
    }
  }

  private tell(sessions: readonly SessionInfo[], mode: Settings['notificationPolicy']['mode'], isFirst: boolean): void {
    const now = this.deps.clock.now()
    this.clearOver(sessions)
    const alertedBefore = new Map(sessions.map(({ id }) => [id, this.waits.alertedAt(id)]))
    const { began, stopped, next } = this.waits.next(sessions, this.deps.attendance, now)
    this.noteRuns(sessions, isFirst)
    for (const { bot, reason } of began) {
      if (this.wasTold(reason)) continue
      const isAllowed = shouldNotify(mode, reason.kind === 'finished' ? 'finish' : 'need')
      if (isAllowed) this.raiseFor(bot, reason)
      else this.waits.wasSilent(bot.id, alertedBefore.get(bot.id) ?? null)
    }
    if (shouldNotify(mode, 'need')) for (const bots of stopped) this.raiseStopped(bots)
    this.stopNext?.()
    this.stopNext = next === null ? null : this.deps.clock.after(next - now, () => void this.botsChanged())
  }

  /** What a run told before the app looked, or while the user was at its bot, is told by nobody else either. */
  private noteRuns(sessions: readonly SessionInfo[], isFirst: boolean): void {
    for (const bot of sessions) {
      if (!isFirst && !this.deps.attendance(bot.id).isAt) continue
      for (const { key } of reasonsOf(bot, this.deps.clock.now())) this.toldOfRuns.add(key)
    }
  }

  private wasTold({ kind, key }: AlertReason): boolean {
    if (kind !== 'finished' && kind !== 'run-failed' && kind !== 'run-paused') return false
    const wasTold = this.toldOfRuns.has(key)
    this.toldOfRuns.add(key)
    return wasTold
  }

  private raiseFor(bot: SessionInfo, reason: AlertReason): void {
    const isFinish = reason.kind === 'finished'
    this.raise(alertWords(bot, reason.kind), {
      sessionRef: bot.id,
      agentType: bot.agentType,
      entityRef: attachmentToEntityRef(bot.attachment),
      kind: isFinish ? 'run-lifecycle' : 'waiting'
    }, targetOf(bot, reason), (sessions) => {
      if (isFinish) return false
      const now = sessions.find(({ id }) => id === bot.id)
      return !now || !reasonsOf(now, this.deps.clock.now()).some(({ key }) => key === reason.key)
    })
  }

  private raiseStopped(bots: SessionInfo[]): void {
    const [first] = bots
    const isShared = bots.length > 1
    const words = isShared ? { title: `${bots.length} bots stopped unexpectedly`, body: '' } : alertWords(first, 'stopped-unexpectedly')
    const target: NotificationNavigatePayload = isShared ? { bots: { view: 'crew' } } : targetOf(first, { kind: 'stopped-unexpectedly', key: '' })
    const ids = new Set(bots.map(({ id }) => id))
    this.raise(words, { sessionRef: first.id, agentType: first.agentType, kind: 'waiting' }, target,
      (sessions) => !sessions.some(({ id, need }) => ids.has(id) && need === 'stopped-unexpectedly'))
  }

  private raise({ title, body }: Words, of: Pick<NotificationRecord, 'sessionRef' | 'agentType' | 'entityRef' | 'kind'>, target: NotificationNavigatePayload, isOver?: Raised['isOver']): void {
    // The words below the title go to the system's notification only; the history keeps the title.
    const record: NotificationRecord = { id: randomUUID(), ...of, classification: title, timestamp: Date.now(), seen: false }
    this.pushRecord(record)
    const notification = this.fireOsNotification(title, body, target)
    if (isOver) this.open.push({ record, notification, isOver })
  }

  private clearOver(sessions: readonly SessionInfo[]): void {
    const over = this.open.filter((raised) => raised.isOver(sessions))
    this.open = this.open.filter((raised) => !over.includes(raised))
    for (const { record, notification } of over) {
      notification?.close()
      if (!record.seen) this.unseenCount = Math.max(0, this.unseenCount - 1)
      record.seen = true
      record.isOver = true
      this.onCleared?.(record.id)
    }
  }

  /** A run's terminal status, once per run. *feature* is what its feature is called. Its bot is where the alert leads. */
  async notifyRunTerminal(runId: string, status: RunStatus, feature?: string | null): Promise<void> {
    const isFailure = status === 'failed'
    const bot = await this.driverOf(runId)
    if (isFailure && bot && botRule(bot).isOpenable) return
    await this.tellRun(isFailure ? failureKey(runId) : finishKey(runId), runId, runWords(this.calledOf(runId, bot, feature), status), 'finish', bot)
  }

  /** A testing-environment pause: the run waits for the user's reply, which is never a failure. */
  async notifyRunPaused(runId: string, pause: Pick<TestingPause, 'paused_at'>, feature?: string | null): Promise<void> {
    const bot = await this.driverOf(runId)
    if (bot && botRule(bot).isOpenable) return
    await this.tellRun(pauseKey(runId, pause.paused_at ?? null), runId, runWords(this.calledOf(runId, bot, feature), 'paused'), 'need', bot)
  }

  private calledOf(runId: string, bot: SessionInfo | undefined, feature: string | null | undefined): string {
    return (bot && workOfRunBy(bot)) ?? feature ?? runId.slice(0, 8)
  }

  private async driverOf(runId: string): Promise<SessionInfo | undefined> {
    return (await this.deps.bots().catch(() => [])).find(({ run }) => run?.id === runId)
  }

  private async tellRun(key: string, runId: string, title: string, trigger: 'finish' | 'need', bot: SessionInfo | undefined): Promise<void> {
    if (this.toldOfRuns.has(key)) return
    this.toldOfRuns.add(key)
    if (bot && this.deps.attendance(bot.id).isAt) return
    const { mode } = (await this.deps.getSettings()).notificationPolicy
    if (!shouldNotify(mode, trigger)) return
    const entityRef = { entityType: 'run', ref: { run: runId } } as const
    const words = bot ? { ...alertWords(bot, 'finished'), title } : { title, body: '' }
    this.raise(words, { sessionRef: bot?.id ?? runId, agentType: 'factory', entityRef, kind: 'run-lifecycle' }, bot ? { sessionRef: bot.id } : { entityRef })
  }

  /** Most recent first. */
  list(): NotificationRecord[] {
    return [...this.history]
  }

  markSeen(): void {
    this.unseenCount = 0
    for (const record of this.history) record.seen = true
  }

  getUnseenCount(): number {
    return this.unseenCount
  }

  private pushRecord(record: NotificationRecord): void {
    this.history.unshift(record)
    if (this.history.length > MAX_HISTORY) this.history.length = MAX_HISTORY
    this.unseenCount += 1
    this.onFired?.(record)
  }

  private fireOsNotification(title: string, body: string, target: NotificationNavigatePayload): SystemNotification | null {
    const notification = this.deps.make({ title, body })
    if (!notification) return null
    notification.on('click', () => void this.deps.windowManager.focusWorkbenchAndNavigate(target))
    notification.show()
    return notification
  }
}
