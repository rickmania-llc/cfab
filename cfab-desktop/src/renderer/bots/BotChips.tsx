import type { SessionInfo } from '../../shared/ipc'
import { lookWords, stripLabel } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import type { Work } from '../../shared/bots/botWork'
import { clickOnWork } from './botCardStore'
import { keepFromCard } from './keepFromCard'
import { openBot, WORKBENCH } from './openBot'
import { tooltipOf } from './tooltip'
import { useBotMenu } from './useBotMenu'

export interface BotChipsProps {
  bots: readonly SessionInfo[]
  /** A click shows the small card of the bot on this work; without it, the bot opens. */
  work?: Work
}

/** A chip with face, name and look for each bot on a piece of work. */
export function BotChips({ bots, work }: BotChipsProps) {
  return bots.length > 0 ? <Chips bots={bots} work={work} /> : null
}

function Chips({ bots, work }: BotChipsProps) {
  const menu = useBotMenu(WORKBENCH)
  return (
    <div className="cfab-bot-chips" onClick={keepFromCard} onKeyDown={keepFromCard} onContextMenu={keepFromCard}>
      {bots.map((bot) => (
        <button
          key={bot.id}
          type="button"
          className={`cfab-bot-chip${bot.need ? ' cfab-bot-chip--needs-you' : ''}`}
          title={tooltipOf(bot)}
          aria-label={stripLabel(bot)}
          data-bot-face={bot.id}
          onClick={(event) => (work ? clickOnWork(bot, work, event.currentTarget) : openBot(bot.id))}
          onContextMenu={(event) => menu.openMenu(event, bot)}
        >
          <BotFace job={bot.job} look={bot.look} need={bot.need} size={22} isHidden />
          <span className="cfab-bot-chip__name">{bot.name}</span>
          <span className="cfab-bot-chip__look">{lookWords(bot.look)}</span>
        </button>
      ))}
      {menu.layer}
    </div>
  )
}
