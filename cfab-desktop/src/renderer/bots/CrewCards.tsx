import type { SessionInfo } from '../../shared/ipc'
import { CONVERSATION_UNKNOWN, canRest, duration, needCard, stoppedReason, whereText, workingLine } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { RunBars } from './RunBars'
import { Ticking } from './botClock'
import { tooltipOf } from './tooltip'
import type { BotMenu } from './useBotMenu'

export interface BotCardProps {
  bot: SessionInfo
  menu: BotMenu
}

export function NeedsYouCard({ bot, menu }: BotCardProps) {
  if (!bot.need) return null
  const { headline, line } = needCard(bot.need)
  const isStopped = bot.need === 'stopped-unexpectedly'
  return (
    <article data-bot={bot.id} tabIndex={-1} className="cfab-crew-card cfab-crew-card--needs-you" aria-label={`${bot.name}: ${headline}`} onContextMenu={(event) => menu.openMenu(event, bot)}>
      <span className="cfab-crew-card__face" title={tooltipOf(bot)}>
        <BotFace job={bot.job} look={bot.look} need={bot.need} size={68} />
      </span>
      <div className="cfab-crew-card__body">
        <header className="cfab-crew-card__head">
          <h3 className="cfab-crew-card__name">{bot.name}</h3>
          <span className="cfab-crew-card__since"><Ticking text={(now) => duration(now - bot.since)} /></span>
        </header>
        <BotWork bot={bot} />
        <p className="cfab-crew-card__headline">{headline}</p>
        <p className="cfab-crew-card__line">{menu.reasons[bot.id] ?? (isStopped ? stoppedReason(bot) : line)}</p>
        <div className="cfab-crew-card__actions">
          {isStopped
            ? bot.canReopen && (
              <button type="button" className="cfab-crew-button cfab-crew-button--needs-you" disabled={menu.isPending} onClick={() => menu.act('reopen', bot)}>Reopen</button>
            )
            : <button type="button" className="cfab-crew-button cfab-crew-button--needs-you" onClick={() => menu.act('open', bot)}>Open</button>}
          {isStopped && <button type="button" className="cfab-crew-button" onClick={() => menu.dismiss([bot])}>Dismiss</button>}
          {isStopped && !bot.canReopen && <span className="cfab-crew-card__where">{CONVERSATION_UNKNOWN}</span>}
          {canRest(bot.need) && <button type="button" className="cfab-crew-button" onClick={() => menu.act('rest', bot)}>Set to resting</button>}
          {!isStopped && <span className="cfab-crew-card__where">{whereText(bot)}</span>}
        </div>
      </div>
    </article>
  )
}

export function WorkingCard({ bot, menu }: BotCardProps) {
  return (
    <article data-bot={bot.id} tabIndex={-1} className="cfab-crew-card cfab-crew-card--working" aria-label={bot.name} onContextMenu={(event) => menu.openMenu(event, bot)}>
      <header className="cfab-crew-card__top">
        <span className="cfab-crew-card__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} size={50} /></span>
        <div className="cfab-crew-card__title">
          <h3 className="cfab-crew-card__name">{bot.name}</h3>
          <BotWork bot={bot} />
        </div>
        <button type="button" className="cfab-crew-button" onClick={() => menu.act('open', bot)}>Open</button>
      </header>
      {bot.run?.status === 'running' && <RunBars run={bot.run} />}
      {bot.doing && <p className="cfab-crew-card__line">{bot.doing}</p>}
      <p className="cfab-crew-card__where"><Ticking text={(now) => workingLine(bot, now)} /></p>
    </article>
  )
}
