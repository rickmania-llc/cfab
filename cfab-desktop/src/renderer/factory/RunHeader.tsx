// The run monitor's header: identity, status, connection state, timing and the run's actions.
import { Clock, DollarSign, Eye, FlaskConical, GitBranch, PlayCircle, Trash2, Wifi, WifiOff, XCircle } from 'lucide-react'
import { useState } from 'react'
import { ConfirmDialog, ReviewBadge, StatusBadge, VerdictBadge, toastCliError, toastCliSuccess } from '../components/shared'
import { hasReviewFields, reviewStateOf } from '../../shared/reviewState'
import { useRunRecord } from './useRunRecord'
import { CleanupConfirmBody } from './CleanupConfirmBody'
import { useLiveElapsedMs, useRunLifecycleGating } from './useFactory'
import { formatClock, formatElapsed } from './formatElapsed'
import { useResumeInTerminal } from './useResumeInTerminal'
import {
  isCancellable,
  isLegacyRun,
  isPaused,
  isResumable,
  isTerminal as isTerminalStatus,
  pausedLabel,
  unknownStatusLabel
} from '../../shared/runStatus'
import type { RunState } from '../../shared/types/factory'
import { BotChips } from '../bots/BotChips'
import { useBotsOn } from '../planning/planningSessions'
import './runMonitor.css'

export interface RunHeaderProps {
  run: RunState
  isConnected: boolean
  cancel: () => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

// A pre-F1 run never showed a review chip, so one that was never recorded still shows none.
function RunReviewChip({ runId, legacy }: { runId: string; legacy: boolean }) {
  const { data: record, isLoading } = useRunRecord(runId)
  if (isLoading && record === undefined) return null
  if (record && !hasReviewFields(record.entry)) return null
  if (!record && legacy) return null
  return <ReviewBadge state={reviewStateOf(record?.entry ?? null)} />
}

export function RunHeader({ run, isConnected, cancel }: RunHeaderProps) {
  const {
    run_id: runId,
    project_name: projectName,
    status,
    source,
    dev_branch: devBranch,
    elapsed_ms: elapsedMs,
    started_at: startedAt,
    total_cost_usd: totalCostUsd,
    error
  } = run
  const [cleanupConfirmOpen, setCleanupConfirmOpen] = useState(false)
  const gating = useRunLifecycleGating(run)
  const resume = useResumeInTerminal()
  const bots = useBotsOn({ kind: 'run', runId, sessionId: run.session?.id ?? null })
  const paused = isPaused(run)
  const liveElapsedMs = useLiveElapsedMs(status, startedAt, elapsedMs, paused)

  const canCancel = isCancellable(run)
  const canResume = isResumable(run)
  const isTerminal = isTerminalStatus(status)

  async function handleCleanupConfirm(): Promise<void> {
    try {
      await gating.handleCleanup()
      toastCliSuccess(`Cleanup requested — ${runId}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setCleanupConfirmOpen(false)
    }
  }

  return (
    <div className="cfab-run-header">
      <div className="cfab-run-header__top">
        <div className="cfab-run-header__identity">
          <h2 className="cfab-run-header__project">{projectName || 'Factory Run'}</h2>
          <span className="cfab-run-header__id">{runId}</span>
          <StatusBadge
            status={paused ? 'paused' : status}
            label={status === 'unknown' ? unknownStatusLabel(run.raw_status) : undefined}
          />
          {source === 'cli' && (
            <span className="cfab-run-header__cli-badge" title="Launched via /cfab-factory from a terminal">
              CLI
            </span>
          )}
          {run.pipeline_version && (
            <span className="cfab-run-header__pipeline" title="Factory pipeline version that ran this run">
              {run.pipeline_version}
            </span>
          )}
          {run.test_status && (
            <VerdictBadge kind="test" value={run.test_status} reason={run.test_status_reason} />
          )}
          {isTerminal && <RunReviewChip runId={runId} legacy={isLegacyRun(run)} />}
          {error && (
            <span className="cfab-run-header__error-badge" title={error.phase ? `Phase: ${error.phase}` : undefined}>
              Error
            </span>
          )}
          {run.test_track && (
            <span className="cfab-run-header__track" title={`Test track ${run.test_track.id}`}>
              <FlaskConical size={12} />
              {run.test_track.label}
            </span>
          )}
          {devBranch && (
            <span className="cfab-run-header__branch">
              <GitBranch size={12} />
              {devBranch}
            </span>
          )}
        </div>
        <div className="cfab-run-header__connection">
          {isConnected && !isTerminal ? (
            <span className="cfab-run-header__connection--live">
              <Wifi size={13} />
              Live
            </span>
          ) : isConnected && !isLegacyRun(run) ? (
            <span className="cfab-run-header__connection--watching" title="The run has ended; changes to its files still show here">
              <Eye size={13} />
              Watching
            </span>
          ) : (
            <span className="cfab-run-header__connection--disconnected">
              <WifiOff size={13} />
              Disconnected
            </span>
          )}
        </div>
      </div>

      {paused && <div className="cfab-run-header__paused">{pausedLabel(run.testing_pause?.reason)}</div>}

      <div className="cfab-run-header__meta">
        <span className="cfab-run-header__meta-item">
          <Clock size={13} />
          {formatElapsed(liveElapsedMs)}
          {paused && run.testing_pause?.paused_at && ` · waiting since ${formatClock(run.testing_pause.paused_at)}`}
        </span>
        {totalCostUsd != null && totalCostUsd > 0 && (
          <span className="cfab-run-header__meta-item">
            <DollarSign size={13} />${totalCostUsd.toFixed(2)}
          </span>
        )}
      </div>

      <BotChips bots={bots} />

      <div className="cfab-run-header__actions">
        {canCancel && (
          <button
            type="button"
            onClick={cancel}
            disabled={!gating.canCancel}
            title={gating.cancelTooltip}
            className="cfab-run-header__action cfab-run-header__action--destructive"
          >
            <XCircle size={14} />
            Cancel
          </button>
        )}
        {canResume && (
          <button type="button" onClick={() => resume.requestResume(run)} className="cfab-run-header__action">
            <PlayCircle size={14} />
            Resume in terminal…
          </button>
        )}
        <button
          type="button"
          onClick={() => setCleanupConfirmOpen(true)}
          disabled={!gating.canCleanup || gating.isCleanupPending}
          title={gating.cleanupTooltip}
          className="cfab-run-header__action"
        >
          <Trash2 size={14} />
          {gating.isCleanupPending ? 'Cleaning up…' : 'Cleanup'}
        </button>
      </div>

      <ConfirmDialog
        isOpen={cleanupConfirmOpen}
        isPending={gating.isCleanupPending}
        title={`Clean up ${runId}?`}
        message={<CleanupConfirmBody run={run} />}
        confirmLabel="Cleanup"
        variant="destructive"
        onConfirm={() => void handleCleanupConfirm()}
        onClose={() => setCleanupConfirmOpen(false)}
      />
      {resume.confirmDialog}
    </div>
  )
}

export default RunHeader
