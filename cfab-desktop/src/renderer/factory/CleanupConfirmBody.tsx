// The cleanup confirmation's body: the shared warning, then what is being deleted. Information only, never a gate.
import type { TestTrackRef } from '../../shared/types/factory'
import { isPaused } from '../../shared/runStatus'
import { reviewStateLabel, reviewStateOf } from '../../shared/reviewState'
import { CLEANUP_CONFIRM_MESSAGE } from './factoryApi'
import { useRunRecord } from './useRunRecord'
import './runMonitor.css'

export interface CleanupSubject {
  run_id: string
  status: string
  raw_status?: string | null
  testing_pause?: unknown
  test_status?: string | null
  test_track?: TestTrackRef | null
}

function statusText(run: CleanupSubject): string {
  if (isPaused(run)) return 'paused'
  if (run.status === 'unknown') return run.raw_status ?? 'missing'
  return run.status
}

export function CleanupConfirmBody({ run }: { run: CleanupSubject }) {
  const { data: record, isLoading } = useRunRecord(run.run_id)
  const live = run.status === 'running'

  return (
    <div className="cfab-cleanup-body">
      <p>{CLEANUP_CONFIRM_MESSAGE}</p>
      <ul className="cfab-cleanup-body__details">
        <li>Status: {statusText(run)}</li>
        <li>Test verdict: {run.test_status ?? 'none'}</li>
        {isLoading && record === undefined ? (
          <li className="cfab-cleanup-body__skeleton" aria-label="Loading the run's record">
            Loading review state…
          </li>
        ) : (
          <>
            <li>Review: {reviewStateLabel(reviewStateOf(record?.entry ?? null))}</li>
            <li>
              {record
                ? `Recorded in ${record.epic}/${record.feature}: its reports stay in the planning store`
                : 'Not recorded: none of its reports are kept'}
            </li>
          </>
        )}
        {live && <li>Still running: its orchestrator may keep writing</li>}
        {live && run.test_track && <li>Holds track {run.test_track.label}</li>}
      </ul>
    </div>
  )
}

export default CleanupConfirmBody
