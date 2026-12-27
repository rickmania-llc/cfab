import { useState } from 'react'
import { MoreVertical } from 'lucide-react'
import { ContextMenu, StatusBadge, type ContextMenuItem } from '../components/shared'
import type { SessionInfo } from '../../shared/ipc'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { sessionLabel } from '../terminal/sessionLabel'
import { formatDuration } from '../terminal/uptime'
import './agents.css'

export interface SessionRowProps {
  session: SessionInfo
  now: number
  /** When the state last changed; undefined until the navigator has seen a change. */
  stateSince?: number
  onJump: () => void
  onKillRequest: () => void
}

export function SessionRow({ session, now, stateSince, onJump, onKillRequest }: SessionRowProps) {
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const Icon = AGENT_TYPE_ICONS[session.agentType]

  const items: ContextMenuItem[] = [
    { label: 'Jump to terminal', action: onJump },
    {
      label: 'Open in Command Center',
      action: () => void window.cfab.windows.openCommandCenter(session.id)
    },
    { label: 'Kill session', action: onKillRequest, destructive: true }
  ]

  const durationSuffix =
    (session.state === 'idle' || session.state === 'waiting-for-input') && stateSince !== undefined
      ? ` · ${session.state === 'idle' ? 'idle' : 'waiting'} ${formatDuration(stateSince, now)}`
      : ''

  return (
    <div
      className="cfab-agents-row"
      onContextMenu={(event) => {
        event.preventDefault()
        setMenu({ x: event.clientX, y: event.clientY })
      }}
    >
      <Icon size={14} className="cfab-agents-row__icon" aria-hidden="true" />
      <div className="cfab-agents-row__main">
        <span className="cfab-agents-row__label" title={sessionLabel(session)}>
          {sessionLabel(session)}
        </span>
        <span className="cfab-agents-row__meta">
          {formatDuration(session.spawnedAt, now)}
          {durationSuffix}
        </span>
      </div>
      <StatusBadge status={session.state} showIcon />
      <button
        type="button"
        className="cfab-agents-row__menu-btn"
        title="Actions"
        aria-label="Session actions"
        onClick={(event) => setMenu({ x: event.clientX, y: event.clientY })}
      >
        <MoreVertical size={14} />
      </button>
      {menu && <ContextMenu x={menu.x} y={menu.y} items={items} onClose={() => setMenu(null)} />}
    </div>
  )
}

export default SessionRow
