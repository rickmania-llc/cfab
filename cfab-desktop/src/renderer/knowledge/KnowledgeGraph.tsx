// The project graph. New data is merged into the existing nodes (`graphSync.ts`), so a watcher update neither moves
// a node nor refits the view. Positions are read from `knowledgeGraphStore` once, at mount; after that this
// component is its only writer.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  type EdgeMouseHandler,
  type NodeMouseHandler,
  type ReactFlowInstance,
  type Viewport
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { DockviewPanelApi } from 'dockview-react'
import type { EntityRef } from '../../shared/entity'
import type { GraphNodePosition } from '../../shared/ipc'
import { useIntegrations, useProjects } from './hooks/useKnowledge'
import { registerRefitOnVisible } from '../workbench/panelRegistry'
import {
  buildIntegrationEdges,
  presentIntegrationEdge,
  rebuildProjectNodes,
  reconcileProjectNodes,
  type IntegrationFlowEdge,
  type ProjectFlowNode
} from './graphSync'
import { ProjectNode } from './ProjectNode'
import { GraphToolbar } from './GraphToolbar'
import { GraphLegend } from './GraphLegend'
import { NodeContextMenu, type NodeContextMenuState } from './NodeContextMenu'
import { EdgeIntegrationsMenu, type EdgeIntegrationsMenuState } from './EdgeIntegrationsMenu'
import { useKnowledgeGraphStore } from './knowledgeGraphStore'
import './knowledgeGraph.css'

const NODE_TYPES = { projectNode: ProjectNode }
/** How long the entrance highlight stays on a new node. */
const ENTRANCE_CLEAR_MS = 1400

export interface KnowledgeGraphProps {
  onOpenEntity: (ref: EntityRef) => void
  /** The hosting panel's api, to restore or fit the view when the panel becomes visible again. */
  panelApi?: DockviewPanelApi
}

