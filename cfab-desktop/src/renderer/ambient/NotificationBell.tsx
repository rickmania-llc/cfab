// The popover behind the status bar's bell: notification history, updated when one is fired or cleared.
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
        // A notification that arrives while the popover is open counts as seen, so no stale badge comes back.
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
    const stops = (['notification:fired', 'notification:cleared'] as const).map((channel) => window.cfab.events.on(channel, () => refresh()))
    return () => { for (const stop of stops) stop() }
  }, [])

  // The subscription captures `refresh` once, so it reads the open state from a ref.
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
                <div key={record.id} className={`cfab-bell__row${record.isOver ? ' cfab-bell__row--over' : ''}`}>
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
