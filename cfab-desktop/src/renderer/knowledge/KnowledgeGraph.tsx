// KnowledgeGraph PORT + NEW re-sync (RD d10-knowledge-panels R5 -- the
// expensive `@xyflow/react` canvas, ported near-verbatim, PLUS the one
// genuinely net-new behavior: watcher-driven node re-sync + entrance
// highlight, grail Rec #4 / Decision 2 -- "the single largest risk in an
// otherwise-mechanical feature").
//
// Captures the setters `useNodesState`/`useEdgesState` return (the port's
// own `const [nodes, , onNodesChange] = useNodesState(initialNodes)`
// discards `setNodes`, which is exactly why the port never re-syncs --
// `initialNodes` only seeds state on first render, a `useMemo`-derived prop
// change never flows in). A `useEffect` keyed on `[projects, integrations]`
// (R6's live `useProjects`/`useIntegrations`, invalidated by
// `topic:knowledge/*`) drives `graphSync.ts`'s pure reconciler through
// `setNodes`/`setEdges`; `fitView` is called ONLY on first mount (captured
// via `onInit`), never on a later re-sync, so an incoming/outgoing project
// never jumps the user's pan/zoom.
//
// Geometry persistence: node positions and the pan/zoom live in
// `knowledgeGraphStore` (seeded from the session blob before this mounts,
// saved by `layoutPersistence.ts` on every change). Positions are read ONCE
// at mount to seed the reconciler; after that this component is the store's
// only writer (drag stop, move end, and the re-run-layout reset).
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
/** How long the entrance-highlight CSS class stays applied before this component clears it (RD R5: "on animationend (or a setTimeout)"). */
const ENTRANCE_CLEAR_MS = 1400

export interface KnowledgeGraphProps {
  onOpenEntity: (ref: EntityRef) => void
  /** The hosting Dockview panel's api (R7's panel host passes this down) -- wired to re-fit on visibility regain, mirroring D:9/D:13's `renderer:'always'` re-fit convention (`knowledge-graph` is in `ALWAYS_RENDER_PANEL_NAMES`, see panelRegistry.ts). Omitted when embedded outside a Dockview panel context. */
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

  // `store:reloaded` (branch switch, D:4) -- discard entirely and rebuild
  // clean, no per-node entrance animation for the bulk rebuild (RD R5). A
  // local listener purely to distinguish "this projects/integrations change
  // came from a branch switch" from "this came from an ordinary watcher
  // tick" for the re-sync effect below (the app-root `useStoreReloaded()`,
  // R6, already triggers `useProjects`/`useIntegrations` to refetch via
  // `queryRegistry.ts` -- this only changes HOW this component reacts to
  // the resulting data change).
  useEffect(() => {
    return window.cfab.events.on('store:reloaded', () => {
      justReloadedRef.current = true
    })
  }, [])

  useEffect(() => {
    if (justReloadedRef.current) {
      justReloadedRef.current = false
      // A clean grid rebuild also forgets the remembered positions, so the
      // next launch shows the same grid the user is looking at now.
      seedPositionsRef.current = {}
      setSavedPositions({})
      setNodes(rebuildProjectNodes(projects))
    } else {
      setNodes((current) => reconcileProjectNodes(current, projects, seedPositionsRef.current))
    }
    // Only `projects` should re-trigger this -- `setNodes` is stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projects])

  // Keyed on the node-id SET, not `nodes` itself -- that array is replaced
  // on every drag frame, and edges only care about which projects exist.
  const nodeIdKey = nodes.map((node) => node.id).sort().join('\n')
  useEffect(() => {
    setEdges(buildIntegrationEdges(integrations, new Set(nodeIdKey.split('\n'))))
  }, [integrations, nodeIdKey, setEdges])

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

  /** The manual "layout re-run" toolbar action -- the same clean-rebuild path `store:reloaded` uses, plus a full geometry reset and a fit, so it means "start over". */
  function handleRelayout(): void {
    seedPositionsRef.current = {}
    resetGeometry()
    setNodes(rebuildProjectNodes(projects))
    // Next frame: React Flow syncs the `nodes` prop into its own store in
    // an effect, so a fit issued in this handler would still see the old
    // positions.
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

  /** A remembered pan/zoom wins over a fit -- both on first mount and on every visibility regain. */
  function restoreViewportOrFit(instance: ReactFlowInstance<ProjectFlowNode, IntegrationFlowEdge>, duration: number): void {
    const saved = useKnowledgeGraphStore.getState().viewport
    if (saved) void instance.setViewport(saved, { duration })
    else void instance.fitView({ duration })
  }

  const handleNodeContextMenu: NodeMouseHandler<ProjectFlowNode> = useCallback((event, node) => {
    event.preventDefault()
    setContextMenu({ x: event.clientX, y: event.clientY, projectId: node.id })
  }, [])

  // Web parity: clicking a project node navigates straight to its overview
  // (the context menu keeps the code-map/integration alternates).
  const handleNodeClick: NodeMouseHandler<ProjectFlowNode> = useCallback(
    (_event, node) => {
      onOpenEntity({ entityType: 'project', ref: { project: node.id } })
    },
    [onOpenEntity]
  )

  // A single-integration edge opens its detail directly; a bundled edge
  // opens the picker at the click point so each integration stays reachable.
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
    // Restore-or-fit on first mount ONLY (RD R5: "never call fitView on re-sync").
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

/** `ReactFlowProvider` wraps `GraphCanvas` so `useReactFlow()` (`GraphToolbar`) resolves -- the RD's own port source mounts the provider at this same boundary. */
export function KnowledgeGraph(props: KnowledgeGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}

export default KnowledgeGraph
