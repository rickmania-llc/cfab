// RequirementGrid / StoryGrid (RD d12-factory-panels R2 -- PORT + tile->plan
// cross-link, SOURCE `cfab-ui/frontend/src/components/factory/
// RequirementGrid.tsx`, 147 lines). Status tiles (id, title, status color,
// current-requirement pulse) ported; the SOURCE has no `onClick` -- this is
// the one NEW addition (panel-catalog §4.3 story->plan cross-link), wired
// via `openEntity` against a best-effort `plan` `EntityRef` parsed from the
// run's own `plan_path` (`factoryDocPath.ts`'s `parsePlanPathSuffix` +
// `resolveEntityRef`). Degrades gracefully -- no cross-link at all when the
// plan path can't be resolved, never a crash or a fabricated ref.
import { CheckCircle, Circle, Loader2, XCircle } from 'lucide-react'
import { useFactoryStore } from './factoryStore'
import { resolveEntityRef } from '../../shared/resolveEntityRef'
import { parsePlanPathSuffix } from './factoryDocPath'
import { openEntity } from '../workbench/openEntity'
import { ProgressBadge } from '../components/shared'
import { cx } from '../components/shared/classNames'
import './runMonitor.css'

const REQUIREMENT_STATUS_CONFIG: Record<string, { label: string; className: string; icon: typeof Circle }> = {
  pending: { label: 'Pending', className: 'cfab-requirement-tile__status--neutral', icon: Circle },
  in_progress: { label: 'In Progress', className: 'cfab-requirement-tile__status--active', icon: Loader2 },
  complete: { label: 'Complete', className: 'cfab-requirement-tile__status--success', icon: CheckCircle },
  failed: { label: 'Failed', className: 'cfab-requirement-tile__status--error', icon: XCircle }
}

export interface RequirementGridProps {
  runId: string
}

export function RequirementGrid({ runId }: RequirementGridProps) {
  const requirements = useFactoryStore((state) => state.runs[runId]?.requirements)
  const currentRequirementId = useFactoryStore((state) => state.runs[runId]?.current_requirement_id)
  const requirementsCompleted = useFactoryStore((state) => state.runs[runId]?.requirements_completed)
  const requirementsTotal = useFactoryStore((state) => state.runs[runId]?.requirements_total)
  const planPath = useFactoryStore((state) => state.runs[runId]?.plan_path)

  const planRef = (() => {
    const suffix = parsePlanPathSuffix(planPath)
    if (!suffix) return null
    const ref = resolveEntityRef(suffix)
    return ref?.entityType === 'plan' ? ref : null
  })()

  function handleTileClick(): void {
    if (planRef) openEntity(planRef)
  }

  if (!requirements || requirements.length === 0) {
    return <div className="cfab-requirement-grid__empty">No requirements yet</div>
  }

  const completed = requirementsCompleted ?? 0
  const total = requirementsTotal ?? requirements.length

  return (
    <div className="cfab-requirement-grid">
      <div className="cfab-requirement-grid__header">
        <span className="cfab-requirement-grid__title">Requirements</span>
        <ProgressBadge current={completed} total={total} variant={completed === total && total > 0 ? 'executed' : 'default'} />
      </div>

      <div className="cfab-requirement-grid__list">
        {requirements.map((req) => {
          const config = REQUIREMENT_STATUS_CONFIG[req.status] ?? REQUIREMENT_STATUS_CONFIG.pending
          const Icon = config.icon
          const isCurrent = req.id === currentRequirementId

          return (
            <button
              key={req.id}
              type="button"
              disabled={!planRef}
              title={planRef ? `Open plan — ${planRef.ref.plan}` : undefined}
              className={cx('cfab-requirement-tile', isCurrent && 'cfab-requirement-tile--current')}
              onClick={handleTileClick}
            >
              <span
                className={cx(
                  'cfab-requirement-tile__order',
                  req.status === 'complete' && 'cfab-requirement-tile__order--complete',
                  isCurrent && req.status !== 'complete' && 'cfab-requirement-tile__order--current'
                )}
              >
                {req.id}
              </span>
              <span className={cx('cfab-requirement-tile__title', req.status === 'complete' && 'cfab-requirement-tile__title--dim')}>
                {req.title}
              </span>
              <span className={cx('cfab-requirement-tile__status', config.className)}>
                <Icon size={12} className={isCurrent && req.status !== 'complete' ? 'cfab-spin' : undefined} />
                {config.label}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

export default RequirementGrid
