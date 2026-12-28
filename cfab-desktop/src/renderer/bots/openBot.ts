import { placeOfClick } from '../../shared/bots/botStatus'
import { useTerminalStore } from '../terminal/terminalStore'
import { openBotsPage } from '../workbench/openEntity'
import { useBotsStore } from './botsStore'

/** Shows a session in the drawer, or in Crew when there is no terminal to show. */
export function openBot(id: string): void {
  const bot = useBotsStore.getState().sessions.find((session) => session.id === id)
  if (bot && placeOfClick(bot) === 'crew') openBotsPage('crew', id)
  else useTerminalStore.getState().openInDrawer(id)
}
