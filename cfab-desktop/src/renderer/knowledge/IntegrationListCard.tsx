// IntegrationListCard (web-parity port of `cfab-ui`'s
// `IntegrationCard.tsx` LIST form -- distinct from the desktop's existing
// `IntegrationCard.tsx`, which is the detail panel's header summary). The
// knowledge board's stacked full-width integration card: icon tile + name +
// colored type pill (+ Deprecated pill) + two-line description + a
// "Projects:" chip row (each chip jumps to that project's overview) + a
// "Document" staged-terminal action + a decorative trailing arrow. The
// whole card opens the `integration-detail` panel (the desktop's tab-level
// integration entity, standing in for the web's in-place list→detail swap).
import type { KeyboardEvent, MouseEvent } from 'react'
import { ArrowRight, FileEdit, Link2 } from 'lucide-react'
import type { Integration } from '../../shared/types/knowledge'
import type { EntityRef } from '../../shared/entity'
import { cx } from '../components/shared/classNames'
import './knowledgeBoard.css'

const TYPE_LABELS: Record<string, string> = {
  websocket: 'WebSocket',
  rest_api: 'REST API',
  grpc: 'gRPC',
  message_queue: 'Messaging',
  messaging: 'Messaging'
}

const TYPE_CLASSES: Record<string, string> = {
  websocket: 'cfab-integration-list-card__type--purple',
  rest_api: 'cfab-integration-list-card__type--blue',
  grpc: 'cfab-integration-list-card__type--green',
  message_queue: 'cfab-integration-list-card__type--orange',
  messaging: 'cfab-integration-list-card__type--orange'
}

export interface IntegrationListCardProps {
  integration: Integration
  onDocument: () => void
  onOpenEntity: (ref: EntityRef) => void
}

export function IntegrationListCard({ integration, onDocument, onOpenEntity }: IntegrationListCardProps) {
  function handleOpen(): void {
    onOpenEntity({ entityType: 'integration', ref: { slug: integration.id } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
  }

  function handleProjectClick(event: MouseEvent, projectId: string): void {
    event.stopPropagation()
    onOpenEntity({ entityType: 'project', ref: { project: projectId } })
  }

  function handleDocument(event: MouseEvent): void {
    event.stopPropagation()
    onDocument()
  }

  return (
    <div role="button" tabIndex={0} className="cfab-integration-list-card" onClick={handleOpen} onKeyDown={handleKeyDown}>
      <span className="cfab-integration-list-card__icon-tile">
        <Link2 size={16} aria-hidden="true" />
      </span>

      <div className="cfab-integration-list-card__content">
        <div className="cfab-integration-list-card__title-row">
          <span className="cfab-integration-list-card__name">{integration.name}</span>
          <span className={cx('cfab-integration-list-card__type', TYPE_CLASSES[integration.type])}>
            {TYPE_LABELS[integration.type] ?? integration.type}
          </span>
          {integration.status === 'deprecated' && (
            <span className="cfab-planning-pill cfab-planning-pill--yellow">Deprecated</span>
          )}
        </div>

        {integration.description && (
          <p className="cfab-integration-list-card__description">{integration.description}</p>
        )}

        {integration.projects.length > 0 && (
          <div className="cfab-integration-list-card__projects">
            <span className="cfab-integration-list-card__projects-label">Projects:</span>
            {integration.projects.map((projectId) => (
              <button
                key={projectId}
                type="button"
                className="cfab-integration-list-card__project-chip"
                onClick={(event) => handleProjectClick(event, projectId)}
              >
                {projectId}
              </button>
            ))}
          </div>
        )}

        <button type="button" className="cfab-integration-list-card__document" onClick={handleDocument}>
          <FileEdit size={12} aria-hidden="true" /> Document
        </button>
      </div>

      <ArrowRight size={16} className="cfab-integration-list-card__arrow" aria-hidden="true" />
    </div>
  )
}

export default IntegrationListCard
