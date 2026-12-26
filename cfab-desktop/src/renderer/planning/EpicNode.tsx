// EpicNode (RD d11-planning-panels R3 -- PORT of `PlanningGraph.tsx`'s
// inline `EpicNode`, ported near-verbatim then generalized to render all
// three node KINDS the upgraded hierarchy needs, `graphSync.ts`'s
// `PlanningNodeData.kind`): Mountain=epic, Compass=quest, Lightbulb=feature
// (the shared icon vocabulary). Status-colored dot (`statusConfig`); the
// transient entrance highlight (R3's NEW re-sync behavior) is a pure CSS
// animation keyed off `data.entering`, mirroring `knowledge/ProjectNode.tsx`.
import type { NodeProps } from '@xyflow/react'
import { Handle, Position } from '@xyflow/react'
import { Compass, Lightbulb, Mountain, type LucideIcon } from 'lucide-react'
import { statusConfig } from '../components/shared/StatusBadge'
import { cx } from '../components/shared/classNames'
import type { PlanningFlowNode, PlanningNodeKind } from './graphSync'
import './planningGraph.css'

const KIND_ICON: Record<PlanningNodeKind, LucideIcon> = {
  epic: Mountain,
  quest: Compass,
  feature: Lightbulb
}

export function EpicNode({ data, selected }: NodeProps<PlanningFlowNode>) {
  const Icon = KIND_ICON[data.kind]
  const dotColor = statusConfig[data.status]?.color ?? 'var(--cfab-status-neutral)'

  return (
    <div
      className={cx(
        'cfab-planning-node',
        `cfab-planning-node--${data.kind}`,
        selected && 'cfab-planning-node--selected',
        data.entering && 'cfab-planning-node--entering'
      )}
      title={`${data.name} — ${data.status}`}
    >
      <Handle type="target" position={Position.Left} className="cfab-planning-node__handle" />
      <Handle type="source" position={Position.Right} className="cfab-planning-node__handle" />
      <span className="cfab-planning-node__dot" style={{ background: dotColor }} aria-hidden="true" />
      <Icon size={13} className="cfab-planning-node__icon" aria-hidden="true" />
      <span className="cfab-planning-node__name">{data.name}</span>
    </div>
  )
}

export default EpicNode
