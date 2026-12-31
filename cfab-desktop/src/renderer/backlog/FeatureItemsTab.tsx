import { useState } from 'react'
import { itemOf } from '../../shared/backlog/backlogIds'
import { placeText } from '../../shared/backlog/backlogRows'
import { takeOutCall } from '../../shared/backlog/backlogText'
import { canTakeOut, featureItemsText } from '../../shared/backlog/trailText'
import type { TrailRow } from '../../shared/backlogShapes'
import { ConfirmDialog, toastCliError, toastCliSuccess } from '../components/shared'
import { openBacklog } from '../workbench/openEntity'
import { isOnRow } from './isOnRow'
import { ImpactPill, StatePill, TypeWord } from './BacklogPills'
import { callCli } from './useBacklogActs'
import { useKeptFocus } from './useKeptFocus'
import './backlog.css'

/** The backlog items that a feature is to fix, or has fixed. */
export function FeatureItemsTab({ rows, feature }: { rows: readonly TrailRow[]; feature: string }) {
  const [asked, setAsked] = useState<TrailRow | null>(null)
  const [isPending, setIsPending] = useState(false)
  const kept = useKeptFocus<HTMLDivElement>()

  async function takeOut(row: TrailRow): Promise<void> {
    setIsPending(true)
    const result = await callCli('backlogReopen', takeOutCall(row.item, feature))
    setIsPending(false)
    setAsked(null)
    if (result.ok) toastCliSuccess(`${row.item} is open again`)
    else toastCliError(result)
  }

  return (
    <div {...kept} className="cfab-backlog-run" tabIndex={-1}>
      <p>{featureItemsText(rows)}</p>
      <table className="cfab-backlog-plain">
        <thead>
          <tr>
            <th className="cfab-backlog-plain__number">No.</th><th>Item</th><th className="cfab-backlog-table__type">Type</th><th className="cfab-backlog-table__impact">Impact</th>
            <th className="cfab-backlog-table__state">State</th><th className="cfab-backlog-plain__act"><span className="cfab-backlog-hidden">Take out</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const name = itemOf(row.item)
            return (
              <tr key={row.item} className="cfab-backlog-plain__row--click" onClick={(event) => { if (name && isOnRow(event)) openBacklog(name.project, row.item) }}>
                <td className="cfab-backlog-mono">{name?.number ?? row.item}</td>
                <td>
                  <button type="button" className="cfab-backlog-link" onClick={() => name && openBacklog(name.project, row.item)}>{row.title}</button>
                  {row.place?.path && <div className="cfab-backlog-mono cfab-backlog-muted">{placeText(row.place)}</div>}
                </td>
                <td><TypeWord type={row.type} /></td>
                <td><ImpactPill impact={row.impact} /></td>
                <td><StatePill state={row.state} /></td>
                <td>{canTakeOut(row) && <button type="button" className="cfab-backlog-btn" onClick={() => setAsked(row)}>Take out</button>}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <ConfirmDialog
        title="Take the item out?"
        message={<>{asked?.item} goes back to open. The FRD, the RD and the plan of {feature} still name it.</>}
        confirmLabel="Take out"
        variant="default"
        isOpen={asked !== null}
        isPending={isPending}
        onConfirm={() => void (asked && takeOut(asked))}
        onClose={() => setAsked(null)}
      />
    </div>
  )
}
