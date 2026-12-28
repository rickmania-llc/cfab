// Root of the Command Center window: a plain React tree, with no dock, over the workbench's main-process services.
import { useEffect } from 'react'
import type { NotificationNavigatePayload } from '../../shared/ipc'
import { useCommandCenterStore } from './commandCenterStore'
import { CCHeader } from './CCHeader'
import { ToastLayer } from '../components/shared'
import { TileGrid } from './TileGrid'
import { ZoomedSessionView } from './ZoomedSessionView'
import './command-center.css'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'

/** A notification click sends this window a session to zoom. It may not be in the session list yet. */
function useNotificationNavigateReceiver(): void {
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)
  useEffect(() => {
    return window.cfab.events.on('notification:navigate', (payload: NotificationNavigatePayload) => {
      if (payload.sessionRef) zoomSession(payload.sessionRef)
    })
  }, [zoomSession])
}

export function CommandCenterApp() {
  useNotificationNavigateReceiver()

  return (
    <AgentLaunchProvider>
    <div className="cfab-cc-app">
      <CCHeader />
      <div className="cfab-cc-app__body">
        <TileGrid />
        <ToastLayer />
        <ZoomedSessionView />
      </div>
    </div>
    </AgentLaunchProvider>
  )
}

export default CommandCenterApp
