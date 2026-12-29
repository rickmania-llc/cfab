import { useEffect } from 'react'
import ActivityRail from '../workbench/ActivityRail'
import ActivityPanel from '../workbench/ActivityPanel'
import DockLayout from '../workbench/DockLayout'
import RightRail from '../workbench/RightRail'
import { BotPopover } from '../bots/BotPopover'
import { NotificationNotice } from '../workbench/NotificationNotice'
import StatusBar from '../workbench/StatusBar'
import { QuitConfirmDialog } from '../workbench/QuitConfirmDialog'
import { useStoreReloaded } from '../hooks/useStoreReloaded'
import { useSetupLaunchNotice } from '../hooks/useSystemInfo'
import { openBot } from '../bots/openBot'
import { OpenBotArea } from '../bots/OpenBotArea'
import { ToastLayer } from '../components/shared'
import { CommandPalette } from '../ambient/CommandPalette'
import { useActivityIngest } from '../ambient/useActivityIngest'
import { openBotsPage, openEntity, openProjectFile } from '../workbench/openEntity'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'

/** Opens the session or entity of a clicked notification; main has already focused the workbench. */
function useNotificationNavigate(): void {
  useEffect(() => {
    return window.cfab.events.on('notification:navigate', (payload) => {
      if (payload.sessionRef) openBot(payload.sessionRef)
      else if (payload.entityRef) openEntity(payload.entityRef)
      else if (payload.file) openProjectFile(payload.file)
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
        <OpenBotArea><DockLayout /></OpenBotArea>
        <ActivityPanel />
        <RightRail />
      </div>
      <NotificationNotice />
      <BotPopover />
      <StatusBar />
      <CommandPalette />
      <ToastLayer />
      <QuitConfirmDialog />
    </div>
    </AgentLaunchProvider>
  )
}

export default App
