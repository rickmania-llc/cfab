// The factory navigator: every run, live from the run-list topic, grouped as waiting for you, active,
// completed, failed and unknown status.
import { useState } from 'react'
import { Factory } from 'lucide-react'
import { CardSkeleton, EmptyState } from '../components/shared'
import { useFactoryRuns } from './useFactory'
import { RunGroup } from './RunGroup'
import { runStatusGroup } from '../../shared/runStatus'
import './factory.css'

type NavigatorFilter = 'all' | 'active' | 'completed' | 'failed'

const FILTER_OPTIONS: ReadonlyArray<{ value: NavigatorFilter; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'active', label: 'Active' },
  { value: 'completed', label: 'Completed' },
  { value: 'failed', label: 'Failed' }
]


export function FactoryNavigator() {
  const [filter, setFilter] = useState<NavigatorFilter>('all')
  const { data, isLoading } = useFactoryRuns()
  const runs = data?.runs ?? []

  const waiting = runs.filter((run) => runStatusGroup(run) === 'waiting')
  const active = runs.filter((run) => runStatusGroup(run) === 'active')
  const completed = runs.filter((run) => runStatusGroup(run) === 'completed')
  const failed = runs.filter((run) => runStatusGroup(run) === 'failed')
  const unknown = runs.filter((run) => runStatusGroup(run) === 'unknown')

  const showActive = filter === 'all' || filter === 'active'
  const showCompleted = filter === 'all' || filter === 'completed'
  const showFailed = filter === 'all' || filter === 'failed'

  const showUnknown = filter === 'all'

  const visibleCount =
    (showActive ? waiting.length + active.length : 0) +
    (showCompleted ? completed.length : 0) +
    (showFailed ? failed.length : 0) +
    (showUnknown ? unknown.length : 0)

  return (
    <div className="cfab-factory-navigator">
      <div className="cfab-navigator-header">
        <div className="cfab-navigator-header__row">
          <span className="cfab-navigator-header__title">Factory</span>
        </div>
        <div className="cfab-segmented">
          {FILTER_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => setFilter(option.value)}
              className={
                'cfab-segmented__btn' + (filter === option.value ? ' cfab-segmented__btn--active' : '')
              }
            >
              <span>{option.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="cfab-factory-navigator__body">
        {isLoading && runs.length === 0 ? (
          <CardSkeleton count={3} />
        ) : runs.length === 0 ? (
          <EmptyState icon={Factory} message="No runs yet" hint="Launch one with the /cfab-factory command." />
        ) : visibleCount === 0 ? (
          <EmptyState icon={Factory} message="No runs match this filter" />
        ) : (
          <>
            {showActive && <RunGroup label="Waiting for you" runs={waiting} defaultExpanded />}
            {showActive && <RunGroup label="Active" runs={active} defaultExpanded />}
            {showCompleted && <RunGroup label="Completed" runs={completed} defaultExpanded={false} />}
            {showFailed && <RunGroup label="Failed" runs={failed} defaultExpanded={false} />}
            {showUnknown && <RunGroup label="Unknown status" runs={unknown} defaultExpanded={false} />}
          </>
        )}
      </div>
    </div>
  )
}

export default FactoryNavigator
