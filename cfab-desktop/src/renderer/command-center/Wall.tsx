// The Wall, in the workbench and in a window of its own. It fills its parent, and a zoomed bot covers no more than that.
import type { MouseEvent } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { TileGrid } from './TileGrid'
import { ZoomedSessionView } from './ZoomedSessionView'
import './command-center.css'

export interface WallProps {
  query: string
  /** False while another page stands in front of it. */
  isPageShown: boolean
  /** The bot in the drawer of the same window. */
  openBelow?: string | null
  onShowBelow?: (id: string) => void
  onMenu: (event: MouseEvent, bot: SessionInfo) => void
  onEnd: (bots: readonly SessionInfo[]) => void
}

export function Wall({ query, isPageShown, openBelow = null, onShowBelow, onMenu, onEnd }: WallProps) {
  return (
    <div className="cfab-wall">
      <TileGrid query={query} isPageShown={isPageShown} openBelow={openBelow} onMenu={onMenu} onEnd={onEnd} />
      <ZoomedSessionView isPageShown={isPageShown} onShowBelow={onShowBelow} />
    </div>
  )
}
