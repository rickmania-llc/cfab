import type { CSSProperties, FC } from 'react'
import { BookOpen, Bot, ClipboardList, Code2, Factory, MonitorPlay, Settings } from 'lucide-react'
import { useWorkbenchStore, type UniverseKey } from './workbenchStore'
import { switchUniverse, useUniverseStore } from './universeStore'
import { hasNavigator } from './navigatorSwap'
import { openBotsPage } from './openEntity'
import { SettingsDialog } from './SettingsDialog'
import { useBotCounts } from '../bots/botsStore'
import { needYouText } from '../../shared/bots/botText'

const RAIL_TOP_ITEMS: ReadonlyArray<{ key: UniverseKey; label: string; Icon: typeof BookOpen }> = [
  { key: 'knowledge', label: 'Knowledge', Icon: BookOpen },
  { key: 'planning', label: 'Planning', Icon: ClipboardList },
  { key: 'factory', label: 'Factory', Icon: Factory },
  { key: 'agents', label: 'Bots', Icon: Bot },
  { key: 'code', label: 'Code', Icon: Code2 }
]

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
  const needYou = useBotCounts()?.needYou ?? 0
  const settingsOpen = useWorkbenchStore((state) => state.settingsOpen)
  const settingsSection = useWorkbenchStore((state) => state.settingsSection)
  const settingsRequest = useWorkbenchStore((state) => state.settingsRequest)
  const openSettings = useWorkbenchStore((state) => state.openSettings)
  const closeSettings = useWorkbenchStore((state) => state.closeSettings)

  function handleRailClick(key: UniverseKey): void {
    if (!api) return

    if (activeUniverse === key && !hasNavigator(key)) {
      openBotsPage()
      return
    }

    if (activeUniverse === key) {
      // Clicking the active icon collapses or expands the left dock.
      const leftGroup = api.getEdgeGroup('left')
      if (!leftGroup) return
      if (leftGroup.isCollapsed()) leftGroup.expand()
      else leftGroup.collapse()
      return
    }

    // A universe switch swaps the center tabs too, not just the navigator.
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
            aria-label={key === 'agents' && needYou > 0 ? `${label}, ${needYouText(needYou)}` : label}
            aria-pressed={activeUniverse === key}
            onClick={() => handleRailClick(key)}
            style={railButtonStyle(activeUniverse === key)}
          >
            <Icon size={18} />
            {key === 'agents' && needYou > 0 && (
              <span
                aria-hidden="true"
                style={{
                  position: 'absolute',
                  top: 2,
                  right: 2,
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: 'var(--cfab-status-waiting)',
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
      {/* Mounted only while open, so a cancelled edit does not survive closing. */}
      {settingsOpen && (
        // Keyed by the request, so asking for a section always mounts the dialog at it.
        <SettingsDialog key={settingsRequest} isOpen initialSection={settingsSection} onClose={closeSettings} />
      )}
    </div>
  )
}

export default ActivityRail
