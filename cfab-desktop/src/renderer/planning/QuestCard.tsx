// Each card reads its full quest for `shard_map`, which the summary lacks.
import type { KeyboardEvent, MouseEvent } from 'react'
import { Compass, Eye, FileSearch } from 'lucide-react'
import type { QuestSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { ProgressBadge, StatusBadge, toastCliError } from '../components/shared'
import { useQuest } from './hooks/usePlanning'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import './planning.css'
import './epicDetail.css'

export interface QuestCardProps {
  epicSlug: string
  quest: QuestSummary
  onOpenEntity: (ref: EntityRef) => void
}

export function QuestCard({ epicSlug, quest, onOpenEntity }: QuestCardProps) {
  const { data: detail } = useQuest(epicSlug, quest.slug)
  const openTerminal = useOpenTerminal()

  const shardMap = detail?.shard_map ?? []
  const shardsComplete = shardMap.filter((shard) => shard.status === 'complete').length

  function handleOpen(): void {
    onOpenEntity({ entityType: 'quest', ref: { epic: epicSlug, quest: quest.slug } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
  }

  function handleViewGrail(event: MouseEvent): void {
    event.stopPropagation()
    onOpenEntity({ entityType: 'grail', ref: { epic: epicSlug, quest: quest.slug } })
  }

  function handleResearch(event: MouseEvent): void {
    event.stopPropagation()
    void openTerminal({
      agentType: 'planner',
      attachment: { type: 'quest', ref: `${epicSlug}/${quest.slug}` },
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` research quest: ${quest.slug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) }))
  }

  return (
    <div role="button" tabIndex={0} onClick={handleOpen} onKeyDown={handleKeyDown} className="cfab-quest-card">
      <div className="cfab-quest-card__header">
        <Compass size={15} className="cfab-quest-card__icon" aria-hidden="true" />
        <span className="cfab-quest-card__name">{quest.name}</span>
        <StatusBadge status={quest.status} type="quest" />
      </div>

      {shardMap.length > 0 && (
        <div className="cfab-quest-card__shards">
          <FileSearch size={13} className="cfab-quest-card__row-icon" aria-hidden="true" />
          <ProgressBadge current={shardsComplete} total={shardMap.length} label="Shards" />
        </div>
      )}

      {quest.created_by_feature && (
        <p className="cfab-quest-card__created-by">Created by: {quest.created_by_feature}</p>
      )}

      <div className="cfab-quest-card__footer">
        <div className="cfab-quest-card__footer-actions">
          {quest.status === 'complete' ? (
            <button type="button" className="cfab-quest-card__grail" onClick={handleViewGrail}>
              <Eye size={13} aria-hidden="true" /> View Grail
            </button>
          ) : (
            <button type="button" className="cfab-quest-card__research" onClick={handleResearch}>
              {quest.status === 'researching' ? 'Continue Research' : 'Start Research'}
            </button>
          )}
        </div>
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default QuestCard
