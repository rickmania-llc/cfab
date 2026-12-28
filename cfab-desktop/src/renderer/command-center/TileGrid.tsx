import type { MouseEvent } from 'react'
import { MonitorPlay } from 'lucide-react'
import { EmptyState } from '../components/shared'
import type { SessionInfo } from '../../shared/ipc'
import { crewText } from '../../shared/bots/botText'
import { searchBots } from '../../shared/bots/botSearch'
import { wallOrder } from '../../shared/bots/crew'
import { useSessions } from '../bots/botsStore'
import { useTerminalStore } from '../terminal/terminalStore'
import { useCommandCenterStore } from './commandCenterStore'
import { SessionTile } from './SessionTile'

export interface TileGridProps {
  query: string
  isPageShown: boolean
  openBelow: string | null
  onMenu: (event: MouseEvent, bot: SessionInfo) => void
  onEnd: (bots: readonly SessionInfo[]) => void
}

export function TileGrid({ query, isPageShown, openBelow, onMenu, onEnd }: TileGridProps) {
  const bots = wallOrder(useSessions())
  const found = wallOrder(searchBots(bots, query))
  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)

  /** The drawer goes, or the bot would be shown twice in one window. */
  function handleZoom(id: string): void {
    if (openBelow === id) useTerminalStore.getState().closeDrawer()
    zoomSession(id)
  }

  function handlePopOut(id: string): void {
    void window.cfab.windows.openTerminalWindow(id).catch((err: unknown) => console.error('[wall] pop-out failed:', err))
  }

  const text = crewText(bots, found, query)
  if (text) return <div className="cfab-cc-grid"><EmptyState icon={MonitorPlay} message={text} /></div>
  return (
    <div className="cfab-cc-grid">
      {found.map((bot) => (
        <div key={bot.id} className="cfab-cc-grid__cell">
          <SessionTile
            bot={bot}
            isPageShown={isPageShown}
            isZoomed={zoomedSessionId === bot.id}
            isOpenBelow={openBelow === bot.id}
            onZoom={handleZoom}
            onPopOut={handlePopOut}
            onMenu={onMenu}
            onEnd={(each) => onEnd([each])}
          />
        </div>
      ))}
    </div>
  )
}
