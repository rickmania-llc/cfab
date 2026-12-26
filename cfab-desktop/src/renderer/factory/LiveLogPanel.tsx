// LiveLogPanel (RD d12-factory-panels R2 -- PORT verbatim, SOURCE
// `cfab-ui/frontend/src/components/factory/LiveLogPanel.tsx`, 175 lines).
// Header (entry count + auto-scroll affordance) over the scrolling list; the
// 5 LogEntry types with icon+color+label -- Text/Thinking/Tool Call/Result/
// fallback Event; HH:MM:SS timestamp; collapsible/truncated long tool
// payloads; auto-scroll sticks to bottom, scroll-up disengages, "Jump to
// latest" resume affordance. Honors `MAX_LOG_ENTRIES = 500` (store cap, R3).
//
// Transport-reality note (see `useFactoryWebSocket.ts`'s header comment):
// the desktop transport never emits `session:text|thinking|tool_call|
// tool_result` messages (no such stream exists in D:4) -- every entry this
// feature's `factoryStore` appends today uses the fallback `'event'` type
// (phase/requirement/completion/error transitions). The full 5-type
// dispatch table is kept verbatim regardless: it is the documented type
// contract (`LogEntry.type`), and a future D:4 enhancement that DOES emit
// real session events would render correctly with zero changes here.
import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, Brain, CheckCircle, MessageSquare, Wrench } from 'lucide-react'
import type { LogEntry } from '../../shared/types/factory'
import { useFactoryStore } from './factoryStore'
import { cx } from '../components/shared/classNames'
import './runMonitor.css'

const LOG_TYPE_CONFIG: Record<string, { icon: typeof MessageSquare; className: string; label: string }> = {
  'session:text': { icon: MessageSquare, className: 'cfab-log-entry__icon--text', label: 'Text' },
  'session:thinking': { icon: Brain, className: 'cfab-log-entry__icon--thinking', label: 'Thinking' },
  'session:tool_call': { icon: Wrench, className: 'cfab-log-entry__icon--tool-call', label: 'Tool Call' },
  'session:tool_result': { icon: CheckCircle, className: 'cfab-log-entry__icon--result', label: 'Result' }
}

const DEFAULT_LOG_CONFIG = { icon: AlertCircle, className: 'cfab-log-entry__icon--event', label: 'Event' }

function formatTimestamp(ts: string): string {
  try {
    const date = new Date(ts)
    return date.toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
  } catch {
    return '--:--:--'
  }
}

const TOOL_INPUT_TRUNCATE = 200

function renderContent(entry: LogEntry) {
  if (entry.type === 'session:tool_call') {
    return (
      <div>
        <span className="cfab-log-entry__tool-name">{entry.tool_name || 'unknown tool'}</span>
        {entry.tool_input && (
          <span className="cfab-log-entry__tool-input">
            {entry.tool_input.length > TOOL_INPUT_TRUNCATE
              ? `${entry.tool_input.slice(0, TOOL_INPUT_TRUNCATE)}...`
              : entry.tool_input}
          </span>
        )}
      </div>
    )
  }
  if (entry.type === 'session:tool_result') {
    return (
      <div>
        <span className="cfab-log-entry__tool-name">{entry.tool_name || 'result'}</span>
        <span className="cfab-log-entry__tool-input">{entry.content}</span>
      </div>
    )
  }
  if (entry.type === 'session:thinking') {
    return <span className="cfab-log-entry__thinking">{entry.content}</span>
  }
  return <span className="cfab-log-entry__text">{entry.content}</span>
}

export interface LiveLogPanelProps {
  runId: string
}

export function LiveLogPanel({ runId }: LiveLogPanelProps) {
  const log = useFactoryStore((state) => state.runs[runId]?.log)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [isAutoScroll, setIsAutoScroll] = useState(true)

  const handleScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const threshold = 50
    setIsAutoScroll(el.scrollHeight - el.scrollTop - el.clientHeight < threshold)
  }, [])

  useEffect(() => {
    if (isAutoScroll && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [log?.length, isAutoScroll])

  if (!log || log.length === 0) {
    return (
      <div className="cfab-live-log__empty">
        <p>No log entries yet</p>
      </div>
    )
  }

  return (
    <div className="cfab-live-log">
      <div className="cfab-live-log__header">
        <span className="cfab-live-log__count">
          {log.length} {log.length === 1 ? 'entry' : 'entries'}
        </span>
        {!isAutoScroll && (
          <button
            type="button"
            className="cfab-live-log__jump"
            onClick={() => {
              setIsAutoScroll(true)
              if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight
            }}
          >
            Jump to latest
          </button>
        )}
      </div>

      <div ref={scrollRef} onScroll={handleScroll} className="cfab-live-log__scroll">
        <div className="cfab-live-log__list">
          {log.map((entry, index) => {
            const config = LOG_TYPE_CONFIG[entry.type] ?? DEFAULT_LOG_CONFIG
            const Icon = config.icon
            return (
              <div key={index} className={cx('cfab-log-entry', entry.type === 'session:thinking' && 'cfab-log-entry--thinking')}>
                <span className="cfab-log-entry__timestamp">{formatTimestamp(entry.timestamp)}</span>
                <Icon size={13} className={cx('cfab-log-entry__icon', config.className)} />
                <div className="cfab-log-entry__content">{renderContent(entry)}</div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

export default LiveLogPanel
