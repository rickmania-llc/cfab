// Main-process notifications: one for each wait of a bot, and the opt-in run-lifecycle triggers (a run's terminal
// status, each testing pause), each deduped, with a bounded history for the bell.
import { randomUUID } from 'node:crypto'
import type { NotificationRecord, SessionInfo, Settings } from '../../shared/ipc'
import type { RunStatus } from '../../shared/runStatus'
import type { TestingPause } from '../../shared/types/factory'
import { waitNotice } from '../../shared/bots/botText'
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
  /** Null where the system shows no notifications. */
  make: (words: { title: string; body: string }) => SystemNotification | null
}

/** What is used of Electron's own, so that plain Node can load this file. */
export interface SystemNotification {
  on(event: 'click' | 'close', listener: () => void): unknown
  show(): void
  close(): void
}

function describeRunStatus(status: RunStatus): string {
  switch (status) {
    case 'completed':
      return 'completed'
    case 'completed_with_findings':
      return 'completed with findings'
    case 'failed':
      return 'failed'
    case 'cancelled':
      return 'cancelled'
    default:
      return status
  }
}

function runLabel(runId: string): string {
  return `run ${runId.slice(0, 8)}`
}

function describeTestVerdict(testStatus: string): string {
  return `tests ${testStatus.replace(/_/g, ' ')}`
}

export class NotificationService {
  private readonly deps: NotificationServiceDeps
  private readonly history: NotificationRecord[] = []
  private unseenCount = 0
  private readonly waits = new Waits()
  /** By the bot. The system's notification is held until the wait is over, or its click could get lost. */
  private readonly waiting = new Map<string, { record: NotificationRecord; notification: SystemNotification | null }>()
  private reading: Promise<void> | null = null
  private isAskedAgain = false
  /** Run ids already handled, so a finished run notifies at most once. */
  private readonly notifiedTerminalRuns = new Set<string>()
  /** Keyed by run and pause time, so each pause notifies once and a later pause of the same run still can. */
  private readonly notifiedPauses = new Set<string>()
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
    while (this.isAskedAgain) {
      this.isAskedAgain = false
      try {
        const { began, over } = this.waits.next(await this.deps.bots())
        for (const id of over) this.clear(id)
        for (const bot of began) await this.raise(bot)
      } catch (error) {
        console.error('[notifications] a wait could not be notified:', error)
      }
    }
  }

  private async raise(bot: SessionInfo): Promise<void> {
    const settings = await this.deps.getSettings()
    if (!shouldNotify(settings.notificationPolicy.mode, 'waiting')) return
    const { title, body } = waitNotice(bot)
    const record: NotificationRecord = {
      id: randomUUID(),
      sessionRef: bot.id,
      agentType: bot.agentType,
      classification: title,
      entityRef: attachmentToEntityRef(bot.attachment),
      timestamp: Date.now(),
      kind: 'waiting',
      seen: false
    }
    this.pushRecord(record)
    // The words below the title go to the system's notification only; the history keeps the title.
    this.waiting.set(bot.id, { record, notification: this.fireOsNotification(title, body, record) })
  }

  private clear(id: string): void {
    const wait = this.waiting.get(id)
    if (!wait) return
    this.waiting.delete(id)
    wait.notification?.close()
    if (!wait.record.seen) this.unseenCount = Math.max(0, this.unseenCount - 1)
    wait.record.seen = true
    wait.record.isOver = true
    this.onCleared?.(wait.record.id)
  }

  /** A run's terminal status, once per run, and only under the opt-in `all` policy. */
  async notifyRunTerminal(runId: string, status: RunStatus, testStatus?: string | null): Promise<void> {
    if (this.notifiedTerminalRuns.has(runId)) return
    this.notifiedTerminalRuns.add(runId)
    const settings = await this.deps.getSettings()
    if (!shouldNotify(settings.notificationPolicy.mode, 'run-lifecycle')) return

    const verdict = testStatus ? ` — ${describeTestVerdict(testStatus)}` : ''
    this.pushRunRecord(runId, `${runLabel(runId)} ${describeRunStatus(status)}${verdict}`)
  }

  /** A testing-environment pause: the run waits for the user's reply, which is never a failure. */
  async notifyRunPaused(runId: string, pause: Pick<TestingPause, 'reason' | 'paused_at'>): Promise<void> {
    const key = `${runId}|${pause.paused_at ?? ''}`
    if (this.notifiedPauses.has(key)) return
    this.notifiedPauses.add(key)
    const settings = await this.deps.getSettings()
    if (!shouldNotify(settings.notificationPolicy.mode, 'run-lifecycle')) return

    const reason = pause.reason ? `: ${pause.reason}` : ''
    this.pushRunRecord(runId, `${runLabel(runId)} paused — waiting for you${reason}`)
  }

  private pushRunRecord(runId: string, classification: string): void {
    const record: NotificationRecord = {
      id: randomUUID(),
      sessionRef: runId,
      agentType: 'factory',
      classification,
      entityRef: { entityType: 'run', ref: { run: runId } },
      timestamp: Date.now(),
      kind: 'run-lifecycle',
      seen: false
    }
    this.pushRecord(record)
    this.fireOsNotification(classification, classification, record)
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

  /** A click opens the session of a `waiting` record in the drawer, or the run. */
  private fireOsNotification(title: string, body: string, record: NotificationRecord): SystemNotification | null {
    const notification = this.deps.make({ title, body })
    if (!notification) return null
    notification.on('click', () => {
      const target = record.kind === 'waiting' ? { sessionRef: record.sessionRef } : { entityRef: record.entityRef }
      void this.deps.windowManager.focusWorkbenchAndNavigate(target)
    })
    notification.show()
    return notification
  }
}
