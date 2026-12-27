// The Command Center's header: counts of live sessions and the New session menu. It does not use `useOpenTerminal`,
// which also opens a tab in the terminal dock, and this window has none.
import { useState } from 'react'
import type { SessionAgentType } from '../../shared/ipc'
import { ContextMenu, type ContextMenuItem } from '../components/shared'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { TERMINAL_SPAWN_OPTIONS } from '../terminal/terminalSpawnOptions'
import { useTerminalSessions } from '../hooks/useTerminal'
import './command-center.css'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'

export function CCHeader() {
  const { openAgentLaunch } = useAgentLaunch()
  const { sessions } = useTerminalSessions()
  const [spawnMenuAnchor, setSpawnMenuAnchor] = useState<{ x: number; y: number } | null>(null)

  // Exited sessions keep their tile until closed but are not counted.
  const live = sessions.filter((session) => session.state !== 'exited')
  const active = live.filter((session) => session.state === 'running').length
  const waiting = live.filter((session) => session.state === 'waiting-for-input').length
  const idle = live.filter((session) => session.state === 'idle').length

  const spawnMenuItems: ContextMenuItem[] = TERMINAL_SPAWN_OPTIONS.map((option) => ({
    label: option.label,
    icon: AGENT_TYPE_ICONS[option.agentType as SessionAgentType],
    action: () => {
      if (option.agentType === 'shell') {
        void window.cfab.sessions.spawn({ agentType: 'shell' }).catch((err: unknown) =>
          console.error('[command-center] spawn failed:', err))
      } else if (option.intent) {
        void openAgentLaunch({ kind: 'new', agentType: option.agentType, intent: option.intent }).catch((err: unknown) =>
          console.error('[command-center] spawn failed:', err))
      }
    }
  }))

  return (
    <div className="cfab-cc-header">
      <div className="cfab-cc-header__counts" aria-live="polite">
        <span>
          {live.length} session{live.length === 1 ? '' : 's'}
        </span>
        <span className="cfab-cc-header__dot">●</span>
        <span>{active} active</span>
        <span className="cfab-cc-header__dot">●</span>
        <span>
          {waiting} waiting for input
        </span>
        <span className="cfab-cc-header__dot">●</span>
        <span>{idle} idle</span>
      </div>

      <div className="cfab-cc-header__actions">
        <button
          type="button"
          className="cfab-cc-header__spawn"
          aria-label="New session"
          onClick={(event) => {
            const rect = event.currentTarget.getBoundingClientRect()
            setSpawnMenuAnchor({ x: rect.left, y: rect.bottom + 4 })
          }}
        >
          + New session
        </button>
      </div>

      {spawnMenuAnchor && (
        <ContextMenu
          x={spawnMenuAnchor.x}
          y={spawnMenuAnchor.y}
          items={spawnMenuItems}
          onClose={() => setSpawnMenuAnchor(null)}
        />
      )}
    </div>
  )
}

export default CCHeader
