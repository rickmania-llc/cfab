import { placeOfClick } from '../../shared/bots/botStatus'
import { openBotsPage } from '../workbench/openEntity'
import { useBotsStore } from './botsStore'
import { showBot, tellOpenBot, useOpenBotStore } from './openBotStore'
import type { BotPlaces } from './useBotMenu'

/** Whether only its card in Crew can be shown. One that is not in the list yet has a terminal. */
function isOnlyInCrew(id: string): boolean {
  const bot = useBotsStore.getState().sessions.find((session) => session.id === id)
  return bot !== undefined && placeOfClick(bot) === 'crew'
}

/** The one way to a bot in the workbench: its terminal over the pages, or its card in Crew when there is none. */
export function openBot(id: string): void {
  if (isOnlyInCrew(id)) openBotsPage('crew', id)
  else showBot(id)
}

/** A click in the right bar, which goes back when the bot is the open one, also when it has stopped meanwhile. */
export function clickFace(id: string): void {
  if (useOpenBotStore.getState().id !== id && isOnlyInCrew(id)) openBotsPage('crew', id)
  else tellOpenBot({ what: 'face', id })
}

export const WORKBENCH: BotPlaces = { open: openBot }
