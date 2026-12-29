// The status bar's mark for the subscriptions, and the panel with every limit that opens from it.
import { useEffect, useRef, useState, type RefObject } from 'react'
import { Gauge, RefreshCw } from 'lucide-react'
import { duration } from '../../shared/bots/botText'
import {
  levelOf, resetWords, shownLimits, usageMarks, USAGE_NAMES, wholePercent,
  type UsageLimit, type UsageReading, type UsageView
} from '../../shared/usage'
import { cx } from '../components/shared/classNames'
import { useUsage } from '../hooks/useUsage'
import { useWorkbenchStore } from './workbenchStore'
import './usage.css'

export function UsageMeter() {
  const { view, hidden, now } = useUsage()
  const [isOpen, setIsOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const marks = usageMarks(view, hidden, now)
  if (marks.length === 0 && !isOpen) return null

  function open(): void {
    setIsOpen(true)
    void window.cfab.usage.refresh().catch(() => {})
  }

  function close(hasFocus: boolean): void {
    setIsOpen(false)
    if (hasFocus) button.current?.focus()
  }

  return (
    <>
      <button
        ref={button}
        type="button"
        className="cfab-usage-meter"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label={`Subscription usage. ${marks.map(({ title }) => title).join('. ')}`}
        title={marks.map(({ title }) => title).join('\n')}
        onClick={() => (isOpen ? close(false) : open())}
      >
        <Gauge size={12} aria-hidden="true" />
        {marks.map(({ client, text, level }) => <span key={client} className={`cfab-usage--${level}`}>{text}</span>)}
      </button>
      {isOpen && <UsagePanel view={view} hidden={hidden} now={now} opener={button} onClose={close} />}
    </>
  )
}

interface UsagePanelProps {
  view: UsageView
  hidden: string[]
  now: number
  opener: RefObject<HTMLButtonElement | null>
  onClose: (hasFocus: boolean) => void
}

function UsagePanel({ view, hidden, now, opener, onClose }: UsagePanelProps) {
  const panel = useRef<HTMLDivElement>(null)
  const openSettings = useWorkbenchStore((state) => state.openSettings)
  const checked = view.readings.flatMap(({ checkedAt }) => checkedAt ?? [])
  const readings = view.readings.filter(({ state }) => state !== 'absent')

  useEffect(() => {
    panel.current?.focus({ preventScroll: true })
  }, [])

  useEffect(() => {
    const clickElsewhere = (event: PointerEvent): void => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !opener.current?.contains(target)) onClose(false)
    }
    document.addEventListener('pointerdown', clickElsewhere, true)
    return () => document.removeEventListener('pointerdown', clickElsewhere, true)
  }, [onClose, opener])

  return (
    <div
      ref={panel}
      className="cfab-usage-panel"
      role="dialog"
      aria-label="Subscription usage"
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        event.stopPropagation()
        onClose(true)
      }}
    >
      <h2 className="cfab-usage-panel__title">Subscription usage</h2>
      {readings.map((reading) => <Program key={reading.client} reading={reading} limits={shownLimits(reading, hidden)} now={now} />)}
      <footer className="cfab-usage-panel__foot">
        <span role="status">{view.isChecking ? 'Checking…' : checked.length > 0 ? checkedWords(now - Math.min(...checked)) : ''}</span>
        <button type="button" onClick={() => { onClose(false); openSettings('usage') }}>Settings</button>
        <button type="button" disabled={view.isChecking} onClick={() => void window.cfab.usage.refresh().catch(() => {})}>
          <RefreshCw size={12} className={cx(view.isChecking && 'dv-spin')} aria-hidden="true" /> Refresh
        </button>
      </footer>
    </div>
  )
}

const checkedWords = (ago: number): string => (ago < 60_000 ? 'Checked just now' : `Checked ${duration(ago)} ago`)

function Program({ reading, limits, now }: { reading: UsageReading; limits: UsageLimit[]; now: number }) {
  return (
    <section className="cfab-usage-panel__program">
      <h3>{USAGE_NAMES[reading.client].long}</h3>
      {reading.state === 'checking' && <p>Checking…</p>}
      {reading.state === 'unknown' && <p>Unknown. {reading.reason}</p>}
      {reading.state === 'none' && <p>{reading.reason}</p>}
      {reading.state === 'known' && limits.length === 0 && <p>All its limits are hidden in Settings.</p>}
      {limits.map((limit) => {
        const percent = wholePercent(limit.left)
        return (
          <div key={limit.id} className="cfab-usage-limit">
            <span className="cfab-usage-limit__name">{limit.label}</span>
            <span className={`cfab-usage-limit__left cfab-usage--${levelOf(limit.left)}`}>{percent}% left</span>
            <span className="cfab-usage-limit__bar" aria-hidden="true">
              <span className={`cfab-usage-limit__fill cfab-usage-limit__fill--${levelOf(limit.left)}`} style={{ width: `${percent}%` }} />
            </span>
            <span className="cfab-usage-limit__reset">{resetWords(limit.resets, now)}</span>
          </div>
        )
      })}
    </section>
  )
}

export default UsageMeter
