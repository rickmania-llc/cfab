// FeatureCard (RD d11-planning-panels R4/R6, component-catalog §5.6;
// web-parity rework). Mirrors the web `FeatureCard`: the WHOLE card opens
// `feature-detail` (role="button", Enter-key support); header = yellow
// Lightbulb + name + purple size pill + StatusBadge ("Planned" for
// complete); progress rows with the web's leading icons (Compass/FileText/
// ListChecks, parsed from `FeatureSummary`'s pre-formatted "x/y" strings);
// the first 2 quest slugs as plain pills -- green-tinted when that ref is
// complete -- then "+N more" (non-clickable, per the web); and a footer
// whose "+ RDs"/"+ Plans" staged-terminal actions appear only while the
// feature is still plannable (hidden once complete/executed, and for
// dev_frd). The footer "View →" is decorative; inner buttons
// stopPropagation. Self-fetches via `useFeature` for `size`/`quest_refs`.
import type { KeyboardEvent, MouseEvent } from 'react'
import { Compass, FileText, Lightbulb, ListChecks, Plus } from 'lucide-react'
import type { FeatureSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { ProgressBadge, StatusBadge, toastCliError } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useFeature } from './hooks/usePlanning'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import './planning.css'
import './epicDetail.css'

export interface FeatureCardProps {
  epicSlug: string
  feature: FeatureSummary
  onOpenEntity: (ref: EntityRef) => void
}

const MAX_QUEST_PILLS = 2

function parseProgress(value: string | undefined): { current: number; total: number } | null {
  if (!value) return null
  const match = /^(\d+)\s*\/\s*(\d+)$/.exec(value.trim())
  if (!match) return null
  return { current: Number(match[1]), total: Number(match[2]) }
}

export function FeatureCard({ epicSlug, feature, onOpenEntity }: FeatureCardProps) {
  const { data: detail } = useFeature(epicSlug, feature.slug)
  const openTerminal = useOpenTerminal()
  const isDevFrd = feature.type === 'dev_frd'
  const isPlannable = !isDevFrd && feature.status !== 'complete' && feature.status !== 'executed'

  const questProgress = parseProgress(feature.quest_progress)
  const rdProgress = parseProgress(feature.rd_progress)
  const planProgress = parseProgress(feature.plan_progress)

  const questRefs = detail?.quest_refs ?? []
  const questPills = questRefs.slice(0, MAX_QUEST_PILLS)
  const moreQuests = questRefs.length - questPills.length

  function handleOpen(): void {
    onOpenEntity({ entityType: 'feature', ref: { epic: epicSlug, feature: feature.slug } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
  }

  function handleCreateRDs(event: MouseEvent): void {
    event.stopPropagation()
    void openTerminal({
      agentType: 'planner',
      attachment: { type: 'feature', ref: `${epicSlug}/${feature.slug}` },
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create rds for feature: ${feature.slug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) }))
  }

  function handleCreatePlans(event: MouseEvent): void {
    event.stopPropagation()
    void openTerminal({
      agentType: 'planner',
      attachment: { type: 'feature', ref: `${epicSlug}/${feature.slug}` },
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create plans for feature: ${feature.slug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) }))
  }

  return (
    <div role="button" tabIndex={0} onClick={handleOpen} onKeyDown={handleKeyDown} className="cfab-feature-card">
      <div className="cfab-feature-card__header">
        <Lightbulb size={15} className="cfab-feature-card__icon" aria-hidden="true" />
        <span className="cfab-feature-card__name">{feature.name}</span>
        {!isDevFrd && detail?.size && (
          <span className="cfab-planning-pill cfab-planning-pill--purple">{detail.size}</span>
        )}
        <StatusBadge status={feature.status} type="feature" />
      </div>

      {!isDevFrd && (questProgress || rdProgress || planProgress) && (
        <div className="cfab-feature-card__progress-stack">
          {questProgress && (
            <div className="cfab-feature-card__progress-row">
              <Compass size={13} className="cfab-feature-card__row-icon" aria-hidden="true" />
              <ProgressBadge current={questProgress.current} total={questProgress.total} label="Quests" />
            </div>
          )}
          {rdProgress && (
            <div className="cfab-feature-card__progress-row">
              <FileText size={13} className="cfab-feature-card__row-icon" aria-hidden="true" />
              <ProgressBadge current={rdProgress.current} total={rdProgress.total} label="RDs" />
            </div>
          )}
          {planProgress && (
            <div className="cfab-feature-card__progress-row">
              <ListChecks size={13} className="cfab-feature-card__row-icon" aria-hidden="true" />
              <ProgressBadge current={planProgress.current} total={planProgress.total} label="Plans" />
            </div>
          )}
        </div>
      )}

      {!isDevFrd && questPills.length > 0 && (
        <div className="cfab-feature-card__quest-pills">
          {questPills.map((questRef) => (
            <span
              key={questRef.slug}
              className={cx('cfab-planning-pill', questRef.status === 'complete' && 'cfab-planning-pill--green')}
            >
              {questRef.slug}
            </span>
          ))}
          {moreQuests > 0 && <span className="cfab-planning-pill cfab-planning-pill--more">+{moreQuests} more</span>}
        </div>
      )}

      <div className="cfab-feature-card__footer">
        <div className="cfab-feature-card__footer-actions">
          {isPlannable && (
            <>
              <button type="button" className="cfab-feature-card__plan-action" onClick={handleCreateRDs}>
                <Plus size={12} aria-hidden="true" /> RDs
              </button>
              <button type="button" className="cfab-feature-card__plan-action" onClick={handleCreatePlans}>
                <Plus size={12} aria-hidden="true" /> Plans
              </button>
            </>
          )}
        </div>
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default FeatureCard
