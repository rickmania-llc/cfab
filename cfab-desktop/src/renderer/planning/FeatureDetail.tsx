// The feature panel: header with the executed hold and the next action (review or a factory run), linked
// runs, and the FRD, RDs, Plans, Quests and Quality Reports tabs. The Reports tab reads a run's mirrored
// files, from its recorded paths and the mirror listing, and renders each through its artifact viewer.
import { ClipboardCheck, Compass, Copy, Factory, FileQuestion, FileSearch, FileText, Lightbulb, ListChecks, Scale } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import { artifactLabel, mirrorArtifactsOf, orderArtifacts } from '../../shared/runArtifacts'
import type { FactoryRunRef, SizeDetails } from '../../shared/types/planning'
import { useState } from 'react'
import {
  ContextMenu,
  EmptyState,
  MarkdownSkeleton,
  MarkdownViewer,
  ProgressBadge,
  StatusBadge,
  Tab,
  TabPanel,
  Tabs,
  TabsList,
  toast,
  toastCliError,
  toastCliSuccess,
  type ContextMenuItem
} from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useFeature, useFeatureRoadmapItems, usePlan, useRD, useRoadmaps, useRunMirror, useUpdateFeatureStatus } from './hooks/usePlanning'
import { FeatureRoadmapChips } from './roadmap/FeatureRoadmapChips'
import { RunArtifactDocument } from '../artifacts/RunArtifactDocument'
import { executedHolds, type ExecutedHold } from '../../shared/reviewState'
import { toCliToast } from '../cliError'
import { workflowIntent } from '../../shared/agentLaunch'
import { useFactoryRun } from '../factory/useFactory'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { openPlanningBoardPanel } from '../workbench/openEntity'
import { featureFrdFilePath } from './planningDocPath'
import { RDList } from './RDList'
import { PlanList } from './PlanList'
import { QuestRefsList } from './QuestRefsList'
import { ReportList } from './ReportList'
import { ReviewBlock } from './ReviewBlock'
import { LinkedRunsStrip } from './LinkedRunsStrip'
import './planning.css'
import './featureDetail.css'

export type FeatureDetailTab = 'frd' | 'rds' | 'plans' | 'quests' | 'reports'

