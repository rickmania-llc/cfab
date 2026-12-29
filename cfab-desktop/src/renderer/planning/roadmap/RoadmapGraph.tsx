import { Fragment, useId, useMemo, useState, type KeyboardEvent } from 'react'
import { AlertTriangle, Factory, Flag } from 'lucide-react'
import type { SessionInfo } from '../../../shared/ipc'
import type { RoadmapItem, RoadmapView } from '../../../shared/types/roadmap'
import { BAND_H, GUTTER_W, HEADER_H, layoutRoadmap, NODE_H, NODE_W, type LayoutNode } from '../../../shared/roadmap/roadmapLayout'
import { columnLabel, roadmapStatusStyle } from '../../../shared/roadmap/roadmapStatus'
import { routeEdges, type EdgePoint, type RoutedEdge } from '../../../shared/roadmap/roadmapEdges'
import { traceSet } from '../../../shared/roadmap/roadmapTrace'
import { cx } from '../../components/shared/classNames'
import { useAppearance } from '../../components/shared/appearanceRuntime'
import { BUILTIN_MONO_FONT_STACK, BUILTIN_UI_FONT_STACK, resolveFontStack, type Appearance } from '../../../shared/appearance'
import { RoadmapFaces } from './RoadmapFaces'
import '../planning.css'
import './roadmap.css'

const CORNER_R = 6
const TEXT_PAD = 8
const TEXT_GAP = 6
const NO_BOTS: readonly SessionInfo[] = []

export interface RoadmapGraphProps {
  view: RoadmapView
  hiddenLanes: readonly string[]
  landedCollapsed: boolean
  selectedItem: string | null
  onSelectItem: (id: string | null) => void
  /** Left out for a picture of the roadmap, which has no faces. */
  bots?: readonly SessionInfo[]
}

interface GraphFonts {
  id: string
  status: string
  title: string
  meta: string
  lane: string
}

// Mirrors the node and lane classes in roadmap.css, built from the Appearance stacks so cuts follow the font settings.
function graphFonts(appearance: Appearance): GraphFonts {
  const ui = resolveFontStack(appearance.uiFontFamily, BUILTIN_UI_FONT_STACK)
  const mono = resolveFontStack(appearance.monoFontFamily, BUILTIN_MONO_FONT_STACK)
  return { id: `11px ${mono}`, status: `600 10px ${ui}`, title: `500 12.5px ${ui}`, meta: `11px ${ui}`, lane: `600 13px ${ui}` }
}

let measureContext: CanvasRenderingContext2D | null | undefined

function textWidth(text: string, font: string): number | null {
  measureContext ??= document.createElement('canvas').getContext('2d')
  if (!measureContext) return null
  measureContext.font = font
  return measureContext.measureText(text).width
}

// SVG text never wraps or clips, so a long id, title or note would run over its neighbours.
function fitText(text: string, maxWidth: number, font: string): string {
  const full = textWidth(text, font)
  if (full === null || full <= maxWidth) return text
  let lo = 0
  let hi = text.length - 1
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2)
    if ((textWidth(`${text.slice(0, mid).trimEnd()}…`, font) ?? 0) <= maxWidth) lo = mid
    else hi = mid - 1
  }
  return `${text.slice(0, lo).trimEnd()}…`
}

// The meta line shares its row with the warning, flag and run markers, so it stops before the leftmost one.
function metaRoom(hasIssue: boolean, asks: number, running: boolean): number {
  const markerX = hasIssue ? NODE_W - 58 : asks > 0 ? NODE_W - 40 : running ? NODE_W - 20 : null
  return (markerX === null ? NODE_W - TEXT_PAD : markerX - TEXT_GAP) - TEXT_PAD
}

function roundedPath(points: EdgePoint[]): string {
  const [first, ...rest] = points
  let d = `M ${first[0]} ${first[1]}`
  rest.forEach((point, index) => {
    const next = rest[index + 1]
    if (!next) {
      d += ` L ${point[0]} ${point[1]}`
      return
    }
    const prev = index === 0 ? first : rest[index - 1]
    const inLength = Math.abs(point[0] - prev[0]) + Math.abs(point[1] - prev[1])
    const outLength = Math.abs(next[0] - point[0]) + Math.abs(next[1] - point[1])
    const r = Math.min(CORNER_R, inLength / 2, outLength / 2)
    const toward = (from: EdgePoint, to: EdgePoint, distance: number): EdgePoint => [
      from[0] + Math.sign(to[0] - from[0]) * distance,
      from[1] + Math.sign(to[1] - from[1]) * distance
    ]
    const before = toward(point, prev, r)
    const after = toward(point, next, r)
    d += ` L ${before[0]} ${before[1]} Q ${point[0]} ${point[1]} ${after[0]} ${after[1]}`
  })
  return d
}

