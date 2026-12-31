// The run monitor's body: header, artifact chips and the Progress, Live Log, Summary and Backlog tabs.
import { useState } from 'react'
import { Tab, TabPanel, Tabs, TabsList } from '../components/shared'
import { NEEDS_NEWER, counted, tabNotice } from '../../shared/backlog/backlogText'
import { trailCount } from '../../shared/backlog/trailText'
import { RunBacklogTab } from '../backlog/RunBacklogTab'
import { useBacklogTrail } from '../backlog/useBacklog'
import { useFactoryStore } from './factoryStore'
import { useLiveElapsedMs } from './useFactory'
import { formatElapsed } from './formatElapsed'
import { RunHeader } from './RunHeader'
import { ArtifactLinksRow } from './ArtifactLinksRow'
import { runArtifactsOf } from '../../shared/runArtifacts'
import { PhaseTimeline } from './PhaseTimeline'
import { PausePanel } from './PausePanel'
import { TestingProgress } from './TestingProgress'
import { isLegacyRun, isPaused, isTerminal } from '../../shared/runStatus'
import { RequirementGrid } from './RequirementGrid'
import { LiveLogPanel } from './LiveLogPanel'
import { SummaryGrid } from './SummaryGrid'
import { PhaseTimingTable } from './PhaseTimingTable'
import './runMonitor.css'

export interface RunDetailPaneProps {
  runId: string
  cancel: () => void
  isConnected: boolean
}

export function RunDetailPane({ runId, cancel, isConnected }: RunDetailPaneProps) {
  const [activeTab, setActiveTab] = useState('progress')
  const run = useFactoryStore((state) => state.runs[runId])
  const isMissing = useFactoryStore((state) => state.missingRuns[runId] === true)
  // Called unconditionally (Rules of Hooks) -- safe no-op defaults before
  // `run` exists; the early return below never reaches the JSX that uses it.
  const liveElapsedMs = useLiveElapsedMs(
    run?.status ?? '',
    run?.started_at,
    run?.elapsed_ms ?? 0,
    run ? isPaused(run) : false
  )

  const trail = useBacklogTrail({ run: runId })
  const trailProblem = tabNotice(trail.read)
  const items = trail.data ? trailCount(trail.data) : null

  if (!run && isMissing) {
    return (
      <div className="cfab-run-detail-pane__connecting">
        <p>
          This run&apos;s directory no longer exists. Its recorded reports stay in the feature&apos;s Quality Reports.
        </p>
      </div>
    )
  }

  if (!run) {
    return (
      <div className="cfab-run-detail-pane__connecting">
        <p>
          Connecting to run <span className="cfab-run-detail-pane__connecting-id">{runId}</span>…
        </p>
      </div>
    )
  }

  return (
    <div className="cfab-run-detail-pane">
      <RunHeader run={run} isConnected={isConnected} cancel={cancel} />

      <ArtifactLinksRow
        runId={runId}
        artifacts={runArtifactsOf(runId, run.artifacts, {
          hasQcReport: run.has_qc_report,
          hasTriageReport: run.has_triage_report,
          hasE2e: run.has_e2e,
          hasDiff: run.has_diff
        })}
        legacy={isLegacyRun(run) && !run.artifacts}
      />

      <Tabs value={activeTab} onChange={setActiveTab} className="cfab-run-detail-pane__tabs">
        <TabsList className="cfab-run-detail-pane__tabs-list">
          <Tab value="progress">Progress</Tab>
          <Tab value="log">Live Log</Tab>
          <Tab value="summary">Summary</Tab>
          {trailProblem !== NEEDS_NEWER && <Tab value="backlog" label={items === null ? 'Backlog' : `Backlog, ${counted(items, 'item')}`}>Backlog {items !== null && <span className="cfab-backlog-count">{items}</span>}</Tab>}
        </TabsList>

        <div className="cfab-run-detail-pane__tab-body">
          <TabPanel value="progress" className="cfab-run-detail-pane__panel--scroll">
            <PausePanel run={run} />
            <PhaseTimeline runId={runId} />
            <TestingProgress run={run} />
            <RequirementGrid runId={runId} />
          </TabPanel>

          <TabPanel value="log" className="cfab-run-detail-pane__panel--log">
            <LiveLogPanel runId={runId} />
          </TabPanel>

          <TabPanel value="summary" className="cfab-run-detail-pane__panel--scroll">
            <SummaryGrid
              status={run.status}
              elapsedLabel={formatElapsed(liveElapsedMs)}
              totalCostUsd={run.total_cost_usd}
              requirementsCompleted={run.requirements_completed}
              requirementsTotal={run.requirements_total}
            />
            <PhaseTimingTable
              phaseTimings={run.phase_timings}
              totalCostUsd={run.total_cost_usd}
              isLive={!isTerminal(run.status)}
              legacy={isLegacyRun(run)}
            />
          </TabPanel>

          <TabPanel value="backlog" className="cfab-run-detail-pane__panel--scroll">
            <RunBacklogTab trail={trail.data} problem={trail.data ? null : trailProblem} />
          </TabPanel>
        </div>
      </Tabs>
    </div>
  )
}

export default RunDetailPane
