// The panel registry (RD d7-workbench-shell R2, grail Theme 5 +
// Recommendation 2; handoff §3.3). This feature (D:7) owns the NAME SET +
// the registration mechanism + a placeholder stub for every name; the
// panel *implementations* are Wave 3 (D:9-D:13) and D:14/D:15, which
// replace a stub at the SAME registry name once they land.
//
// -- Registry names are a VERSIONED SCHEMA, not a free-to-refactor detail --
// Dockview stores each panel's `component` name as `contentComponent` in
// the serialized blob (R5). Renaming a registered name breaks every
// persisted perspective/layout that referenced it. Treat every name below
// as frozen once shipped: ADD new names, never rename or remove an
// existing one. `PANEL_REGISTRY_SCHEMA_VERSION` is the version tag R5's
// LayoutStore stamps onto every stored blob and checks on restore.
//
// -- The ONE sanctioned removal (D:17 R6) --
// That append-only discipline exists to protect PERSISTED blobs. The
// d17-universe-tabs v3 schema bump discards every older blob exactly once
// (`LAYOUT_SCHEMA_VERSION` 2 -> 3, `shared/ipc.ts`), which is the single
// moment at which no stored blob can still reference a dropped name -- so
// `activity-feed` and `terminal` are removed here, their components having
// re-homed into plain chrome (`ActivityPanel.tsx`, `TerminalDrawer.tsx` +
// `RightRail.tsx`'s session strip). `PANEL_REGISTRY_SCHEMA_VERSION` is
// bumped in lockstep with `LAYOUT_SCHEMA_VERSION`, exactly as this comment
// has always required. **After this feature the append-only discipline
// resumes** -- treat the removal as spent, not as precedent.
//
// -- Name provenance --
// Enumerated from the panel-type names this RD's own text names verbatim
// (the R6 perspective layout intents, the R2/Models-&-Data examples, and
// the R7 ActivityRail's K/P/F/A/C top group, which structurally requires
// one left-dock navigator per rail icon): `knowledge-navigator` (K),
// `planning-navigator` (P), `factory-navigator` (F), `agents-navigator`
// (A), `code-navigator` (C); `planning-board` (Planning's center,
// D:10/D:11); `epic-detail` (the RD's own `{ epicRef }` params example,
// D:10/D:11); `run-monitor` (Factory Watch's center, D:12); `code-viewer` /
// `diff-viewer` (Deep Work's center split, D:13); `activity-feed` (the
// right dock's home, D:14); `terminal` (the bottom dock's home, D:9). This
// is the exact set the four shipped perspectives (R6) reference -- the
// registry-before-fromJSON contract (R2/R5) requires nothing more, but
// nothing less either.
//
// -- D:10 finding (gap in the set above) --
// The d10-knowledge-panels RD's own Research Foundation describes D:7 as
// already reserving placeholder stubs for `project-overview` /
// `code-map-viewer` / `integration-detail` / `knowledge-graph` (its four
// center-document panels) alongside `knowledge-navigator` -- but the four
// document names were never added to the set above (only the navigator
// was). Added here, appended (never inserted/reordered -- "ADD new names,
// never rename or remove an existing one" still holds), as the mechanical
// completion D:10 needs to register real implementations for R2-R5 at the
// exact stub names its own RD assumed already existed.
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
  // (`activity-feed` and `terminal` stood here until D:17 R6 -- see the
  // sanctioned-removal note in this file's header.)
  // D:10 finding -- appended, see the doc comment above.
  'project-overview',
  'code-map-viewer',
  'integration-detail',
  'knowledge-graph',
  // Web-parity addition: the Knowledge cards overview (project grid +
  // integrations list) -- the desktop analogue of the web's /knowledge
  // page, mirroring `planning-board`'s singleton convention.
  'knowledge-board',
  // D:11 finding (same shape as the D:10 finding immediately above): the
  // d11-planning-panels RD's own Cross-Cutting Concerns table assumes D:7
  // already reserved stub names for all SIX of its panels
  // (`planning-navigator`/`planning-board`/`planning-graph`/`epic-detail`/
  // `quest-detail`/`feature-detail`) -- but, verified against this file as
  // originally authored, only `planning-navigator`/`planning-board`/
  // `epic-detail` actually existed above; `planning-graph`/`quest-detail`/
  // `feature-detail` were never added. Appended here (never
  // inserted/reordered) as the mechanical completion D:11 needs to register
  // real implementations for its own requirements at the exact stub names
  // its RD assumed already existed. `markdown-viewer` is a SEPARATE gap: the
  // d8-shared-primitives RD describes a `markdown-viewer` PANEL this feature
  // "only opens" (built by D:8), but D:8 only ever shipped the
  // `MarkdownViewer` react COMPONENT + primitives (`components/shared/`) --
  // no panel-registry entry, no panel-host wrapper. D:11 is the first (and,
  // per the panel-catalog's own panel list, only currently-planned) consumer
  // that actually needs to open an RD/plan/report/grail/shard as its own
  // Dockview tab, so this feature builds and owns that panel too (see
  // `planning/panels/MarkdownDocumentPanel.tsx`'s own doc comment).
  'planning-graph',
  'quest-detail',
  'feature-detail',
  'markdown-viewer',
  // The Code section's git views.
  'git-branches',
  'git-file-diff',
  'roadmap-detail'
] as const

