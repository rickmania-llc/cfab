// NotificationBell (RD d14-ambient-layer R3, component-catalog §2.4) --
// the status-bar popover CONTENT (D:7 ships the bell SLOT in `StatusBar.tsx`;
// this feature ships what fills it). Reads `notifications.list()`,
// subscribes `notification:fired` for live updates (no poll), renders
// history rows (kind icon + classified sentence + relative time +
// `EntityChip`), shows the unseen-count indicator, and calls
// `notifications.markSeen()` on popover open.
//
// Plan-time confirmation 1 (bell-slot injection mechanism), resolved here:
// `StatusBar.tsx` had no injected-content prop to begin with (its own R8
// comment: "the popover body ships in D:14") -- this feature renders
// directly into the slot's DOM position (`StatusBar.tsx` now imports and
// mounts this component in place of the inert placeholder button), the
// second of the two wiring options the RD names.
import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Bell, Factory as FactoryIcon } from 'lucide-react'
import { EntityChip } from '../components/shared'
import type { NotificationRecord } from '../../shared/ipc'
import type { EntityRef } from '../../shared/entity'
import { openEntity } from '../workbench/openEntity'
import { useNowTick } from '../terminal/uptime'
import './ambient.css'
import { isAgentLaunchModalActive } from '../terminal/modalActive'

function formatRelativeTime(timestamp: number, now: number): string {
  const deltaSec = Math.max(0, Math.floor((now - timestamp) / 1000))
  if (deltaSec < 60) return `${deltaSec}s`
  const deltaMin = Math.floor(deltaSec / 60)
  if (deltaMin < 60) return `${deltaMin}m`
  const deltaHour = Math.floor(deltaMin / 60)
  if (deltaHour < 24) return `${deltaHour}h`
  return `${Math.floor(deltaHour / 24)}d`
}

export function NotificationBell() {
  const [records, setRecords] = useState<NotificationRecord[]>([])
  const [unseenCount, setUnseenCount] = useState(0)
  const [isOpen, setIsOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const isOpenRef = useRef(false)

  function refresh(): void {
    void window.cfab.notifications
      .list()
      .then((list) => {
        setRecords(list)
        // Info-2: while the popover is already open the user is actively
        // viewing history, so a notification firing right now counts as seen.
        // Keep the badge cleared and persist markSeen so a later reopen does
        // not resurrect a stale unseen count.
        if (isOpenRef.current) {
          setUnseenCount(0)
          void window.cfab.notifications.markSeen()
        } else {
          setUnseenCount(list.filter((record) => !record.seen).length)
        }
      })
      .catch(() => {
        setRecords([])
        setUnseenCount(0)
      })
  }

  useEffect(() => {
    refresh()
    return window.cfab.events.on('notification:fired', () => refresh())
  }, [])

  // Mirror popover open-state into a ref so the mount-time `notification:fired`
  // subscription (which captures `refresh` once) always reads the live value.
  useEffect(() => {
    isOpenRef.current = isOpen
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    function handlePointerDown(event: MouseEvent): void {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) setIsOpen(false)
    }
    function handleKeydown(event: KeyboardEvent): void {
      if (isAgentLaunchModalActive()) return
      if (event.key === 'Escape') setIsOpen(false)
    }
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeydown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeydown)
    }
  }, [isOpen])

  function handleToggle(): void {
    setIsOpen((wasOpen) => {
      const next = !wasOpen
      if (next) {
        void window.cfab.notifications.markSeen().then(() => setUnseenCount(0))
      }
      return next
    })
  }

  function handleOpenEntity(ref: EntityRef): void {
    openEntity(ref)
    setIsOpen(false)
  }

  const now = useNowTick()

  return (
    <div className="cfab-bell" ref={containerRef}>
      <button
        type="button"
        className="cfab-bell__button"
        title="Notifications"
        aria-label={unseenCount > 0 ? `Notifications (${unseenCount} unseen)` : 'Notifications'}
        aria-expanded={isOpen}
        onClick={handleToggle}
      >
        <Bell size={14} />
        {unseenCount > 0 && <span className="cfab-bell__badge">{unseenCount}</span>}
      </button>
      {isOpen && (
        <div className="cfab-bell__popover" role="menu" aria-label="Notification history">
          {records.length === 0 ? (
            <div className="cfab-bell__empty">No notifications yet</div>
          ) : (
            records.map((record) => {
              const Icon = record.kind === 'run-lifecycle' ? FactoryIcon : AlertTriangle
              return (
                <div key={record.id} className="cfab-bell__row">
                  <Icon size={13} className="cfab-bell__icon" aria-hidden="true" />
                  <div className="cfab-bell__body">
                    <span className="cfab-bell__text">{record.classification}</span>
                    {record.entityRef && (
                      <EntityChip target={record.entityRef} onOpenEntity={handleOpenEntity} />
                    )}
                  </div>
                  <span className="cfab-bell__time">{formatRelativeTime(record.timestamp, now)}</span>
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}

export default NotificationBell
