// QuestRefsList (RD d11-planning-panels R6 -- PORT, component-catalog
// §5.8; web-parity containment rework). Mirrors the web `QuestRefsList`:
// a card GRID (green-tinted once the quest is complete), each card a status
// icon + quest slug + "Provides:" line, with two explicit affordances --
// the ExternalLink button opens the quest's OWN Dockview tab (quest stays
// the lowest tab-level entity; the card body itself is not clickable, per
// the web), and "View Grail" (complete quests with a grail) deep-links into
// that quest tab's Grail view via the grail EntityRef, which `openEntity`
// resolves by re-parameterizing the quest panel -- the web `?tab=grail`
// equivalent.
import { Award, CheckCircle, Circle, Compass, ExternalLink, Loader2 } from 'lucide-react'
import type { QuestRef } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { EmptyState } from '../components/shared'
import { cx } from '../components/shared/classNames'
import './planning.css'
import './featureDetail.css'

export interface QuestRefsListProps {
  epicSlug: string
  questRefs: readonly QuestRef[]
  onOpenEntity: (ref: EntityRef) => void
}

function statusIconFor(status: string): { Icon: typeof Circle; color: string; spin: boolean } {
  if (status === 'complete') return { Icon: CheckCircle, color: 'var(--cfab-status-success)', spin: false }
  if (status === 'researching' || status === 'in_progress') {
    return { Icon: Loader2, color: 'var(--cfab-status-active)', spin: true }
  }
  return { Icon: Circle, color: 'var(--cfab-status-neutral)', spin: false }
}

export function QuestRefsList({ epicSlug, questRefs, onOpenEntity }: QuestRefsListProps) {
  if (questRefs.length === 0) {
    return <EmptyState icon={Compass} message="No quest dependencies" />
  }

  const completeCount = questRefs.filter((ref) => ref.status === 'complete').length

  return (
    <div className="cfab-quest-refs-wrap">
      <h3 className="cfab-select-list__header">
        Quest Dependencies ({completeCount}/{questRefs.length} complete)
      </h3>
      <div className="cfab-quest-refs">
        {questRefs.map((ref) => {
          const { Icon, color, spin } = statusIconFor(ref.status)
          const isComplete = ref.status === 'complete'
          return (
            <div key={ref.slug} className={cx('cfab-quest-refs__card', isComplete && 'cfab-quest-refs__card--complete')}>
              <div className="cfab-quest-refs__head">
                <Icon
                  size={14}
                  className={cx('cfab-quest-refs__status-icon', spin && 'cfab-select-list__status-icon--spin')}
                  style={{ color }}
                  aria-hidden="true"
                />
                <h4 className="cfab-quest-refs__slug">{ref.slug}</h4>
                <button
                  type="button"
                  className="cfab-quest-refs__open"
                  title="Open quest"
                  aria-label={`Open quest ${ref.slug}`}
                  onClick={() => onOpenEntity({ entityType: 'quest', ref: { epic: epicSlug, quest: ref.slug } })}
                >
                  <ExternalLink size={13} aria-hidden="true" />
                </button>
              </div>
              {ref.provides && (
                <p className="cfab-quest-refs__provides">
                  <strong>Provides:</strong> {ref.provides}
                </p>
              )}
              {isComplete && ref.grail_path && (
                <button
                  type="button"
                  className="cfab-quest-refs__grail"
                  onClick={() => onOpenEntity({ entityType: 'grail', ref: { epic: epicSlug, quest: ref.slug } })}
                >
                  <Award size={13} aria-hidden="true" /> View Grail
                </button>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default QuestRefsList
