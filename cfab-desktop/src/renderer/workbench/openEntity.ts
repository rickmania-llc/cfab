// The one `onOpenEntity` dispatcher every panel wires: it opens, or re-points, the center document an
// EntityRef resolves to. Quest and feature are the lowest entities with their own tab; their documents route
// into the parent panel through the `navigate` merge. `params` hold identity and view state only.
import type { DockviewApi } from 'dockview-react'
import type { EntityRef, RunArtifactRef } from '../../shared/entity'
import {
  artifactLabel,
  kindOf,
  legacyReportFilename,
  legacyReportType,
  runArtifactPath,
  viewerFor
} from '../../shared/runArtifacts'
import type { ReportType } from '../../shared/types/planning'
import type { RoadmapDetailTab, RoadmapItemsFilter, RoadmapItemsSort } from '../../shared/types/roadmap'
import type { BotsView, ProjectFile } from '../../shared/ipc'
import { useCrewStore } from '../bots/crewStore'
import { botsDocument } from './botsPage'
import { goElsewhere } from './elsewhere'
import { openDocument } from './openDocument'
import { useWorkbenchStore } from './workbenchStore'
import { useFactoryStore } from '../factory/factoryStore'
import { switchUniverse } from './universeStore'
import type { DiffViewerPanelParams } from '../code/DiffViewer'
import type { CodeViewerPanelParams } from '../code/CodeViewer'
import { codeViewerDocument, gitFileDiffDocument } from '../code/codeDocuments'
import { baseName } from '../code/sourcePath'
import type { QuestDetailTab } from '../planning/QuestDetail'
import type { FeatureDetailTab } from '../planning/FeatureDetail'
import type { EpicDetailTab, EpicFeaturesView } from '../planning/EpicDetail'
import type { ProjectOverviewTabKey } from '../knowledge/ProjectOverview'

/** Everything but the project is view state: saved for restore, and set through `navigate` by a `system` ref or by a link to the backlog. */
export interface ProjectOverviewPanelParams {
  projectId: string
  tab?: ProjectOverviewTabKey
  systemSlug?: string | null
  backlogItem?: string | null
  backlogProposal?: string | null
}

/** `selectedPath` is view state, set through `navigate` by a `code-map-node` ref. */
export interface CodeMapViewerPanelParams {
  projectId: string
  selectedPath?: string
}

export interface IntegrationDetailPanelParams {
  integrationId: string
}

/** `tab` and `featuresView` are view state, saved for restore. */
export interface EpicDetailPanelParams {
  epic: string
  tab?: EpicDetailTab
  featuresView?: EpicFeaturesView
}

/** `tab` and `selectedShard` are view state: saved for restore, and set through `navigate` by grail and shard refs. */
export interface QuestDetailPanelParams {
  epic: string
  quest: string
  tab?: QuestDetailTab
  selectedShard?: string | null
}

/** The tab and selections are view state: saved for restore, and set through `navigate` by rd, plan and report refs. */
export interface FeatureDetailPanelParams {
  epic: string
  feature: string
  tab?: FeatureDetailTab
  selectedRD?: string | null
  selectedPlan?: string | null
  selectedRunId?: string | null
  /** The selected run artifact's file name. */
  selectedArtifact?: string | null
  /** Read only from layouts saved before `selectedArtifact`; mapped to its file name. */
  selectedReportType?: ReportType | null
}

/** `roadmap-detail` panel identity; every other field is view state, written through for restore and re-pointed by a roadmap ref's `doc` or `item`. */
export interface RoadmapDetailPanelParams {
  epic: string
  roadmap: string
  tab?: RoadmapDetailTab
  selectedItem?: string | null
  selectedDoc?: string | null
  hiddenLanes?: string[]
  landedCollapsed?: boolean
  itemsSort?: RoadmapItemsSort
  itemsFilter?: RoadmapItemsFilter
}

/** A singleton tab; `epicFilter` opens the board filtered to one epic. */
export interface PlanningBoardPanelParams {
  epicFilter?: string
}

