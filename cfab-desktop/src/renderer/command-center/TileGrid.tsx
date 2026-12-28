import type { MouseEvent } from 'react'
import { MonitorPlay } from 'lucide-react'
import { EmptyState } from '../components/shared'
import type { SessionInfo } from '../../shared/ipc'
import { crewText } from '../../shared/bots/botText'
import { searchBots } from '../../shared/bots/botSearch'
import { wallOrder } from '../../shared/bots/crew'
import { useSessions } from '../bots/botsStore'
import { popOut, showBot, useOpenBotStore } from '../bots/openBotStore'
import { SessionTile } from './SessionTile'

export interface TileGridProps {
  query: string
  /** False while another page stands in front of it. */
  isPageShown: boolean
  onMenu: (event: MouseEvent, bot: SessionInfo) => void
  onEnd: (bots: readonly SessionInfo[]) => void
}

export function TileGrid({ query, isPageShown, onMenu, onEnd }: TileGridProps) {
  const bots = wallOrder(useSessions())
  const found = wallOrder(searchBots(bots, query))
  const openId = useOpenBotStore((state) => state.id)

  function handlePopOut(id: string): void {
    void popOut(id).catch((err: unknown) => console.error('[wall] pop-out failed:', err))
  }

  const text = crewText(bots, found, query)
  if (text) return <div className="cfab-cc-grid"><EmptyState icon={MonitorPlay} message={text} /></div>
  return (
    <div className="cfab-cc-grid">
      {found.map((bot) => (
        <div key={bot.id} className="cfab-cc-grid__cell">
          <SessionTile
            bot={bot}
            isPageShown={isPageShown && openId === null}
            isOpen={openId === bot.id}
            onOpen={showBot}
            onPopOut={handlePopOut}
            onMenu={onMenu}
            onEnd={(each) => onEnd([each])}
          />
        </div>
      ))}
    </div>
  )
}
