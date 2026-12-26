// CCHeader (RD d15-command-center R2). Live aggregate session counts (`4
// sessions ● 2 active ● 1 waiting for input ● 1 idle`) -- a pure VIEW over
// the SAME `sessions.list()`/`session:state` stream `TileGrid` already
// subscribes to (reusing D:9's `useTerminalSessions` hook verbatim, R7 --
// one subscription, not a second `session:state` source, per R2 Notes) --
// and the `+ New session` staged-spawn menu (planner/knowledge/factory/
// shell, mirroring D:9's `sessions.spawn` calls directly -- R2's own
// fallback: `useOpenTerminal` itself also opens a W1 dock tab
// (`terminalStore`/`revealTerminalDock`), which has no meaning in W2's
// separate renderer, so this header calls `sessions.spawn` directly rather
// than reusing that W1-coupled hook).
//
// Window controls (component-catalog §7.3): CONSUMED, not built. D:2's
// `WindowManager` creates every `BrowserWindow` (W1 and W2 alike) with no
// `frame:false`/`titleBarStyle` override (`WindowManager.securityWebPreferences`
// -- D13 posture only), so W2 already has the OS-native minimize/maximize/
// close chrome; D:15 adds no IPC channel (RD Technical Context: "D:15 adds
// no IPC channels") to duplicate that with custom buttons.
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

  // Exited sessions drop from the counted roster (RD R2: "exited sessions
  // drop from the active roster per D:6; a dismissable exited tile is R3")
  // -- the header counts the LIVE roster only, independent of TileGrid's
  // own dismissed-tile visibility state.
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