/** `markdown-viewer` panel identity: one instance per document ref. Only `run-artifact` is minted today; the other members stay so panels restored from older saved layouts still resolve. */
export interface MarkdownDocumentPanelParams {
  ref: Extract<
    EntityRef,
    { entityType: 'grail' | 'shard' | 'rd' | 'plan' | 'report' | 'factory-report' | 'run-artifact' }
  >
}

export interface RunMonitorPanelParams {
  runId: string
}

/** A file of a project, or what a branch changed in it. */
export function openProjectFile(file: ProjectFile): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return goElsewhere()?.file(file)
  const { root, relPath, project: projectId, changed } = file
  openDocument<object>(api, changed ? gitFileDiffDocument({ root, relPath, projectId, ...changed }) : codeViewerDocument(root, relPath, { projectId }))
}

/** Opens the center document of `ref`; does nothing for a type with no panel, or before the dock is mounted. */
export function openEntity(ref: EntityRef): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return goElsewhere()?.entity(ref)

  switch (ref.entityType) {
    case 'project': {
      const params: ProjectOverviewPanelParams = { projectId: ref.ref.project }
      openDocument(api, { id: `project-overview:${ref.ref.project}`, component: 'project-overview', params, title: ref.ref.project })
      return
    }
    // A system is shown inside its project's overview.
    case 'system': {
      const navigate: Partial<ProjectOverviewPanelParams> = { tab: 'systems', systemSlug: ref.ref.slug }
      const params: ProjectOverviewPanelParams = { projectId: ref.ref.project, ...navigate }
      openDocument(api, {
        id: `project-overview:${ref.ref.project}`,
        component: 'project-overview',
        params,
        navigate,
        title: ref.ref.project
      })
      return
    }
    case 'integration': {
      const params: IntegrationDetailPanelParams = { integrationId: ref.ref.slug }
      openDocument(api, { id: `integration-detail:${ref.ref.slug}`, component: 'integration-detail', params, title: ref.ref.slug })
      return
    }
    case 'code-map-node': {
      // A ref's path starts below `code-map/`; the viewer's tree and documents start at it.
      const navigate: Partial<CodeMapViewerPanelParams> = { selectedPath: ref.ref.path ? `code-map/${ref.ref.path}` : 'code-map' }
      const params: CodeMapViewerPanelParams = { projectId: ref.ref.project, ...navigate }
      openDocument(api, {
        id: `code-map-viewer:${ref.ref.project}`,
        component: 'code-map-viewer',
        params,
        navigate,
        title: ref.ref.project
      })
      return
    }
    case 'epic': {
      const params: EpicDetailPanelParams = { epic: ref.ref.epic }
      openDocument(api, { id: `epic-detail:${ref.ref.epic}`, component: 'epic-detail', params, title: ref.ref.epic })
      return
    }
    case 'quest': {
      const params: QuestDetailPanelParams = { epic: ref.ref.epic, quest: ref.ref.quest }
      openDocument(api, {
        id: `quest-detail:${ref.ref.epic}:${ref.ref.quest}`,
        component: 'quest-detail',
        params,
        title: ref.ref.quest
      })
      return
    }
    case 'roadmap': {
      const { epic, roadmap, doc, item } = ref.ref
      let navigate: Partial<RoadmapDetailPanelParams> | undefined
      if (doc) navigate = { tab: 'documents', selectedDoc: doc }
      else if (item) navigate = { tab: 'graph', selectedItem: item }
      const params: RoadmapDetailPanelParams = { epic, roadmap, ...navigate }
      openDocument(api, { id: `roadmap-detail:${epic}:${roadmap}`, component: 'roadmap-detail', params, navigate, title: roadmap })
      return
    }
    case 'feature': {
      const params: FeatureDetailPanelParams = { epic: ref.ref.epic, feature: ref.ref.feature }
      openDocument(api, {
        id: `feature-detail:${ref.ref.epic}:${ref.ref.feature}`,
        component: 'feature-detail',
        params,
        title: ref.ref.feature
      })
      return
    }
    case 'grail': {
      const navigate: Partial<QuestDetailPanelParams> = { tab: 'grail' }
      const params: QuestDetailPanelParams = { epic: ref.ref.epic, quest: ref.ref.quest, ...navigate }
      openDocument(api, {
        id: `quest-detail:${ref.ref.epic}:${ref.ref.quest}`,
        component: 'quest-detail',
        params,
        navigate,
        title: ref.ref.quest
      })
      return
    }
    case 'shard': {
      const navigate: Partial<QuestDetailPanelParams> = { tab: 'shards', selectedShard: ref.ref.shard }
      const params: QuestDetailPanelParams = { epic: ref.ref.epic, quest: ref.ref.quest, ...navigate }
      openDocument(api, {
        id: `quest-detail:${ref.ref.epic}:${ref.ref.quest}`,
        component: 'quest-detail',
        params,
        navigate,
        title: ref.ref.quest
      })
      return
    }
    case 'rd': {
      const navigate: Partial<FeatureDetailPanelParams> = { tab: 'rds', selectedRD: ref.ref.rd }
      const params: FeatureDetailPanelParams = { epic: ref.ref.epic, feature: ref.ref.feature, ...navigate }
      openDocument(api, {
        id: `feature-detail:${ref.ref.epic}:${ref.ref.feature}`,
        component: 'feature-detail',
        params,
        navigate,
        title: ref.ref.feature
      })
      return
    }
    case 'plan': {
      const navigate: Partial<FeatureDetailPanelParams> = { tab: 'plans', selectedPlan: ref.ref.plan }
      const params: FeatureDetailPanelParams = { epic: ref.ref.epic, feature: ref.ref.feature, ...navigate }
      openDocument(api, {
        id: `feature-detail:${ref.ref.epic}:${ref.ref.feature}`,
        component: 'feature-detail',
        params,
        navigate,
        title: ref.ref.feature
      })
      return
    }
    case 'report': {
      const navigate: Partial<FeatureDetailPanelParams> = {
        tab: 'reports',
        selectedRunId: ref.ref.run,
        selectedArtifact: legacyReportFilename(ref.ref.reportType)
      }
      const params: FeatureDetailPanelParams = { epic: ref.ref.epic, feature: ref.ref.feature, ...navigate }
      openDocument(api, {
        id: `feature-detail:${ref.ref.epic}:${ref.ref.feature}`,
        component: 'feature-detail',
        params,
        navigate,
        title: ref.ref.feature
      })
      return
    }
    case 'run': {
      const params: RunMonitorPanelParams = { runId: ref.ref.run }
      openDocument(api, {
        id: `run-monitor:${ref.ref.run}`,
        component: 'run-monitor',
        params,
        title: ref.ref.run
      })
      return
    }
    case 'factory-report':
      openRunArtifact(api, { run: ref.ref.run, name: legacyReportFilename(ref.ref.reportType) })
      return
    case 'run-artifact':
      openRunArtifact(api, ref.ref)
      return
    case 'diff': {
      const params: DiffViewerPanelParams = {
        diffArtifactPath: ref.ref.diffArtifactPath,
        runRef: ref.ref.runRef
      }
      openDocument(api, {
        id: `diff-viewer:${ref.ref.diffArtifactPath}`,
        component: 'diff-viewer',
        params,
        title: 'Diff'
      })
      return
    }
    default:
      return
  }
}

