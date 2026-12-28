// The pop-out window's root. It has no Escape listener, because Escape belongs to the terminal here.
// Closing the window detaches from the session and never kills it.
import { useEffect, useState } from 'react'
import { BotBar } from '../bots/BotBar'
import { useOpenSession } from '../bots/botsStore'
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
  const [removed, setRemoved] = useState(false)
  const { requestKill, dialog: killDialog } = useKillSessionConfirm()

  const session = useOpenSession(sessionId)
  const label = session ? session.name : sessionId

  // The window title follows document.title, so main formats no label.
  useEffect(() => {
    document.title = label
  }, [label])

  // Main closes this window on removal; unmounting the view first means no re-attach is attempted.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === sessionId) setRemoved(true)
    })
  }, [sessionId])

  if (removed) return null

  return (
    <div className="cfab-tw-app">
      <BotBar id={sessionId} session={session} onEnd={requestKill} />
      <div className="cfab-tw-body">
        <TerminalView key={sessionId} sessionId={sessionId} isVisible />
      </div>
      {session && <LaunchConfigurationDetails session={session} />}
      {killDialog}
    </div>
  )
}

export default TerminalWindowApp
