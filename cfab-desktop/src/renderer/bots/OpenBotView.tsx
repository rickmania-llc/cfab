// A bot or a shell at full size over the pages of its window. Going back lets go of the session and never ends it.
import { useEffect, useRef } from 'react'
import { RotateCcw, X } from 'lucide-react'
import { takesKeyForBack } from '../../shared/bots/openView'
import { isBot, isOver } from '../../shared/bots/crew'
import { firstTab } from '../../shared/bots/desk'
import type { SessionInfo } from '../../shared/ipc'
import { useSendBot } from './useSendBot'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'
import { TerminalStatusRow } from '../terminal/TerminalStatusRow'
import { TerminalView } from '../terminal/TerminalView'
import { useFeature } from '../planning/hooks/usePlanning'
import { BotBar } from './BotBar'
import { DeskSide } from './DeskSide'
import { DeskStrip } from './DeskStrip'
import { useOpenSession, useViewKey } from './botsStore'
import { popOut, showBot, tellOpenBot } from './openBotStore'
import { ReopenBar } from './ReopenBar'
import { useDesk, type Desk } from './useDesk'
import { whatIsAbove } from './whatIsAbove'
import './crew.css'
import './desk.css'

const goBack = (): void => tellOpenBot({ what: 'back' })

export function OpenBotView({ id }: { id: string }) {
  // The list may not have this ID yet, after a click on a notification. The terminal works from the ID alone.
  const session = useOpenSession(id)
  const viewKey = useViewKey(id, session)
  const row = useRef<HTMLDivElement>(null)
  const desk = useDesk(row)
  const { link } = session ?? {}
  const { data } = useFeature(link?.here ? link.epic ?? '' : '', link?.here ? link.feature ?? '' : '')
  const feature = data && data.slug === link?.feature ? data : undefined
  const hasSide = session !== undefined && firstTab(session) !== null
  const isSideShown = hasSide && (desk.layout.side > 0 || desk.isOver)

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
        isDesk={session !== undefined && isBot(session)}
        side={hasSide ? { isShown: isSideShown, onToggle: desk.toggle } : undefined}
        onPopOut={() => void popOut(id).catch((error: unknown) => console.error('[bots] pop-out failed:', error))}
      />
      {session && <DeskStrip bot={session} feature={feature} />}
      <div ref={row} className="cfab-desk">
        <div className="cfab-open-bot__terminal">
          <TerminalView key={viewKey} sessionId={id} isVisible />
        </div>
        {session && isSideShown && (
          <aside
            className={desk.isOver ? 'cfab-desk__side cfab-desk__side--over' : 'cfab-desk__side'}
            style={desk.isOver ? undefined : { width: desk.layout.side, position: 'relative' }}
            aria-label="Its work"
          >
            {!desk.isOver && <Sash desk={desk} />}
            <DeskSide bot={session} feature={feature} />
          </aside>
        )}
        {desk.guide !== null && <div className="cfab-desk__guide" style={{ right: desk.guide }} />}
      </div>
      {session?.hold === 'app' && session.state === 'exited' && <ExitedBar session={session} />}
      {session?.hold === 'helper' && isOver(session) && <ReopenBar session={session} />}
      {session && <TerminalStatusRow session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
    </section>
  )
}

const STEP = 40

function Sash({ desk: { sash, moveBy, layout } }: { desk: Desk }) {
  return (
    <div
      className="cfab-desk__sash"
      role="separator"
      aria-orientation="vertical"
      aria-label="Width of the side"
      aria-valuenow={layout.side}
      tabIndex={0}
      onPointerDown={sash.onPointerDown}
      onKeyDown={({ key }) => {
        if (key === 'ArrowLeft') moveBy(STEP)
        if (key === 'ArrowRight') moveBy(-STEP)
      }}
    />
  )
}

function ExitedBar({ session }: { session: SessionInfo }) {
  const send = useSendBot()

  /** A shell starts again at once and takes the place of the ended one, an agent goes through the launch dialog. */
  async function restart(): Promise<void> {
    if (session.agentType === 'shell') {
      const { id } = await window.cfab.sessions.spawn({ agentType: 'shell', cwd: session.cwd })
      tellOpenBot({ what: 'replaced', id: session.id, next: id })
      return window.cfab.sessions.remove(session.id)
    }
    const next = await send({ restart: session.id })
    if (next) tellOpenBot({ what: 'replaced', id: session.id, next: next.id })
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
