// The faces of the bots on a piece of work. They stand beside a row's button, never in it, and may stand on a card.
import type { SessionInfo } from '../../shared/ipc'
import { stripLabel } from '../../shared/bots/botText'
import { facesOf, type Work } from '../../shared/bots/botWork'
import { BotFace } from './BotFace'
import { clickOnWork } from './botCardStore'
import { keepFromCard } from './keepFromCard'
import { openBot, WORKBENCH } from './openBot'
import { tooltipOf } from './tooltip'
import { useBotMenu } from './useBotMenu'

export interface BotFacesProps {
  bots: readonly SessionInfo[]
  size?: number
  most?: number
  /** A click shows the small card of the bot on this work; without it, the bot opens. */
  work?: Work
}

export function BotFaces(props: BotFacesProps) {
  return props.bots.length > 0 ? <Faces {...props} /> : null
}

function Faces({ bots, size = 22, most = 3, work }: BotFacesProps) {
  const menu = useBotMenu(WORKBENCH)
  const { faces, more } = facesOf(bots, most)
  return (
    <span className="cfab-bot-faces" onClick={keepFromCard} onKeyDown={keepFromCard} onContextMenu={keepFromCard}>
      {faces.map((bot) => (
        <button
          key={bot.id}
          type="button"
          className="cfab-bot-faces__bot"
          title={tooltipOf(bot)}
          aria-label={stripLabel(bot)}
          data-bot-face={bot.id}
          onClick={(event) => (work ? clickOnWork(bot, work, event.currentTarget) : openBot(bot.id))}
          onContextMenu={(event) => menu.openMenu(event, bot)}
        >
          <BotFace job={bot.job} look={bot.look} need={bot.need} size={size} isHidden />
        </button>
      ))}
      {more && <span className="cfab-bot-faces__more" title={bots.slice(most).map(({ name }) => name).join(', ')}>{more}</span>}
      {menu.layer}
    </span>
  )
}
