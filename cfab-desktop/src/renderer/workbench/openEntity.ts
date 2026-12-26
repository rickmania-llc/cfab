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
import { openDocument } from './openDocument'
import { useWorkbenchStore } from './workbenchStore'
import { useFactoryStore } from '../factory/factoryStore'
import { switchUniverse } from './universeStore'
import type { DiffViewerPanelParams } from '../code/DiffViewer'
import type { CodeViewerPanelParams } from '../code/CodeViewer'
import { baseName } from '../code/sourcePath'
import type { QuestDetailTab } from '../planning/QuestDetail'
import type { FeatureDetailTab } from '../planning/FeatureDetail'
import type { EpicDetailTab, EpicFeaturesView } from '../planning/EpicDetail'
import type { ProjectOverviewTabKey } from '../knowledge/ProjectOverview'

/** `project-overview` panel identity (D:10 R2; web-parity rework) -- `tab`/`systemSlug` are the panel-local view state, serialized for restore AND writable via `openDocument`'s `navigate` merge (a `system` EntityRef re-points an already-open overview at its Systems drill-down). */
export interface ProjectOverviewPanelParams {
  projectId: string
  tab?: ProjectOverviewTabKey
  systemSlug?: string | null
}

/** `code-map-viewer` panel identity (D:10 R3; web-parity rework) -- `selectedPath` is the panel-local selection, serialized for restore and writable via `navigate` (a `code-map-node` EntityRef re-points an already-open viewer). */
export interface CodeMapViewerPanelParams {
  projectId: string
  selectedPath?: string
}

export interface IntegrationDetailPanelParams {
  integrationId: string
}

/** `epic-detail` panel identity (RD d11-planning-panels R4; web-parity rework) -- `tab`/`featuresView` are the panel-local view state, serialized for restore via the same stateless write-through convention as quest/feature detail. */
export interface EpicDetailPanelParams {
  epic: string
  tab?: EpicDetailTab
  featuresView?: EpicFeaturesView
}

/**
 * `quest-detail` panel identity (RD R5; web-parity containment rework) --
 * `tab`/`selectedShard` are the panel-local view state (OQ9 Decision 1),
 * serialized so they restore on reopen/perspective-restore AND writable via
 * `openDocument`'s `navigate` merge: a shard/grail EntityRef re-points an
 * already-open quest panel at that inner view (the web `?tab=` equivalent)
 * instead of minting a separate `markdown-viewer` tab.
 */
export interface QuestDetailPanelParams {
  epic: string
  quest: string
  tab?: QuestDetailTab
  selectedShard?: string | null
}

/** `feature-detail` panel identity (RD R6; web-parity containment rework) -- the panel-local view state (OQ9 Decision 1): active tab + the RD/plan/run/report-type selections, serialized for restore and writable via `navigate` (rd/plan/report EntityRefs re-point an open feature panel). */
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

/** `planning-board` panel identity (RD R2) -- a singleton tab (mirrors `knowledge-graph`'s own no-per-instance-identity precedent), `epicFilter` seeds the navigator's "Open Board filtered to the epic" context-menu action (R1). */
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

/** `run-monitor` panel identity (RD d12-factory-panels R2/R7) -- a factory run addressed by `run_id` alone. */
export interface RunMonitorPanelParams {
  runId: string
}

/**
 * Opens (or activates, if already open) the center-document panel `ref`
 * resolves to, via the shared `openDocument` helper (which owns the
 * center-placement rule). A no-op for an entity type no landed feature owns
 * yet, or when the dock isn't mounted.
 */
