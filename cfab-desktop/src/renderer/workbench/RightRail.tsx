// RightRail (RD d17-universe-tabs R4/R5) -- the PERMANENT vertical rail on
// the right edge of the workbench row. Plain React, never a dockview
// surface: the right and bottom edge docks are retired by this feature and
// their contents re-home into chrome this rail governs.
//
//   top    -- the Activity toggle: shows/hides `ActivityPanel` (R4). This is
//             the only affordance that ever hides the feed; the panel itself
//             has no close button.
//   bottom -- the terminal strip: the `+` spawn menu plus one icon per live
//             session, each with a state dot. Clicking an icon opens that
//             session in the `TerminalDrawer` (R5).
//
// Terminals are UNIVERSE-AGNOSTIC: this rail and the drawer are visible and
// functional regardless of the active universe, and switching universes
// never touches drawer state or a session.
//
// Mirrors `ActivityRail.tsx`'s plain-chrome conventions: 48px-class metrics,
// `--cfab-*` tokens, lucide glyphs, `aria-pressed` for toggle state.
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

/**
 * The session-state -> dot treatment mapping, salvaged verbatim from
 * `TerminalTabStrip`'s own `dotClassName` (waiting pulses in the most
 * urgent tone, exited is muted, idle is neutral, everything else reads as
 * running). Same states, same tokens, one rail-scoped class prefix -- so a
 * rail dot and the Agents badge, which derive from the SAME `session:state`
 * signal, can never disagree about a session.
 */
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

/** Stable icon order: spawn time, never a state-derived sort -- an icon must not jump position the moment its session starts waiting for input. */
function bySpawnTime(sessions: readonly SessionInfo[]): SessionInfo[] {
  return [...sessions].sort((a, b) => a.spawnedAt - b.spawnedAt)
}

export const RightRail: FC = () => {
  const activityExpanded = useWorkbenchStore((state) => state.activityExpanded)
  const setActivityExpanded = useWorkbenchStore((state) => state.setActivityExpanded)
  // The exact `useWaitingSessionCount` convention the Agents badge already
  // uses -- `sessions.list()` re-fetched on every `session:state` push, no
  // poll, degrading to an empty list rather than crashing when D:6 is
  // absent or the call rejects.
  const { sessions } = useTerminalSessions()
  const activeSessionId = useTerminalStore((state) => state.activeSessionId)
  const drawerOpen = useTerminalStore((state) => state.drawerOpen)
  const openInDrawer = useTerminalStore((state) => state.openInDrawer)
  const openTerminal = useOpenTerminal()
  const [spawnMenuAnchor, setSpawnMenuAnchor] = useState<{ x: number; y: number } | null>(null)
  const spawnButtonRef = useRef<HTMLButtonElement>(null)

  function openSpawnMenu(): void {
    const rect = spawnButtonRef.current?.getBoundingClientRect()
    // `ContextMenu` clamps itself to the viewport, so anchoring at the
    // button's own top-left is enough even hard against the right edge.
    setSpawnMenuAnchor({ x: rect?.left ?? 0, y: rect?.top ?? 0 })
  }

  /** The `+` split-menu's session-type semantics, salvaged from `TerminalTabStrip` -- the same `TERMINAL_SPAWN_OPTIONS` set, through the same `useOpenTerminal` fan-in. */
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

      {/* The terminal strip. Empty (and correctly so) whenever no session is
          alive: an empty rail with a `+` IS the idle state, which is why the
          first-launch auto-spawn is retired. */}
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