function RoadmapEdge({ edge, markerId, trace }: { edge: RoutedEdge; markerId: string; trace: Set<string> | null }) {
  const traced = trace !== null && trace.has(edge.from) && trace.has(edge.to)
  return (
    <path
      d={roundedPath(edge.points)}
      className={cx(
        'cfab-roadmap-edge',
        edge.soft && 'cfab-roadmap-edge--soft',
        traced && 'cfab-roadmap-edge--traced',
        trace !== null && !traced && 'cfab-roadmap-edge--faded'
      )}
      markerEnd={`url(#${markerId}-${edge.soft ? 'soft' : 'hard'})`}
    />
  )
}

function metaLine(item: RoadmapItem): string {
  return [item.feature_size ?? item.size, item.note].filter(Boolean).join(' · ')
}

function nodeAriaLabel(item: RoadmapItem): string {
  const parts = [`${item.id}: ${item.title}`, roadmapStatusStyle(item.status).label]
  const meta = metaLine(item)
  if (meta) parts.push(meta)
  if (item.feature_name) parts.push(`Linked to ${item.feature_name}`)
  if (item.open_asks.length > 0) parts.push(`${item.open_asks.length} open ask${item.open_asks.length === 1 ? '' : 's'}`)
  if (item.factory_run) parts.push('Factory run in progress')
  return parts.join('. ')
}

interface NodeProps {
  item: RoadmapItem
  node: LayoutNode
  fonts: GraphFonts
  hasIssue: boolean
  selected: boolean
  faded: boolean
  onSelect: (id: string) => void
  onTrace: (id: string | null, focus?: boolean) => void
}

function RoadmapNode({ item, node, fonts, hasIssue, selected, faded, onSelect, onTrace }: NodeProps) {
  const style = roadmapStatusStyle(item.status)
  const stroke = `var(--cfab-${style.token})`
  const asks = item.open_asks.length
  const running = Boolean(item.factory_run)
  const meta = metaLine(item)
  const shown = useMemo(() => {
    const statusWidth = textWidth(style.label, fonts.status) ?? 0
    return {
      id: fitText(item.id, NODE_W - 2 * TEXT_PAD - TEXT_GAP - statusWidth, fonts.id),
      title: fitText(item.title, NODE_W - 2 * TEXT_PAD, fonts.title),
      meta: fitText(meta, metaRoom(hasIssue, asks, running), fonts.meta)
    }
  }, [item.id, item.title, meta, style.label, fonts, hasIssue, asks, running])
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={nodeAriaLabel(item)}
      data-item={item.id}
      className={cx(
        'cfab-roadmap-node',
        style.dimmed && 'cfab-roadmap-node--dimmed',
        selected && 'cfab-roadmap-node--selected',
        faded && 'cfab-roadmap-node--faded'
      )}
      transform={`translate(${node.x} ${node.y})`}
      onClick={() => onSelect(item.id)}
      onKeyDown={(event: KeyboardEvent) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onSelect(item.id)
        }
      }}
      onMouseEnter={() => onTrace(item.id)}
      onMouseLeave={() => onTrace(null)}
      onFocus={() => onTrace(item.id, true)}
      onBlur={() => onTrace(null, true)}
    >
      <title>{meta ? `${item.title}\n${meta}` : item.title}</title>
      <rect
        width={NODE_W}
        height={NODE_H}
        rx={6}
        fill={`var(--cfab-${style.token}-bg)`}
        stroke={stroke}
        strokeWidth={selected ? 2 : 1}
        strokeDasharray={item.feature_status === null ? '5 4' : undefined}
      />
      <text x={TEXT_PAD} y={16} className="cfab-roadmap-node__id">{shown.id}</text>
      <text x={NODE_W - TEXT_PAD} y={16} textAnchor="end" className="cfab-roadmap-node__status" fill={stroke}>
        {style.label}
      </text>
      <text x={TEXT_PAD} y={36} className="cfab-roadmap-node__title">{shown.title}</text>
      <text x={TEXT_PAD} y={54} className="cfab-roadmap-node__meta">{shown.meta}</text>
      {asks > 0 && (
        <g className="cfab-roadmap-node__flag" transform={`translate(${NODE_W - 40} 42)`}>
          <Flag x={0} y={0} width={12} height={12} />
          {asks > 1 && <text x={14} y={10}>{asks}</text>}
        </g>
      )}
      {item.factory_run && (
        <g className="cfab-roadmap-node__run" transform={`translate(${NODE_W - 20} 42)`}>
          <circle cx={6} cy={6} r={4} className="cfab-running-agent-indicator__ping" />
          <Factory x={0} y={0} width={12} height={12} />
        </g>
      )}
      {hasIssue && (
        <g className="cfab-roadmap-warning" transform={`translate(${NODE_W - 58} 42)`}>
          <AlertTriangle x={0} y={0} width={12} height={12} />
        </g>
      )}
    </g>
  )
}

