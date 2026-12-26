// The testing phase's progress: track, stage, step and fix rounds while it runs, the span once it ends.
import { FlaskConical } from 'lucide-react'
import type { RunState } from '../../shared/types/factory'
import { isTerminal } from '../../shared/runStatus'
import './runMonitor.css'

const MAX_ROUNDS = 3

function stageLabel(stage: string | null): string {
  if (!stage) return '—'
  const round = /^round-(\d+)$/.exec(stage)
  return round ? `round ${round[1]}` : stage
}

function formatTime(iso: string | null): string {
  if (!iso) return '—'
  const time = Date.parse(iso)
  return Number.isNaN(time) ? iso : new Date(time).toLocaleString()
}

export interface TestingProgressProps {
  run: RunState
}

export function TestingProgress({ run }: TestingProgressProps) {
  const testing = run.testing
  if (!testing) return null

  const finished = testing.status === 'done' || isTerminal(run.status)
  const rounds = testing.rounds_used ?? 0

  return (
    <section className="cfab-testing-progress">
      <div className="cfab-testing-progress__title">
        <FlaskConical size={14} />
        Testing{run.test_track ? ` on ${run.test_track.label}` : ''}
      </div>
      {finished ? (
        <div className="cfab-testing-progress__line">
          Rounds used {rounds} of {MAX_ROUNDS} · {formatTime(testing.started_at)} to {formatTime(testing.ended_at)}
        </div>
      ) : (
        <div className="cfab-testing-progress__line">
          Stage {stageLabel(testing.stage)} · step {testing.step ?? '—'} · rounds used {rounds} of {MAX_ROUNDS}
        </div>
      )}
      {testing.placed_files.length > 0 && (
        <div className="cfab-testing-progress__line cfab-testing-progress__files">
          Listed files placed: {testing.placed_files.join(', ')}
        </div>
      )}
    </section>
  )
}

export default TestingProgress
