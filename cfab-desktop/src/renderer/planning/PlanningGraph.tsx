// PlanningGraph PORT + NEW re-sync (RD d11-planning-panels R3 -- the
// expensive `@xyflow/react` canvas; "the single largest risk in an
// otherwise-mechanical feature"). Upgrades the port's naive
// `useEffect(() => setNodes(initialNodes), [initialNodes])` full-replace
// (Decision 5) to the `graphSync.ts` identity-by-id reconciler (reusing the
// D:10 pattern, per the RD's own instruction, rather than re-deriving it):
// `fitView` fires ONLY on first mount (captured via `onInit`), never on a
// later re-sync, so an incoming/outgoing entity never jumps the user's
// pan/zoom.
//
// Data model: derives the desired node/edge set from a fresh `useEpics()`
// read (R7) PLUS the "entity reads" R3's own prose calls for -- each epic's
// own detail (`useAllEpicDetails`, quest/feature summaries for node data)
// and each feature's own detail (`useAllFeatureDetails`, `quest_refs` for
// edge data, since `FeatureSummary` doesn't carry it). Both fan-out reads
// piggyback on `useEpics()`'s OWN `planning/*` watcher subscription
// (refetching whenever its response object changes identity) rather than
// opening a second watcher subscription of their own.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  type NodeMouseHandler,
  type ReactFlowInstance
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { DockviewPanelApi } from 'dockview-react'
import type { EntityRef } from '../../shared/entity'
import type { Epic, EpicListResponse, Feature } from '../../shared/types/planning'
import { useEpics } from './hooks/usePlanning'
import * as planningStore from './planningStore'
import { registerRefitOnVisible } from '../workbench/panelRegistry'
import {
  buildDesiredNodes,
  featureDetailKey,
  rebuildPlanningNodes,
  reconcilePlanningEdges,
  reconcilePlanningNodes,
  type PlanningFlowEdge,
  type PlanningFlowNode
} from './graphSync'
import { EpicNode } from './EpicNode'
import { GraphToolbar } from './GraphToolbar'
import { GraphLegend } from './GraphLegend'
import { NodeContextMenu, type NodeContextMenuState } from './NodeContextMenu'
import './planningGraph.css'

const NODE_TYPES = { planningNode: EpicNode }
/** How long the entrance-highlight CSS class stays applied before this component clears it (mirrors `knowledge/KnowledgeGraph.tsx`). */
const ENTRANCE_CLEAR_MS = 1400

export interface PlanningGraphProps {
  onOpenEntity: (ref: EntityRef) => void
  /** The hosting Dockview panel's api -- wired to re-fit on visibility regain (`planning-graph` is in `ALWAYS_RENDER_PANEL_NAMES`, panelRegistry.ts). Omitted when embedded outside a Dockview panel context. */
  panelApi?: DockviewPanelApi
}

function useAllEpicDetails(epicsResponse: EpicListResponse | undefined): {
  detailsByEpic: Map<string, Epic>
} {
  const [detailsByEpic, setDetailsByEpic] = useState<Map<string, Epic>>(new Map())

  useEffect(() => {
    if (!epicsResponse) return undefined
    let cancelled = false
    Promise.all(epicsResponse.epics.map(async (epic) => [epic.slug, await planningStore.getEpic(epic.slug)] as const))
      .then((entries) => {
        if (cancelled) return
        const map = new Map<string, Epic>()
        for (const [slug, detail] of entries) {
          if (detail) map.set(slug, detail)
        }
        setDetailsByEpic(map)
      })
      .catch(() => {
        // Degrade gracefully -- a failed fan-out leaves the last-known map,
        // never a crash.
      })
    return () => {
      cancelled = true
    }
  }, [epicsResponse])

  return { detailsByEpic }
}

function useAllFeatureDetails(detailsByEpic: Map<string, Epic>): Map<string, Feature> {
  const [detailsByFeature, setDetailsByFeature] = useState<Map<string, Feature>>(new Map())

  useEffect(() => {
    let cancelled = false
    const pairs: Array<{ epicSlug: string; featureSlug: string }> = []
    for (const [epicSlug, detail] of detailsByEpic) {
      for (const feature of detail.features) {
        pairs.push({ epicSlug, featureSlug: feature.slug })
      }
    }
    // `Promise.all([])` still resolves on a microtask (asynchronously) even
    // for an empty `pairs` -- letting it run unconditionally (rather than an
    // early `setDetailsByFeature(new Map())` here) keeps every setState call
    // inside the async `.then()` below, never synchronously in the effect
    // body itself (`react-hooks/set-state-in-effect`).
    Promise.all(
      pairs.map(
        async ({ epicSlug, featureSlug }) =>
          [featureDetailKey(epicSlug, featureSlug), await planningStore.getFeature(epicSlug, featureSlug)] as const
      )
    )
      .then((entries) => {
        if (cancelled) return
        const map = new Map<string, Feature>()
        for (const [key, detail] of entries) {
          if (detail) map.set(key, detail)
        }
        setDetailsByFeature(map)
      })
      .catch(() => {
        // Degrade gracefully.
      })
    return () => {
      cancelled = true
    }
  }, [detailsByEpic])

  return detailsByFeature
}

