// One navigator row per run: status dot, branch, project, phase, track, elapsed time and the CLI badge, with
// a context menu to open the monitor, resume in a terminal, cancel or clean up.
import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { PlayCircle, Trash2, XCircle } from 'lucide-react'
import type { FactoryRunSummary } from '../../shared/types/factory'
import { ConfirmDialog, ContextMenu, toastCliError, toastCliSuccess, type ContextMenuItem } from '../components/shared'
import { openEntity } from '../workbench/openEntity'
import { CleanupConfirmBody } from './CleanupConfirmBody'
import { useLiveElapsedMs, useRunLifecycleGating } from './useFactory'
import { formatClock, formatElapsed } from './formatElapsed'
import { useResumeInTerminal } from './useResumeInTerminal'
import { isCancellable, isPaused, isResumable, pausedLabel, unknownStatusLabel } from '../../shared/runStatus'
import { BotFaces } from '../bots/BotFaces'
import { useBotsOn } from '../planning/planningSessions'
import './factory.css'

export interface RunRowProps {
  run: FactoryRunSummary
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

interface MenuState {
  x: number
  y: number
}

export function RunRow({ run }: RunRowProps) {
  const [menu, setMenu] = useState<MenuState | null>(null)
  const [cleanupConfirmOpen, setCleanupConfirmOpen] = useState(false)
  const gating = useRunLifecycleGating(run)
  const resume = useResumeInTerminal()
  const bots = useBotsOn({ kind: 'run', runId: run.run_id, sessionId: run.session?.id ?? null })
  const paused = isPaused(run)
  const elapsedMs = useLiveElapsedMs(run.status, run.started_at, run.elapsed_ms, paused)

  const isRunning = run.status === 'running'
  const canResume = isResumable(run)

  function handleOpen(): void {
    openEntity({ entityType: 'run', ref: { run: run.run_id } })
  }

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  async function handleCancel(): Promise<void> {
    try {
      await gating.handleCancel()
      toastCliSuccess(`Cancel requested — ${run.run_id}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  async function handleCleanupConfirm(): Promise<void> {
    try {
      await gating.handleCleanup()
      toastCliSuccess(`Cleanup requested — ${run.run_id}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setCleanupConfirmOpen(false)
    }
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open monitor', action: handleOpen },
    ...(canResume
      ? [{ label: 'Resume in terminal…', icon: PlayCircle, action: () => resume.requestResume(run) }]
      : []),
    ...(isCancellable(run)
      ? [
          {
            label: 'Cancel',
            icon: XCircle,
            disabled: !gating.canCancel || gating.isCancelPending,
            tooltip: gating.cancelTooltip,
            action: () => void handleCancel()
          }
        ]
      : []),
    {
      label: 'Cleanup',
      icon: Trash2,
      destructive: true,
      disabled: !gating.canCleanup || gating.isCleanupPending,
      tooltip: gating.cleanupTooltip,
      action: () => setCleanupConfirmOpen(true)
    }
  ]

  return (
    <div className="cfab-run-row cfab-row-with-bots" onContextMenu={handleContextMenu}>
      <button type="button" className="cfab-run-row__main" onClick={handleOpen}>
        <span className="cfab-run-row__line">
          <span className="cfab-run-row__head">
            <span
              className={
                'cfab-run-row__dot' +
                ` cfab-run-row__dot--${paused ? 'paused' : run.status}` +
                (isRunning && !paused ? ' cfab-run-row__dot--pulsing' : '')
              }
              aria-hidden="true"
            />
            <span className="cfab-run-row__branch" title={run.run_id}>
              {run.dev_branch || run.run_id}
            </span>
          </span>
          <span className="cfab-run-row__facts">
            <span className="cfab-run-row__sep">·</span>
            <span className="cfab-run-row__project">{run.project_name}</span>
            {run.phase && <span className="cfab-run-row__phase">{run.phase}</span>}
            {run.test_track && (
              <span className="cfab-run-row__track" title={`Test track ${run.test_track.label} (${run.test_track.id})`}>
                {run.test_track.label}
              </span>
            )}
            {run.status === 'unknown' && <span className="cfab-run-row__status">{unknownStatusLabel(run.raw_status)}</span>}
            <span className="cfab-run-row__elapsed">{formatElapsed(elapsedMs)}</span>
            {run.source === 'cli' && (
              <span className="cfab-run-row__cli-badge" title="Launched via /cfab-factory from a terminal">
                CLI
              </span>
            )}
          </span>
        </span>
        {paused && (
          <span className="cfab-run-row__paused">
            <span className="cfab-run-row__paused-label" title={pausedLabel(run.testing_pause?.reason)}>
              {pausedLabel(run.testing_pause?.reason)}
            </span>
            {run.testing_pause?.paused_at && (
              <span className="cfab-run-row__paused-since">
                · waiting since {formatClock(run.testing_pause.paused_at)}
              </span>
            )}
          </span>
        )}
      </button>
      <BotFaces bots={bots} size={18} />

      {menu && <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}

      <ConfirmDialog
        isOpen={cleanupConfirmOpen}
        isPending={gating.isCleanupPending}
        title={`Clean up ${run.run_id}?`}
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

export default RunRow
