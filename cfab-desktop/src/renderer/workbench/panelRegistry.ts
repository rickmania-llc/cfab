// Every dockview panel type by name. A saved layout stores these names, so a rename or removal breaks it: only add.
// A removal is safe only with a `LAYOUT_SCHEMA_VERSION` bump (`shared/ipc.ts`), which discards every stored layout.
import type { FC } from 'react'
import type { DockviewIDisposable, DockviewPanelApi, IDockviewPanelProps } from 'dockview-react'
import type { UniverseKey } from './workbenchStore'
import { PlaceholderPanel } from './PlaceholderPanel'
import { AgentsNavigator } from '../agents/AgentsNavigator'
import { KnowledgeNavigator } from '../knowledge/KnowledgeNavigator'
import { ProjectOverviewPanel } from '../knowledge/panels/ProjectOverviewPanel'
import { CodeMapViewerPanel } from '../knowledge/panels/CodeMapViewerPanel'
import { IntegrationDetailPanel } from '../knowledge/panels/IntegrationDetailPanel'
import { KnowledgeGraphPanel } from '../knowledge/panels/KnowledgeGraphPanel'
import { KnowledgeBoardPanel } from '../knowledge/panels/KnowledgeBoardPanel'
import { PlanningNavigator } from '../planning/PlanningNavigator'
import { PlanningBoardPanel } from '../planning/panels/PlanningBoardPanel'
import { PlanningGraphPanel } from '../planning/panels/PlanningGraphPanel'
import { EpicDetailPanel } from '../planning/panels/EpicDetailPanel'
import { QuestDetailPanel } from '../planning/panels/QuestDetailPanel'
import { FeatureDetailPanel } from '../planning/panels/FeatureDetailPanel'
import { RoadmapDetailPanel } from '../planning/panels/RoadmapDetailPanel'
import { MarkdownDocumentPanel } from '../planning/panels/MarkdownDocumentPanel'
import { FactoryNavigator } from '../factory/FactoryNavigator'
import { RunMonitor } from '../factory/RunMonitor'
import { CodeNavigator } from '../code/CodeNavigator'
import { CodeViewer } from '../code/CodeViewer'
import { DiffViewer } from '../code/DiffViewer'
import { GitBranchesPanel } from '../code/GitBranchesPanel'
import { GitFileDiff } from '../code/GitFileDiff'

/** Nothing reads this; stored layouts are versioned by `LAYOUT_SCHEMA_VERSION`. */
export const PANEL_REGISTRY_SCHEMA_VERSION = 2

export const PANEL_TYPE_NAMES = [
  'knowledge-navigator',
  'planning-navigator',
  'factory-navigator',
  'agents-navigator',
  'code-navigator',
  'planning-board',
  'epic-detail',
  'run-monitor',
  'code-viewer',
  'diff-viewer',
  'project-overview',
  'code-map-viewer',
  'integration-detail',
  'knowledge-graph',
  'knowledge-board',
  'planning-graph',
  'quest-detail',
  'feature-detail',
  'markdown-viewer',
  'git-branches',
  'git-file-diff',
  'roadmap-detail'
] as const

export type PanelTypeName = (typeof PANEL_TYPE_NAMES)[number]

/**
 * Panel types kept in the DOM while hidden. Dockview's default shrinks hidden content to 0px, which breaks
 * Monaco's `.layout()` and the graph canvases' viewport fitting.
 */
export const ALWAYS_RENDER_PANEL_NAMES: ReadonlySet<PanelTypeName> = new Set<PanelTypeName>([
  'code-viewer',
  'diff-viewer',
  'git-file-diff',
  'knowledge-graph',
  'planning-graph'
])

export function isAlwaysRenderPanel(name: string): boolean {
  return ALWAYS_RENDER_PANEL_NAMES.has(name as PanelTypeName)
}

/**
 * The universe that owns a panel type. A `UniverseKey` is fixed: opening the panel switches to it first.
 * `'opener'` stays in whichever universe opened it. `'not-a-center-tab'` is for the left dock's navigators.
 */
export type PanelUniverseOwner = UniverseKey | 'opener' | 'not-a-center-tab'

