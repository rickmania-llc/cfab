// ProjectNode PORT (RD d10-knowledge-panels R5 -- ported near-verbatim).
// The graph's node visual: a near-square card (status dot + name, slug,
// branch, live staleness stacked and centered) with default/hover/selected
// (accent ring) states. The transient entrance highlight (R5's NEW behavior) is a pure
// CSS animation keyed off `data.entering`.
import type { NodeProps } from '@xyflow/react'
import { Handle, Position } from '@xyflow/react'
import { GitBranch } from 'lucide-react'
import { statusConfig } from '../components/shared/StatusBadge'
import { cx } from '../components/shared/classNames'
import type { ProjectFlowNode } from './graphSync'
import { useStaleness } from './hooks/useKnowledge'
import { StalenessBadge } from './StalenessBadge'
import './knowledgeGraph.css'

const NODE_WIDTH = 160

export function ProjectNode({ data, selected }: NodeProps<ProjectFlowNode>) {
  const dotColor = statusConfig[data.status]?.color ?? 'var(--cfab-status-neutral)'
  // The same per-project read the navigator's ProjectRow makes: two CLI
  // spawns per node on mount and nothing caches them (see `useStaleness`).
  const { data: staleness, isLoading: stalenessLoading } = useStaleness(data.projectId)

  return (
    <div
      className={cx(
        'cfab-graph-node',
        selected && 'cfab-graph-node--selected',
        data.entering && 'cfab-graph-node--entering'
      )}
      style={{ width: NODE_WIDTH }}
      title={`${data.displayName} \u2014 ${data.status}`}
    >
      <Handle type="target" position={Position.Left} className="cfab-graph-node__handle" />
      <Handle type="source" position={Position.Right} className="cfab-graph-node__handle" />
      <div className="cfab-graph-node__title">
        <span className="cfab-graph-node__dot" style={{ background: dotColor }} aria-hidden="true" />
        <span className="cfab-graph-node__name">{data.displayName}</span>
      </div>
      <div className="cfab-graph-node__slug">{data.projectId}</div>
      {data.branch && (
        <span className="cfab-graph-node__branch" title={data.branch}>
          <GitBranch size={11} aria-hidden="true" />
          <span>{data.branch}</span>
        </span>
      )}
      <StalenessBadge staleness={staleness} isLoading={stalenessLoading} className="cfab-graph-node__staleness" />
    </div>
  )
}

export default ProjectNode
