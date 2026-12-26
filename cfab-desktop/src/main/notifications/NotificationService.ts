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

/** Bounded ring size (RD R3's "the NotificationRecord history is a bounded ring... unbounded growth is a memory-leak risk over a long-running desktop session"). */
const MAX_HISTORY = 50

export interface NotificationServiceDeps {
  /** Live settings lookup (mirrors every other main-process service's own `SettingsStore.get()` convention) -- a runtime policy change takes effect on the very next transition, no restart. */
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
  /** De-dupes a run-lifecycle fire to once per run (RD: policy expansion, not a re-notify-forever loop) -- unbounded only in the sense that a run id is never removed, which is fine: a run's own id space is naturally bounded by how many runs this app ever launches in a session, nothing like the per-message growth the history ring itself guards against. */
  private readonly notifiedTerminalRuns = new Set<string>()
  /** Keyed by run and pause time, so each pause notifies once and a later pause of the same run still can. */
  private readonly notifiedPauses = new Set<string>()
  private onFired?: (record: NotificationRecord) => void

  constructor(deps: NotificationServiceDeps) {
    this.deps = deps
  }

  /** Wired once by `main/index.ts` to the `notification:fired` broadcast helper (`ipc/notificationHandlers.ts`) -- this class never reaches into a renderer/window registry itself, same discipline `CliInvoker`'s `onProgress` already follows. */
  onRecordFired(listener: (record: NotificationRecord) => void): void {
    this.onFired = listener
  }

  /**
   * D:6's `session:state` transition handler (RD R3) -- called by
   * `SessionRegistry`'s own `onSessionState` hook on EVERY transition; only
   * `waiting-for-input` is ever a notification trigger (idle/running/exited
   * are no-ops here). Never re-detects the transition itself.
   */
  async notifySessionState(session: SessionInfo, state: SessionState, meta?: SessionStateMeta): Promise<void> {
    if (state !== 'waiting-for-input') return
    const settings = await this.deps.getSettings()
    if (!shouldNotify(settings.notificationPolicy.mode, 'waiting')) return

    const attachmentLabel = session.attachment?.ref
    // Sheet-4g payload shape: `"planner needs input — atlas-portal/checkout-v2"`.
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
    // `meta.promptExcerpt` (RD R3: "using the prompt excerpt D:6 carries in
    // session:state.meta", plan pin 4) is the OS notification's own body
    // detail -- the classification line is the title (sheet-4g's prominent
    // "planner needs input — ..." text); the bell history's own line is the
    // classification alone (the excerpt is a transient OS-toast detail, not
    // part of the persisted record -- D:6 does not guarantee it survives
    // longer than the transition itself).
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

  /** `notifications.list()` -- the bounded history, most-recent-first. */
  list(): NotificationRecord[] {
    return [...this.history]
  }

  /** `notifications.markSeen()` -- resets the unseen-count indicator. */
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

  /**
   * Fires the Electron OS `Notification` (main-only -- the sandboxed
   * renderer cannot). `title` is the sheet-4g classification line
   * ("planner needs input — atlas-portal/checkout-v2"); `promptExcerpt`
   * (present only for the waiting trigger, RD R3's "using the prompt
   * excerpt D:6 carries in session:state.meta") becomes the notification's
   * body detail when D:6 supplied one. The click-through (Coordination Pin
   * A): a `'waiting'` record routes through `windows.openCommandCenter
   * (sessionRef)`'s own pre-D:15 degradation; a `'run-lifecycle'` record has
   * no session to hand that channel (Pin A is scoped to the
   * waiting-for-input trigger), so it focuses the workbench and navigates
   * straight to the run's `entityRef`.
   */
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
