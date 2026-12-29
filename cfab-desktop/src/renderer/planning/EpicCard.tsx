// The whole card opens the epic; the "View →" in its footer is only a label.
import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { Compass, Lightbulb, Mountain, Upload } from 'lucide-react'
import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { ProgressBadge, StatusBadge } from '../components/shared'
import { cx } from '../components/shared/classNames'
import type { EpicRoadmapSummary } from '../../shared/roadmap/roadmapSummary'
import { BotFaces } from '../bots/BotFaces'
import { useBotsOn } from './planningSessions'
import { RoadmapBadge } from './roadmap/RoadmapBadge'
import './planning.css'
import './planningBoard.css'

export interface EpicCardProps {
  epic: EpicSummary
  roadmapSummary: EpicRoadmapSummary | null
  onOpenEntity: (ref: EntityRef) => void
  onExport: (epic: EpicSummary) => void
  canExport: boolean
}

const MAX_PROJECT_PILLS = 3

/** Flashes the card when a re-read changes one of its completed counts; not on first mount. */
function useProgressFlash(epic: EpicSummary): boolean {
  const [flash, setFlash] = useState(false)
  const prevRef = useRef(epic)

  useEffect(() => {
    const prev = prevRef.current
    prevRef.current = epic
    const changed =
      prev.quest_complete !== epic.quest_complete ||
      prev.feature_complete !== epic.feature_complete ||
      prev.feature_executed !== epic.feature_executed ||
      prev.feature_dev_frd_executed !== epic.feature_dev_frd_executed
    if (!changed) return undefined

    setFlash(true)
    const timer = window.setTimeout(() => setFlash(false), 900)
    return () => window.clearTimeout(timer)
  }, [epic])

  return flash
}

export function EpicCard({ epic, roadmapSummary, onOpenEntity, onExport, canExport }: EpicCardProps) {
  const flash = useProgressFlash(epic)
  const bots = useBotsOn({ kind: 'epic', epic: epic.slug })

  function handleOpen(): void {
    onOpenEntity({ entityType: 'epic', ref: { epic: epic.slug } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
  }

  function handleExportClick(event: MouseEvent): void {
    event.stopPropagation()
    onExport(epic)
  }

  // The card itself opens on Enter, so the button's own keys must not reach it.
  function handleExportKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
  }

  const projectPills = epic.related_projects.slice(0, MAX_PROJECT_PILLS)
  const moreProjects = epic.related_projects.length - projectPills.length

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={handleOpen}
      onKeyDown={handleKeyDown}
      className={cx('cfab-epic-card', flash && 'cfab-epic-card--flash')}
    >
      <div className="cfab-epic-card__header">
        <Mountain size={16} className="cfab-epic-card__icon" aria-hidden="true" />
        <span className="cfab-epic-card__name">{epic.name}</span>
        <StatusBadge status={epic.status} type="epic" />
        <button
          type="button"
          className="cfab-epic-card__export"
          aria-label="Export epic…"
          title={canExport ? 'Export epic…' : 'Export needs a newer cfab'}
          disabled={!canExport}
          onClick={handleExportClick}
          onKeyDown={handleExportKeyDown}
        >
          <Upload size={13} />
        </button>
      </div>

      <div className="cfab-epic-card__progress-row">
        <Compass size={14} className="cfab-epic-card__row-icon" aria-hidden="true" />
        <ProgressBadge current={epic.quest_complete} total={epic.quest_count} label="Quests" />
      </div>
      <div className="cfab-epic-card__progress-row">
        <Lightbulb size={14} className="cfab-epic-card__row-icon" aria-hidden="true" />
        <div className="cfab-epic-card__progress-stack">
          <ProgressBadge current={epic.feature_complete} total={epic.feature_count} label="Planned" />
          {epic.feature_dev_frd > 0 && (
            <ProgressBadge
              current={epic.feature_dev_frd_executed}
              total={epic.feature_dev_frd}
              label="Dev FRDs"
              variant="dev_frd"
            />
          )}
          {epic.feature_executed > 0 && (
            <ProgressBadge current={epic.feature_executed} total={epic.feature_count} label="Executed" variant="executed" />
          )}
        </div>
      </div>

      {projectPills.length > 0 && (
        <div className="cfab-epic-card__chips">
          {projectPills.map((projectId) => (
            <span key={projectId} className="cfab-planning-pill">
              {projectId}
            </span>
          ))}
          {moreProjects > 0 && <span className="cfab-planning-pill cfab-planning-pill--more">+{moreProjects} more</span>}
        </div>
      )}

      <div className="cfab-epic-card__footer">
        {roadmapSummary && <RoadmapBadge epicSlug={epic.slug} summary={roadmapSummary} onOpenEntity={onOpenEntity} />}
        <BotFaces bots={bots} work={{ kind: 'epic', epic: epic.slug }} />
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default EpicCard
