// The bar above an open session, the same in the drawer, over the Wall and in a window of its own.
import { AppWindow, ChevronDown, ExternalLink, LayoutGrid, Square, Terminal as TerminalIcon, X } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { BAR_WORDS, lookBadge, needInBar, openWhereInBar, whereHeld } from '../../shared/bots/botText'
import { botRule } from '../../shared/bots/botStatus'
import { isBot } from '../../shared/bots/crew'
import { StatusBadge } from '../components/shared'
import { useViewState } from '../terminal/viewStore'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { tooltipOf } from './tooltip'
import { useBotMenu, type BotPlaces } from './useBotMenu'

/** Where the bar can lead, passed in because two of the three pages have no workbench. */
export interface BotBarProps {
  id: string
  session: SessionInfo | undefined
  /** Where the menu of its face leads. */
  places: BotPlaces
  onEnd: (session: SessionInfo) => void
  onOpenOnWall?: () => void
  onShowBelow?: () => void
  onPopOut?: () => void
  onHide?: () => void
  onClose?: () => void
}

export function BotBar({ id, session, places, onEnd, onOpenOnWall, onShowBelow, onPopOut, onHide, onClose }: BotBarProps) {
  const { notice } = useViewState(id)
  const menu = useBotMenu({ ...places, onEnd })
  const rule = session && botRule(session)
  return (
    <div className="cfab-bot-bar">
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
      {menu.layer}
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
        {onOpenOnWall && (
          <button type="button" className="cfab-bot-bar__icon" title="Open on the Wall" aria-label="Open on the Wall" disabled={!rule?.isOpenable} onClick={onOpenOnWall}>
            <LayoutGrid size={14} />
          </button>
        )}
        {onShowBelow && (
          <button type="button" className="cfab-bot-bar__button" disabled={!rule?.isOpenable} onClick={onShowBelow}>
            <AppWindow size={12} /> Show below
          </button>
        )}
        {onPopOut && (
          <button type="button" className="cfab-bot-bar__icon" title="Pop out" aria-label="Pop out" disabled={!rule?.isOpenable} onClick={onPopOut}>
            <ExternalLink size={14} />
          </button>
        )}
        <button
          type="button"
          className="cfab-bot-bar__button cfab-bot-bar__button--framed"
          disabled={!rule?.isEndable}
          onClick={() => session && onEnd(session)}
        >
          <Square size={11} /> {BAR_WORDS.end}
        </button>
        {onHide && (
          <button type="button" className="cfab-bot-bar__button" title={BAR_WORDS.hideTitle} onClick={onHide}>
            <ChevronDown size={14} /> {BAR_WORDS.hide}
          </button>
        )}
        {onClose && (
          <button type="button" className="cfab-bot-bar__button" onClick={onClose}>
            <X size={14} /> {BAR_WORDS.close}
          </button>
        )}
      </div>
    </div>
  )
}

export default BotBar
