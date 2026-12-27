// Main-process notifications: the waiting-for-input trigger from session state, and the opt-in run-lifecycle
// triggers (a run's terminal status, each testing pause), each deduped, with a bounded history for the bell.
import { Notification } from 'electron'
import { randomUUID } from 'node:crypto'
import type {
  NotificationRecord,
  SessionInfo,
  SessionState,
  SessionStateMeta,
  Settings
} from '../../shared/ipc'
import type { RunStatus } from '../../shared/runStatus'
import type { TestingPause } from '../../shared/types/factory'
import { shouldNotify } from './policy'
import { attachmentToEntityRef } from './attachmentEntityRef'
import type { WindowManager } from '../WindowManager'

/** History is bounded so that a long-running app does not grow without limit. */
const MAX_HISTORY = 50

export interface NotificationServiceDeps {
  /** Read on every event, so a policy change applies at once. */
  getSettings: () => Promise<Settings>
  windowManager: WindowManager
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
  /** Run ids already handled, so a finished run notifies at most once. */
  private readonly notifiedTerminalRuns = new Set<string>()
  /** Keyed by run and pause time, so each pause notifies once and a later pause of the same run still can. */
  private readonly notifiedPauses = new Set<string>()
  private onFired?: (record: NotificationRecord) => void

  constructor(deps: NotificationServiceDeps) {
    this.deps = deps
  }

  /** Set once by `main/index.ts`; this class does not reach into windows itself. */
  onRecordFired(listener: (record: NotificationRecord) => void): void {
    this.onFired = listener
  }

  /** Receives every state change; only `waiting-for-input` notifies. */
  async notifySessionState(session: SessionInfo, state: SessionState, meta?: SessionStateMeta): Promise<void> {
    if (state !== 'waiting-for-input') return
    const settings = await this.deps.getSettings()
    if (!shouldNotify(settings.notificationPolicy.mode, 'waiting')) return

    const attachmentLabel = session.attachment?.ref
    // For example: `planner needs input — atlas-portal/checkout-v2`.
    const classification = `${session.agentType} needs input${attachmentLabel ? ` — ${attachmentLabel}` : ''}`

    const record: NotificationRecord = {
      id: randomUUID(),
      sessionRef: session.id,
      agentType: session.agentType,
      classification,
      entityRef: attachmentToEntityRef(session.attachment),
      timestamp: Date.now(),
      kind: 'waiting',
      seen: false
    }
    this.pushRecord(record)
    // The prompt excerpt goes to the OS notification only; the history keeps the title line.
    this.fireOsNotification(classification, meta?.promptExcerpt, record)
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
    this.fireOsNotification(classification, undefined, record)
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

  /** A click on a `waiting` record opens the session in the Command Center; a run record opens in the workbench. */
  private fireOsNotification(title: string, promptExcerpt: string | undefined, record: NotificationRecord): void {
    if (!Notification.isSupported()) return
    const notification = new Notification({ title, body: promptExcerpt ?? title })
    notification.on('click', () => {
      if (record.kind === 'waiting') {
        void this.deps.windowManager.openCommandCenter(record.sessionRef)
      } else {
        void this.deps.windowManager.focusWorkbenchAndNavigate({ entityRef: record.entityRef })
      }
    })
    notification.show()
  }
}
