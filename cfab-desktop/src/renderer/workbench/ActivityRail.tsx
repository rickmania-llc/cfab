// The ActivityRail (RD d7-workbench-shell R7, component-catalog 2.1;
// panel-catalog §3; handoff D9). A ~48px vertical icon strip, far-left,
// full height. Top group: Knowledge/Planning/Factory/Agents/Code -- icon
// buttons with tooltip labels (Lucide icon set, per the RD). Bottom group:
// Command Center launcher + Settings. Markup-self-sufficient (plain chrome
// elements) -- no D:8 primitive; the badge is a plain dot per the RD's own
// "ship the badge as a plain dot in v1" note.
import { useEffect, useState, type CSSProperties, type FC } from 'react'
import { BookOpen, Bot, ClipboardList, Code2, Factory, MonitorPlay, Settings } from 'lucide-react'
import { useWorkbenchStore, type UniverseKey } from './workbenchStore'
import { switchUniverse, useUniverseStore } from './universeStore'
import { SettingsDialog } from './SettingsDialog'

const RAIL_TOP_ITEMS: ReadonlyArray<{ key: UniverseKey; label: string; Icon: typeof BookOpen }> = [
  { key: 'knowledge', label: 'Knowledge', Icon: BookOpen },
  { key: 'planning', label: 'Planning', Icon: ClipboardList },
  { key: 'factory', label: 'Factory', Icon: Factory },
  { key: 'agents', label: 'Agents', Icon: Bot },
  { key: 'code', label: 'Code', Icon: Code2 }
]

/**
 * The Agents badge-overlay count (R7): sessions in `waiting-for-input`,
 * derived from D:6's `sessions.list()` + `session:state`. Degrades
 * gracefully -- `null` (renders no badge) whenever D:6 is absent/the call
 * rejects, never a crash. Re-fetches the full list on every `session:state`
 * and `session:removed` event rather than tracking individual transitions
 * itself (D:6's own session counts are typically small; simplicity over a
 * hand-rolled diff).
 */
function useWaitingSessionCount(): number | null {
  const [count, setCount] = useState<number | null>(null)

  useEffect(() => {
    let cancelled = false

    async function refresh(): Promise<void> {
      try {
        const sessions = await window.cfab.sessions.list()
        if (cancelled) return
        setCount(sessions.filter((session) => session.state === 'waiting-for-input').length)
      } catch {
        if (!cancelled) setCount(null)
      }
    }

    void refresh()
    const unlistenState = window.cfab.events.on('session:state', () => void refresh())
    const unlistenRemoved = window.cfab.events.on('session:removed', () => void refresh())
    return () => {
      cancelled = true
      unlistenState()
      unlistenRemoved()
    }
  }, [])

  return count
}

const railButtonStyle = (active: boolean): CSSProperties => ({
  position: 'relative',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 40,
  height: 40,
  border: 'none',
  borderRadius: 8,
  background: active ? 'var(--cfab-primary)' : 'transparent',
  color: active ? 'var(--cfab-primary-foreground)' : 'var(--cfab-foreground)',
  cursor: 'pointer'
})

export const ActivityRail: FC = () => {
  const api = useWorkbenchStore((state) => state.dockviewApi)
  const activeUniverse = useUniverseStore((state) => state.activeUniverse)
  const waitingCount = useWaitingSessionCount()
  const settingsOpen = useWorkbenchStore((state) => state.settingsOpen)
  const settingsSection = useWorkbenchStore((state) => state.settingsSection)
  const settingsRequest = useWorkbenchStore((state) => state.settingsRequest)
  const openSettings = useWorkbenchStore((state) => state.openSettings)
  const closeSettings = useWorkbenchStore((state) => state.closeSettings)

  function handleRailClick(key: UniverseKey): void {
    if (!api) return

    if (activeUniverse === key) {
      // Already-active icon click collapses/expands the left dock
      // (component-catalog 2.1; panel-catalog §3 -- the JetBrains
      // behavior), wired to R3's edge-group collapse API. D:17 keeps this
      // affordance (it is NOT on the retirement list) because the plan pins
      // the left dock as a dockview edge group.
      const leftGroup = api.getEdgeGroup('left')
      if (!leftGroup) return
      if (leftGroup.isCollapsed()) leftGroup.expand()
      else leftGroup.collapse()
      return
    }

    // D:17 R1: a rail click is a UNIVERSE switch, not merely a navigator
    // swap -- R2 grows the same entry point into the center tab set's
    // capture -> close -> recreate.
    switchUniverse(api, key)
  }

  function handleOpenCommandCenter(): void {
    void window.cfab.windows.openCommandCenter()
  }

  function handleOpenSettings(): void {
    openSettings()
  }

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        alignItems: 'center',
        width: 48,
        height: '100%',
        padding: '8px 4px',
        background: 'var(--cfab-card)',
        borderRight: '1px solid var(--cfab-border)'
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {RAIL_TOP_ITEMS.map(({ key, label, Icon }) => (
          <button
            key={key}
            type="button"
            title={label}
            aria-label={label}
            aria-pressed={activeUniverse === key}
            onClick={() => handleRailClick(key)}
            style={railButtonStyle(activeUniverse === key)}
          >
            <Icon size={18} />
            {key === 'agents' && waitingCount !== null && waitingCount > 0 && (
              <span
                aria-label={`${waitingCount} session${waitingCount === 1 ? '' : 's'} waiting for input`}
                style={{
                  position: 'absolute',
                  top: 2,
                  right: 2,
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: 'var(--cfab-primary)',
                  boxShadow: '0 0 0 2px var(--cfab-card)'
                }}
              />
            )}
          </button>
        ))}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <button
          type="button"
          title="Command Center"
          aria-label="Open Command Center"
          onClick={handleOpenCommandCenter}
          style={railButtonStyle(false)}
        >
          <MonitorPlay size={18} />
        </button>
        <button
          type="button"
          title="Settings"
          aria-label="Settings"
          onClick={handleOpenSettings}
          style={railButtonStyle(false)}
        >
          <Settings size={18} />
        </button>
      </div>
      {/* Mounted only while open: a cancelled edit must not outlive the session that made it. */}
      {settingsOpen && (
        // Keyed by the request, so asking for a section always mounts the dialog at it.
        <SettingsDialog key={settingsRequest} isOpen initialSection={settingsSection} onClose={closeSettings} />
      )}
    </div>
  )
}

export default ActivityRail