export function openEntity(ref: EntityRef): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return

  switch (ref.entityType) {
    case 'project': {
      const params: ProjectOverviewPanelParams = { projectId: ref.ref.project }
      openDocument(api, { id: `project-overview:${ref.ref.project}`, component: 'project-overview', params, title: ref.ref.project })
      return
    }
    // Web-parity containment (same doctrine as the planning cases below): a
    // system lives INSIDE its project's overview -- the ref re-points an
    // already-open overview at the Systems drill-down via the `navigate`
    // merge instead of only focusing the tab.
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
      const navigate: Partial<CodeMapViewerPanelParams> = { selectedPath: ref.ref.path || 'code-map' }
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
    // Web-parity containment (the cfab-ui layout doctrine): quest and
    // feature are the LOWEST-level entities that get their own Dockview tab.
    // Everything beneath them -- grail/shard under a quest, rd/plan/report
    // under a feature -- routes INTO the parent panel via the `navigate`
    // param merge (the web `?tab=` deep-link equivalent), never into a
    // separate `markdown-viewer` tab.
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
    // R-B3 (d16-desktop-punch-list): the diff route every producer (the
    // factory diff chip, Reports diff rows) shares -- opens the D:13
    // `diff-viewer` document panel, reconstructing via
    // `src/main/code/diffArtifactLoader.ts`.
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

/**
 * R-B1 (d16-desktop-punch-list): "Open source" (`ProjectOverview`'s "Open
 * source root", `CodeMapViewer`'s "Open source") pre-scopes the
 * `code-navigator` left-dock panel to `projectId` and activates it. Not an
 * `onOpenEntity` target -- a code-map node's `path` is always a SOURCE
 * DIRECTORY (`buildCodeMapNode`, main-side, recurses directories only,
 * never individual files), so "open the referenced source" means "browse
 * this project's real source tree from its resolved root," not open one
 * guessed file in the D:13 code viewer. `pendingCodeRoot`
 * (`workbenchStore.ts`) is the one-shot handoff `CodeNavigator` consumes on
 * mount/update to pre-select this root via the same `store.resolveSourceRoot`
 * C5 joiner its own RootPicker flow already uses.
 */
export function openProjectSourceRoot(projectId: string): void {
  const { dockviewApi: api, setPendingCodeRoot } = useWorkbenchStore.getState()
  if (!api) return
  // D:17 R1/R3: switching to the Code UNIVERSE (not just its navigator)
  // restores Code's own center tab set alongside the navigator; the
  // `pendingCodeRoot` one-shot handoff is unchanged, and is set BEFORE the
  // switch so `CodeNavigator` sees it on its very first render.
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
  if (!api) return
  const params: CodeViewerPanelParams = { root, relPath, line, endLine }
  openDocument(api, {
    id: `code-viewer:${root}:${relPath}`,
    component: 'code-viewer',
    params,
    title: baseName(relPath),
    navigate: { line, endLine }
  })
}

/**
 * Opens (or activates) the singleton `knowledge-board` panel -- the
 * web-parity Knowledge cards overview (project grid + integrations list,
 * the desktop analogue of the web's `/knowledge` page), mirroring
 * `openPlanningBoardPanel`'s singleton convention.
 */
export function openKnowledgeBoardPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  openDocument(api, { id: 'knowledge-board', component: 'knowledge-board', params: {}, title: 'Knowledge' })
}

/**
 * Opens (or activates) the single global `knowledge-graph` panel (D:10 R1's
 * NavigatorHeader toolbar button; R5 marks it floatable/maximizable). Not
 * an `onOpenEntity` target -- the graph isn't a single entity's document --
 * so this is its own small helper rather than a fabricated `EntityRef`.
 */
export function openKnowledgeGraphPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  // `knowledge-graph` is an ALWAYS_RENDER panel, so `openDocument` applies
  // `renderer:'always'` automatically (the imperative-open counterpart of the
  // serialized-perspective policy) -- @xyflow needs a real size for fitView.
  openDocument(api, { id: 'knowledge-graph', component: 'knowledge-graph', params: {}, title: 'Knowledge Graph' })
}

/**
 * Opens (or activates) the singleton `planning-board` panel (RD R1's
 * navigator toolbar / R2's ViewToggle target). `epicFilter` seeds the
 * board's StatusFilter/scope when opened from a specific epic's context
 * menu ("Open Board filtered to the epic", R1) -- omitted for the plain
 * toolbar open.
 */
export function openPlanningBoardPanel(epicFilter?: string): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  const params: PlanningBoardPanelParams = { epicFilter }
  openDocument(api, { id: 'planning-board', component: 'planning-board', params, title: 'Planning Board' })
}

/** Opens (or activates) the singleton `planning-graph` panel (RD R1/R2's ViewToggle target; R3 marks it floatable/maximizable). */
export function openPlanningGraphPanel(): void {
  const api = useWorkbenchStore.getState().dockviewApi
  if (!api) return
  // `planning-graph` is an ALWAYS_RENDER panel (panelRegistry.ts) -- same
  // `renderer:'always'` reasoning as `openKnowledgeGraphPanel` above.
  openDocument(api, { id: 'planning-graph', component: 'planning-graph', params: {}, title: 'Planning Graph' })
}