/** `satisfies` makes a new panel type without an owner a compile error. */
export const PANEL_UNIVERSE_OWNERS = {
  'knowledge-navigator': 'not-a-center-tab',
  'planning-navigator': 'not-a-center-tab',
  'factory-navigator': 'not-a-center-tab',
  'agents-navigator': 'not-a-center-tab',
  'code-navigator': 'not-a-center-tab',
  'planning-board': 'planning',
  'planning-graph': 'planning',
  'epic-detail': 'planning',
  'quest-detail': 'planning',
  'feature-detail': 'planning',
  'roadmap-detail': 'planning',
  'knowledge-board': 'knowledge',
  'project-overview': 'knowledge',
  'code-map-viewer': 'knowledge',
  'integration-detail': 'knowledge',
  'knowledge-graph': 'knowledge',
  'run-monitor': 'factory',
  // A project's branches belong with its tree, wherever they are opened from.
  'git-branches': 'code',
  'markdown-viewer': 'opener',
  'diff-viewer': 'opener',
  'code-viewer': 'opener',
  'git-file-diff': 'opener',
} as const satisfies Record<PanelTypeName, PanelUniverseOwner>

export function panelUniverseOwner(panelType: string): PanelUniverseOwner | undefined {
  return PANEL_UNIVERSE_OWNERS[panelType as PanelTypeName]
}

/** The universe to switch to before opening `panelType`; undefined means it opens in the active one. */
export function fixedOwnerUniverse(panelType: string): UniverseKey | undefined {
  const owner = panelUniverseOwner(panelType)
  if (owner === undefined || owner === 'opener' || owner === 'not-a-center-tab') return undefined
  return owner
}

/** Re-fits an always-rendered panel when it shows again, as its DOM has no real size while hidden. */
export function registerRefitOnVisible(api: DockviewPanelApi, refit: () => void): DockviewIDisposable {
  return api.onDidVisibilityChange(({ isVisible }) => {
    if (isVisible) refit()
  })
}

/** Dockview's `components` map. Every name starts as the placeholder and gets its real panel below. */
export const PANEL_REGISTRY: Record<PanelTypeName, FC<IDockviewPanelProps>> = PANEL_TYPE_NAMES.reduce(
  (registry, name) => {
    registry[name] = PlaceholderPanel
    return registry
  },
  {} as Record<PanelTypeName, FC<IDockviewPanelProps>>
)

PANEL_REGISTRY['agents-navigator'] = AgentsNavigator

PANEL_REGISTRY['knowledge-navigator'] = KnowledgeNavigator
PANEL_REGISTRY['project-overview'] = ProjectOverviewPanel
PANEL_REGISTRY['code-map-viewer'] = CodeMapViewerPanel
PANEL_REGISTRY['integration-detail'] = IntegrationDetailPanel
PANEL_REGISTRY['knowledge-graph'] = KnowledgeGraphPanel
PANEL_REGISTRY['knowledge-board'] = KnowledgeBoardPanel

PANEL_REGISTRY['planning-navigator'] = PlanningNavigator
PANEL_REGISTRY['planning-board'] = PlanningBoardPanel
PANEL_REGISTRY['planning-graph'] = PlanningGraphPanel
PANEL_REGISTRY['epic-detail'] = EpicDetailPanel
PANEL_REGISTRY['quest-detail'] = QuestDetailPanel
PANEL_REGISTRY['feature-detail'] = FeatureDetailPanel
// Shows run artifacts (`run-artifact` refs, panel ids `markdown-viewer:run-artifact:*`)
// and the planning documents of older saved layouts.
PANEL_REGISTRY['markdown-viewer'] = MarkdownDocumentPanel
PANEL_REGISTRY['roadmap-detail'] = RoadmapDetailPanel

PANEL_REGISTRY['factory-navigator'] = FactoryNavigator
PANEL_REGISTRY['run-monitor'] = RunMonitor

PANEL_REGISTRY['code-navigator'] = CodeNavigator
PANEL_REGISTRY['code-viewer'] = CodeViewer
PANEL_REGISTRY['diff-viewer'] = DiffViewer
PANEL_REGISTRY['git-branches'] = GitBranchesPanel
PANEL_REGISTRY['git-file-diff'] = GitFileDiff
