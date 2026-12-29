// The menu of a bot, the same wherever its face stands, with the question before an end.
import { useState, type MouseEvent, type ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { botMenu, type BotAction } from '../../shared/bots/crew'
import { ContextMenu } from '../components/shared'
import { popOut } from './openBotStore'
import { showWork } from './showWork'
import { useChangeWork } from './useChangeWork'
import { useEndBots } from './useEndBots'
import { useRenameBot } from './useRenameBot'
import { useReopen, type Reopen } from './useReopen'

/** Where the menu can lead, passed in because a window of its own has nothing to open a bot over. What is missing is not offered. */
export interface BotPlaces {
  open?: (id: string) => void
}

export interface BotMenu extends Reopen {
  isMenuOpen: boolean
  openMenu: (event: MouseEvent, bot: SessionInfo) => void
  /** Whether there is a terminal to go to. */
  canOpen: (bot: SessionInfo) => boolean
  act: (action: BotAction, bot: SessionInfo) => void
  requestEnd: (bots: readonly SessionInfo[]) => void
  dismiss: (bots: readonly SessionInfo[]) => void
  rest: (bots: readonly SessionInfo[]) => void
  /** The menu and the dialog, to be put once into the page. */
  layer: ReactNode
}

export function useBotMenu({ open }: BotPlaces): BotMenu {
  const [menu, setMenu] = useState<{ x: number; y: number; bot: SessionInfo } | null>(null)
  const { requestEnd, dialog } = useEndBots()
  const { requestRename, dialog: renameDialog } = useRenameBot()
  const { requestChange, dialog: workDialog } = useChangeWork()
  const reopening = useReopen()

  async function reopenAndShow(bot: SessionInfo): Promise<void> {
    const [running] = await reopening.reopen([bot.id])
    if (running) open?.(running.id)
  }

  function act(action: BotAction, bot: SessionInfo): void {
    const actions: Record<BotAction, () => unknown> = {
      open: () => open?.(bot.id),
      'pop-out': () => popOut(bot.id),
      reopen: () => reopenAndShow(bot),
      work: () => showWork(bot.link),
      'change-work': () => requestChange(bot),
      rename: () => requestRename(bot),
      rest: () => window.cfab.sessions.rest([bot.id]),
      end: () => requestEnd([bot])
    }
    void Promise.resolve(actions[action]()).catch((error: unknown) => console.error(`[bots] ${action} failed:`, error))
  }

  function dismiss(bots: readonly SessionInfo[]): void {
    void window.cfab.sessions.dismiss(bots.map(({ id }) => id)).catch((error: unknown) => console.error('[bots] dismissing failed:', error))
  }

  function rest(bots: readonly SessionInfo[]): void {
    void window.cfab.sessions.rest(bots.map(({ id }) => id)).catch((error: unknown) => console.error('[bots] setting to resting failed:', error))
  }

  function itemsOf(bot: SessionInfo): ReturnType<typeof botMenu> {
    return botMenu(bot).filter(({ key }) => key !== 'open' || open)
  }

  function openMenu(event: MouseEvent, bot: SessionInfo): void {
    event.preventDefault()
    if (itemsOf(bot).length > 0) setMenu({ x: event.clientX, y: event.clientY, bot })
  }

  const layer = (
    <>
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          items={itemsOf(menu.bot).map(({ key, label }) => ({ label, destructive: key === 'end', action: () => act(key, menu.bot) }))}
          onClose={() => setMenu(null)}
        />
      )}
      {dialog}
      {renameDialog}
      {workDialog}
    </>
  )
  return { ...reopening, isMenuOpen: menu !== null, openMenu, canOpen: (bot) => itemsOf(bot).some(({ key }) => key === 'open'), act, requestEnd, dismiss, rest, layer }
}