function GraphCanvas({ onOpenEntity, panelApi }: KnowledgeGraphProps) {
  const { data: projectsResponse } = useProjects()
  const { data: integrationsResponse } = useIntegrations()
  const projects = useMemo(() => projectsResponse?.projects ?? [], [projectsResponse])
  const integrations = useMemo(() => integrationsResponse?.integrations ?? [], [integrationsResponse])

  const [nodes, setNodes, onNodesChange] = useNodesState<ProjectFlowNode>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<IntegrationFlowEdge>([])
  const [hiddenEdgeTypes, setHiddenEdgeTypes] = useState<ReadonlySet<string>>(new Set())
  const [contextMenu, setContextMenu] = useState<NodeContextMenuState | null>(null)
  const [edgeMenu, setEdgeMenu] = useState<EdgeIntegrationsMenuState | null>(null)

  const setSavedPositions = useKnowledgeGraphStore((state) => state.setPositions)
  const setSavedViewport = useKnowledgeGraphStore((state) => state.setViewport)
  const resetGeometry = useKnowledgeGraphStore((state) => state.reset)
  const seedPositionsRef = useRef(useKnowledgeGraphStore.getState().positions)

  const reactFlowInstanceRef = useRef<ReactFlowInstance<ProjectFlowNode, IntegrationFlowEdge> | null>(null)
  const hasFitOnMount = useRef(false)
  const justReloadedRef = useRef(false)
  const entranceTimerRef = useRef<number | null>(null)

  // `store:reloaded` (a branch switch or a manual refresh) rebuilds the graph instead of merging: this marks the next
  // data change as that one.
  useEffect(() => {
    return window.cfab.events.on('store:reloaded', () => {
      justReloadedRef.current = true
    })
  }, [])

  useEffect(() => {
    if (justReloadedRef.current) {
      justReloadedRef.current = false
      // A rebuild also forgets remembered positions, so the next launch shows the same grid.
      seedPositionsRef.current = {}
      setSavedPositions({})
      setNodes(rebuildProjectNodes(projects))
    } else {
      setNodes((current) => reconcileProjectNodes(current, projects, seedPositionsRef.current))
    }
    // Only `projects` should re-trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projects])

  // Keyed on the set of node ids: `nodes` itself is replaced on every drag frame.
  const nodeIdKey = nodes.map((node) => node.id).sort().join('\n')
  useEffect(() => {
    setEdges(buildIntegrationEdges(integrations, new Set(nodeIdKey.split('\n'))))
  }, [integrations, nodeIdKey, setEdges])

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

  const edgeTypeOptions = useMemo(() => {
    return Array.from(new Set(integrations.map((integration) => integration.type))).sort()
  }, [integrations])

  const visibleEdges = useMemo(
    () => edges.flatMap((edge) => presentIntegrationEdge(edge, hiddenEdgeTypes) ?? []),
    [edges, hiddenEdgeTypes]
  )

  const hasMixedEdges = useMemo(
    () =>
      visibleEdges.some(
        (edge) => new Set((edge.data?.integrations ?? []).map((integration) => integration.type)).size > 1
      ),
    [visibleEdges]
  )

  function handleToggleEdgeType(type: string): void {
    setHiddenEdgeTypes((current) => {
      const next = new Set(current)
      if (next.has(type)) next.delete(type)
      else next.add(type)
      return next
    })
  }

  /** "Start over": a clean rebuild that also forgets the saved geometry, then fits. */
  function handleRelayout(): void {
    seedPositionsRef.current = {}
    resetGeometry()
    setNodes(rebuildProjectNodes(projects))
    // React Flow copies the `nodes` prop into its store in an effect: a fit now would see the old positions.
    window.requestAnimationFrame(() => void reactFlowInstanceRef.current?.fitView())
  }

  function handleNodeDragStop(_event: unknown, _node: ProjectFlowNode, draggedNodes: ProjectFlowNode[]): void {
    const positions: Record<string, GraphNodePosition> = {}
    for (const node of [...nodes, ...draggedNodes]) positions[node.id] = { x: node.position.x, y: node.position.y }
    setSavedPositions(positions)
  }

  function handleMoveEnd(_event: unknown, viewport: Viewport): void {
    setSavedViewport({ x: viewport.x, y: viewport.y, zoom: viewport.zoom })
  }

  /** A remembered pan/zoom wins over a fit. */
  function restoreViewportOrFit(instance: ReactFlowInstance<ProjectFlowNode, IntegrationFlowEdge>, duration: number): void {
    const saved = useKnowledgeGraphStore.getState().viewport
    if (saved) void instance.setViewport(saved, { duration })
    else void instance.fitView({ duration })
  }

  const handleNodeContextMenu: NodeMouseHandler<ProjectFlowNode> = useCallback((event, node) => {
    event.preventDefault()
    setContextMenu({ x: event.clientX, y: event.clientY, projectId: node.id })
  }, [])

  const handleNodeClick: NodeMouseHandler<ProjectFlowNode> = useCallback(
    (_event, node) => {
      onOpenEntity({ entityType: 'project', ref: { project: node.id } })
    },
    [onOpenEntity]
  )

  const handleEdgeClick: EdgeMouseHandler<IntegrationFlowEdge> = useCallback(
    (event, edge) => {
      const edgeIntegrations = edge.data?.integrations ?? []
      if (edgeIntegrations.length === 1) {
        onOpenEntity({ entityType: 'integration', ref: { slug: edgeIntegrations[0].id } })
      } else if (edgeIntegrations.length > 1) {
        setEdgeMenu({ x: event.clientX, y: event.clientY, integrations: edgeIntegrations })
      }
    },
    [onOpenEntity]
  )

  function handleInit(instance: ReactFlowInstance<ProjectFlowNode, IntegrationFlowEdge>): void {
    reactFlowInstanceRef.current = instance
    if (!hasFitOnMount.current) {
      hasFitOnMount.current = true
      restoreViewportOrFit(instance, 0)
    }
  }

  useEffect(() => {
    if (!panelApi) return undefined
    const disposable = registerRefitOnVisible(panelApi, () => {
      const instance = reactFlowInstanceRef.current
      if (instance) restoreViewportOrFit(instance, 0)
    })
    return () => disposable.dispose()
  }, [panelApi])

  return (
    <div className="cfab-knowledge-graph">
      <ReactFlow
        nodes={nodes}
        edges={visibleEdges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        nodeTypes={NODE_TYPES}
        onInit={handleInit}
        onNodeClick={handleNodeClick}
        onNodeContextMenu={handleNodeContextMenu}
        onNodeDragStop={handleNodeDragStop}
        onMoveEnd={handleMoveEnd}
        onEdgeClick={handleEdgeClick}
        onPaneClick={() => {
          setContextMenu(null)
          setEdgeMenu(null)
        }}
        proOptions={{ hideAttribution: true }}
        fitView={false}
      >
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable />
      </ReactFlow>
      <GraphToolbar
        edgeTypes={edgeTypeOptions}
        hiddenEdgeTypes={hiddenEdgeTypes}
        onToggleEdgeType={handleToggleEdgeType}
        onRelayout={handleRelayout}
      />
      <GraphLegend edgeTypes={edgeTypeOptions} hasMixedEdges={hasMixedEdges} />
      {contextMenu && (
        <NodeContextMenu
          state={contextMenu}
          integrations={integrations}
          onOpenEntity={onOpenEntity}
          onClose={() => setContextMenu(null)}
        />
      )}
      {edgeMenu && (
        <EdgeIntegrationsMenu state={edgeMenu} onOpenEntity={onOpenEntity} onClose={() => setEdgeMenu(null)} />
      )}
    </div>
  )
}

/** The provider is what lets `GraphToolbar` call `useReactFlow()`. */
export function KnowledgeGraph(props: KnowledgeGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}

export default KnowledgeGraph
