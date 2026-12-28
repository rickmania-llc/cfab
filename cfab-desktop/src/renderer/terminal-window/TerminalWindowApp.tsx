// The pop-out window's root. It has no Escape listener, because Escape belongs to the terminal here.
// Closing the window detaches from the session and never ends it.
import { useEffect, useState } from 'react'
import { BotBar } from '../bots/BotBar'
import { ReopenBar } from '../bots/ReopenBar'
import { useOpenSession, useViewKey } from '../bots/botsStore'
import { useEndBots } from '../bots/useEndBots'
import { ToastLayer } from '../components/shared'
import TerminalView from '../terminal/TerminalView'
import './terminal-window.css'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'

/** This window has neither a drawer nor a Wall. */
const NOWHERE = {}

export function TerminalWindowApp() {
  const sessionId = new URLSearchParams(window.location.search).get('session')
  if (!sessionId) {
    return <div className="cfab-tw-app cfab-tw-app--error">No session id on this window&apos;s URL.</div>
  }
  return <TerminalWindow sessionId={sessionId} />
}

function TerminalWindow({ sessionId }: { sessionId: string }) {
  const [removed, setRemoved] = useState(false)
  const { requestEnd, dialog: endDialog } = useEndBots()

  const session = useOpenSession(sessionId)
  const viewKey = useViewKey(sessionId, session)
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
      <BotBar id={sessionId} session={session} places={NOWHERE} onEnd={(each) => requestEnd([each])} />
      <div className="cfab-tw-body">
        <TerminalView key={viewKey} sessionId={sessionId} isVisible />
      </div>
      {session?.hold === 'helper' && (session.look === 'ended' || session.look === 'stopped') && <ReopenBar session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
      {endDialog}
      <ToastLayer />
    </div>
  )
}

export default TerminalWindowApp
