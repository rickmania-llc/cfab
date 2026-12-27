// A slim row of live session chips; the caller filters the sessions (an epic's or a roadmap's), and a chip
// jumps to its terminal.
import { StatusBadge } from '../components/shared'
import type { SessionInfo } from '../../shared/ipc'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { useResumeTerminal } from '../hooks/useOpenTerminal'
import './epicDetail.css'

export interface AttachedSessionsStripProps {
  sessions: readonly SessionInfo[]
}

export function AttachedSessionsStrip({ sessions }: AttachedSessionsStripProps) {
  const resumeTerminal = useResumeTerminal()

  if (sessions.length === 0) return null

  return (
    <div className="cfab-attached-sessions-strip">
      {sessions.map((session) => {
        const Icon = AGENT_TYPE_ICONS[session.agentType]
        return (
          <button
            key={session.id}
            type="button"
            className="cfab-attached-sessions-strip__chip"
            title="Jump to terminal"
            disabled={session.hold !== 'app'}
            onClick={() => resumeTerminal(session.id)}
          >
            <Icon size={12} aria-hidden="true" />
            <span>{session.name}</span>
            <StatusBadge status={session.look} showIcon />
          </button>
        )
      })}
    </div>
  )
}

export default AttachedSessionsStrip
