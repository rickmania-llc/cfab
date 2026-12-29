// The card of a bot over its face on the work. The workbench has one of these, whatever page the face is on.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { duration, jobWithStep, lookBadge, needInBar, whereText } from '../../shared/bots/botText'
import { botOfCard, type OpenCard } from '../../shared/bots/smallCard'
import { BotFace } from './BotFace'
import { closeBotCard, followFace, useBotCardStore } from './botCardStore'
import { Ticking } from './botClock'
import { useSessions } from './botsStore'
import { NeedsBody } from './CrewCards'
import { HelperHeads } from './HelperHeads'
import { IndexBar } from './IndexBar'
import { NextStepOfBot } from './NextStepOfBot'
import { WORKBENCH } from './openBot'
import { useOpenBotStore } from './openBotStore'
import { RunBars } from './RunBars'
import { useBotMenu } from './useBotMenu'
import './crew.css'

const EDGE = 8

const isEscape = (event: Pick<KeyboardEvent, 'key' | 'shiftKey' | 'defaultPrevented'>): boolean => event.key === 'Escape' && !event.shiftKey && !event.defaultPrevented

export function BotPopover() {
  const open = useBotCardStore((state) => state.open)
  const sessions = useSessions()
  const bot = botOfCard(open, sessions)
  const hasLeft = open !== null && bot === undefined
  const isCovered = useOpenBotStore((state) => state.id !== null)
  useEffect(() => { if (hasLeft || isCovered) closeBotCard() }, [hasLeft, isCovered])
  useEffect(followFace, [sessions])
  return open && bot ? <Card key={open.id} open={open} bot={bot} /> : null
}

function Card({ open: { at }, bot }: { open: OpenCard; bot: SessionInfo }) {
  const menu = useBotMenu(WORKBENCH)
  const card = useRef<HTMLDivElement>(null)
  const [place, setPlace] = useState({ left: at.x, top: at.y })

  // It may grow with what the bot asks, so it is kept in the window after each drawing.
  useLayoutEffect(() => {
    const box = card.current?.getBoundingClientRect()
    if (!box) return
    const left = Math.max(EDGE, Math.min(at.x, window.innerWidth - box.width - EDGE))
    const top = Math.max(EDGE, Math.min(at.y, window.innerHeight - box.height - EDGE))
    if (left !== place.left || top !== place.top) setPlace({ left, top })
  })

  // The button that gave an answer goes with the request, and the focus would go with it.
  useLayoutEffect(() => { if (document.activeElement === document.body) card.current?.focus({ preventScroll: true }) }, [bot])

  useEffect(() => {
    card.current?.focus({ preventScroll: true })
    const clickElsewhere = (event: PointerEvent): void => {
      // A click on a face says itself what it does.
      const target = event.target instanceof Element ? event.target : null
      if (!card.current?.contains(target) && !target?.closest('[data-bot-face]')) closeBotCard(false)
    }
    // While an answer is on its way its button is off, and then keys go to the page.
    const escapeOnPage = (event: KeyboardEvent): void => { if (event.target === document.body && isEscape(event)) closeBotCard() }
    document.addEventListener('pointerdown', clickElsewhere, true)
    document.addEventListener('keydown', escapeOnPage)
    return () => {
      document.removeEventListener('pointerdown', clickElsewhere, true)
      document.removeEventListener('keydown', escapeOnPage)
    }
  }, [])

  const { need, look } = bot
  const [action, label] = menu.canOpen(bot) ? ['open', 'Open'] as const : ['reopen', 'Reopen'] as const
  return (
    <div
      ref={card}
      className="cfab-bot-card"
      role="dialog"
      aria-label={bot.name}
      tabIndex={-1}
      style={place}
      onKeyDown={(event) => {
        if (!isEscape(event)) return
        event.stopPropagation()
        closeBotCard()
      }}
    >
      <header className="cfab-bot-card__head">
        <BotFace job={bot.job} look={look} need={need} size={44} />
        <div>
          <h3 className="cfab-bot-card__name" title={bot.name}>{jobWithStep(bot)}</h3>
          <p className={need ? 'cfab-bot-card__look cfab-bot-card__look--needs-you' : 'cfab-bot-card__look'}>
            {need ? needInBar(need) : lookBadge(look)}, <Ticking text={(now) => duration(now - bot.since)} />
          </p>
        </div>
      </header>
      {need
        ? <NeedsBody bot={bot} menu={menu} />
        : (
          <>
            {bot.run?.status === 'running' && <RunBars run={bot.run} />}
            {bot.job === 'index' && <IndexBar bot={bot} />}
            {bot.doing && <p className="cfab-crew-card__line">{bot.doing}</p>}
            <HelperHeads bot={bot} />
            <div className="cfab-crew-card__actions">
              <span className="cfab-crew-card__where">{whereText(bot)}</span>
              <NextStepOfBot bot={bot} />
              {(action === 'open' || bot.canReopen) && <button type="button" className="cfab-crew-button" onClick={() => menu.act(action, bot)}>{label}</button>}
            </div>
          </>
        )}
      {menu.layer}
    </div>
  )
}