/** Named by the run's branch, as the factory navigator names runs; without one, by the run id. A legacy run keeps its report-type label. */
export function runArtifactTitle(ref: RunArtifactRef, branch?: string): string {
  const legacyType = ref.legacy ? legacyReportType(ref.name) : null
  const label = legacyType ?? artifactLabel(ref.kind ?? kindOf(ref.name), ref.name)
  return `${label} — ${branch || (legacyType ? ref.run : ref.run.slice(0, 8))}`
}

// From the run monitor the diff opens the diff review; a mirrored diff renders as markdown, as the Reports tab does.
function openRunArtifact(api: DockviewApi, ref: RunArtifactRef): void {
  const kind = ref.kind ?? kindOf(ref.name)
  if (viewerFor(kind, ref.name) === 'diff' && !ref.mirror) {
    const params: DiffViewerPanelParams = { diffArtifactPath: runArtifactPath(ref.run, ref.name), runRef: ref.run }
    openDocument(api, { id: `diff-viewer:${params.diffArtifactPath}`, component: 'diff-viewer', params, title: 'Diff' })
    return
  }
  const scopeKey = ref.mirror ? `${ref.mirror.epic}/${ref.mirror.feature}` : 'run'
  const params: MarkdownDocumentPanelParams = { ref: { entityType: 'run-artifact', ref } }
  // A legacy run keeps the factory-report panel id, so a panel restored from an older layout is reused.
  const legacyType = ref.legacy ? legacyReportType(ref.name) : null
  openDocument(api, {
    id: legacyType
      ? `markdown-viewer:factory-report:${ref.run}:${legacyType}`
      : `markdown-viewer:run-artifact:${scopeKey}:${ref.run}:${ref.name}`,
    component: 'markdown-viewer',
    params,
    title: runArtifactTitle(ref, useFactoryStore.getState().runs[ref.run]?.dev_branch)
  })
}

