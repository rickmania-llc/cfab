// The bar above an open session, over the pages and in a window of its own.
import type { MouseEvent } from 'react'
import { ChevronLeft, ExternalLink, PanelRight, Square, Terminal as TerminalIcon } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { BAR_WORDS, LEAVE_WORDS, jobWithStep, lookBadge, needInBar, openHereToo, openWhereInBar, whereHeld } from '../../shared/bots/botText'
import { botRule } from '../../shared/bots/botStatus'
import { isBot } from '../../shared/bots/crew'
import { StatusBadge } from '../components/shared'
import { useViewState } from '../terminal/viewStore'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { tooltipOf } from './tooltip'
import { useBotMenu } from './useBotMenu'

export interface BotBarProps {
  id: string
  session: SessionInfo | undefined
  /** Without them there is nowhere to go: a window of its own has no pages. */
  onOpen?: (id: string) => void
  onBack?: () => void
  onPopOut?: () => void
  /** At the desk it says what the bot does and has room for its work. */
  isDesk?: boolean
  /** Shows or hides what stands beside the terminal. */
  side?: { isShown: boolean; onToggle: () => void }
}

/** A click with the mouse leaves the focus in the terminal, so that it is there again when a dialog closes. */
function keepFocus(event: MouseEvent): void {
  event.preventDefault()
}

export function BotBar({ id, session, onOpen, onBack, onPopOut, isDesk = false, side }: BotBarProps) {
  const { notice } = useViewState(id)
  const menu = useBotMenu({ open: onOpen })
  const rule = session && botRule(session)
  return (
    <>
      <div className={isDesk ? 'cfab-bot-bar cfab-bot-bar--desk' : 'cfab-bot-bar'} onMouseDown={keepFocus}>
        {onBack && (
          <button type="button" className="cfab-bot-bar__button cfab-bot-bar__back" title={BAR_WORDS.backTitle} onClick={onBack}>
            <ChevronLeft size={14} /> {BAR_WORDS.back}
          </button>
        )}
        {session && (isBot(session)
          ? (
            <span title={tooltipOf(session)} onContextMenu={(event) => menu.openMenu(event, session)}>
              <BotFace job={session.job} look={session.look} need={session.need} size={isDesk ? 40 : 24} />
            </span>
          )
          : <TerminalIcon size={14} aria-hidden="true" />)}
        {session && isBot(session) && isDesk ? (
          <div className="cfab-bot-bar__titles">
            <button type="button" className="cfab-bot-bar__name cfab-bot-bar__name--button" title={`${session.name}. Rename`} onClick={() => menu.act('rename', session)}>
              {jobWithStep(session)}
            </button>
            <BotWork bot={session} onChange={() => menu.act('change-work', session)} />
          </div>
        ) : session && isBot(session) ? (
          <button type="button" className="cfab-bot-bar__name cfab-bot-bar__name--button" title="Rename" onClick={() => menu.act('rename', session)}>
            {session.name}
          </button>
        ) : <span className="cfab-bot-bar__name" title={session?.name ?? id}>{session?.name ?? id}</span>}
        {session && isBot(session) && (
          <>
            {!isDesk && <span className="cfab-bot-bar__work"><BotWork bot={session} /></span>}
            <StatusBadge status={session.look} showIcon={false} label={session.need ? needInBar(session.need) : lookBadge(session.look)} />
            <span className="cfab-bot-bar__where">
              {whereHeld(session) || (isDesk ? openHereToo(session.openElsewhere) : openWhereInBar(session.openElsewhere))}
            </span>
          </>
        )}
        {notice && <span className="cfab-bot-bar__notice" role="status">{notice}</span>}
        <div className="cfab-bot-bar__actions">
          {side && (
            <button type="button" className="cfab-bot-bar__button" aria-pressed={side.isShown} title={side.isShown ? 'Hide the side' : 'Show the side'} aria-label={side.isShown ? 'Hide the side' : 'Show the side'} onClick={side.onToggle}>
              <PanelRight size={14} />
            </button>
          )}
          {onPopOut && (
            <button type="button" className="cfab-bot-bar__button" disabled={!rule?.isOpenable} onClick={onPopOut}>
              <ExternalLink size={14} /> {BAR_WORDS.popOut}
            </button>
          )}
          {isDesk && onBack && (
            <button type="button" className="cfab-bot-bar__button cfab-bot-bar__button--framed" title={LEAVE_WORDS.leaveTitle} onClick={onBack}>{LEAVE_WORDS.leave}</button>
          )}
          <button
            type="button"
            className="cfab-bot-bar__button cfab-bot-bar__button--framed"
            disabled={!rule?.isEndable}
            onClick={() => session && menu.requestEnd([session])}
          >
            <Square size={11} /> {BAR_WORDS.end}
          </button>
        </div>
      </div>
      {menu.layer}
    </>
  )
}

export default BotBar