export function RoadmapGraph({ view, hiddenLanes, landedCollapsed, selectedItem, onSelectItem, bots = NO_BOTS }: RoadmapGraphProps) {
  const layout = useMemo(() => layoutRoadmap(view, { hiddenLanes, landedCollapsed }), [view, hiddenLanes, landedCollapsed])
  const items = useMemo(() => new Map(view.items.map((item) => [item.id, item])), [view.items])
  const appearance = useAppearance()
  const fonts = useMemo(() => graphFonts(appearance), [appearance])
  const issueItems = useMemo(() => new Set(view.issues.map((issue) => issue.item).filter((id): id is string => id !== null)), [view.issues])
  const lanesById = useMemo(() => new Map(view.lanes.map((lane) => [lane.id, lane])), [view.lanes])
  const edges = useMemo(() => routeEdges(view, layout), [view, layout])
  const markerId = `cfab-roadmap-arrow-${useId().replace(/:/g, '')}`
  const [hovered, setHovered] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const traceId = hovered ?? focused
  const trace = useMemo(() => (traceId && items.has(traceId) ? traceSet(view.items, traceId) : null), [traceId, items, view.items])

  // Leaving one node keeps the trace of the node that still holds focus.
  function handleTrace(id: string | null, focus = false): void {
    if (focus) setFocused(id)
    else setHovered(id)
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key !== 'Escape') return
    if (selectedItem) onSelectItem(null)
    else {
      setHovered(null)
      setFocused(null)
    }
  }

  return (
    <div className="cfab-roadmap-graph" onKeyDown={handleKeyDown}>
      <svg width={layout.width} height={layout.height} className="cfab-roadmap-graph__svg" role="group" aria-label={`${view.name} roadmap`}>
        {layout.columns.map((column) => (
          <text key={column.id} x={column.x + column.width / 2} y={HEADER_H / 2 + 4} textAnchor="middle" className="cfab-roadmap-graph__column">
            {column.collapsed ? columnLabel(column.id).slice(0, 1) : columnLabel(column.id)}
          </text>
        ))}
        {layout.lanes.map((lane) => {
          const info = lanesById.get(lane.id)
          const collapsed = layout.columns.find((column) => column.collapsed)
          return (
            <g key={lane.id} className="cfab-roadmap-graph__lane">
              <rect x={0} y={lane.y} width={layout.width} height={lane.height} className="cfab-roadmap-graph__lane-bg" />
              <rect x={0} y={lane.bandY} width={layout.width} height={BAND_H} className="cfab-roadmap-graph__band" />
              <text x={12} y={lane.y + BAND_H + 18} className="cfab-roadmap-graph__lane-name">
                {fitText(info?.name ?? lane.id, GUTTER_W - 12 - TEXT_PAD, fonts.lane)}
                <title>{info?.name ?? lane.id}</title>
              </text>
              {info?.subtitle && (
                <text x={12} y={lane.y + BAND_H + 36} className="cfab-roadmap-graph__lane-subtitle">
                  {fitText(info.subtitle, GUTTER_W - 12 - TEXT_PAD, fonts.meta)}
                  <title>{info.subtitle}</title>
                </text>
              )}
              {collapsed && (
                <text
                  x={collapsed.x + collapsed.width / 2}
                  y={lane.y + BAND_H + NODE_H / 2}
                  textAnchor="middle"
                  className="cfab-roadmap-graph__landed-count"
                >
                  {lane.landedCount}
                  <title>{`${lane.landedCount} landed`}</title>
                </text>
              )}
            </g>
          )
        })}
        <line x1={GUTTER_W} y1={HEADER_H} x2={GUTTER_W} y2={layout.height} className="cfab-roadmap-graph__gutter" />
        <defs>
          {(['hard', 'soft'] as const).map((kind) => (
            <marker
              key={kind}
              id={`${markerId}-${kind}`}
              viewBox="0 0 8 8"
              refX={8}
              refY={4}
              markerWidth={7}
              markerHeight={7}
              orient="auto"
            >
              <path d="M 0 0 L 8 4 L 0 8 z" className={cx('cfab-roadmap-edge__arrow', kind === 'soft' && 'cfab-roadmap-edge__arrow--soft')} />
            </marker>
          ))}
        </defs>
        <g className="cfab-roadmap-graph__edges">
          {edges.map((edge) => (
            <RoadmapEdge key={`${edge.from}>${edge.to}`} edge={edge} markerId={markerId} trace={trace} />
          ))}
        </g>
        {layout.order.map((id) => {
          const node = layout.nodes.find((entry) => entry.id === id)
          const item = items.get(id)
          if (!node || !item) return null
          return (
            <Fragment key={id}>
              <RoadmapNode
                item={item}
                node={node}
                fonts={fonts}
                hasIssue={issueItems.has(id)}
                selected={selectedItem === id}
                faded={trace !== null && !trace.has(id)}
                onSelect={onSelectItem}
                onTrace={handleTrace}
              />
              {item.feature !== null && <RoadmapFaces bots={bots} node={node} work={{ kind: 'feature', epic: view.epic, feature: item.feature }} />}
            </Fragment>
          )
        })}
      </svg>
    </div>
  )
}

export default RoadmapGraph
