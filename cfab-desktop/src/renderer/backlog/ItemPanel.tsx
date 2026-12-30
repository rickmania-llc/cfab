import { useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { ArrowUpRight, ChevronDown, ChevronUp, ClipboardList, ScanSearch, X } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import type { BacklogItem, BacklogSighting } from '../../shared/backlogShapes'
import { actsOf, capital, neighbours, statesAfter, withOnTheWay, type OnTheWay } from '../../shared/backlog/backlogRows'
import { agoText, counted, dayText, featureSection, historyLines, resultText, sourceWords, whereSection } from '../../shared/backlog/backlogText'
import { IMPACTS, TYPES } from '../../shared/backlog/backlogView'
import { MarkdownSkeleton, MarkdownViewer } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useCodeFile } from '../code/hooks/useCodeFile'
import { openSourceCitation } from '../workbench/openEntity'
import { useBacklogChanges, useBacklogItem } from './useBacklog'
import { useKeptFocus } from './useKeptFocus'
import type { BacklogActs } from './useBacklogActs'

export interface ItemPanelProps {
  project: string
  /** Where the project's code is on this computer; null when it is not here. */
  root: string | null
  name: string
  /** The items in their present order, for the way to the neighbours. */
  shown: readonly string[]
  onTheWay: OnTheWay
  width: number | null
  now: Date
  acts: BacklogActs
  onWidthChange: (width: number) => void
  onGoTo: (item: string) => void
  onClose: () => void
  onDismiss: (item: BacklogItem) => void
  onFixed: (item: BacklogItem) => void
  onPlan: (items: string[]) => void
  onCheck: (items: string[]) => void
  onOpenEntity: (ref: EntityRef) => void
}

const NARROWEST = 320
const WIDEST = 900

function Section({ title, children, beside }: { title: string; children: ReactNode; beside?: ReactNode }) {
  return (
    <section className="cfab-backlog-panel__section">
      <div className="cfab-backlog-panel__title"><h4>{title}</h4>{beside}</div>
      {children}
    </section>
  )
}

/** The edge between the list and the panel, for the pointer and for the arrow keys. */
function Edge({ width, onWidthChange }: { width: number | null; onWidthChange: (width: number) => void }) {
  const clamp = (wanted: number): number => Math.round(Math.min(WIDEST, Math.max(NARROWEST, wanted)))
  const widthOf = (edge: HTMLElement): number => edge.parentElement?.offsetWidth ?? 500

  function handlePointerDown(event: PointerEvent<HTMLDivElement>): void {
    const edge = event.currentTarget
    const right = edge.parentElement?.getBoundingClientRect().right ?? 0
    edge.setPointerCapture(event.pointerId)
    const move = (moved: globalThis.PointerEvent): void => onWidthChange(clamp(right - moved.clientX))
    const stop = (): void => edge.removeEventListener('pointermove', move)
    edge.addEventListener('pointermove', move)
    edge.addEventListener('pointerup', stop, { once: true })
    edge.addEventListener('pointercancel', stop, { once: true })
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    const step = event.key === 'ArrowLeft' ? 20 : event.key === 'ArrowRight' ? -20 : 0
    if (step === 0) return
    event.preventDefault()
    onWidthChange(clamp(widthOf(event.currentTarget) + step))
  }

  return (
    <div
      className="cfab-backlog-panel__edge"
      role="separator"
      aria-orientation="vertical"
      aria-label="Width of the item"
      aria-valuemin={NARROWEST}
      aria-valuemax={WIDEST}
      aria-valuenow={width ?? 500}
      tabIndex={0}
      onPointerDown={handlePointerDown}
      onKeyDown={handleKeyDown}
    />
  )
}

function Seen({ sighting, item, now, onOpenEntity }: { sighting: BacklogSighting; item: BacklogItem; now: Date; onOpenEntity: (ref: EntityRef) => void }) {
  const { run, text } = sourceWords(sighting)
  const isOther = sighting.source.kind === 'person' && sighting.source.name !== null && Boolean(sighting.description || sighting.title !== item.title)
  return (
    <li>
      <span className="cfab-backlog-muted">{dayText(sighting.at, now)}</span>
      <div>
        {run && <button type="button" className="cfab-backlog-link" onClick={() => onOpenEntity({ entityType: 'run', ref: { run: run.id } })}>{run.label}</button>}
        {text}
        {isOther && (
          <details>
            <summary>Their words</summary>
            <p className="cfab-backlog-text">{[sighting.title, sighting.description].filter(Boolean).join('\n\n')}</p>
          </details>
        )}
      </div>
    </li>
  )
}

