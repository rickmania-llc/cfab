import type { SessionInfo } from '../../shared/ipc'
import { botTooltip } from '../../shared/bots/botText'

export const TIME_ZONE = Intl.DateTimeFormat().resolvedOptions().timeZone

export function tooltipOf(bot: SessionInfo): string {
  return botTooltip(bot, Date.now(), TIME_ZONE)
}
