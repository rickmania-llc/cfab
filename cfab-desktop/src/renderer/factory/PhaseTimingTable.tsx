// Per-phase active time and cost, in the pipeline's phase order, then any other recorded phase key.
import { Clock, DollarSign } from 'lucide-react'
import type { PhaseTimings } from '../../shared/types/factory'
import { formatElapsed } from './formatElapsed'
import './runMonitor.css'

// A copy of bookkeeping's phase order; a key it does not list still gets its own row, under its raw name.
const PHASE_ORDER: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'init', label: 'Init' },
  { key: 'stub_author', label: 'Stub author' },
  { key: 'executing', label: 'Execute' },
  { key: 'qc', label: 'QC' },
  { key: 'triaging', label: 'Triage' },
  { key: 'testing', label: 'Testing' }
]

function numberOr0(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function formatCost(value: number): string {
  return `$${value.toFixed(2)}`
}

export interface PhaseTimingTableProps {
  phaseTimings: PhaseTimings | undefined
  totalCostUsd: number | undefined
  /** A live run has no timings yet: they are written with its terminal status. */
  isLive: boolean
  /** A run from before the stub author and testing phases keeps its phase rows only, as it rendered then. */
  legacy?: boolean
}

export function PhaseTimingTable({ phaseTimings, totalCostUsd, isLive, legacy = false }: PhaseTimingTableProps) {
  const timings = phaseTimings && typeof phaseTimings === 'object' ? phaseTimings : {}
  const keys = Object.keys(timings)
  if (keys.length === 0) {
    if (!isLive) return null
    return (
      <div className="cfab-phase-timing-table">
        <p className="cfab-phase-timing-table__title">Per-Phase Timing</p>
        <p className="cfab-phase-timing-table__empty">Timings appear when the run finishes</p>
      </div>
    )
  }

  const known = new Set(PHASE_ORDER.map((phase) => phase.key))
  const rows = [
    ...PHASE_ORDER.filter((phase) => keys.includes(phase.key)),
    ...keys.filter((key) => !known.has(key)).map((key) => ({ key, label: key }))
  ]
  const costSum = rows.reduce((sum, row) => sum + numberOr0(timings[row.key]?.cost_usd), 0)

  return (
    <div className="cfab-phase-timing-table">
      <p className="cfab-phase-timing-table__title">Per-Phase Timing</p>
      <div className="cfab-phase-timing-table__rows">
        {!legacy && (
          <div className="cfab-phase-timing-table__row cfab-phase-timing-table__row--head">
            <span className="cfab-phase-timing-table__label">Phase</span>
            <span className="cfab-phase-timing-table__cell" title="Summed active time of the phase's agents">
              Active time
            </span>
            <span className="cfab-phase-timing-table__cell">Cost</span>
          </div>
        )}
        {rows.map((row) => {
          const entry = timings[row.key]
          return (
            <div key={row.key} className="cfab-phase-timing-table__row">
              <span className="cfab-phase-timing-table__label">{row.label}</span>
              <span className="cfab-phase-timing-table__cell">
                <Clock size={13} />
                {formatElapsed(numberOr0(entry?.elapsed_ms))}
              </span>
              <span className="cfab-phase-timing-table__cell">
                <DollarSign size={13} />
                {formatCost(numberOr0(entry?.cost_usd))}
              </span>
            </div>
          )
        })}
        {!legacy && (
          <div className="cfab-phase-timing-table__row cfab-phase-timing-table__row--total">
            <span className="cfab-phase-timing-table__label">Total</span>
            <span className="cfab-phase-timing-table__cell" />
            <span className="cfab-phase-timing-table__cell">
              <DollarSign size={13} />
              {formatCost(costSum)}
            </span>
            {totalCostUsd !== undefined && (
              <span className="cfab-phase-timing-table__total-note">run total {formatCost(totalCostUsd)}</span>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default PhaseTimingTable
