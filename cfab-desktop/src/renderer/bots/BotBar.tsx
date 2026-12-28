// The bar above an open session, over the pages and in a window of its own.
import type { MouseEvent } from 'react'
import { ChevronLeft, ExternalLink, Square, Terminal as TerminalIcon } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { BAR_WORDS, lookBadge, needInBar, openWhereInBar, whereHeld } from '../../shared/bots/botText'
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
}

/** A click with the mouse leaves the focus in the terminal, so that it is there again when a dialog closes. */
function keepFocus(event: MouseEvent): void {
  event.preventDefault()
}

export function BotBar({ id, session, onOpen, onBack, onPopOut }: BotBarProps) {
  const { notice } = useViewState(id)
  const menu = useBotMenu({ open: onOpen })
  const rule = session && botRule(session)
  return (
    <>
      <div className="cfab-bot-bar" onMouseDown={keepFocus}>
        {onBack && (
          <button type="button" className="cfab-bot-bar__button cfab-bot-bar__back" title={BAR_WORDS.backTitle} onClick={onBack}>
            <ChevronLeft size={14} /> {BAR_WORDS.back}
          </button>
        )}
        {session && (isBot(session)
          ? (
            <span title={tooltipOf(session)} onContextMenu={(event) => menu.openMenu(event, session)}>
              <BotFace job={session.job} look={session.look} need={session.need} size={24} />
            </span>
          )
          : <TerminalIcon size={14} aria-hidden="true" />)}
        {session && isBot(session) ? (
          <button type="button" className="cfab-bot-bar__name cfab-bot-bar__name--button" title="Rename" onClick={() => menu.act('rename', session)}>
            {session.name}
          </button>
        ) : <span className="cfab-bot-bar__name" title={session?.name ?? id}>{session?.name ?? id}</span>}
        {session && isBot(session) && (
          <>
            <span className="cfab-bot-bar__work"><BotWork bot={session} /></span>
            <StatusBadge status={session.look} showIcon={false} label={session.need ? needInBar(session.need) : lookBadge(session.look)} />
            <span className="cfab-bot-bar__where">
              {whereHeld(session) || openWhereInBar(session.openElsewhere)}
            </span>
          </>
        )}
        {notice && <span className="cfab-bot-bar__notice" role="status">{notice}</span>}
        <div className="cfab-bot-bar__actions">
          {onPopOut && (
            <button type="button" className="cfab-bot-bar__button" disabled={!rule?.isOpenable} onClick={onPopOut}>
              <ExternalLink size={14} /> {BAR_WORDS.popOut}
            </button>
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
