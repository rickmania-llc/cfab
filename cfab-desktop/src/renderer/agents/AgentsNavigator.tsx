// AgentsNavigator (RD d9-terminal-dock R6, panel-catalog §4.4, component-
// catalog §7.1; MOD from the web AgentsPage). The left-dock `agents-navigator`
// panel (opened by activity rail A, D:7 R7): the sorted SessionRow list, the
// QuickActionButton spawn group, and the empty state -- sourced from
// `sessions.list()` + `session:state` push (`useTerminalSessions`, no poll).
// It is the GLOBAL session manager (every session, any attachment); the
// epic-scoped AttachedSessionsStrip is D:11, re-sourced from the same
// `sessions.list()` (Resolved & Carried Decisions §9).
import { useEffect, useState } from 'react'
import { Bot } from 'lucide-react'
import { EmptyState } from '../components/shared'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useResumeTerminal, TERMINAL_SPAWN_OPTIONS } from '../hooks/useOpenTerminal'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useNowTick } from '../terminal/uptime'
import { SessionRow } from './SessionRow'
import { QuickActionButton } from './QuickActionButton'
import './agents.css'

/**
 * Tracks the `Date.now()` of each session's last observed `session:state`
 * transition (R6's "idle duration") -- a lightweight LOCAL map, not a D:6
 * field (D:6 does not carry a "since" timestamp on `SessionInfo`). Relies
 * entirely on the `session:state` push, never a seeding effect keyed off
 * the session list: a session only ever NEEDS a duration once it reaches
 * `idle`/`waiting-for-input`, and reaching either of those FROM its initial
 * `running` state always fires a `session:state` transition first
 * (`stateDetect.ts`'s own `transitionTo` guard only calls back on an actual
 * change) -- so this map is always populated by the time a duration would
 * render. A session already sitting in `idle`/`waiting-for-input` before
 * this navigator ever mounted degrades gracefully (no duration suffix
 * until its NEXT transition) rather than needing a second data source.
 */
function useStateSince(): Record<string, number> {
  const [since, setSince] = useState<Record<string, number>>({})

  useEffect(() => {
    const unlisten = window.cfab.events.on('session:state', (payload) => {
      setSince((prev) => ({ ...prev, [payload.id]: Date.now() }))
    })
    return unlisten
  }, [])

  return since
}

export function AgentsNavigator() {
  const { sessions } = useTerminalSessions()
  const now = useNowTick()
  const resumeTerminal = useResumeTerminal()
  const { requestKill, dialog } = useKillSessionConfirm()

  // The global navigator lists every LIVE session; an exited one is no
  // longer a running/waiting/idle agent to act on (it stays in the roster
  // until removed, so this filter hides it here) -- the terminal drawer is
  // where its "process exited" bar still shows.
  const liveSessions = sessions.filter((session) => session.state !== 'exited')
  const stateSince = useStateSince()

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
              stateSince={stateSince[session.id]}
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
