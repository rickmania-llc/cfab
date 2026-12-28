// A bot on the Wall: a real terminal in the session's own size, scaled to fit, that takes no typing.
import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type RefObject } from 'react'
import { ExternalLink, Square } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { lookBadge, NOT_CONNECTED, tileGuess, tileNote, tileTime, tileWhere } from '../../shared/bots/botText'
import { botRule } from '../../shared/bots/botStatus'
import { hasAnswer } from '../../shared/bots/crew'
import { Ticking } from '../bots/botClock'
import { BotFace } from '../bots/BotFace'
import { BotWork } from '../bots/BotWork'
import { tooltipOf } from '../bots/tooltip'
import { StatusBadge } from '../components/shared'
import { keepFromCard } from '../bots/keepFromCard'
import { ViewNotice } from '../terminal/ViewNotice'
import { usePassiveTerminal } from './tileRenderCore'

export interface SessionTileProps {
  bot: SessionInfo
  isPageShown: boolean
  isZoomed: boolean
  isOpenBelow: boolean
  onZoom: (id: string) => void
  onPopOut: (id: string) => void
  onMenu: (event: MouseEvent, bot: SessionInfo) => void
  onEnd: (bot: SessionInfo) => void
}

export function SessionTile(props: SessionTileProps) {
  const { bot, isPageShown, isZoomed, isOpenBelow, onZoom, onPopOut, onMenu, onEnd } = props
  const rule = botRule(bot)
  const note = tileNote({ isZoomed, isOpenBelow })
  const guess = tileGuess(bot)

  function zoom(): void {
    if (rule.isOpenable) onZoom(bot.id)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    // A key event bubbling up from a button of the tile must not also zoom it.
    if (event.target !== event.currentTarget || (event.key !== 'Enter' && event.key !== ' ')) return
    event.preventDefault()
    zoom()
  }

  /** The tile around the button reacts to a click as well. */
  function only(act: () => void): (event: MouseEvent) => void {
    return (event) => {
      event.stopPropagation()
      act()
    }
  }

  return (
    <div
      className={`cfab-cc-tile${bot.need ? ' cfab-cc-tile--needs-you' : ''}${rule.isOpenable ? '' : ' cfab-cc-tile--closed'}`}
      role="button"
      tabIndex={0}
      aria-label={bot.name}
      onClick={zoom}
      onKeyDown={handleKeyDown}
      onContextMenu={(event) => onMenu(event, bot)}
    >
      <div className="cfab-cc-tile__viewport">
        {note && <p className="cfab-cc-tile__instead">{note}</p>}
        {!note && rule.isOpenable && <Picture key={bot.spawnedAt} bot={bot} isPageShown={isPageShown} />}
        {!rule.isOpenable && (
          <div className="cfab-cc-tile__instead">
            <BotFace job={bot.job} look={bot.look} need={bot.need} size={68} isHidden />
            <p>{NOT_CONNECTED}</p>
          </div>
        )}
      </div>
      <div className="cfab-cc-tile__meta">
        <div className="cfab-cc-tile__row">
          <span className="cfab-cc-tile__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} need={bot.need} size={22} /></span>
          <span className="cfab-cc-tile__name" title={bot.name}>{bot.name}</span>
          {hasAnswer(bot) && (
            <button type="button" className="cfab-crew-button cfab-crew-button--needs-you cfab-cc-tile__answer" onClick={only(zoom)}>Answer</button>
          )}
          <StatusBadge status={bot.look} showIcon={false} label={lookBadge(bot.look)} />
        </div>
        {guess && <div className="cfab-cc-tile__guess" title={guess}>{guess}</div>}
        <div className="cfab-cc-tile__row cfab-cc-tile__row--facts">
          <span className="cfab-cc-tile__work"><BotWork bot={bot} /></span>
          <span className="cfab-cc-tile__time"><Ticking text={(now) => tileTime(bot, now)} /></span>
          <span className="cfab-cc-tile__where">{tileWhere(bot)}</span>
          <button type="button" className="cfab-cc-tile__action" title="Pop out" aria-label="Pop out" disabled={!rule.isOpenable} onClick={only(() => onPopOut(bot.id))}>
            <ExternalLink size={14} />
          </button>
          <button type="button" className="cfab-cc-tile__action" title="End" aria-label="End" disabled={!rule.isEndable} onClick={only(() => onEnd(bot))}>
            <Square size={13} />
          </button>
        </div>
      </div>
    </div>
  )
}

interface Size { width: number; height: number }

function useSizeOf(find: () => Element | null | undefined): Size | null {
  const [size, setSize] = useState<Size | null>(null)
  const findRef = useRef(find)
  useEffect(() => {
    const element = findRef.current()
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setSize({ width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return size
}

/** A tile that scrolls out of sight lets go of its session, which keeps running. */
function useIsInSight(element: RefObject<HTMLElement | null>): boolean {
  const [isInSight, setIsInSight] = useState(false)
  useEffect(() => {
    if (!element.current) return
    const observer = new IntersectionObserver((entries) => setIsInSight(entries.at(-1)?.isIntersecting ?? false))
    observer.observe(element.current)
    return () => observer.disconnect()
  }, [element])
  return isInSight
}

function Picture({ bot, isPageShown }: Pick<SessionTileProps, 'bot' | 'isPageShown'>) {
  const frame = useRef<HTMLDivElement>(null)
  const terminal = useRef<HTMLDivElement>(null)
  const isInSight = useIsInSight(frame)
  // Declared before the sizes are looked for, because it makes the element whose size is the picture's own.
  const { told, tryAgain } = usePassiveTerminal(terminal, {
    sessionId: bot.id, isHeld: bot.hold === 'helper', startedAt: bot.spawnedAt, isShown: isInSight, isPageShown
  })
  const room = useSizeOf(() => frame.current)
  const own = useSizeOf(() => terminal.current?.querySelector('.xterm'))
  // The grid changes the scale only; the session is never resized for a tile.
  const scale = room && own ? Math.min(room.width / own.width, room.height / own.height) : 1
  return (
    <div ref={frame} className="cfab-cc-tile__frame">
      <div ref={terminal} className="cfab-cc-tile__terminal-natural" style={{ transform: `scale(${scale})` }} />
      {told && (
        <div className="cfab-cc-tile__notice" onClick={keepFromCard} onKeyDown={keepFromCard}>
          <ViewNotice told={told} onTryAgain={tryAgain} />
        </div>
      )}
    </div>
  )
}
