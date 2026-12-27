// The permanent right rail: the Activity toggle, a spawn menu, and one icon per session, whichever universe is active.
import { useRef, useState, type FC } from 'react'
import { Activity, Plus } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '../components/shared'
import type { SessionInfo, SessionState } from '../../shared/ipc'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useOpenTerminal, TERMINAL_SPAWN_OPTIONS, type TerminalSpawnOption } from '../hooks/useOpenTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { sessionLabel } from '../terminal/sessionLabel'
import { useTerminalStore } from '../terminal/terminalStore'
import { useWorkbenchStore } from './workbenchStore'
import './chrome.css'

function dotClassName(state: SessionState): string {
  switch (state) {
    case 'waiting-for-input':
      return 'cfab-right-rail__dot cfab-right-rail__dot--waiting'
    case 'exited':
      return 'cfab-right-rail__dot cfab-right-rail__dot--exited'
    case 'idle':
      return 'cfab-right-rail__dot cfab-right-rail__dot--idle'
    default:
      return 'cfab-right-rail__dot cfab-right-rail__dot--running'
  }
}

/** By spawn time, never by state: an icon must not jump the moment its session starts waiting for input. */
function bySpawnTime(sessions: readonly SessionInfo[]): SessionInfo[] {
  return [...sessions].sort((a, b) => a.spawnedAt - b.spawnedAt)
}

export const RightRail: FC = () => {
  const activityExpanded = useWorkbenchStore((state) => state.activityExpanded)
  const setActivityExpanded = useWorkbenchStore((state) => state.setActivityExpanded)
  const { sessions } = useTerminalSessions()
  const activeSessionId = useTerminalStore((state) => state.activeSessionId)
  const drawerOpen = useTerminalStore((state) => state.drawerOpen)
  const openInDrawer = useTerminalStore((state) => state.openInDrawer)
  const openTerminal = useOpenTerminal()
  const [spawnMenuAnchor, setSpawnMenuAnchor] = useState<{ x: number; y: number } | null>(null)
  const spawnButtonRef = useRef<HTMLButtonElement>(null)

  function openSpawnMenu(): void {
    const rect = spawnButtonRef.current?.getBoundingClientRect()
    // ContextMenu clamps itself to the viewport, so the button's corner is enough.
    setSpawnMenuAnchor({ x: rect?.left ?? 0, y: rect?.top ?? 0 })
  }

  function handleSpawn(option: TerminalSpawnOption): void {
    void openTerminal(option.agentType === 'shell'
      ? { agentType: 'shell' }
      : { agentType: option.agentType, intent: option.intent! }).catch(
      (err: unknown) => console.error('[terminal] spawn failed:', err)
    )
  }

  const spawnMenuItems: ContextMenuItem[] = TERMINAL_SPAWN_OPTIONS.map((option) => ({
    label: option.label,
    icon: AGENT_TYPE_ICONS[option.agentType],
    action: () => handleSpawn(option)
  }))

  return (
    <div className="cfab-right-rail">
      <div className="cfab-right-rail__group">
        <button
          type="button"
          title="Activity"
          aria-label="Toggle the activity panel"
          aria-pressed={activityExpanded}
          className={
            'cfab-right-rail__button' + (activityExpanded ? ' cfab-right-rail__button--active' : '')
          }
          onClick={() => setActivityExpanded(!activityExpanded)}
        >
          <Activity size={18} />
        </button>
      </div>

      <div className="cfab-right-rail__group cfab-right-rail__terminals">
        {bySpawnTime(sessions).map((session) => {
          const Icon = AGENT_TYPE_ICONS[session.agentType]
          const isShowing = drawerOpen && session.id === activeSessionId
          return (
            <button
              key={session.id}
              type="button"
              title={sessionLabel(session)}
              aria-label={`Open ${sessionLabel(session)} in the terminal drawer`}
              aria-pressed={isShowing}
              className={
                'cfab-right-rail__button cfab-right-rail__session' +
                (isShowing ? ' cfab-right-rail__button--active' : '') +
                (session.state === 'exited' ? ' cfab-right-rail__session--exited' : '')
              }
              onClick={() => openInDrawer(session.id)}
            >
              <Icon size={18} />
              <span className={dotClassName(session.state)} aria-hidden="true" />
            </button>
          )
        })}
        <button
          ref={spawnButtonRef}
          type="button"
          className="cfab-right-rail__button"
          title="New session"
          aria-label="New session"
          onClick={openSpawnMenu}
        >
          <Plus size={18} />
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

export default RightRail
