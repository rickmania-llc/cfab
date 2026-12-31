import type { BacklogTrail } from '../../shared/backlogShapes'
import { itemOf } from '../../shared/backlog/backlogIds'
import { NOTHING_IN_RUN, trailSections } from '../../shared/backlog/trailText'
import { MarkdownSkeleton } from '../components/shared'
import { openBacklog } from '../workbench/openEntity'
import { isOnRow } from './isOnRow'
import { ImpactPill, StatePill } from './BacklogPills'
import './backlog.css'

/** What a run did to the backlogs. A row opens the item in its project's page. */
export function RunBacklogTab({ trail, problem }: { trail: BacklogTrail | undefined; problem: string | null }) {
  if (problem) return <p role="alert">{problem}</p>
  if (!trail) return <MarkdownSkeleton />
  const sections = trailSections(trail)
  if (sections.length === 0) return <p>{NOTHING_IN_RUN}</p>
  const open = (item: string): void => {
    const name = itemOf(item)
    if (name) openBacklog(name.project, item)
  }
  return (
    <div className="cfab-backlog-run">
      {trail.problem && <p className="cfab-backlog-notice">{trail.problem}</p>}
      {sections.map(({ key, title, text, lines }) => (
        <section key={key} aria-label={title}>
          <h3>{title} <span className="cfab-backlog-count">{lines.length}</span> <small className="cfab-backlog-muted">{text}</small></h3>
          <table className="cfab-backlog-plain">
            <thead><tr><th className="cfab-backlog-plain__number">No.</th><th>Item</th><th className="cfab-backlog-table__impact">Impact</th><th className="cfab-backlog-table__state">State</th><th>What this run did</th></tr></thead>
            <tbody>
              {lines.map(({ row, number, did }) => (
                <tr key={row.item} className="cfab-backlog-plain__row--click" onClick={(event) => { if (isOnRow(event)) open(row.item) }}>
                  <td className="cfab-backlog-mono">{number}</td>
                  <td><button type="button" className="cfab-backlog-link" onClick={() => open(row.item)}>{row.title}</button></td>
                  <td><ImpactPill impact={row.impact} /></td>
                  <td><StatePill state={row.state} /></td>
                  <td>{did}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  )
}