function GraphCanvas({ onOpenEntity, panelApi }: PlanningGraphProps) {
  const { data: epicsResponse } = useEpics()
  // Hide archived epics -- consistent with the navigator/board's default
  // Active scope (the graph previously showed archived epics the other views
  // hid, a silent inconsistency flagged in UX review).
  const epics = useMemo(
    () => (epicsResponse?.epics ?? []).filter((epic) => epic.status !== 'archived'),
    [epicsResponse]
  )
  const { detailsByEpic } = useAllEpicDetails(epicsResponse)
  const detailsByFeature = useAllFeatureDetails(detailsByEpic)

  const [nodes, setNodes, onNodesChange] = useNodesState<PlanningFlowNode>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<PlanningFlowEdge>([])
  const [contextMenu, setContextMenu] = useState<NodeContextMenuState | null>(null)

  const reactFlowInstanceRef = useRef<ReactFlowInstance<PlanningFlowNode, PlanningFlowEdge> | null>(null)
  const hasFitOnMount = useRef(false)
  const justReloadedRef = useRef(false)
  const entranceTimerRef = useRef<number | null>(null)

  // `store:reloaded` (branch switch, D:4) -- discard entirely and rebuild
  // clean, no per-node entrance animation for the bulk rebuild (R3).
  useEffect(() => {
    return window.cfab.events.on('store:reloaded', () => {
      justReloadedRef.current = true
    })
  }, [])

  const desired = useMemo(() => buildDesiredNodes(epics, detailsByEpic), [epics, detailsByEpic])

  useEffect(() => {
    if (justReloadedRef.current) {
      justReloadedRef.current = false
      setNodes(rebuildPlanningNodes(desired))
    } else {
      setNodes((current) => reconcilePlanningNodes(current, desired))
    }
    // Only `desired` should re-trigger this -- `setNodes` is stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [desired])

  useEffect(() => {
    const nodeIds = new Set(nodes.map((node) => node.id))
    setEdges((current) => reconcilePlanningEdges(current, epics, detailsByEpic, detailsByFeature, nodeIds))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [epics, detailsByEpic, detailsByFeature, nodes])

  // Clear the transient entrance flag ~1.4s after any node was added.
  useEffect(() => {
    const hasEntering = nodes.some((node) => node.data.entering)
    if (!hasEntering) return undefined
    if (entranceTimerRef.current) window.clearTimeout(entranceTimerRef.current)
    entranceTimerRef.current = window.setTimeout(() => {
      setNodes((current) =>
        current.map((node) => (node.data.entering ? { ...node, data: { ...node.data, entering: false } } : node))
      )
    }, ENTRANCE_CLEAR_MS)
    return () => {
      if (entranceTimerRef.current) window.clearTimeout(entranceTimerRef.current)
    }
  }, [nodes, setNodes])

  /** The manual "layout re-run" toolbar action -- the same clean-rebuild path `store:reloaded` uses, just user-triggered. */
  function handleRelayout(): void {
    setNodes(rebuildPlanningNodes(desired))
  }

  const handleNodeContextMenu: NodeMouseHandler<PlanningFlowNode> = useCallback((event, node) => {
    event.preventDefault()
    setContextMenu({
      x: event.clientX,
      y: event.clientY,
      kind: node.data.kind,
      epicSlug: node.data.epicSlug,
      slug: node.data.slug
    })
  }, [])

  /** `onEpicClick` injection (Port-Source Facts) standardized on `onOpenEntity` (R8) -- the port's `useNavigate` fallback (L102-108) is cut entirely, extended here to every node kind (not just epic). */
  const handleNodeClick: NodeMouseHandler<PlanningFlowNode> = useCallback(
    (_event, node) => {
      if (node.data.kind === 'epic') {
        onOpenEntity({ entityType: 'epic', ref: { epic: node.data.epicSlug } })
      } else if (node.data.kind === 'quest') {
        onOpenEntity({ entityType: 'quest', ref: { epic: node.data.epicSlug, quest: node.data.slug } })
      } else {
        onOpenEntity({ entityType: 'feature', ref: { epic: node.data.epicSlug, feature: node.data.slug } })
      }
    },
    [onOpenEntity]
  )

  function handleInit(instance: ReactFlowInstance<PlanningFlowNode, PlanningFlowEdge>): void {
    reactFlowInstanceRef.current = instance
    // fitView on first mount ONLY (never on re-sync, R3).
    if (!hasFitOnMount.current) {
      hasFitOnMount.current = true
      instance.fitView()
    }
  }

  useEffect(() => {
    if (!panelApi) return undefined
    const disposable = registerRefitOnVisible(panelApi, () => reactFlowInstanceRef.current?.fitView({ duration: 0 }))
    return () => disposable.dispose()
  }, [panelApi])

  return (
    <div className="cfab-planning-graph">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        nodeTypes={NODE_TYPES}
        onInit={handleInit}
        onNodeClick={handleNodeClick}
        onNodeContextMenu={handleNodeContextMenu}
        onPaneClick={() => setContextMenu(null)}
        proOptions={{ hideAttribution: true }}
        fitView={false}
      >
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable />
      </ReactFlow>
      <GraphToolbar onRelayout={handleRelayout} />
      <GraphLegend />
      {contextMenu && (
        <NodeContextMenu state={contextMenu} onOpenEntity={onOpenEntity} onClose={() => setContextMenu(null)} />
      )}
    </div>
  )
}

/** `ReactFlowProvider` wraps `GraphCanvas` so `useReactFlow()` (`GraphToolbar`) resolves -- mirrors `knowledge/KnowledgeGraph.tsx`'s own boundary. */
export function PlanningGraph(props: PlanningGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}

export default PlanningGraph
