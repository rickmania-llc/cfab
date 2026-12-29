// `all` (the default) also tells what is finished; `waitingOnly` only when a bot or a shell needs the user; `none` is silent.
import type { NotificationPolicyMode } from '../../shared/ipc'

export type NotificationTrigger = 'need' | 'finish'

export function shouldNotify(mode: NotificationPolicyMode, trigger: NotificationTrigger): boolean {
  if (mode === 'none') return false
  return trigger === 'need' || mode === 'all'
}
