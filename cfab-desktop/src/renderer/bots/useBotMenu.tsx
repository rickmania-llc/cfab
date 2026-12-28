// The menu of a bot, the same wherever its face stands, with the question before an end.
import { useState, type MouseEvent, type ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { botMenu, type BotAction } from '../../shared/bots/crew'
import { entityOfLink } from '../../shared/bots/botWork'
import { ContextMenu } from '../components/shared'
import { openEntity } from '../workbench/openEntity'
import { openBot } from './openBot'
import { useEndBots } from './useEndBots'
import { useRenameBot } from './useRenameBot'
import { useReopen, type Reopen } from './useReopen'

export interface BotMenu extends Reopen {
  openMenu: (event: MouseEvent, bot: SessionInfo) => void
  act: (action: BotAction, bot: SessionInfo) => void
  requestEnd: (bots: readonly SessionInfo[]) => void
  dismiss: (bots: readonly SessionInfo[]) => void
  /** The menu and the dialog, to be put once into the page. */
  layer: ReactNode
}

export function useBotMenu(): BotMenu {
  const [menu, setMenu] = useState<{ x: number; y: number; bot: SessionInfo } | null>(null)
  const { requestEnd, dialog } = useEndBots()
  const { requestRename, dialog: renameDialog } = useRenameBot()
  const reopening = useReopen()

  function goToWork(bot: SessionInfo): void {
    const work = entityOfLink(bot.link)
    if (work) openEntity(work)
  }

  async function reopenAndShow(bot: SessionInfo): Promise<void> {
    const [running] = await reopening.reopen([bot.id])
    if (running) openBot(running.id)
  }

  function act(action: BotAction, bot: SessionInfo): void {
    const actions: Record<BotAction, () => unknown> = {
      open: () => openBot(bot.id),
      wall: () => window.cfab.windows.openCommandCenter(bot.id),
      'pop-out': () => window.cfab.windows.openTerminalWindow(bot.id),
      reopen: () => reopenAndShow(bot),
      work: () => goToWork(bot),
      rename: () => requestRename(bot),
      rest: () => window.cfab.sessions.rest(bot.id),
      end: () => requestEnd([bot])
    }
    void Promise.resolve(actions[action]()).catch((error: unknown) => console.error(`[bots] ${action} failed:`, error))
  }

  function dismiss(bots: readonly SessionInfo[]): void {
    void window.cfab.sessions.dismiss(bots.map(({ id }) => id)).catch((error: unknown) => console.error('[bots] dismissing failed:', error))
  }

  function openMenu(event: MouseEvent, bot: SessionInfo): void {
    event.preventDefault()
    if (botMenu(bot).length > 0) setMenu({ x: event.clientX, y: event.clientY, bot })
  }

  const layer = (
    <>
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          items={botMenu(menu.bot).map(({ key, label }) => ({ label, destructive: key === 'end', action: () => act(key, menu.bot) }))}
          onClose={() => setMenu(null)}
        />
      )}
      {dialog}
      {renameDialog}
    </>
  )
  return { ...reopening, openMenu, act, requestEnd, dismiss, layer }
}
