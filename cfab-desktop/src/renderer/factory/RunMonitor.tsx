// The run monitor panel: owns the run's held watcher subscription and titles its tab, with a bullet while
// the run is live (a plain title glyph, since the dock has no custom tab renderer).
import { useEffect } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import type { RunMonitorPanelParams } from '../workbench/openEntity'
import { useFactoryStore } from './factoryStore'
import { useFactoryWebSocket } from './useFactoryWebSocket'
import { RunDetailPane } from './RunDetailPane'
import { isPaused } from '../../shared/runStatus'

export function RunMonitor({ api, params }: IDockviewPanelProps<RunMonitorPanelParams>) {
  const { runId } = params
  const { cancel, isConnected } = useFactoryWebSocket(runId)
  const live = useFactoryStore((state) => {
    const run = state.runs[runId]
    return run ? run.status === 'running' && !isPaused(run) : false
  })
  const projectName = useFactoryStore((state) => state.runs[runId]?.project_name)
  const devBranch = useFactoryStore((state) => state.runs[runId]?.dev_branch)

  // Named by branch like the navigator row; a paused run is waiting for the user, so its tab drops the live marker.
  useEffect(() => {
    const name = devBranch || runId
    const label = projectName ? `${name} · ${projectName}` : name
    api.setTitle(live ? `● ${label}` : label)
  }, [api, runId, devBranch, projectName, live])

  return <RunDetailPane runId={runId} cancel={cancel} isConnected={isConnected} />
}

export default RunMonitor
