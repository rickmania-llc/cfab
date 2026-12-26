// A feature's factory run history: one row per recorded run with its date, plan, verdict and review badges,
// track and manual-test count. Selection is lifted into the panel's params; the host renders the selected run.
import { AlertTriangle, CheckCircle, Circle, Factory, ListChecks } from 'lucide-react'
import type { FactoryRunRef } from '../../shared/types/planning'
import { EmptyState, ReviewBadge, StatusBadge, VerdictBadge } from '../components/shared'
import { hasReviewFields, reviewStateOf } from '../../shared/reviewState'
import { cx } from '../components/shared/classNames'
import './planning.css'
import './featureDetail.css'

export interface ReportListProps {
  runs: readonly FactoryRunRef[]
  selectedRunId: string | null
  onSelectRun: (runId: string | null) => void
}

function byStartedAtDesc(a: FactoryRunRef, b: FactoryRunRef): number {
  return (b.started_at ?? '').localeCompare(a.started_at ?? '')
}

export function ReportList({ runs, selectedRunId, onSelectRun }: ReportListProps) {
  if (runs.length === 0) {
    return <EmptyState icon={Factory} message="No factory runs yet" hint="Run in Factory from the toolbar above." />
  }

  const sorted = [...runs].sort(byStartedAtDesc)

  return (
    <div className="cfab-select-list">
      <h3 className="cfab-select-list__header">Factory Runs ({runs.length})</h3>
      {sorted.map((run) => {
        const isSelected = selectedRunId === run.run_id
        const StatusIcon =
          run.status === 'completed_with_findings' ? AlertTriangle : run.status === 'completed' ? CheckCircle : Circle
        const statusColor =
          run.status === 'completed_with_findings'
            ? 'var(--cfab-status-warning)'
            : run.status === 'completed'
              ? 'var(--cfab-status-success)'
              : 'var(--cfab-muted-foreground)'
        return (
          <button
            key={run.run_id}
            type="button"
            className={cx('cfab-select-list__row', isSelected && 'cfab-select-list__row--selected')}
            onClick={() => onSelectRun(isSelected ? null : run.run_id)}
          >
            <StatusIcon
              size={14}
              className="cfab-select-list__status-icon"
              style={{ color: statusColor }}
              aria-hidden="true"
            />
            <span className="cfab-select-list__main">
              <span className="cfab-select-list__title">
                {run.started_at ? new Date(run.started_at).toLocaleString() : 'Unknown date'}
              </span>
              {run.plan_slug && <span className="cfab-select-list__meta">Plan: {run.plan_slug}</span>}
              <span className="cfab-select-list__chips">
                <StatusBadge status={run.status} showIcon={false} />
                {run.qc_status && <VerdictBadge kind="qc" value={run.qc_status} />}
                {run.triage_status && <VerdictBadge kind="triage" value={run.triage_status} />}
                {run.test_status && (
                  <VerdictBadge kind="test" value={run.test_status} reason={run.test_status_reason} />
                )}
                {hasReviewFields(run) && <ReviewBadge state={reviewStateOf(run)} />}
                {run.test_track && (
                  <span className="cfab-mini-badge cfab-mini-badge--muted" title={`Test track ${run.test_track.id}`}>
                    {run.test_track.label}
                  </span>
                )}
                {run.manual_test_count > 0 && (
                  <span className="cfab-mini-badge cfab-mini-badge--cyan">
                    <ListChecks size={11} aria-hidden="true" />
                    {run.manual_test_count} manual
                  </span>
                )}
              </span>
              <span className="cfab-run-id">{run.run_id.slice(0, 8)}</span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default ReportList
