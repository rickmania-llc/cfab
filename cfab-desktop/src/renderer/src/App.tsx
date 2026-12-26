// The W1 Workbench root (RD d7-workbench-shell R1). Replaces the D:2 empty
// shell with the real `<DockLayout>` (the `<DockviewReact>` docking
// surface). Grows across this feature's Implementation Order: R1 mounted
// just the dock; R7 added the ActivityRail on the far left; R8 wrapped the
// bottom with the StatusBar and mounted `useStoreReloaded()` here at the
// app root -- "the shell owns subscribing to store:reloaded and driving
// the workbench-wide clean reload" (R8's own framing). R6's
// PerspectiveSwitcher bar was later REMOVED along with the whole
// perspective system -- the workbench has one fixed standard layout now
// (`standardLayout.ts`), so no top chrome bar remains.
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
import { useResumeTerminal } from '../hooks/useOpenTerminal'
import { ToastLayer } from '../components/shared'
import { CommandPalette } from '../ambient/CommandPalette'
import { useActivityIngest } from '../ambient/useActivityIngest'
import { openEntity } from '../workbench/openEntity'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'

/**
 * The pre-D:15 degraded notification click-through's renderer-side half
 * (RD d14-ambient-layer R3, Coordination Pin A / Plan-time confirmation 2)
 * -- `WindowManager.focusWorkbenchAndNavigate` (main) already focused W1
 * before sending this event; this hook only routes WITHIN the now-focused
 * workbench: a `sessionRef` resumes/focuses that session's terminal-dock
 * tab (D:9's own `useResumeTerminal`), an `entityRef` opens it via the
 * shared `openEntity` dispatcher (e.g. a run-lifecycle notification's
 * `run-monitor`). Mounted once at the app root -- there is exactly one W1
 * workbench to route within.
 */
function useNotificationNavigate(): void {
  const resumeTerminal = useResumeTerminal()
  useEffect(() => {
    return window.cfab.events.on('notification:navigate', (payload) => {
      if (payload.sessionRef) resumeTerminal(payload.sessionRef)
      else if (payload.entityRef) openEntity(payload.entityRef)
    })
  }, [resumeTerminal])
}

function App() {
  useStoreReloaded()
  useNotificationNavigate()
  useSetupLaunchNotice()
  // D:17 triage (QC W-1): the activity feed's INGEST is an app-root
  // singleton, not the panel's. `ActivityPanel` unmounts `ActivityFeed` on
  // collapse, and this is the app's only `activity:entry` subscriber on a
  // channel main never replays -- everything arriving while collapsed used
  // to be lost forever, permanently so, since `activityExpanded` persists.
  useActivityIngest()

  return (
    <AgentLaunchProvider>
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      {/* D:17 R4/R5 workbench topology: ActivityRail | (DockLayout + the
          terminal drawer, stacked) | ActivityPanel | RightRail, with the
          StatusBar spanning below. The right and bottom EDGE DOCKS are gone
          -- their contents are the plain-chrome ActivityPanel and (R5)
          TerminalDrawer, governed by the permanent RightRail. Only the left
          navigator dock is still inside `<DockLayout>`. */}
      <div style={{ display: 'flex', flex: 1, minHeight: 0 }}>
        <ActivityRail />
        <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, minHeight: 0 }}>
          <div style={{ flex: 1, minHeight: 0 }}>
            <DockLayout />
          </div>
          <TerminalDrawer />
        </div>
        <ActivityPanel />
        <RightRail />
      </div>
      <StatusBar />
      {/* D:14: the global command palette (Ctrl+Shift+P, chrome not a panel)
          and the toast layer (D:8, never mounted by any prior feature) --
          both mount once here, at the app root, per their own doc comments. */}
      <CommandPalette />
      <ToastLayer />
      {/* R-A1: the quit-confirm round-trip's renderer half -- mounts once
          here, at the app root, same convention as CommandPalette/ToastLayer. */}
      <QuitConfirmDialog />
    </div>
    </AgentLaunchProvider>
  )
}

export default App
