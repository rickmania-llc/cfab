// The paused run's environment pause: what failed, what to check, and how to answer the waiting session.
import { Copy, PauseCircle, PlayCircle } from 'lucide-react'
import type { RunState, TestingPauseRecord } from '../../shared/types/factory'
import { REPLIES, isPaused, isResumable } from '../../shared/runStatus'
import { toast, toastCliError } from '../components/shared'
import { listed, resumeCommand, useResumeInTerminal } from './useResumeInTerminal'
import './runMonitor.css'

function formatTime(iso: string | null): string {
  if (!iso) return '—'
  const time = Date.parse(iso)
  return Number.isNaN(time) ? iso : new Date(time).toLocaleString()
}

function PauseField({ label, value }: { label: string; value: string | null }) {
  if (!value) return null
  return (
    <div className="cfab-pause-panel__field">
      <span className="cfab-pause-panel__field-label">{label}</span>
      <span className="cfab-pause-panel__field-value">{value}</span>
    </div>
  )
}

function PauseHistory({ pauses }: { pauses: readonly TestingPauseRecord[] }) {
  if (pauses.length === 0) return null
  return (
    <div className="cfab-pause-panel__history">
      <div className="cfab-pause-panel__history-title">Earlier pauses</div>
      <ul className="cfab-pause-panel__history-list">
        {pauses.map((pause, index) => (
          <li key={`${pause.paused_at ?? ''}-${index}`}>
            <span className="cfab-pause-panel__history-step">
              {pause.step ?? '—'} · {pause.stage ?? '—'}
            </span>{' '}
            {pause.reason ?? ''}{' '}
            <span className="cfab-pause-panel__history-meta">
              cleared {formatTime(pause.cleared_at)} with <code>{pause.action ?? 'unknown'}</code>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export interface PausePanelProps {
  run: RunState
}

export function PausePanel({ run }: PausePanelProps) {
  const resume = useResumeInTerminal()
  const pause = isPaused(run) ? run.testing_pause : null
  const history = run.testing?.pauses ?? []
  if (!pause && history.length === 0) return null

  const command = resumeCommand(run.run_id)

  function handleCopy(): void {
    navigator.clipboard
      .writeText(command)
      .then(() => toast(`Copied — ${command}`))
      .catch((err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) }))
  }

  return (
    <section className="cfab-pause-panel">
      {pause && (
        <>
          <div className="cfab-pause-panel__title">
            <PauseCircle size={15} />
            Paused — waiting for you{pause.reason ? `: ${pause.reason}` : ''}
          </div>
          <div className="cfab-pause-panel__fields">
            <PauseField label="Step" value={pause.step} />
            <PauseField label="Stage" value={pause.stage} />
            <PauseField label="Error" value={pause.error} />
            <PauseField label="Tried" value={pause.tried} />
            <PauseField label="Check" value={pause.check} />
            <PauseField label="Paused at" value={pause.paused_at ? formatTime(pause.paused_at) : null} />
          </div>
          <p className="cfab-pause-panel__reply">
            In the waiting session, reply {listed(REPLIES.map(({ text }) => <code key={text}>{text}</code>))}.
          </p>
          <div className="cfab-pause-panel__command-row">
            <span>If that session was closed:</span>
            <code className="cfab-pause-panel__command">{command}</code>
            <button type="button" className="cfab-pause-panel__btn" onClick={handleCopy} title="Copy the command">
              <Copy size={13} />
              Copy
            </button>
            {isResumable(run) && (
              <button type="button" className="cfab-pause-panel__btn" onClick={() => resume.requestResume(run)}>
                <PlayCircle size={13} />
                Resume in terminal…
              </button>
            )}
          </div>
        </>
      )}
      <PauseHistory pauses={history} />
      {resume.confirmDialog}
    </section>
  )
}

export default PausePanel
