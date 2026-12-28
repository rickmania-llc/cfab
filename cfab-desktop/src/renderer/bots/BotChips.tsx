import type { SessionInfo } from '../../shared/ipc'
import { lookWords, stripLabel } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import { keepFromCard } from './keepFromCard'
import { openBot, WORKBENCH } from './openBot'
import { tooltipOf } from './tooltip'
import { useBotMenu } from './useBotMenu'

/** A chip with face, name and look for each bot on a piece of work. */
export function BotChips({ bots }: { bots: readonly SessionInfo[] }) {
  return bots.length > 0 ? <Chips bots={bots} /> : null
}

function Chips({ bots }: { bots: readonly SessionInfo[] }) {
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
          onClick={() => openBot(bot.id)}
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
