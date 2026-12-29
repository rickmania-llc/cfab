// Every feature on its way from the idea to done, with the bots that work on it.
import { memo, useMemo, useState } from 'react'
import { BookOpen, Mountain } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { Work } from '../../shared/bots/botWork'
import { helperHeads } from '../../shared/bots/smallCard'
import { workText } from '../../shared/bots/botText'
import { FLOOR_COLUMNS, botLine, cardLine, floorOf, notConnectedLine, type FloorCard, type FloorColumn, type FloorRow } from '../../shared/bots/columns'
import { openEntity } from '../workbench/openEntity'
import { BotFace } from './BotFace'
import { BotFaces } from './BotFaces'
import { Ticking } from './botClock'
import { useBotsStore, useSessions } from './botsStore'
import { useIndexShown } from './crewData'
import { StepButton } from './NextStepButton'
import { useFloor } from './useFloor'
import './floor.css'

const FACE = 38
const HEAD = 18

export interface FloorProps {
  query: string
  /** False while the page is behind another one. */
  isShown: boolean
  onShowCrew: () => void
}

export function Floor({ query, isShown, onShowCrew }: FloorProps) {
  const floor = useFloor(isShown)
  const sessions = useSessions()
  const isLoading = useBotsStore((state) => state.isLoading)
  const [showsFinished, setShowsFinished] = useState(false)
  const view = useMemo(() => floor && floorOf(floor, sessions, query, showsFinished), [floor, sessions, query, showsFinished])
  if (!view || isLoading) return null
  const { rows, finished, knowledge, elsewhere, notConnected } = view
  const isEmpty = rows.length === 0 && !finished && knowledge.length === 0 && elsewhere.length === 0 && notConnected.length === 0
  return (
    <div className="cfab-floor">
      {isEmpty
        ? <p className="cfab-crew__empty">{query.trim() ? `No bot and no work fits "${query.trim()}".` : 'No epics yet.'}</p>
        : rows.length > 0 && <div className="cfab-floor__names" aria-hidden="true">{FLOOR_COLUMNS.map(({ key, name }) => <span key={key}>{name}</span>)}</div>}
      {rows.map((row) => <EpicRow key={row.epic.slug} row={row} />)}
      {knowledge.length > 0 && (
        <section className="cfab-floor__row" aria-label="Knowledge">
          <h2 className="cfab-floor__epic"><BookOpen size={15} aria-hidden="true" />Knowledge</h2>
          <div className="cfab-floor__wide">
            {knowledge.map(({ project, bots }) => (
              <BotsCard key={project} name={bots[0].link?.title ?? project} bots={bots} work={{ kind: 'project', project }} onOpen={() => openEntity({ entityType: 'project', ref: { project } })} />
            ))}
          </div>
        </section>
      )}
      {elsewhere.length > 0 && (
        <section className="cfab-floor__row" aria-label="Elsewhere">
          <h2 className="cfab-floor__epic">Elsewhere</h2>
          <div className="cfab-floor__wide">{elsewhere.map((bot) => <BotsCard key={bot.id} name={bot.link ? workText(bot) : bot.name} bots={[bot]} work={{ kind: 'bot', id: bot.id }} />)}</div>
        </section>
      )}
      {notConnected.length > 0 && (
        <p className="cfab-floor__line">
          <BotFace job={notConnected[0].job} look="not-connected" size={24} isHidden />
          {notConnectedLine(notConnected)} <button type="button" className="cfab-crew-link" onClick={onShowCrew}>{notConnected.length === 1 ? 'Show it in Crew' : 'Show them in Crew'}</button>
        </p>
      )}
      {finished && <p className="cfab-floor__line"><button type="button" className="cfab-crew-link" onClick={() => setShowsFinished(true)}>{finished}</button></p>}
    </div>
  )
}

function EpicRow({ row: { epic, columns, more } }: { row: FloorRow }) {
  const open = (): void => openEntity({ entityType: 'epic', ref: { epic: epic.slug } })
  return (
    <section className="cfab-floor__row" aria-label={epic.name}>
      <h2 className="cfab-floor__epic">
        <Mountain size={15} aria-hidden="true" />
        <button type="button" onClick={open}>{epic.name}</button>
      </h2>
      {FLOOR_COLUMNS.map(({ key, name }) => (
        <ul key={key} className={`cfab-floor__column cfab-floor__column--${key}`} aria-label={name}>
          {columns[key].map(({ entry, bots }) => <Card key={entry.feature.slug} entry={entry} bots={bots} column={key} />)}
          {key === 'done' && more && <li><button type="button" className="cfab-crew-link" onClick={open}>{more}</button></li>}
        </ul>
      ))}
    </section>
  )
}

const areSame = (one: readonly SessionInfo[], other: readonly SessionInfo[]): boolean => one.length === other.length && one.every((bot, at) => bot === other[at])

/** Ten changes a second and many bots must not draw every card again. */
const Card = memo(function Card({ entry, bots }: FloorCard & { column: FloorColumn }) {
  const { epic, feature, next, runs } = entry
  const ref: EntityRef = { entityType: 'feature', ref: { epic, feature: feature.slug } }
  return (
    <li className={bots.length > 0 ? 'cfab-floor-card cfab-floor-card--with-bots' : 'cfab-floor-card'}>
      {bots.length > 0 && (
        <div className="cfab-floor-card__bots">
          <BotFaces bots={bots} size={FACE} work={{ kind: 'feature', epic, feature: feature.slug }} />
          <Heads bots={bots} />
        </div>
      )}
      <button type="button" className="cfab-floor-card__open" title={feature.name} onClick={() => openEntity(ref)}>
        <span className="cfab-floor-card__name">{feature.name}</span>
        {feature.type === 'dev_frd' && <span className="cfab-floor-card__label">Dev FRD</span>}
        <span className="cfab-floor-card__line"><Ticking text={(now) => cardLine(entry, bots, now)} /></span>
      </button>
      {next && <StepButton facts={{ epic, feature, runs }} className="cfab-crew-button cfab-floor-card__next" />}
    </li>
  )
}, (one, other) => one.entry === other.entry && one.column === other.column && areSame(one.bots, other.bots))

function Heads({ bots }: { bots: readonly SessionInfo[] }) {
  return bots.map((bot) => {
    const { heads, more, titles } = helperHeads(bot.helpers)
    if (heads.length === 0) return null
    return (
      <span key={bot.id} className="cfab-floor-card__heads" title={titles}>
        {heads.map(({ id }) => <BotFace key={id} job={bot.job} look="working" size={HEAD} isHidden />)}
        {more}
      </span>
    )
  })
}

/** A project or other work with its bots. */
function BotsCard({ name, bots, work, onOpen }: { name: string; bots: readonly SessionInfo[]; work: Work; onOpen?: () => void }) {
  const [first] = bots
  useIndexShown(bots.find(({ job }) => job === 'index') ?? first)
  const line = bots.map(botLine).find((text) => text !== null) ?? (first.doing || 'Resting')
  return (
    <div className="cfab-floor-card cfab-floor-card--wide">
      <BotFaces bots={bots} size={FACE} work={work} />
      <Heads bots={bots} />
      <div>
        {onOpen ? <button type="button" className="cfab-floor-card__name" onClick={onOpen}>{name}</button> : <span className="cfab-floor-card__name">{name}</span>}
        <span className="cfab-floor-card__line">{line}</span>
      </div>
    </div>
  )
}