export type PanelTypeName = (typeof PANEL_TYPE_NAMES)[number]

/**
 * The terminal (D:9) and Monaco-backed (D:13) panel-type names that need
 * `renderer:'always'` (R2) -- Dockview's default `'onlyWhenVisible'`
 * removes hidden DOM to 0px, which breaks xterm's `FitAddon` and Monaco's
 * `.layout()`. Every canned perspective (R6) that places one of these
 * names must set `renderer: 'always'` on that panel's serialized entry;
 * this set is the single source of truth for which names need it.
 */
export const ALWAYS_RENDER_PANEL_NAMES: ReadonlySet<PanelTypeName> = new Set<PanelTypeName>([
  // (`terminal` stood here until D:17 R6. The terminal is plain chrome
  // now; `TerminalView`'s re-fit is driven by drawer state and its own
  // `ResizeObserver`, not by a dockview renderer policy.)
  'code-viewer',
  'diff-viewer',
  'git-file-diff',
  // D:10 addition (RD R5: "mark the panel floatable/maximizable... D:10
  // only marks the panel"). Floating groups are already dock-wide
  // (`disableFloatingGroups={false}`, DockLayout.tsx) and maximize-center
  // is a generic center-panel keybinding -- neither has a per-panel opt-in
  // flag to set. The one concrete, per-panel mechanism this codebase
  // already has is this set: `@xyflow/react`'s canvas needs a real
  // (non-zero) container size to compute its viewport/fitView correctly,
  // the same class of concern xterm's `FitAddon`/Monaco's `.layout()` have
  // -- so `knowledge-graph` is marked here too, and `KnowledgeGraph.tsx`
  // wires `registerRefitOnVisible` the same way D:9/D:13 do.
  'knowledge-graph',
  // D:11 addition -- `planning-graph` is the exact same `@xyflow/react`
  // canvas class of concern (RD R3: "mark the panel floatable/maximizable");
  // `PlanningGraph.tsx` wires `registerRefitOnVisible` the same way
  // `KnowledgeGraph.tsx` does.
  'planning-graph'
])

export function isAlwaysRenderPanel(name: string): boolean {
  return ALWAYS_RENDER_PANEL_NAMES.has(name as PanelTypeName)
}

/**
 * Which universe owns a panel type (RD d17-universe-tabs R3).
 *
 * - a `UniverseKey` -- a FIXED owner: opening this type anywhere
 *   auto-switches to that universe first (Pinned Decision 1).
 * - `'opener'` -- FOLLOW-YOUR-OPENER: the opening universe owns the tab, so
 *   a source file opened from a Knowledge code map stays in Knowledge and a
 *   run diff opened from Factory stays a Factory tab (Pinned Decision 2).
 * - `'not-a-center-tab'` -- never a center document at all: the five
 *   navigators (left dock only) and the two panel types D:17 R4/R5 re-home
 *   into plain chrome. Listed rather than omitted precisely so the map can
 *   be EXHAUSTIVE over `PANEL_TYPE_NAMES` -- see below.
 */
