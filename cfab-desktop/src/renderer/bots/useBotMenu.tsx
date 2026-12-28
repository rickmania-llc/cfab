// The menu of a bot, the same wherever its face stands, with the question before an end.
import { useState, type MouseEvent, type ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { botMenu, type BotAction } from '../../shared/bots/crew'
import { ContextMenu } from '../components/shared'
import { showWork } from './showWork'
import { useEndBots } from './useEndBots'
import { useRenameBot } from './useRenameBot'
import { useReopen, type Reopen } from './useReopen'

/** Where the menu can lead, passed in because only one of the windows has a workbench. What is missing is not offered. */
export interface BotPlaces {
  open?: (id: string) => void
  openOnWall?: (id: string) => void
}

export interface BotMenuOptions extends BotPlaces {
  /** Asks in the page's own dialog, for a page that takes Escape before a dialog can. */
  onEnd?: (bot: SessionInfo) => void
}

export interface BotMenu extends Reopen {
  openMenu: (event: MouseEvent, bot: SessionInfo) => void
  act: (action: BotAction, bot: SessionInfo) => void
  requestEnd: (bots: readonly SessionInfo[]) => void
  dismiss: (bots: readonly SessionInfo[]) => void
  /** The menu and the dialog, to be put once into the page. */
  layer: ReactNode
}

export function useBotMenu({ open, openOnWall, onEnd }: BotMenuOptions): BotMenu {
  const [menu, setMenu] = useState<{ x: number; y: number; bot: SessionInfo } | null>(null)
  const { requestEnd, dialog } = useEndBots()
  const { requestRename, dialog: renameDialog } = useRenameBot()
  const reopening = useReopen()

  async function reopenAndShow(bot: SessionInfo): Promise<void> {
    const [running] = await reopening.reopen([bot.id])
    if (running) (open ?? openOnWall)?.(running.id)
  }

  function act(action: BotAction, bot: SessionInfo): void {
    const actions: Record<BotAction, () => unknown> = {
      open: () => open?.(bot.id),
      wall: () => openOnWall?.(bot.id),
      'pop-out': () => window.cfab.windows.openTerminalWindow(bot.id),
      reopen: () => reopenAndShow(bot),
      work: () => showWork(bot.link),
      rename: () => requestRename(bot),
      rest: () => window.cfab.sessions.rest(bot.id),
      end: () => (onEnd ? onEnd(bot) : requestEnd([bot]))
    }
    void Promise.resolve(actions[action]()).catch((error: unknown) => console.error(`[bots] ${action} failed:`, error))
  }

  function dismiss(bots: readonly SessionInfo[]): void {
    void window.cfab.sessions.dismiss(bots.map(({ id }) => id)).catch((error: unknown) => console.error('[bots] dismissing failed:', error))
  }

  function itemsOf(bot: SessionInfo): ReturnType<typeof botMenu> {
    return botMenu(bot).filter(({ key }) => (key !== 'open' || open) && (key !== 'wall' || openOnWall))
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
    </>
  )
  return { ...reopening, openMenu, act, requestEnd, dismiss, layer }
}
