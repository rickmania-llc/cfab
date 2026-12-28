// A bot or a shell at full size over the pages of its window. Going back lets go of the session and never ends it.
import { useEffect } from 'react'
import { RotateCcw, X } from 'lucide-react'
import { takesKeyForBack } from '../../shared/bots/openView'
import { isOver } from '../../shared/bots/crew'
import type { SessionInfo } from '../../shared/ipc'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'
import { TerminalStatusRow } from '../terminal/TerminalStatusRow'
import { TerminalView } from '../terminal/TerminalView'
import { BotBar } from './BotBar'
import { useOpenSession, useViewKey } from './botsStore'
import { popOut, showBot, tellOpenBot } from './openBotStore'
import { ReopenBar } from './ReopenBar'
import { whatIsAbove } from './whatIsAbove'

const goBack = (): void => tellOpenBot({ what: 'back' })

export function OpenBotView({ id }: { id: string }) {
  // The list may not have this ID yet, after a click on a notification. The terminal works from the ID alone.
  const session = useOpenSession(id)
  const viewKey = useViewKey(id, session)

  // Taken before the terminal gets it, which would send it to the agent.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent): void {
      if (!takesKeyForBack(event, whatIsAbove())) return
      event.preventDefault()
      event.stopPropagation()
      goBack()
    }
    window.addEventListener('keydown', handleKeyDown, true)
    return () => window.removeEventListener('keydown', handleKeyDown, true)
  }, [])

  return (
    <section className="cfab-open-bot" aria-label={session?.name ?? id}>
      <BotBar
        id={id}
        session={session}
        onOpen={showBot}
        onBack={goBack}
        onPopOut={() => void popOut(id).catch((error: unknown) => console.error('[bots] pop-out failed:', error))}
      />
      <div className="cfab-open-bot__terminal">
        <TerminalView key={viewKey} sessionId={id} isVisible />
      </div>
      {session?.hold === 'app' && session.state === 'exited' && <ExitedBar session={session} />}
      {session?.hold === 'helper' && isOver(session) && <ReopenBar session={session} />}
      {session && <TerminalStatusRow session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
    </section>
  )
}

function ExitedBar({ session }: { session: SessionInfo }) {
  const { openAgentLaunch } = useAgentLaunch()

  /** A shell starts again at once and takes the place of the ended one, an agent goes through the launch dialog. */
  async function restart(): Promise<void> {
    if (session.agentType === 'shell') {
      const { id } = await window.cfab.sessions.spawn({ agentType: 'shell', cwd: session.cwd })
      tellOpenBot({ what: 'replaced', id: session.id, next: id })
      return window.cfab.sessions.remove(session.id)
    }
    const result = await openAgentLaunch({ kind: 'restart', sessionId: session.id })
    if (result.kind === 'created') tellOpenBot({ what: 'replaced', id: session.id, next: result.session.id })
  }

  function close(): void {
    void window.cfab.sessions.remove(session.id).catch((error: unknown) => console.error('[bots] closing failed:', error))
    goBack()
  }

  return (
    <div className="cfab-terminal-exited-bar" role="status">
      <span>Process exited</span>
      <div className="cfab-terminal-exited-bar__actions">
        <button
          type="button"
          className="cfab-terminal-exited-bar__btn"
          onClick={() => void restart().catch((error: unknown) => console.error('[bots] restart failed:', error))}
        >
          <RotateCcw size={12} /> Restart
        </button>
        <button type="button" className="cfab-terminal-exited-bar__btn" onClick={close}>
          <X size={12} /> Close
        </button>
      </div>
    </div>
  )
}
