import { entityOfLink } from '../../shared/bots/botWork'
import { placeOfClick } from '../../shared/bots/botStatus'
import { useCommandCenterStore } from '../command-center/commandCenterStore'
import { useTerminalStore } from '../terminal/terminalStore'
import { openBotsPage, openEntity } from '../workbench/openEntity'
import { useBotsStore } from './botsStore'
import type { BotPlaces } from './useBotMenu'

/** Shows a session in the drawer, or in Crew when there is no terminal to show. */
export function openBot(id: string): void {
  const bot = useBotsStore.getState().sessions.find((session) => session.id === id)
  if (bot && placeOfClick(bot) === 'crew') openBotsPage('crew', id)
  else useTerminalStore.getState().openInDrawer(id)
}

/** The drawer goes, or the bot would be shown twice in one window. */
export function openOnWall(id: string): void {
  useTerminalStore.getState().closeDrawer()
  useCommandCenterStore.getState().zoomSession(id)
  openBotsPage('wall')
}

export function showBelow(id: string): void {
  useCommandCenterStore.getState().closeZoom()
  openBot(id)
}

export const WORKBENCH: BotPlaces = {
  open: openBot,
  openOnWall,
  goToWork: ({ link }) => {
    const work = entityOfLink(link)
    if (work) openEntity(work)
  }
}
