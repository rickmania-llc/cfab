import { RefreshCw, ScrollText } from 'lucide-react'
import type { RoadmapView } from '../../../shared/types/roadmap'
import { isDocName } from '../../../shared/roadmap/roadmapIds'
import { EmptyState, MarkdownSkeleton } from '../../components/shared'
import { useRoadmapLog } from '../hooks/usePlanning'
import { RelativeDate } from './RelativeDate'
import './roadmap.css'

export interface RoadmapLogProps {
  epicSlug: string
  slug: string
  view: RoadmapView
  active: boolean
  onOpenItem: (id: string) => void
  onOpenDoc: (name: string) => void
}

export function RoadmapLog({ epicSlug, slug, view, active, onOpenItem, onOpenDoc }: RoadmapLogProps) {
  const { data: log, read, refetch } = useRoadmapLog(epicSlug, slug, { enabled: active })
  const known = new Set(view.items.map((item) => item.id))

  if (!log) {
    if (read?.state === 'invalid') return <EmptyState icon={ScrollText} message={read.problems[0]?.message || "The session log can't be read"} />
    if (read?.state === 'error') {
      return (
        <EmptyState
          icon={ScrollText}
          message={read.message}
          action={
            <button type="button" className="cfab-action-button cfab-action-button--outline" onClick={refetch}>
              <RefreshCw size={13} aria-hidden="true" /> Retry
            </button>
          }
        />
      )
    }
    if (read && read.state !== 'ok') return <EmptyState icon={ScrollText} message="The session log is not available" />
    return <MarkdownSkeleton />
  }

  if (log.entries.length === 0) return <EmptyState icon={ScrollText} message="No sessions logged yet" />

  return (
    <ol className="cfab-roadmap-log">
      {log.entries.map((entry) => (
        <li key={entry.seq} className="cfab-roadmap-log__entry">
          <div className="cfab-roadmap-log__head">
            <strong>#{entry.seq}</strong>
            <RelativeDate at={entry.at} className="cfab-roadmap-muted" />
            {entry.by && <span className="cfab-roadmap-muted">{entry.by}</span>}
          </div>
          <div>{entry.summary}</div>
          {entry.changes.length > 0 && (
            <ul className="cfab-roadmap-log__changes">
              {entry.changes.map((change, index) => (
                <li key={index}>{change}</li>
              ))}
            </ul>
          )}
          {(entry.items.length > 0 || entry.docs.length > 0) && (
            <div className="cfab-roadmap-waiting__items">
              {entry.items.map((id) =>
                known.has(id) ? (
                  <button key={`i:${id}`} type="button" className="cfab-roadmap-chip" onClick={() => onOpenItem(id)}>
                    {id}
                  </button>
                ) : (
                  <span key={`i:${id}`} className="cfab-roadmap-muted">{id}</span>
                )
              )}
              {entry.docs.map((name) =>
                isDocName(name) ? (
                  <button key={`d:${name}`} type="button" className="cfab-roadmap-link" onClick={() => onOpenDoc(name)}>
                    {name}
                  </button>
                ) : (
                  <span key={`d:${name}`} className="cfab-roadmap-muted">{name}</span>
                )
              )}
            </div>
          )}
          {entry.absorbed.map((absorbed, index) => (
            <div key={index} className="cfab-roadmap-muted">
              {absorbed.run_id ?? 'run'} signed {absorbed.signed_at ?? ''}
            </div>
          ))}
        </li>
      ))}
    </ol>
  )
}

export default RoadmapLog
