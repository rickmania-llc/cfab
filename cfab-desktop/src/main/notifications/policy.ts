// The pure notification-policy evaluator (RD d14-ambient-layer R3). Reuses
// D:2's own reserved `NotificationPolicyMode` (`src/shared/ipc.ts`,
// `Settings.notificationPolicy`) verbatim rather than inventing a second
// policy shape -- `'waitingOnly'` (the shipped default) fires only on the
// waiting-for-input trigger; `'all'` additionally fires on run-lifecycle
// events (off by default, opt-in); `'none'` never fires.
//
// D:14 owns ONLY this decision -- D:6 already detected + emitted the
// `session:state` transition this evaluates, and the run's terminal status
// (for the run-lifecycle trigger) is read straight off the store, never
// re-derived by a D:14 detector of its own.
import type { NotificationPolicyMode } from '../../shared/ipc'

export type NotificationTrigger = 'waiting' | 'run-lifecycle'

export function shouldNotify(mode: NotificationPolicyMode, trigger: NotificationTrigger): boolean {
  if (mode === 'none') return false
  if (trigger === 'waiting') return true
  return mode === 'all'
}
