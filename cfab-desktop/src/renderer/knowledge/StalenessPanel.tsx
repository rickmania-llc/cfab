// StalenessPanel (web-parity port of `cfab-ui`'s `StalenessPanel.tsx`) --
// the collapsible per-project staleness strip under the project-overview
// header. Header row = one big expand/collapse button (chevron + status
// icon + summary sentence + "(x/y systems stale, n broken)" counts) plus an
// "Update Knowledge" action; the expanded body is the read-only per-system
// table (System / Status / Commits Behind / Changes). Expansion defaults to
// open exactly when the project is stale; once the user toggles, their
// choice sticks (the web's `userExpanded` behavior). The web's
// `knowledge_pipeline` agent launch severs to the desktop's staged
// `/cfab-knowledge` terminal convention -- the caller owns the launch
// (`onUpdate`) and the busy flag (`isUpdating`), same sourcing as
// ProjectRow's Re-index.
import { useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Clock, Database, HelpCircle, Loader2 } from 'lucide-react'
import type { StalenessResponse, SystemStaleness } from '../../shared/types/knowledge'
import { NOT_INDEXED_SENTENCE } from '../../shared/projectIndexState'
import { cx } from '../components/shared/classNames'
import './projectOverview.css'

export interface StalenessPanelProps {
  staleness: StalenessResponse | null | undefined
  isLoading: boolean
  isUpdating: boolean
  onUpdate: () => void
  onIndex: () => void
}

function summaryText(staleness: StalenessResponse | null | undefined, isLoading: boolean): string {
  if (isLoading && !staleness) return 'Checking staleness...'
  if (staleness?.status === 'not_indexed') return NOT_INDEXED_SENTENCE
  if (!staleness || staleness.status === 'unknown') {
    return staleness?.error ? `Knowledge staleness is unknown — ${staleness.error}` : 'Knowledge staleness is unknown'
  }
  if (staleness.status === 'up_to_date') return 'Knowledge is up to date'
  const behind = staleness.commits_behind ?? 0
  return `Knowledge is ${behind} commit${behind === 1 ? '' : 's'} behind`
}

function systemStatusLabel(status: SystemStaleness['status']): string {
  if (status === 'up_to_date') return 'Up to date'
  if (status === 'stale') return 'Stale'
  if (status === 'broken') return 'Broken'
  return 'Unknown'
}

function systemStatusColor(status: SystemStaleness['status']): string {
  if (status === 'up_to_date') return 'var(--cfab-status-success)'
  if (status === 'stale') return 'var(--cfab-status-warning)'
  if (status === 'broken') return 'var(--cfab-status-error)'
  return 'var(--cfab-status-neutral)'
}

function changesText(system: SystemStaleness): string {
  if (system.status === 'broken') return 'Entry point deleted'
  if (system.status === 'stale' && system.changed_entry_points.length > 0) {
    return `${system.changed_entry_points.length} file(s) changed`
  }
  return '—'
}

export function StalenessPanel({ staleness, isLoading, isUpdating, onUpdate, onIndex }: StalenessPanelProps) {
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)

  const status = staleness?.status ?? 'unknown'
  const expanded = userExpanded ?? (status === 'stale' || (isLoading && !staleness))
  const isUpToDate = status === 'up_to_date'
  const notIndexed = status === 'not_indexed'
  const brokenCount = staleness?.systems.filter((system) => system.status === 'broken').length ?? 0

  const StatusIcon =
    isLoading && !staleness ? Loader2 : status === 'up_to_date' ? CheckCircle2 : status === 'stale' ? Clock : HelpCircle
  const statusColor =
    status === 'up_to_date'
      ? 'var(--cfab-status-success)'
      : status === 'stale'
        ? 'var(--cfab-status-warning)'
        : 'var(--cfab-muted-foreground)'

  return (
    <div className="cfab-staleness-panel">
      <div className="cfab-staleness-panel__header">
        <button
          type="button"
          className="cfab-staleness-panel__summary"
          aria-expanded={expanded}
          onClick={() => setUserExpanded(!expanded)}
        >
          {expanded ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
          <StatusIcon
            size={14}
            className={cx(isLoading && !staleness && 'cfab-select-list__status-icon--spin')}
            style={{ color: statusColor }}
            aria-hidden="true"
          />
          <span>{summaryText(staleness, isLoading)}</span>
          {staleness && staleness.total_system_count > 0 && (
            <span className="cfab-staleness-panel__counts">
              ({staleness.stale_system_count}/{staleness.total_system_count} systems stale
              {brokenCount > 0 && <span className="cfab-staleness-panel__broken">, {brokenCount} broken</span>})
            </span>
          )}
        </button>
        {notIndexed ? (
          <button type="button" className="cfab-staleness-panel__update" disabled={isUpdating} onClick={onIndex}>
            {isUpdating ? <Loader2 size={13} className="cfab-select-list__status-icon--spin" /> : <Database size={13} />}
            {isUpdating ? 'Indexing...' : 'Index project'}
          </button>
        ) : (status !== 'unknown' || isUpdating) && (
          <button
            type="button"
            className="cfab-staleness-panel__update"
            disabled={isUpdating || isUpToDate}
            onClick={onUpdate}
          >
            {isUpdating ? <Loader2 size={13} className="cfab-select-list__status-icon--spin" /> : <Database size={13} />}
            {isUpdating ? 'Updating...' : 'Update Knowledge'}
          </button>
        )}
      </div>

      {expanded && (
        <div className="cfab-staleness-panel__body">
          {!staleness || staleness.systems.length === 0 ? (
            <div className="cfab-staleness-panel__empty">No systems documented for this project.</div>
          ) : (
            <table className="cfab-staleness-panel__table">
              <thead>
                <tr>
                  <th>System</th>
                  <th className="cfab-staleness-panel__col-status">Status</th>
                  <th className="cfab-staleness-panel__col-behind">Commits Behind</th>
                  <th>Changes</th>
                </tr>
              </thead>
              <tbody>
                {staleness.systems.map((system) => (
                  <tr key={system.slug}>
                    <td className="cfab-staleness-panel__system">{system.name || system.slug}</td>
                    <td>
                      <span className="cfab-staleness-panel__status">
                        <span
                          className="cfab-staleness-panel__dot"
                          style={{ background: systemStatusColor(system.status) }}
                          aria-hidden="true"
                        />
                        {systemStatusLabel(system.status)}
                      </span>
                    </td>
                    <td>{system.commits_behind ?? '—'}</td>
                    <td>{changesText(system)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}

export default StalenessPanel
