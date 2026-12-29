import { useEffect, useRef, useState } from 'react'
import type { RunToReview, SessionInfo } from '../../shared/ipc'
import { crewText } from '../../shared/bots/botText'
import { crewGroups, endedLine, groupCount, isBot, type CrewGroup } from '../../shared/bots/crew'
import { reviewFits, searchBots } from '../../shared/bots/botSearch'
import { cardsThatNeedYou } from '../../shared/bots/stoppedTogether'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { BotFace } from './BotFace'
import { NeedsYouCard, WorkingCard } from './CrewCards'
import { FinishedRow, NotConnectedRow, RestingRow } from './CrewRows'
import { useOpenBotStore } from './openBotStore'
import { ReviewCard } from './ReviewCard'
import { StoppedTogetherCard } from './StoppedTogetherCard'
import { useSessions, useBotsStore } from './botsStore'
import { useCrewStore } from './crewStore'
import { useBotMemory, useEndedBots, usePageNotes, useRunsToReview, useSinceLast } from './crewData'
import { tooltipOf } from './tooltip'
import type { BotMenu } from './useBotMenu'

export interface CrewProps {
  query: string
  menu: BotMenu
  onShowEnded: () => void
  /** False while the page is behind another one. */
  isShown: boolean
}

export function Crew({ query, menu, onShowEnded, isShown }: CrewProps) {
  const bots = useSessions().filter((session) => isBot(session) && session.look !== 'ended')
  const isLoading = useBotsStore((state) => state.isLoading)
  const found = searchBots(bots, query)
  const notes = usePageNotes()
  const allReviews = useRunsToReview()
  const reviews = allReviews.filter((review) => reviewFits(review, query))
  const isCovered = useOpenBotStore((state) => state.id !== null)
  const since = useSinceLast(isShown && !isCovered)
  const openSettings = useWorkbenchStore((state) => state.openSettings)
  const page = useRef<HTMLDivElement>(null)
  const { wanted, want } = useCrewStore()

  // Runs after each drawing, because the bot may not be in the list yet when it is asked for.
  useEffect(() => {
    const place = wanted && page.current?.querySelector<HTMLElement>(`[data-bot="${CSS.escape(wanted)}"]`)
    if (!place) return
    place.scrollIntoView({ block: 'center' })
    place.focus({ preventScroll: true })
    want(null)
  })

  if (isLoading) return null
  const text = reviews.length > 0 ? null : crewText(allReviews.length > 0 ? [...bots, ...allReviews] : bots, found, query)
  return (
    <div ref={page} className="cfab-crew">
      {notes.top && (
        <p className="cfab-crew__note">
          {notes.top} <button type="button" className="cfab-crew-link" onClick={() => openSettings('sessions')}>Sessions</button>
        </p>
      )}
      {since.line && (
        <p className="cfab-crew__since" role="status">
          <span><strong>Since you were last here:</strong> {since.line}</span>
          <button type="button" className="cfab-crew-link" onClick={since.clear}>Clear</button>
        </p>
      )}
      {text && <p className="cfab-crew__empty">{text}</p>}
      {crewGroups(found, reviews.length).map((group) => <Group key={group.key} group={group} reviews={reviews} menu={menu} />)}
      <EndedLine menu={menu} onShowEnded={onShowEnded} />
      {notes.bottom && <p className="cfab-crew__note">{notes.bottom}</p>}
    </div>
  )
}

function Group({ group, reviews, menu }: { group: CrewGroup; reviews: readonly RunToReview[]; menu: BotMenu }) {
  if (group.key === 'finished') return <FinishedGroup group={group} menu={menu} />
  if (group.key === 'resting') return <RestingGroup group={group} menu={menu} />
  const { key, name, bots } = group
  return (
    <section className={`cfab-crew-group cfab-crew-group--${key}`} aria-label={name}>
      <GroupHead name={name} count={groupCount(group, reviews.length)} />
      {key === 'not-connected'
        ? <ul className="cfab-crew-rows">{bots.map((bot) => <NotConnectedRow key={bot.id} bot={bot} menu={menu} />)}</ul>
        : (
          <div className="cfab-crew-cards">
            {key === 'needs-you'
              ? cardsThatNeedYou(bots).map((card) => ('bots' in card
                ? <StoppedTogetherCard key={card.key} card={card} menu={menu} />
                : <NeedsYouCard key={card.id} bot={card} menu={menu} />))
              : bots.map((bot) => <WorkingCard key={bot.id} bot={bot} menu={menu} />)}
            {key === 'needs-you' && reviews.map((review) => <ReviewCard key={review.runId} review={review} />)}
          </div>
        )}
    </section>
  )
}

function GroupHead({ name, count }: { name: string; count: number }) {
  return <h2 className="cfab-crew-group__name">{name} <span className="cfab-crew-group__count">{count}</span></h2>
}

function FinishedGroup({ group: { name, bots }, menu }: { group: CrewGroup; menu: BotMenu }) {
  return (
    <section className="cfab-crew-group cfab-crew-group--finished" aria-label={name}>
      <div className="cfab-crew-group__head">
        <GroupHead name={name} count={bots.length} />
        {bots.length > 1 && <button type="button" className="cfab-crew-button" onClick={() => menu.rest(bots)}>Set all to resting</button>}
      </div>
      <ul className="cfab-crew-rows cfab-crew-rows--framed">
        {bots.map((bot) => <FinishedRow key={bot.id} bot={bot} menu={menu} />)}
      </ul>
    </section>
  )
}

function RestingGroup({ group: { name, bots }, menu }: { group: CrewGroup; menu: BotMenu }) {
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const memory = useBotMemory(true)
  // A bot that works again has left the group, and with it the choice.
  const chosen: SessionInfo[] = bots.filter(({ id }) => ticked.has(id))

  function tick(id: string, isTicked: boolean): void {
    const next = new Set(chosen.map((bot) => bot.id))
    if (isTicked) next.add(id)
    else next.delete(id)
    setTicked(next)
  }

  return (
    <section className="cfab-crew-group cfab-crew-group--resting" aria-label={name}>
      <div className="cfab-crew-group__head">
        <GroupHead name={name} count={bots.length} />
        {chosen.length > 0 && (
          <button type="button" className="cfab-crew-button" onClick={() => menu.requestEnd(chosen)}>End {chosen.length} selected</button>
        )}
      </div>
      <ul className="cfab-crew-rows cfab-crew-rows--framed">
        {bots.map((bot) => (
          <RestingRow key={bot.id} bot={bot} menu={menu} memory={memory[bot.id]} isTicked={ticked.has(bot.id)} onTick={(isTicked) => tick(bot.id, isTicked)} />
        ))}
      </ul>
    </section>
  )
}

function EndedLine({ menu, onShowEnded }: { menu: BotMenu; onShowEnded: () => void }) {
  const [openedAt] = useState(() => Date.now())
  const ended = useEndedBots()
  const line = ended && endedLine(ended, Math.max(openedAt, ended[0]?.ended?.at ?? 0))
  if (!line) return null
  return (
    <div className="cfab-crew-ended">
      {line.faces.map((bot) => (
        <span key={bot.id} title={tooltipOf(bot)} onContextMenu={(event) => menu.openMenu(event, bot)}>
          <BotFace job={bot.job} look="ended" size={24} />
        </span>
      ))}
      <span>{line.text}</span>
      <button type="button" className="cfab-crew-link" onClick={onShowEnded}>{line.link}</button>
    </div>
  )
}
