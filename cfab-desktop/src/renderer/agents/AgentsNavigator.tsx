// Every live session, whatever it is attached to, with buttons to start a new one.
import { Bot } from 'lucide-react'
import { EmptyState } from '../components/shared'
import { useSessions } from '../bots/botsStore'
import { useResumeTerminal, TERMINAL_SPAWN_OPTIONS } from '../hooks/useOpenTerminal'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useNowTick } from '../terminal/uptime'
import { SessionRow } from './SessionRow'
import { QuickActionButton } from './QuickActionButton'
import './agents.css'

export function AgentsNavigator() {
  const sessions = useSessions()
  const now = useNowTick()
  const resumeTerminal = useResumeTerminal()
  const { requestKill, dialog } = useKillSessionConfirm()

  // Exited sessions stay in the roster until removed, but there is nothing left to do with them here.
  const liveSessions = sessions.filter((session) => session.state !== 'exited')

  return (
    <div className="cfab-agents-navigator">
      <div className="cfab-agents-navigator__quick-actions">
        {TERMINAL_SPAWN_OPTIONS.map((option) => (
          <QuickActionButton key={option.agentType} option={option} />
        ))}
      </div>

      {liveSessions.length === 0 ? (
        <EmptyState icon={Bot} message="No sessions" hint="Start one from a card, tree, or here." />
      ) : (
        <div className="cfab-agents-navigator__list">
          {liveSessions.map((session) => (
            <SessionRow
              key={session.id}
              session={session}
              now={now}
              onJump={() => resumeTerminal(session.id)}
              onKillRequest={() => requestKill(session)}
            />
          ))}
        </div>
      )}

      {dialog}
    </div>
  )
}

export default AgentsNavigator
