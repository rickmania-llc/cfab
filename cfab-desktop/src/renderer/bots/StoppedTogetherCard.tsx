import type { StoppedCard } from '../../shared/bots/stoppedTogether'
import { cardOf } from '../../shared/bots/botCard'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { ResumeRun } from './PausedRun'
import { tooltipOf } from './tooltip'
import type { BotMenu } from './useBotMenu'

/** Several bots that one thing brought down. */
export function StoppedTogetherCard({ card: { title, reason, bots }, menu }: { card: StoppedCard; menu: BotMenu }) {
  const reopenable = bots.filter(({ canReopen }) => canReopen)
  return (
    <article className="cfab-crew-card cfab-crew-card--needs-you cfab-crew-card--shared" aria-label={title}>
      <h3 className="cfab-crew-card__name">{title}</h3>
      <p className="cfab-crew-card__line">{reason}</p>
      <ul className="cfab-crew-rows">
        {bots.map((bot) => (
          <li key={bot.id} data-bot={bot.id} tabIndex={-1} className="cfab-crew-card__bot" onContextMenu={(event) => menu.openMenu(event, bot)}>
            <span className="cfab-crew-row__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} need={bot.need} size={34} /></span>
            <span className="cfab-crew-card__who">
              <span className="cfab-crew-card__bot-name" title={bot.name}>{bot.name}</span>
              <span className="cfab-crew-card__work">{menu.reasons[bot.id] ?? <BotWork bot={bot} onChange={() => menu.act('change-work', bot)} />}</span>
            </span>
            {bot.canReopen && (
              <button type="button" className="cfab-crew-button" disabled={menu.isPending} onClick={() => menu.act('reopen', bot)}>Reopen</button>
            )}
            {cardOf(bot)?.buttons.includes('resume-run') && <ResumeRun bot={bot} label="Resume its run" />}
          </li>
        ))}
      </ul>
      <div className="cfab-crew-card__actions">
        {reopenable.length > 0 && (
          <button
            type="button"
            className="cfab-crew-button cfab-crew-button--needs-you"
            disabled={menu.isPending}
            onClick={() => void menu.reopen(reopenable.map(({ id }) => id))}
          >
            Reopen all
          </button>
        )}
        <button type="button" className="cfab-crew-button" onClick={() => menu.dismiss(bots)}>Dismiss</button>
      </div>
    </article>
  )
}