export function ItemPanel(props: ItemPanelProps) {
  const { project, root, name, shown, onTheWay, width, now, acts, onWidthChange, onGoTo, onClose, onDismiss, onFixed, onPlan, onCheck, onOpenEntity } = props
  const { read, data } = useBacklogItem(project, name)
  const { data: changes } = useBacklogChanges(project, [name])
  const path = data?.place?.path ?? undefined
  const file = useCodeFile(root ?? undefined, path)
  const [asking, setAsking] = useState<string | null>(null)
  const kept = useKeptFocus<HTMLElement>()
  const { previous, next } = neighbours(shown, name)
  const item = data && withOnTheWay([data], onTheWay)[0]

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key !== 'Escape' || event.defaultPrevented) return
    event.stopPropagation()
    onClose()
  }

  function handleState(state: string): void {
    if (!item || !statesAfter(item.state).some((each) => each === state)) return
    if (state === 'open') putBack(item)
    else if (state === 'planned') onPlan([item.item])
    else if (state === 'fixed') onFixed(item)
    else onDismiss(item)
  }

  function putBack(from: BacklogItem): void {
    if (from.state === 'planned' && from.plan && !from.feature_missing) acts.takeOut(from.item, from.plan)
    else acts.reopen(from)
  }

  const head = (
    <div className="cfab-backlog-panel__bar">
      <span className="cfab-backlog-mono">{name}</span>
      <button type="button" className="cfab-backlog-icon" aria-label="Previous item" title="Previous item" disabled={!previous} onClick={() => previous && onGoTo(previous)}><ChevronUp size={14} /></button>
      <button type="button" className="cfab-backlog-icon" aria-label="Next item" title="Next item" disabled={!next} onClick={() => next && onGoTo(next)}><ChevronDown size={14} /></button>
      <button type="button" autoFocus className="cfab-backlog-icon" aria-label="Close" title="Close" onClick={onClose}><X size={14} /></button>
    </div>
  )
  const frame = (content: ReactNode): ReactNode => (
    <aside {...kept} className="cfab-backlog-panel" aria-label={`Item ${name}`} style={width === null ? undefined : { width }} onKeyDown={handleKeyDown}>
      <Edge width={width} onWidthChange={onWidthChange} />
      {content}
    </aside>
  )

  if (!item) {
    const notice = read && read.state !== 'ok' && read.state !== 'unavailable' ? read.message : null
    return frame(<><div className="cfab-backlog-panel__head">{head}</div><div className="cfab-backlog-panel__body" tabIndex={-1} data-focus-home>{notice ? <p role="alert">{notice}</p> : <MarkdownSkeleton />}</div></>)
  }

  const feature = featureSection(item)
  const isRead = file.content !== undefined && !file.isLoading
  const where = whereSection(item.place, isRead ? { exists: file.exists, content: file.content ?? '' } : null, changes?.items[0]?.status ?? null)
  const { last_check: check } = item
  const openPlace = (at: string, line: number | null): void => {
    if (root) openSourceCitation(project, root, at, line ?? undefined)
  }

  return frame(
    <>
      <div className="cfab-backlog-panel__head">
        {head}
        <h3>{item.title}</h3>
        <div className="cfab-backlog-panel__choices">
          <label>
            Type{!item.type_sure && ' (not sure)'}
            <select className="cfab-backlog-select" value={item.type} onChange={(event) => acts.change(item, { type: event.target.value })}>
              {TYPES.map((type) => <option key={type} value={type}>{capital(type)}</option>)}
            </select>
          </label>
          <label>
            Impact
            <select className="cfab-backlog-select" value={item.impact} onChange={(event) => acts.change(item, { impact: event.target.value })}>
              {IMPACTS.map((impact) => <option key={impact} value={impact}>{capital(impact)}</option>)}
            </select>
          </label>
          <label>
            State
            <select className="cfab-backlog-select" value={item.state} onChange={(event) => handleState(event.target.value)}>
              {[item.state, ...statesAfter(item.state)].map((state) => <option key={state} value={state}>{capital(state)}</option>)}
            </select>
          </label>
        </div>
      </div>

      <div className="cfab-backlog-panel__body" tabIndex={-1} data-focus-home>
        <Section title="What is wrong">{item.description ? <MarkdownViewer content={item.description} /> : <p className="cfab-backlog-muted">Nothing was written down.</p>}</Section>
        {item.consequence && <Section title="What it can lead to"><MarkdownViewer content={item.consequence} /></Section>}
        {where.place && (
          <Section
            title="Where"
            beside={where.isLink ? (
              <button type="button" className="cfab-backlog-link cfab-backlog-mono" onClick={() => openPlace(item.place?.path ?? '', item.place?.line ?? null)}>
                {where.place} <ArrowUpRight size={11} aria-hidden="true" />
              </button>
            ) : <span className="cfab-backlog-mono">{where.place}</span>}
          >
            {where.notice && <p className="cfab-backlog-notice">{where.notice}</p>}
            {where.lines.length > 0 && (
              <pre className="cfab-backlog-code">
                {where.lines.map(({ number, text, isPlace }) => (
                  <div key={number} className={cx(isPlace && 'cfab-backlog-code__line')}><span>{number}</span>{text}</div>
                ))}
              </pre>
            )}
          </Section>
        )}
        <Section title={check ? `Last check: ${resultText(check.result)}, ${agoText(check.at, now)}` : 'Last check: never'}>
          {check?.evidence.map(({ ref, note }, index) => (
            <div key={index}>{ref && <span className="cfab-backlog-mono">{ref}</span>}{note && <p>{note}</p>}</div>
          ))}
          {check?.note && <p>{check.note}</p>}
        </Section>
        {item.merged_from.map((joined) => (
          <Section key={joined} title="Joined">
            <div className="cfab-backlog-panel__line">
              <span>Also holds item {joined.split('-').at(-1)}</span>
              <button type="button" className="cfab-backlog-btn" onClick={() => acts.takeApart(joined)}>Take apart</button>
            </div>
          </Section>
        ))}
        <Section title={`Seen ${counted(item.sightings.length, 'time')}`}>
          <ul className="cfab-backlog-days">{item.sightings.map((sighting, index) => <Seen key={index} sighting={sighting} item={item} now={now} onOpenEntity={onOpenEntity} />)}</ul>
        </Section>
        <Section title="History">
          <ul className="cfab-backlog-days">
            {historyLines(item).map(({ at, text, note }, index) => (
              <li key={index}><span className="cfab-backlog-muted">{dayText(at, now)}</span><div>{text}{note && <p className="cfab-backlog-muted cfab-backlog-text">{note}</p>}</div></li>
            ))}
          </ul>
        </Section>
        {feature && (
          <Section title="Its feature">
            {feature.link ? (
              <button
                type="button"
                className="cfab-backlog-link"
                onClick={() => feature.link && onOpenEntity({ entityType: 'feature', ref: { epic: feature.link.epic, feature: feature.link.feature } })}
              >
                {feature.text}
              </button>
            ) : <p>{feature.text}</p>}
            {feature.canPutBack && <button type="button" className="cfab-backlog-btn" onClick={() => acts.reopen(item)}>Put back to open</button>}
          </Section>
        )}
      </div>

      <div className="cfab-backlog-panel__foot">
        {actsOf(item.state).map((act) => {
          switch (act) {
            case 'plan': return <button key={act} type="button" className="cfab-backlog-btn cfab-backlog-btn--main" onClick={() => onPlan([item.item])}><ClipboardList size={13} aria-hidden="true" /> Plan it</button>
            case 'check': return <button key={act} type="button" className="cfab-backlog-btn" onClick={() => onCheck([item.item])}><ScanSearch size={13} aria-hidden="true" /> Have it checked</button>
            case 'dismiss': return <button key={act} type="button" className="cfab-backlog-btn cfab-backlog-btn--last" onClick={() => onDismiss(item)}>Dismiss</button>
            case 'takeOut': return asking === item.item
              ? <span key={act} className="cfab-backlog-panel__line">FRD, RD and plan still name it. <button type="button" className="cfab-backlog-btn" onClick={() => { setAsking(null); putBack(item) }}>Take it out</button></span>
              : <button key={act} type="button" className="cfab-backlog-btn" onClick={() => setAsking(item.item)}>Take out of {item.plan?.feature}</button>
            default: return <button key={act} type="button" className="cfab-backlog-btn" onClick={() => acts.reopen(item)}>Open it again</button>
          }
        })}
      </div>
    </>
  )
}
