// Edge data (`quest_refs`) is only on each feature's full read, so the graph reads every epic and then every feature,
// again whenever `useEpics()` returns a new response. A re-sync never refits, so the user's pan and zoom stay put.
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
const ENTRANCE_CLEAR_MS = 1400

export interface PlanningGraphProps {
  onOpenEntity: (ref: EntityRef) => void
  /** The hosting panel's api, used to refit when the panel becomes visible; omitted outside Dockview. */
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
        // A failed read keeps the last known map.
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
    // Runs even with no pairs, so that every setState stays inside `.then` (`react-hooks/set-state-in-effect`).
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
        // A failed read keeps the last known map.
      })
    return () => {
      cancelled = true
    }
  }, [detailsByEpic])

  return detailsByFeature
}

function GraphCanvas({ onOpenEntity, panelApi }: PlanningGraphProps) {
  const { data: epicsResponse } = useEpics()
  // Archived epics are hidden, as in the default view of the navigator and the board.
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

  // After `store:reloaded` (a branch switch) the next sync is a clean rebuild with no entrance animation.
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [desired])

  useEffect(() => {
    const nodeIds = new Set(nodes.map((node) => node.id))
    setEdges((current) => reconcilePlanningEdges(current, epics, detailsByEpic, detailsByFeature, nodeIds))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [epics, detailsByEpic, detailsByFeature, nodes])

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

/** `useReactFlow()` in `GraphToolbar` needs the provider above it. */
export function PlanningGraph(props: PlanningGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}

export default PlanningGraph