export type PanelUniverseOwner = UniverseKey | 'opener' | 'not-a-center-tab'

/**
 * The exhaustive panel-type -> owner map (RD R3's contract).
 *
 * `as const satisfies Record<PanelTypeName, PanelUniverseOwner>` is the
 * type-level exhaustiveness gate the RD asks for: adding a name to
 * `PANEL_TYPE_NAMES` without giving it an owner here is a COMPILE error, so
 * a future panel type cannot silently lack one. (`satisfies` rather than a
 * type annotation so each entry keeps its literal type.)
 */
export const PANEL_UNIVERSE_OWNERS = {
  // Navigators -- left dock only, never a universe's center tab.
  'knowledge-navigator': 'not-a-center-tab',
  'planning-navigator': 'not-a-center-tab',
  'factory-navigator': 'not-a-center-tab',
  'agents-navigator': 'not-a-center-tab',
  'code-navigator': 'not-a-center-tab',
  // Planning.
  'planning-board': 'planning',
  'planning-graph': 'planning',
  'epic-detail': 'planning',
  'quest-detail': 'planning',
  'feature-detail': 'planning',
  'roadmap-detail': 'planning',
  // Knowledge.
  'knowledge-board': 'knowledge',
  'project-overview': 'knowledge',
  'code-map-viewer': 'knowledge',
  'integration-detail': 'knowledge',
  'knowledge-graph': 'knowledge',
  // Factory.
  'run-monitor': 'factory',
  // Code: a project's branches belong with its tree, wherever they are opened from.
  'git-branches': 'code',
  // Follow-your-opener documents (Pinned Decision 2). The Code universe
  // accumulates `code-viewer` tabs only from its OWN navigator with no
  // special casing -- a `CodeNavigator` open happens while Code is active,
  // so follow-your-opener already yields Code ownership.
  'markdown-viewer': 'opener',
  'diff-viewer': 'opener',
  'code-viewer': 'opener',
  'git-file-diff': 'opener',
  // (`activity-feed`/`terminal` had `'not-a-center-tab'` entries here
  // until D:17 R6 removed both names from the registry outright.)
} as const satisfies Record<PanelTypeName, PanelUniverseOwner>

/** The owner recorded for `panelType`, or `undefined` for a name the registry does not know. */
export function panelUniverseOwner(panelType: string): PanelUniverseOwner | undefined {
  return PANEL_UNIVERSE_OWNERS[panelType as PanelTypeName]
}

/**
 * The universe that MUST be active for `panelType` to open -- `undefined`
 * for follow-your-opener types, non-center types, and unknown names, all of
 * which open in whatever universe is already active (never a switch).
 */
export function fixedOwnerUniverse(panelType: string): UniverseKey | undefined {
  const owner = panelUniverseOwner(panelType)
  if (owner === undefined || owner === 'opener' || owner === 'not-a-center-tab') return undefined
  return owner
}

/**
 * D:7 owns the policy + this re-fit hook contract; D:9/D:13 own the actual
 * xterm `FitAddon`/Monaco `.layout()` re-fit body they call from `refit`.
 * Wire this once per panel instance (e.g. in that panel's own component,
 * on mount) so a re-fit runs every time the panel transitions from hidden
 * back to visible -- the exact moment a `renderer:'always'` panel's
 * previously-0px DOM regains real dimensions.
 */
export function registerRefitOnVisible(api: DockviewPanelApi, refit: () => void): DockviewIDisposable {
  return api.onDidVisibilityChange(({ isVisible }) => {
    if (isVisible) refit()
  })
}

/**
 * The `components` prop (R2) -- a `Record<name, FC<IDockviewPanelProps>>`.
 * Every name shares the same placeholder stub function reference today;
 * D:9-D:15 each replace their own name's entry with a real implementation
 * without touching any other name.
 */
export const PANEL_REGISTRY: Record<PanelTypeName, FC<IDockviewPanelProps>> = PANEL_TYPE_NAMES.reduce(
  (registry, name) => {
    registry[name] = PlaceholderPanel
    return registry
  },
  {} as Record<PanelTypeName, FC<IDockviewPanelProps>>
)

