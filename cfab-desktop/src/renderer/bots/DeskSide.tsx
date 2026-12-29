// What stands beside the terminal of an open bot: the document, run or results of its work, and what it touched.
import { useState } from 'react'
import type { BotJob, SessionInfo, WorkRef } from '../../shared/ipc'
import type { Feature } from '../../shared/types/planning'
import { NOTHING_YET, TAB_NAMES, deskTabs, tabShown, type DeskTab } from '../../shared/bots/desk'
import { runToReview } from '../../shared/bots/nextStep'
import type { RunArtifactScope } from '../../shared/runArtifacts'
import { RunArtifactDocument } from '../artifacts/RunArtifactDocument'
import { Tab, TabPanel, Tabs, TabsList, ViewToggle } from '../components/shared'
import { useKnownRuns } from '../factory/knownRuns'
import { RunDetailPane } from '../factory/RunDetailPane'
import { useFactoryWebSocket } from '../factory/useFactoryWebSocket'
import { DeskDocument } from './DeskDocument'
import { EarlierBots } from './EarlierBots'
import { IndexProgress } from './IndexProgress'
import { TouchedFiles } from './TouchedFiles'

export interface DeskSideProps {
  bot: SessionInfo
  /** The feature of its work, once it was read. */
  feature: Feature | undefined
}

export function DeskSide({ bot, feature }: DeskSideProps) {
  const [chosen, setChosen] = useState<{ job: BotJob | null; tab: DeskTab } | null>(null)
  const tabs = deskTabs(bot, (feature?.factory_runs.length ?? 0) > 0)
  const shown = tabShown(tabs, chosen, bot.job)
  if (!shown) return null
  return (
    <Tabs value={shown} onChange={(tab) => setChosen({ job: bot.job, tab: tab as DeskTab })} className="cfab-desk__tabs">
      <TabsList>{tabs.map((tab) => <Tab key={tab} value={tab}>{TAB_NAMES[tab]}</Tab>)}</TabsList>
      <TabPanel value={shown} className="cfab-desk__panel">
        <Content tab={shown} bot={bot} feature={feature} />
      </TabPanel>
    </Tabs>
  )
}

function Content({ tab, bot, feature }: DeskSideProps & { tab: DeskTab }) {
  const runId = bot.run?.id ?? bot.link?.runId
  switch (tab) {
    case 'document': return <DeskDocument bot={bot} feature={feature} />
    case 'run': return runId ? <Run key={runId} runId={runId} /> : <Nothing tab={tab} />
    case 'tests': return <Tests bot={bot} feature={feature} />
    case 'progress': return <IndexProgress bot={bot} />
    case 'files': return <TouchedFiles bot={bot} />
    case 'earlier': return <Earlier bot={bot} />
  }
}

function Nothing({ tab }: { tab: DeskTab }) {
  return <p className="cfab-desk__nothing">{NOTHING_YET[tab]}</p>
}

function Run({ runId }: { runId: string }) {
  const { cancel, isConnected } = useFactoryWebSocket(runId)
  return <RunDetailPane runId={runId} cancel={cancel} isConnected={isConnected} />
}

const RESULTS = [
  { value: 'e2e-results.json', label: 'Results' }, { value: 'findings.json', label: 'Decisions' }, { value: 'review-checklist.md', label: 'Checklist' }
]

function Tests({ bot, feature }: DeskSideProps) {
  const [name, setName] = useState(RESULTS[0].value)
  const runs = useKnownRuns()
  const runId = bot.link?.runId ?? bot.run?.id ?? (feature && (runToReview(feature) ?? feature.factory_runs.at(-1))?.run_id)
  if (!runId) return <Nothing tab="tests" />
  if (!runs) return null
  const { epic, feature: slug } = bot.link ?? {}
  // A run whose folder was cleaned up has left its reports with the feature.
  const scope: RunArtifactScope = !runs.some(({ run_id }) => run_id === runId) && epic && slug ? { kind: 'mirror', epic, feature: slug } : { kind: 'run' }
  return (
    <div className="cfab-desk-tests">
      <ViewToggle value={name} options={RESULTS} onChange={setName} />
      <div className="cfab-desk__text"><RunArtifactDocument key={`${runId} ${name}`} runId={runId} name={name} scope={scope} /></div>
    </div>
  )
}

function workOf({ link }: SessionInfo): WorkRef | null {
  if (!link?.here) return null
  const { epic, feature, roadmap, project } = link
  if (epic && feature) return { kind: 'feature', epic, feature }
  if (epic && roadmap) return { kind: 'roadmap', epic, roadmap }
  return epic ? { kind: 'epic', epic } : project ? { kind: 'project', project } : null
}

function Earlier({ bot }: { bot: SessionInfo }) {
  const work = workOf(bot)
  return work ? <div className="cfab-desk__text"><EarlierBots work={work} isOpen /></div> : <Nothing tab="earlier" />
}
