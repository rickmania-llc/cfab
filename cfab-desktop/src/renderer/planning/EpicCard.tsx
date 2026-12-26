// EpicCard (RD d11-planning-panels R2 -- PORT, component-catalog §5.2;
// web-parity rework). Mirrors the web `EpicCard`: the WHOLE card is the
// click target (role="button", Enter-key support, hover border/shadow) and
// opens `epic-detail`; the footer "View →" is decorative text, not a
// button. Content model: header (Mountain + name + StatusBadge); progress
// block with the web's leading icons -- a Compass row (Quests x/y) and a
// Lightbulb row stacking Planned / conditional Dev FRDs / conditional
// Executed; up to 3 plain related-project pills + "+N more" (non-clickable,
// per the web -- the chip row is no longer EntityChips); and the
// RunningAgentIndicator in the footer. The value-change flash on watcher
// events (`useProgressFlash`) is the one desktop-only affordance kept.
import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { Compass, Lightbulb, Mountain, Upload } from 'lucide-react'
import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { ProgressBadge, StatusBadge } from '../components/shared'
import { cx } from '../components/shared/classNames'
import type { EpicRoadmapSummary } from '../../shared/roadmap/roadmapSummary'
import { RunningAgentIndicator } from './RunningAgentIndicator'
import { RoadmapBadge } from './roadmap/RoadmapBadge'
import './planning.css'
import './planningBoard.css'

export interface EpicCardProps {
  epic: EpicSummary
  runningCount: number
  roadmapSummary: EpicRoadmapSummary | null
  onOpenEntity: (ref: EntityRef) => void
  onExport: (epic: EpicSummary) => void
  canExport: boolean
}

const MAX_PROJECT_PILLS = 3

/**
 * A subtle value-change flash whenever any of the card's own progress
 * numbers change between renders (a fresh `useEpics()` read on a
 * `planning/*` watcher event, R7) -- no flash on first mount (the ref
 * seeds to the initial `epic`, so the first comparison is always a no-op).
 */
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

export function EpicCard({ epic, runningCount, roadmapSummary, onOpenEntity, onExport, canExport }: EpicCardProps) {
  const flash = useProgressFlash(epic)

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
        <RunningAgentIndicator count={runningCount} />
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default EpicCard
