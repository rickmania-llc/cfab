// Each card reads its full feature for `size` and `quest_refs`, which the summary lacks.
import type { KeyboardEvent } from 'react'
import { Compass, FileText, Lightbulb, ListChecks } from 'lucide-react'
import type { FeatureSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { ProgressBadge, StatusBadge } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { FeatureBots } from './FeatureBots'
import { useFeature } from './hooks/usePlanning'
import { botsOnCard } from '../../shared/bots/botWork'
import { BotFaces } from '../bots/BotFaces'
import { EarlierFaces } from '../bots/EarlierBots'
import { useBotsOn } from './planningSessions'
import { NextStepButton } from '../bots/NextStepButton'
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
  const isDevFrd = feature.type === 'dev_frd'

  const questProgress = parseProgress(feature.quest_progress)
  const rdProgress = parseProgress(feature.rd_progress)
  const planProgress = parseProgress(feature.plan_progress)

  const work = { kind: 'feature' as const, epic: epicSlug, feature: feature.slug }
  const bots = useBotsOn(work)
  const hasRows = !isDevFrd && rdProgress !== null && planProgress !== null
  const { rds, plans } = botsOnCard(hasRows ? bots : [])

  const questRefs = detail?.quest_refs ?? []
  const questPills = questRefs.slice(0, MAX_QUEST_PILLS)
  const moreQuests = questRefs.length - questPills.length

  function handleOpen(): void {
    onOpenEntity({ entityType: 'feature', ref: { epic: epicSlug, feature: feature.slug } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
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
              <BotFaces bots={rds} work={work} />
            </div>
          )}
          {planProgress && (
            <div className="cfab-feature-card__progress-row">
              <ListChecks size={13} className="cfab-feature-card__row-icon" aria-hidden="true" />
              <ProgressBadge current={planProgress.current} total={planProgress.total} label="Plans" />
              <BotFaces bots={plans} work={work} />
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

      <div className="cfab-feature-card__bots">
        <FeatureBots epicSlug={epicSlug} feature={detail ?? { ...feature, plans: [], factory_runs: [] }} hasRows={hasRows} />
        <EarlierFaces work={work} />
      </div>

      <div className="cfab-feature-card__footer">
        <div className="cfab-feature-card__footer-actions">
          <NextStepButton epic={epicSlug} feature={detail} className="cfab-feature-card__plan-action" />
        </div>
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default FeatureCard
