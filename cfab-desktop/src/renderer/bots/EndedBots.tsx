import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { dayAndTime, howItEnded, whyNoReopen } from '../../shared/bots/botText'
import { endedPage, tableLook } from '../../shared/bots/crew'
import { searchBots } from '../../shared/bots/botSearch'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { Ticking } from './botClock'
import { TIME_ZONE } from './tooltip'
import { useEndedBots } from './crewData'
import type { BotMenu } from './useBotMenu'

export interface EndedBotsProps {
  query: string
  menu: BotMenu
  onBack: () => void
}

export function EndedBots({ query, menu, onBack }: EndedBotsProps) {
  const [pages, setPages] = useState(1)
  const ended = useEndedBots()
  const found = searchBots(ended ?? [], query)
  const { bots, hasMore } = endedPage(found, pages)
  return (
    <div className="cfab-crew">
      <p className="cfab-ended__path">
        <button type="button" className="cfab-crew-link" onClick={onBack}>Crew</button> / <strong>Ended bots</strong>
        <span className="cfab-ended__hint">Reopening brings the conversation back, in the same folder and on the same work.</span>
      </p>
      {ended && found.length === 0 && (
        <p className="cfab-crew__empty">{ended.length === 0 ? 'No bot has ended yet.' : `No bot fits "${query.trim()}".`}</p>
      )}
      {bots.length > 0 && (
        <table className="cfab-ended">
          <thead><tr><th>Bot</th><th>Work</th><th>Ended</th><th>How it ended</th><th aria-label="Actions" /></tr></thead>
          <tbody>{bots.map((bot) => <EndedRow key={bot.id} bot={bot} menu={menu} />)}</tbody>
        </table>
      )}
      {hasMore && <button type="button" className="cfab-crew-button" onClick={() => setPages(pages + 1)}>Show more</button>}
    </div>
  )
}

function EndedRow({ bot, menu }: { bot: SessionInfo; menu: BotMenu }) {
  const look = tableLook(bot)
  return (
    <tr onContextMenu={(event) => menu.openMenu(event, bot)}>
      <td><span className="cfab-ended__bot"><BotFace job={bot.job} look={look} size={30} /> <strong>{bot.name}</strong></span></td>
      <td><BotWork bot={bot} onChange={() => menu.act('change-work', bot)} /></td>
      <td>{bot.ended && <Ticking text={(now) => dayAndTime(bot.ended?.at ?? now, now, TIME_ZONE)} />}</td>
      <td className={look === 'stopped' ? 'cfab-ended__unexpected' : undefined}>{menu.reasons[bot.id] ?? (bot.ended && howItEnded(bot.ended))}</td>
      <td className="cfab-ended__action">
        {whyNoReopen(bot) === null
          ? (
            <button type="button" className="cfab-crew-button" disabled={menu.isPending} onClick={() => menu.act('reopen', bot)}>
              <RotateCcw size={12} /> Reopen
            </button>
          )
          : <span className="cfab-crew-card__where">{whyNoReopen(bot)}</span>}
      </td>
    </tr>
  )
}
