import type { BotLink } from '../../shared/ipc'
import { entityOfLink } from '../../shared/bots/botWork'

/** Goes through main, so that it works in the windows without a workbench as well. */
export async function showWork(link: BotLink | undefined): Promise<void> {
  const work = entityOfLink(link)
  if (work) await window.cfab.windows.showWork(work)
}
