import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { AlertTriangle, Flag, Play, Route } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapListEntry } from '../../../shared/types/roadmap'
import { ContextMenu, type ContextMenuItem } from '../../components/shared'
import { cx } from '../../components/shared/classNames'
import { useRoadmapLaunch } from './useRoadmapLaunch'
import { BotFaces } from '../../bots/BotFaces'
import { useBotsOn } from '../planningSessions'
import '../planning.css'
import './roadmap.css'

export interface RoadmapRowProps {
  entry: RoadmapListEntry
  onOpenEntity: (ref: EntityRef) => void
}

export function RoadmapRow({ entry, onOpenEntity }: RoadmapRowProps) {
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const launch = useRoadmapLaunch()
  const bots = useBotsOn({ kind: 'roadmap', epic: entry.epic, roadmap: entry.slug })
  const open = (): void => onOpenEntity({ entityType: 'roadmap', ref: { epic: entry.epic, roadmap: entry.slug } })
  const archived = entry.valid && entry.status === 'archived'
  const openAsks = entry.valid ? entry.counts.open_asks : 0

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open', icon: Route, action: open },
    { label: 'Continue in planner', icon: Play, action: () => launch({ kind: 'continue', epic: entry.epic, slug: entry.slug }) }
  ]

  return (
    <div className="cfab-row-with-bots">
      <button
        type="button"
        className={cx('cfab-planning-row__leaf', archived && 'cfab-roadmap-row--archived')}
        title={entry.valid ? undefined : "Can't read this roadmap"}
        onClick={open}
        onContextMenu={handleContextMenu}
      >
        <Route size={12} className="cfab-planning-row__icon" aria-hidden="true" />
        <span className="cfab-planning-row__name">{entry.valid ? entry.name : entry.slug}</span>
        {!entry.valid && <AlertTriangle size={11} className="cfab-roadmap-warning" aria-label="Can't read this roadmap" />}
        {openAsks > 0 && (
          <span className="cfab-roadmap-card__asks" title={`${openAsks} waiting on you`}>
            <Flag size={10} aria-hidden="true" /> {openAsks}
          </span>
        )}
      </button>
      <BotFaces bots={bots} work={{ kind: 'roadmap', epic: entry.epic, roadmap: entry.slug }} />
      {menu && <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}
    </div>
  )
}

export default RoadmapRow
