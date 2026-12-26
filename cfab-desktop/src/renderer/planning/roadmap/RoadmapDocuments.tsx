import { FileText, Play } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapView } from '../../../shared/types/roadmap'
import { roadmapDocPath } from '../../../shared/roadmap/roadmapPaths'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../../components/shared'
import { cx } from '../../components/shared/classNames'
import { useRoadmapDoc } from '../hooks/usePlanning'
import { RelativeDate } from './RelativeDate'
import './roadmap.css'

export interface RoadmapDocumentsProps {
  epicSlug: string
  slug: string
  view: RoadmapView
  selectedDoc: string | null
  onSelectedDocChange: (name: string) => void
  onOpenEntity: (ref: EntityRef) => void
  onContinue: () => void
}

function kilobytes(bytes: number): string {
  return `${Math.max(0.1, bytes / 1024).toFixed(1)} KB`
}

export function RoadmapDocuments({ epicSlug, slug, view, selectedDoc, onSelectedDocChange, onOpenEntity, onContinue }: RoadmapDocumentsProps) {
  const documents = [...view.documents].sort((a, b) => a.name.localeCompare(b.name))
  const current = documents.find((doc) => doc.name === selectedDoc) ?? documents[0]
  const name = current?.name ?? ''
  const path = roadmapDocPath(epicSlug, slug, name)
  const { data: content, read } = useRoadmapDoc(epicSlug, slug, name)

  if (documents.length === 0) {
    return (
      <EmptyState
        icon={FileText}
        message="No documents yet"
        action={
          <button type="button" className="cfab-action-button cfab-action-button--emerald" onClick={onContinue}>
            <Play size={13} aria-hidden="true" /> Continue in planner
          </button>
        }
      />
    )
  }

  let body
  if (!path) body = <p className="cfab-roadmap-muted">This document name can&apos;t be read</p>
  else if (content !== undefined) body = <MarkdownViewer content={content} path={path} onOpenEntity={onOpenEntity} />
  else if (read && read.state !== 'ok') body = <p className="cfab-roadmap-muted">This document could not be read.</p>
  else body = <MarkdownSkeleton />

  return (
    <div className="cfab-roadmap-docs">
      <ul className="cfab-roadmap-docs__list" aria-label="Documents">
        {documents.map((doc) => (
          <li key={doc.name}>
            <button
              type="button"
              className={cx('cfab-roadmap-docs__entry', doc.name === name && 'cfab-roadmap-docs__entry--selected')}
              aria-current={doc.name === name}
              onClick={() => onSelectedDocChange(doc.name)}
            >
              <span className="cfab-roadmap-docs__title">{doc.title}</span>
              <span className="cfab-roadmap-muted">
                {doc.name} · {kilobytes(doc.bytes)} · <RelativeDate at={doc.updated_at} />
              </span>
            </button>
          </li>
        ))}
      </ul>
      <div className="cfab-roadmap-docs__body">{body}</div>
    </div>
  )
}

export default RoadmapDocuments
