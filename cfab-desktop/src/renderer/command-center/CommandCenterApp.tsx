// CommandCenterApp (RD d15-command-center R1/R2/R3/R5/R6). The W2 React
// root: a PLAIN tree -- no panel registry, no `renderer:'always'`
// machinery, no perspective serialization (Decision 4). W2 is a stateless
// client of the same main-process services as W1 (panel-catalog §2/§1 rule
// 5). R6 (this commit) adds the D:14 click-through RECEIVER:
// `WindowManager.openCommandCenter` delivers a `sessionRef` over the same
// `notification:navigate` event/payload shape W1's own `App.tsx`
// (`useNotificationNavigate`) already subscribes to -- mirrored here for
// W2, zooming the referenced session's tile instead of resuming a
// workbench dock tab.
import { useEffect } from 'react'
import type { NotificationNavigatePayload } from '../../shared/ipc'
import { useCommandCenterStore } from './commandCenterStore'
import { CCHeader } from './CCHeader'
import { TileGrid } from './TileGrid'
import { ZoomedSessionView } from './ZoomedSessionView'
import './command-center.css'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'

/**
 * The D:14 notification click-through's RECEIVER half (R6 / Decision 6,
 * Coordination Pin A) -- mirrors `App.tsx`'s `useNotificationNavigate`
 * exactly, for W2 instead of W1. `WindowManager.openCommandCenter(sessionRef)`
 * only ever sends this event to the Command Center's OWN webContents (never
 * the workbench), and only ever populates `sessionRef` (never `entityRef` --
 * that variant is W1-only, routed via `focusWorkbenchAndNavigate`), so this
 * receiver only ever needs to zoom. If the referenced session isn't yet in
 * this window's own `sessions.list()` snapshot, `zoomSession` still works
 * (it operates on the raw id, not a roster lookup) -- resolving on the next
 * tick rather than dropping the request, per R6's own requirement text.
 */
function useNotificationNavigateReceiver(): void {
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)
  useEffect(() => {
    return window.cfab.events.on('notification:navigate', (payload: NotificationNavigatePayload) => {
      if (payload.sessionRef) void zoomSession(payload.sessionRef)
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
        <ZoomedSessionView />
      </div>
    </div>
    </AgentLaunchProvider>
  )
}

export default CommandCenterApp
