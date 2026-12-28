import { useEffect } from 'react'
import ActivityRail from '../workbench/ActivityRail'
import ActivityPanel from '../workbench/ActivityPanel'
import DockLayout from '../workbench/DockLayout'
import RightRail from '../workbench/RightRail'
import TerminalDrawer from '../terminal/TerminalDrawer'
import StatusBar from '../workbench/StatusBar'
import { QuitConfirmDialog } from '../workbench/QuitConfirmDialog'
import { useStoreReloaded } from '../hooks/useStoreReloaded'
import { useSetupLaunchNotice } from '../hooks/useSystemInfo'
import { openBot } from '../bots/openBot'
import { ToastLayer } from '../components/shared'
import { CommandPalette } from '../ambient/CommandPalette'
import { useActivityIngest } from '../ambient/useActivityIngest'
import { openBotsPage, openEntity } from '../workbench/openEntity'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'

/** Opens the session or entity of a clicked notification; main has already focused the workbench. */
function useNotificationNavigate(): void {
  useEffect(() => {
    return window.cfab.events.on('notification:navigate', (payload) => {
      if (payload.sessionRef) openBot(payload.sessionRef)
      else if (payload.entityRef) openEntity(payload.entityRef)
      else if (payload.bots) openBotsPage(payload.bots.view, payload.bots.id)
    })
  }, [])
}

function App() {
  useStoreReloaded()
  useNotificationNavigate()
  useSetupLaunchNotice()
  // Ingest lives at the root: collapsing the panel unmounts the feed, and main never replays `activity:entry`.
  useActivityIngest()

  return (
    <AgentLaunchProvider>
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      {/* Only the left navigator is a dockview dock (in DockLayout); the other panels are plain React around it. */}
      <div style={{ display: 'flex', flex: 1, minHeight: 0 }}>
        <ActivityRail />
        <div className="cfab-terminal-column" style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, minHeight: 0 }}>
          <div style={{ flex: 1, minHeight: 0 }}>
            <DockLayout />
          </div>
          <TerminalDrawer />
        </div>
        <ActivityPanel />
        <RightRail />
      </div>
      <StatusBar />
      <CommandPalette />
      <ToastLayer />
      <QuitConfirmDialog />
    </div>
    </AgentLaunchProvider>
  )
}

export default App