export interface FeatureDetailProps {
  epicSlug: string
  featureSlug: string
  /** `null` = no explicit choice yet -- the web default applies (Plans when plans exist, else FRD). */
  tab: FeatureDetailTab | null
  onTabChange: (tab: FeatureDetailTab) => void
  selectedRD: string | null
  onSelectedRDChange: (rd: string | null) => void
  selectedPlan: string | null
  onSelectedPlanChange: (plan: string | null) => void
  selectedRunId: string | null
  onSelectedRunIdChange: (runId: string | null) => void
  /** The selected run artifact's name, e.g. `findings.json`. */
  selectedArtifact: string | null
  onSelectedArtifactChange: (name: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

// /cfab-review reads the run dir, so a cleaned-up run cannot be reviewed; its run id rides as the pick.
function ReviewRunButton({ epicSlug, featureSlug, runId }: { epicSlug: string; featureSlug: string; runId: string }) {
  const { data: snapshot, isLoading } = useFactoryRun(runId)
  const openTerminal = useOpenTerminal()
  const available = Boolean(snapshot)

  function handleReview(): void {
    void openTerminal({
      agentType: 'review',
      attachment: { type: 'feature', ref: `${epicSlug}/${featureSlug}` },
      intent: workflowIntent('review', ` ${runId}`)
    }).catch((err: unknown) => toastCliError(toCliToast(err)))
  }

  return (
    <button
      type="button"
      className="cfab-action-button cfab-action-button--amber"
      disabled={!available}
      title={
        available
          ? `Review run ${runId} in a review terminal`
          : isLoading
            ? undefined
            : "This run's directory was cleaned up; /cfab-review needs it"
      }
      onClick={handleReview}
    >
      <ClipboardCheck size={13} aria-hidden="true" /> Review run
    </button>
  )
}

function holdLine(hold: ExecutedHold): string {
  const run = `run ${hold.run_id.slice(0, 8)} (plan ${hold.plan_slug})`
  const signedOff = hold.sign_off_outcome === 'changes-requested' || hold.sign_off_outcome === 'blocked'
  return signedOff
    ? `Awaiting review sign-off: ${run} is ${hold.test_status ?? 'unverified'}; its latest sign-off is ${hold.sign_off_outcome}`
    : `Awaiting review sign-off: ${run} is ${hold.test_status ?? 'unverified'}`
}

const TEST_SURFACE_LABELS: Record<string, string> = {
  none: 'no testing',
  unit: 'unit tests',
  'e2e-local': 'local end-to-end tests',
  'e2e-deployed': 'deployed end-to-end tests'
}

function listOf(value: unknown): string {
  if (Array.isArray(value)) return value.filter((item): item is string => typeof item === 'string' && item !== '').join(', ')
  return typeof value === 'string' ? value : ''
}

// size_details is free-form on disk, so a field of the wrong type is dropped rather than rendered.
function sizeScopeParts(details: SizeDetails): { key: string; text: string }[] {
  const parts: { key: string; text: string }[] = []
  const requirements = details.requirements
  if (typeof requirements === 'number' && Number.isFinite(requirements)) parts.push({ key: 'requirements', text: `~${requirements} requirements` })
  else if (typeof requirements === 'string' && requirements !== '') parts.push({ key: 'requirements', text: `${requirements} requirements` })
  const codebases = listOf(details.codebases)
  if (codebases) parts.push({ key: 'codebases', text: codebases })
  if (typeof details.test_surface === 'string' && details.test_surface !== '') {
    parts.push({ key: 'test_surface', text: TEST_SURFACE_LABELS[details.test_surface] ?? details.test_surface })
  }
  const risk = listOf(details.risk)
  if (risk) parts.push({ key: 'risk', text: `risk: ${risk}` })
  const compared = listOf(details.compared_with)
  if (compared) parts.push({ key: 'compared_with', text: `like ${compared}` })
  return parts
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

/** The RDs tab's right pane -- the selected RD inline. Web parity: no title header, the markdown starts immediately. */
function RDDocumentPane({
  epicSlug,
  featureSlug,
  rdSlug,
  onOpenEntity
}: {
  epicSlug: string
  featureSlug: string
  rdSlug: string
  onOpenEntity: (ref: EntityRef) => void
}) {
  const { data, isLoading } = useRD(epicSlug, featureSlug, rdSlug)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists || !data.content) {
    return <EmptyState icon={FileText} message="No RD content found" />
  }
  return <MarkdownViewer content={data.content} path={data.path} onOpenEntity={onOpenEntity} />
}

/** The Plans tab's right pane -- the web's sticky mono path bar (+ copy) above the inline plan markdown. */
function PlanDocumentPane({
  epicSlug,
  featureSlug,
  planSlug,
  onOpenEntity
}: {
  epicSlug: string
  featureSlug: string
  planSlug: string
  onOpenEntity: (ref: EntityRef) => void
}) {
  const { data, isLoading } = usePlan(epicSlug, featureSlug, planSlug)

  async function handleCopyPath(path: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(path)
      toast(`Copied — ${path}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  if (isLoading && !data) {
    return (
      <div className="cfab-detail-split__doc-scroll">
        <MarkdownSkeleton />
      </div>
    )
  }
  if (!data?.exists || !data.content) {
    return (
      <div className="cfab-detail-split__doc-scroll">
        <EmptyState icon={ListChecks} message="No plan content found" />
      </div>
    )
  }
  return (
    <>
      <div className="cfab-detail-split__path-bar">
        <span className="cfab-detail-split__path">{data.path}</span>
        <button type="button" title="Copy path" aria-label="Copy plan path" onClick={() => void handleCopyPath(data.path)}>
          <Copy size={12} />
        </button>
      </div>
      <div className="cfab-detail-split__doc-scroll">
        <MarkdownViewer content={data.content} path={data.path} onOpenEntity={onOpenEntity} />
      </div>
    </>
  )
}

/** The Reports tab's right pane: the selected run's mirrored artifacts, a type bar in chip order, and "More". */
function RunReportsPane({
  epicSlug,
  featureSlug,
  run,
  selectedArtifact,
  onSelectedArtifactChange
}: {
  epicSlug: string
  featureSlug: string
  run: FactoryRunRef
  selectedArtifact: string | null
  onSelectedArtifactChange: (name: string | null) => void
}) {
  const { data: listing, isLoading } = useRunMirror(epicSlug, featureSlug, run.run_id)
  const [moreMenu, setMoreMenu] = useState<{ x: number; y: number } | null>(null)
  const artifacts = mirrorArtifactsOf(epicSlug, featureSlug, run, listing ?? [])
  const { chips, more } = orderArtifacts(artifacts)

  if (isLoading && !listing && artifacts.length === 0) {
    return (
      <div className="cfab-detail-split__doc-scroll">
        <MarkdownSkeleton />
      </div>
    )
  }
  if (artifacts.length === 0) {
    return (
      <div className="cfab-detail-split__doc-scroll">
        <EmptyState icon={FileSearch} message="This run has no quality reports yet." />
      </div>
    )
  }

  const selected = artifacts.find((artifact) => artifact.name === selectedArtifact) ?? chips[0] ?? artifacts[0]
  const moreItems: ContextMenuItem[] = more.map((artifact) => ({
    label: artifactLabel(artifact.kind, artifact.name),
    action: () => onSelectedArtifactChange(artifact.name)
  }))

  return (
    <>
      <ReviewBlock entry={run} />
      <div className="cfab-detail-split__type-bar">
        {chips.map((artifact) => (
          <button
            key={artifact.name}
            type="button"
            className={cx(selected.name === artifact.name && 'cfab-detail-split__type-bar-button--active')}
            onClick={() => onSelectedArtifactChange(artifact.name)}
          >
            {artifactLabel(artifact.kind, artifact.name)}
          </button>
        ))}
        {more.length > 0 && (
          <button
            type="button"
            className={cx(more.some((artifact) => artifact.name === selected.name) && 'cfab-detail-split__type-bar-button--active')}
            onClick={(event) => {
              const rect = event.currentTarget.getBoundingClientRect()
              setMoreMenu({ x: rect.left, y: rect.bottom + 2 })
            }}
          >
            More ({more.length})
          </button>
        )}
        {moreMenu && <ContextMenu items={moreItems} x={moreMenu.x} y={moreMenu.y} onClose={() => setMoreMenu(null)} />}
      </div>
      <div className="cfab-detail-split__doc-scroll">
        <RunArtifactDocument
          key={selected.name}
          runId={run.run_id}
          name={selected.name}
          kind={selected.kind}
          scope={{ kind: 'mirror', epic: epicSlug, feature: featureSlug }}
        />
      </div>
    </>
  )
}

export function FeatureDetail({
  epicSlug,
  featureSlug,
  tab,
  onTabChange,
  selectedRD,
  onSelectedRDChange,
  selectedPlan,
  onSelectedPlanChange,
  selectedRunId,
  onSelectedRunIdChange,
  selectedArtifact,
  onSelectedArtifactChange,
  onOpenEntity
}: FeatureDetailProps) {
  const { data: feature, isLoading } = useFeature(epicSlug, featureSlug)
  const { capabilities } = useCliCapabilities()
  const { updateFeatureStatus, isPending: statusPending } = useUpdateFeatureStatus()
  const openTerminal = useOpenTerminal()
  const roadmaps = useRoadmaps()
  const epicHasRoadmaps = roadmaps.read?.state === 'ok' && roadmaps.read.data.some((entry) => entry.epic === epicSlug)
  const roadmapItems = useFeatureRoadmapItems(epicSlug, featureSlug, { enabled: epicHasRoadmaps })

  if (isLoading && !feature) return <MarkdownSkeleton />

  if (!feature) {
    return (
      <EmptyState
        icon={FileQuestion}
        message="Feature not found"
        hint="It may have been deleted, or the slug no longer resolves in the planning store."
      />
    )
  }

  const markExecutedAvailable = capabilities?.['mark-executed']?.available ?? false
  const selectedRun = feature.factory_runs.find((run) => run.run_id === selectedRunId) ?? null

  // Web-parity header gating: Run in Code Factory only for a complete
  // feature that still has unexecuted plans; the StatusBadge itself is the
  // mark-executed affordance (clickable only when the CLI verb is live).
  const canRunFactory = feature.status === 'complete' && feature.plans.some((plan) => !plan.executed)
  // A dev FRD has no plans to gate it, so any status but executed can be marked.
  const isDevFrd = feature.type === 'dev_frd'
  const markable = isDevFrd ? feature.status !== 'executed' : feature.status === 'complete'
  const canMarkExecuted = markExecutedAvailable && markable
  const holds = isDevFrd ? [] : executedHolds(feature)
  const sizeParts = feature.size_details ? sizeScopeParts(feature.size_details) : []
  const questsComplete = feature.quest_refs.filter((ref) => ref.status === 'complete').length
  const rdsComplete = feature.rds.filter((rd) => rd.status === 'complete').length
  const plansComplete = feature.plans.filter((plan) => plan.status === 'complete').length

  // Web default-tab logic: Plans when plans exist, else FRD; and a stale
  // param pointing at a hidden tab (no quest refs / no runs) degrades to
  // that same default rather than a blank body.
  const fallbackTab: FeatureDetailTab = feature.plans.length > 0 ? 'plans' : 'frd'
  let activeTab: FeatureDetailTab = tab ?? fallbackTab
  if (activeTab === 'quests' && feature.quest_refs.length === 0) activeTab = fallbackTab
  if (activeTab === 'reports' && feature.factory_runs.length === 0) activeTab = fallbackTab

  // The CLI decides; its refusal arrives with the blocking runs in its details.
  function handleMarkExecuted(): void {
    if (!markExecutedAvailable) return
    void updateFeatureStatus(epicSlug, featureSlug, 'executed')
      .then(() => toastCliSuccess(`Feature marked executed — ${featureSlug}`))
      .catch((err: unknown) => toastCliError(toCliToast(err)))
  }

  function handleRunInFactory(): void {
    void openTerminal({
      agentType: 'factory',
      attachment: { type: 'feature', ref: `${epicSlug}/${featureSlug}` },
      intent: { kind: 'workflow', workflow: 'factory', taskSuffix: ` run for feature: ${featureSlug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  async function handleCopyFrdPath(): Promise<void> {
    const path = featureFrdFilePath(epicSlug, featureSlug)
    try {
      await navigator.clipboard.writeText(path)
      toast(`Copied — ${path}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  // Selecting a run shows its first artifact in chip order; deselecting clears the selection.
  function handleSelectRun(runId: string | null): void {
    onSelectedRunIdChange(runId)
    onSelectedArtifactChange(null)
  }

  return (
    <div className="cfab-feature-detail">
      {/* Web-parity page header: breadcrumb / title row with gated amber
          factory action + clickable StatusBadge (the mark-executed
          affordance) / size-details row / meta row of ProgressBadges +
          related-project pills. */}
      <div className="cfab-page-header">
        <div className="cfab-breadcrumb">
          <button type="button" onClick={() => openPlanningBoardPanel()}>
            Planning
          </button>
          <span>/</span>
          <button type="button" onClick={() => onOpenEntity({ entityType: 'epic', ref: { epic: epicSlug } })}>
            {epicSlug}
          </button>
          <span>/</span>
          <span className="cfab-breadcrumb__current">{feature.name}</span>
        </div>

        <div className="cfab-page-header__title-row">
          <Lightbulb
            size={22}
            className="cfab-page-header__title-icon cfab-page-header__title-icon--yellow"
            aria-hidden="true"
          />
          <h1 className="cfab-page-header__title">{feature.name}</h1>
          <div className="cfab-page-header__actions">
            {holds.length > 0 && (
              <ReviewRunButton epicSlug={epicSlug} featureSlug={featureSlug} runId={holds[0].run_id} />
            )}
            {canRunFactory && (
              <button
                type="button"
                className={cx('cfab-action-button', holds.length > 0 ? 'cfab-action-button--outline' : 'cfab-action-button--amber')}
                onClick={handleRunInFactory}
              >
                <Factory size={13} aria-hidden="true" /> Run in Code Factory
              </button>
            )}
            {feature.size && <span className="cfab-planning-pill cfab-planning-pill--purple">Size: {feature.size}</span>}
            <span
              title={
                markable && !markExecutedAvailable
                  ? 'Set status — CLI verb not yet available'
                  : canMarkExecuted
                    ? 'Mark executed'
                    : undefined
              }
            >
              <StatusBadge
                status={feature.status}
                type="feature"
                clickable={canMarkExecuted && !statusPending}
                onClick={canMarkExecuted && !statusPending ? handleMarkExecuted : undefined}
              />
            </span>
          </div>
        </div>

        {holds.length > 0 && (
          <ul className="cfab-feature-detail__holds">
            {holds.map((hold) => (
              <li key={hold.run_id}>{holdLine(hold)}</li>
            ))}
          </ul>
        )}

        {sizeParts.length > 0 ? (
          <div
            className="cfab-page-header__summary cfab-feature-detail__size-details"
            title={typeof feature.size_details?.note === 'string' ? feature.size_details.note : undefined}
          >
            <Scale size={14} aria-hidden="true" />
            {sizeParts.map((part) => (
              <span key={part.key}>{part.text}</span>
            ))}
          </div>
        ) : (
          feature.size_details &&
          (feature.size_details.sprint_estimate || feature.size_details.duration) && (
            <div className="cfab-page-header__summary cfab-feature-detail__size-details">
              <Scale size={14} aria-hidden="true" />
              {feature.size_details.sprint_estimate && <span>{feature.size_details.sprint_estimate}</span>}
              {feature.size_details.duration && <span>Duration: {feature.size_details.duration}</span>}
            </div>
          )
        )}

        <div className="cfab-page-header__meta">
          {feature.quest_refs.length > 0 && (
            <span className="cfab-page-header__meta-item">
              <Compass size={14} aria-hidden="true" />
              <ProgressBadge current={questsComplete} total={feature.quest_refs.length} label="Quests" />
            </span>
          )}
          {feature.rds.length > 0 && (
            <span className="cfab-page-header__meta-item">
              <FileText size={14} aria-hidden="true" />
              <ProgressBadge current={rdsComplete} total={feature.rds.length} label="RDs" />
            </span>
          )}
          {feature.plans.length > 0 && (
            <span className="cfab-page-header__meta-item">
              <ListChecks size={14} aria-hidden="true" />
              <ProgressBadge current={plansComplete} total={feature.plans.length} label="Plans" />
            </span>
          )}
          {feature.related_projects.map((projectId) => (
            <span key={projectId} className="cfab-planning-pill">
              {projectId}
            </span>
          ))}
          {epicHasRoadmaps && roadmapItems.read?.state === 'ok' && (
            <FeatureRoadmapChips
              epicSlug={epicSlug}
              items={roadmapItems.read.data.items}
              roadmaps={roadmaps.data ?? []}
              onOpenEntity={onOpenEntity}
            />
          )}
        </div>
      </div>

      <LinkedRunsStrip runs={feature.factory_runs} onOpenEntity={onOpenEntity} />

      <Tabs
        value={activeTab}
        onChange={(value) => onTabChange(value as FeatureDetailTab)}
        className="cfab-feature-detail__tabs"
      >
        <TabsList>
          <Tab value="frd">FRD</Tab>
          <Tab value="rds">RDs ({feature.rds.length})</Tab>
          <Tab value="plans">Plans ({feature.plans.length})</Tab>
          {feature.quest_refs.length > 0 && <Tab value="quests">Quests ({feature.quest_refs.length})</Tab>}
          {feature.factory_runs.length > 0 && <Tab value="reports">Quality Reports ({feature.factory_runs.length})</Tab>}
        </TabsList>

        <TabPanel value="frd" className="cfab-feature-detail__panel">
          <div className="cfab-feature-detail__frd-toolbar">
            <button type="button" onClick={() => void handleCopyFrdPath()}>
              <Copy size={12} /> Copy path
            </button>
          </div>
          {feature.frd_content ? (
            <MarkdownViewer
              content={feature.frd_content}
              path={featureFrdFilePath(epicSlug, featureSlug)}
              onOpenEntity={onOpenEntity}
            />
          ) : (
            <EmptyState icon={FileQuestion} message="No FRD documented" />
          )}
        </TabPanel>

        <TabPanel value="rds" className="cfab-feature-detail__panel cfab-feature-detail__panel--split">
          <div className="cfab-detail-split">
            <div className="cfab-detail-split__list">
              <RDList rds={feature.rds} selectedRD={selectedRD} onSelectRD={onSelectedRDChange} />
            </div>
            <div className="cfab-detail-split__doc">
              {selectedRD ? (
                <RDDocumentPane epicSlug={epicSlug} featureSlug={featureSlug} rdSlug={selectedRD} onOpenEntity={onOpenEntity} />
              ) : (
                <EmptyState icon={FileText} message="Select an RD to view its content" />
              )}
            </div>
          </div>
        </TabPanel>

        <TabPanel value="plans" className="cfab-feature-detail__panel cfab-feature-detail__panel--split">
          <div className="cfab-detail-split">
            <div className="cfab-detail-split__list">
              <PlanList plans={feature.plans} selectedPlan={selectedPlan} onSelectPlan={onSelectedPlanChange} />
            </div>
            <div className={cx('cfab-detail-split__doc', selectedPlan && 'cfab-detail-split__doc--stack')}>
              {selectedPlan ? (
                <PlanDocumentPane
                  epicSlug={epicSlug}
                  featureSlug={featureSlug}
                  planSlug={selectedPlan}
                  onOpenEntity={onOpenEntity}
                />
              ) : (
                <EmptyState icon={ListChecks} message="Select a plan to view its content" />
              )}
            </div>
          </div>
        </TabPanel>

        <TabPanel value="quests" className="cfab-feature-detail__panel">
          <QuestRefsList epicSlug={epicSlug} questRefs={feature.quest_refs} onOpenEntity={onOpenEntity} />
        </TabPanel>

        <TabPanel value="reports" className="cfab-feature-detail__panel cfab-feature-detail__panel--split">
          <div className="cfab-detail-split">
            <div className="cfab-detail-split__list">
              <ReportList runs={feature.factory_runs} selectedRunId={selectedRunId} onSelectRun={handleSelectRun} />
            </div>
            <div className={cx('cfab-detail-split__doc', selectedRun && 'cfab-detail-split__doc--stack')}>
              {selectedRun ? (
                <RunReportsPane
                  epicSlug={epicSlug}
                  featureSlug={featureSlug}
                  run={selectedRun}
                  selectedArtifact={selectedArtifact}
                  onSelectedArtifactChange={onSelectedArtifactChange}
                />
              ) : (
                <EmptyState icon={FileSearch} message="Select a factory run to view quality reports" />
              )}
            </div>
          </div>
        </TabPanel>
      </Tabs>
    </div>
  )
}

export default FeatureDetail