/** Shows the project's source tree in the Code universe: code-map paths are directories, so there is no one file. */
export function openProjectSourceRoot(projectId: string): void {
  const { dockviewApi: api, setPendingCodeRoot } = useWorkbenchStore.getState()
  if (!api) return
  // Set before the switch, so CodeNavigator sees it on its first render.
  setPendingCodeRoot(projectId)
  switchUniverse(api, 'code')
}

/**
 * Opens a `project-id:path[:line]` source citation: the file in the
 * `code-viewer` at that line, or the code navigator for a repo-root (`.`)
 * citation. `root` is the CLI-resolved source root.
 */
export function openSourceCitation(
  projectId: string,
  root: string,
  relPath: string,
  line?: number,
  endLine?: number
): void {
  if (relPath === '.') {
    openProjectSourceRoot(projectId)
    return
  }
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return goElsewhere()?.file({ root, relPath, project: projectId })
  const params: CodeViewerPanelParams = { root, relPath, line, endLine }
  openDocument(api, {
    id: `code-viewer:${root}:${relPath}`,
    component: 'code-viewer',
    params,
    title: baseName(relPath),
    navigate: { line, endLine }
  })
}

/** The page Bots, at one of its views and at one of its bots. */
export function openBotsPage(view?: BotsView, bot?: string): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (bot) useCrewStore.getState().want(bot)
  if (api) openDocument(api, botsDocument(view))
}

/** A project's page at its backlog, and there at an item. */
export function openBacklog(projectId: string, item: string | null = null): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return goElsewhere()?.entity({ entityType: 'project', ref: { project: projectId } })
  const navigate: Partial<ProjectOverviewPanelParams> = { tab: 'backlog', backlogItem: item, backlogProposal: null }
  const params: ProjectOverviewPanelParams = { projectId, ...navigate }
  openDocument(api, { id: `project-overview:${projectId}`, component: 'project-overview', params, title: projectId, navigate })
}

/** The Knowledge overview: project cards and integrations. */
export function openKnowledgeBoardPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  openDocument(api, { id: 'knowledge-board', component: 'knowledge-board', params: {}, title: 'Knowledge' })
}

export function openKnowledgeGraphPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  openDocument(api, { id: 'knowledge-graph', component: 'knowledge-graph', params: {}, title: 'Knowledge Graph' })
}

export function openPlanningBoardPanel(epicFilter?: string): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  const params: PlanningBoardPanelParams = { epicFilter }
  openDocument(api, { id: 'planning-board', component: 'planning-board', params, title: 'Planning Board' })
}

export function openPlanningGraphPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  openDocument(api, { id: 'planning-graph', component: 'planning-graph', params: {}, title: 'Planning Graph' })
}
