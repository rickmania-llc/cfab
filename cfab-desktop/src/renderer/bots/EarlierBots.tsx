import { useState } from 'react'
import type { EarlierBot, WorkRef } from '../../shared/ipc'
import { NO_EARLIER_BOTS, dayAndTime, earlierText, howItEnded, whyNoReopen } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import { Ticking } from './botClock'
import { WORKBENCH } from './openBot'
import { TIME_ZONE } from './tooltip'
import { useBotMenu } from './useBotMenu'
import { useEarlierBots } from './useEarlierBots'

const FACES = 3

/** The grey faces in the foot of a feature's card. */
export function EarlierFaces({ work }: { work: WorkRef }) {
  const earlier = useEarlierBots(work)
  if (!earlier || earlier.bots.length === 0) return null
  const { bots, hasMore } = earlier
  return (
    <span className="cfab-earlier-faces" title={bots.slice(0, 10).map(({ bot, did }) => `${bot.name}${did && `: ${did}`}`).join('\n')}>
      {bots.slice(0, FACES).map(({ bot }) => <BotFace key={bot.id} job={bot.job} look="ended" size={20} isHidden />)}
      {hasMore ? `More than ${earlierText(bots.length)}` : earlierText(bots.length, bots[0].did)}
    </span>
  )
}

/** The bots that were on this work before, which can go on. */
export function EarlierBots({ work, isOpen = false }: { work: WorkRef; isOpen?: boolean }) {
  const [page, setPage] = useState(0)
  const earlier = useEarlierBots(work, page)
  const menu = useBotMenu(WORKBENCH)
  if (!earlier) return null
  const { bots, hasMore } = earlier
  return (
    <details className="cfab-earlier" open={isOpen || undefined}>
      <summary>Earlier bots{bots.length > 0 && ` (${bots.length}${hasMore ? '+' : ''})`}</summary>
      {bots.length === 0 ? <p>{NO_EARLIER_BOTS}</p> : (
        <ul className="cfab-crew-rows">
          {bots.map((each) => <EarlierRow key={each.bot.id} earlier={each} menu={menu} />)}
        </ul>
      )}
      {hasMore && <button type="button" className="cfab-crew-button" onClick={() => setPage(page + 1)}>Show more</button>}
      {menu.layer}
    </details>
  )
}

function EarlierRow({ earlier: { bot, did, at, how }, menu }: { earlier: EarlierBot; menu: ReturnType<typeof useBotMenu> }) {
  const words = how === 'moved' ? 'went on to other work' : bot.ended ? howItEnded(bot.ended) : 'ended'
  return (
    <li className="cfab-crew-row" onContextMenu={(event) => menu.openMenu(event, bot)}>
      <span className="cfab-crew-row__face"><BotFace job={bot.job} look="ended" size={28} /></span>
      <span className="cfab-crew-row__name" title={bot.name}>{bot.name}</span>
      <span className="cfab-crew-row__work">{did}</span>
      <span className="cfab-crew-row__fact"><Ticking text={(now) => dayAndTime(at, now, TIME_ZONE)} /></span>
      <span className="cfab-crew-row__fact">{menu.reasons[bot.id] ?? words}</span>
      {how === 'moved' && bot.look !== 'ended' && bot.look !== 'stopped'
        ? <button type="button" className="cfab-crew-button" onClick={() => menu.act('open', bot)}>Open</button>
        : whyNoReopen(bot) === null
          ? <button type="button" className="cfab-crew-button" disabled={menu.isPending} onClick={() => menu.act('reopen', bot)}>Reopen</button>
          : <span className="cfab-crew-card__where">{whyNoReopen(bot)}</span>}
    </li>
  )
}
