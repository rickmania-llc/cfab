// TerminalWindowApp -- the pop-out OS window's React root: a minimal header
// (agent icon + label + Kill) over one full-window `TerminalView`, the same
// unchanged interactive surface the drawer and the zoom mount. Deliberately
// absent: a document-level Escape listener (Escape belongs to the terminal
// here, unlike the zoom overlay), Restart (that stays the drawer's), and an
// in-page Close -- the OS chrome closes the window, which detaches but never
// kills.
import { useEffect, useState } from 'react'
import { Skull } from 'lucide-react'
import { useTerminalSessions } from '../hooks/useTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { sessionLabel } from '../terminal/sessionLabel'
import TerminalView from '../terminal/TerminalView'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import './terminal-window.css'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'

export function TerminalWindowApp() {
  const sessionId = new URLSearchParams(window.location.search).get('session')
  if (!sessionId) {
    return <div className="cfab-tw-app cfab-tw-app--error">No session id on this window&apos;s URL.</div>
  }
  return <TerminalWindow sessionId={sessionId} />
}

function TerminalWindow({ sessionId }: { sessionId: string }) {
  const { sessions } = useTerminalSessions()
  const [removed, setRemoved] = useState(false)
  const { requestKill, dialog: killDialog } = useKillSessionConfirm()

  const session = sessions.find((candidate) => candidate.id === sessionId)
  // Bare id until the roster resolves, as the zoom header does.
  const label = session ? sessionLabel(session) : sessionId

  // The BrowserWindow mirrors document.title, so this is the whole title mechanism -- main formats no label.
  useEffect(() => {
    document.title = label
  }, [label])

  // Main closes this window on removal; going inert first guarantees no re-attach is ever attempted.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === sessionId) setRemoved(true)
    })
  }, [sessionId])

  if (removed) return null

  const Icon = session ? AGENT_TYPE_ICONS[session.agentType] : null

  return (
    <div className="cfab-tw-app">
      <div className="cfab-tw-header">
        <span className="cfab-tw-header__title" title={label}>
          {Icon && <Icon size={13} aria-hidden="true" />}
          {label}
        </span>
        <div className="cfab-tw-header__actions">
          <button
            type="button"
            className="cfab-tw-header__kill"
            title="Kill session"
            aria-label="Kill session"
            disabled={!session || session.state === 'exited'}
            onClick={() => session && requestKill(session)}
          >
            <Skull size={14} />
          </button>
        </div>
      </div>
      <div className="cfab-tw-body">
        <TerminalView key={sessionId} sessionId={sessionId} isVisible />
      </div>
      {session && <LaunchConfigurationDetails session={session} />}
      {killDialog}
    </div>
  )
}

export default TerminalWindowApp