// D:9 replaced the `terminal` and `agents-navigator` stubs with the real
// panels (RD d9-terminal-dock R8/R6). D:17 R5 deleted `TerminalPanel` --
// the terminal re-homed into plain chrome (`TerminalDrawer.tsx` + the
// RightRail's session strip), so nothing opens a `terminal` panel any
// more and this binding fell back to the placeholder stub. The NAME itself
// is retired from `PANEL_TYPE_NAMES` in R6, the one moment the registry's
// "never remove a name" discipline is sanctioned to bend (the v3 schema
// bump discards every blob that could still reference it).
PANEL_REGISTRY['agents-navigator'] = AgentsNavigator

// D:10 replaces the `knowledge-navigator` stub (RD d10-knowledge-panels R1/
// R7) -- `project-overview`/`code-map-viewer`/`integration-detail`/
// `knowledge-graph` keep their placeholders until R2-R5 each land the same
// way, in the plan's own Implementation Order.
PANEL_REGISTRY['knowledge-navigator'] = KnowledgeNavigator
PANEL_REGISTRY['project-overview'] = ProjectOverviewPanel
PANEL_REGISTRY['code-map-viewer'] = CodeMapViewerPanel
PANEL_REGISTRY['integration-detail'] = IntegrationDetailPanel
PANEL_REGISTRY['knowledge-graph'] = KnowledgeGraphPanel
PANEL_REGISTRY['knowledge-board'] = KnowledgeBoardPanel

// D:11 replaces every one of its six placeholder stubs across R1-R6 (RD
// d11-planning-panels), in the plan's own Implementation Order.
PANEL_REGISTRY['planning-navigator'] = PlanningNavigator
// D:11 replaces the `planning-board` stub (RD R2/R8).
PANEL_REGISTRY['planning-board'] = PlanningBoardPanel
// D:11 replaces the `planning-graph` stub (RD R3/R8).
PANEL_REGISTRY['planning-graph'] = PlanningGraphPanel
// D:11 replaces the `epic-detail` stub (RD R4/R8).
PANEL_REGISTRY['epic-detail'] = EpicDetailPanel
// D:11 replaces the `quest-detail` stub (RD R5/R8).
PANEL_REGISTRY['quest-detail'] = QuestDetailPanel
// D:11 replaces the `feature-detail` stub (RD R6/R8).
PANEL_REGISTRY['feature-detail'] = FeatureDetailPanel
// The document panel: run artifacts (`run-artifact` refs, panel ids `markdown-viewer:run-artifact:*`)
// and the planning documents of older saved layouts.
PANEL_REGISTRY['markdown-viewer'] = MarkdownDocumentPanel
PANEL_REGISTRY['roadmap-detail'] = RoadmapDetailPanel

// D:12 replaces the `factory-navigator` stub (RD R1/R7) and the
// `run-monitor` stub (RD R2/R3/R7), in the plan's own Implementation Order.
PANEL_REGISTRY['factory-navigator'] = FactoryNavigator
PANEL_REGISTRY['run-monitor'] = RunMonitor

// D:13 replaces the `code-navigator` stub (RD R1/R6), the `code-viewer`
// stub (RD R2/R6), and the `diff-viewer` stub (RD R3/R6) -- the exact names
// this registry already reserved (including under `ALWAYS_RENDER_PANEL_NAMES`
// for the two Monaco panels, above) -- confirmed, not renamed, per this
// registry's own "add new names, never rename" discipline. This is the
// plan's own R6 gate: every other requirement (R1-R5) built against these
// names already; this step only wires the real implementations in.
PANEL_REGISTRY['code-navigator'] = CodeNavigator
PANEL_REGISTRY['code-viewer'] = CodeViewer
PANEL_REGISTRY['diff-viewer'] = DiffViewer
PANEL_REGISTRY['git-branches'] = GitBranchesPanel
PANEL_REGISTRY['git-file-diff'] = GitFileDiff

// D:14 registered the `activity-feed` stub's real implementation here. D:17
// R4 re-homed `ActivityFeed` into `ActivityPanel.tsx` (plain chrome behind
// the RightRail's Activity toggle) and R6 removed the registry NAME, so
// there is nothing left to register: the feed is no longer a panel type.
