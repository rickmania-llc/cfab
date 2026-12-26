// A collapsible navigator section wrapping its `RunRow`s.
import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { FactoryRunSummary } from '../../shared/types/factory'
import { RunRow } from './RunRow'
import './factory.css'

export interface RunGroupProps {
  label: string
  runs: readonly FactoryRunSummary[]
  /** Only the groups that need the user (Waiting for you, Active) start expanded. */
  defaultExpanded?: boolean
}

export function RunGroup({ label, runs, defaultExpanded = true }: RunGroupProps) {
  const [expanded, setExpanded] = useState(defaultExpanded)

  if (runs.length === 0) return null

  return (
    <div className="cfab-run-group">
      <button
        type="button"
        className="cfab-run-group__header"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
      >
        {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        <span className="cfab-run-group__label">{label}</span>
        <span className="cfab-run-group__count">{runs.length}</span>
      </button>
      {expanded && (
        <div className="cfab-run-group__rows">
          {runs.map((run) => (
            <RunRow key={run.run_id} run={run} />
          ))}
        </div>
      )}
    </div>
  )
}

export default RunGroup
