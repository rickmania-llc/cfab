// `waitingOnly` (the default) notifies only when a session waits for input; `all` adds run events; `none` is silent.
import type { NotificationPolicyMode } from '../../shared/ipc'

export type NotificationTrigger = 'waiting' | 'run-lifecycle'

export function shouldNotify(mode: NotificationPolicyMode, trigger: NotificationTrigger): boolean {
  if (mode === 'none') return false
  if (trigger === 'waiting') return true
  return mode === 'all'
}
