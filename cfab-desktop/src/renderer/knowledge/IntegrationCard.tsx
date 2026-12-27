// The header card of an integration: its projects as chips (all of them, also past two), type and description.
import type { EntityRef } from '../../shared/entity'
import type { Integration } from '../../shared/types/knowledge'
import { EntityChip } from '../components/shared'
import './integrationDetail.css'

export interface IntegrationCardProps {
  integration: Integration
  onOpenEntity: (ref: EntityRef) => void
}

export function IntegrationCard({ integration, onOpenEntity }: IntegrationCardProps) {
  const [first, second, ...rest] = integration.projects

  return (
    <div className="cfab-integration-card">
      <div className="cfab-integration-card__chips">
        {first && (
          <EntityChip target={{ entityType: 'project', ref: { project: first } }} onOpenEntity={onOpenEntity} />
        )}
        {second && (
          <>
            <span className="cfab-integration-card__glyph" aria-hidden="true">
              ⇄
            </span>
            <EntityChip target={{ entityType: 'project', ref: { project: second } }} onOpenEntity={onOpenEntity} />
          </>
        )}
        {rest.map((projectId) => (
          <EntityChip
            key={projectId}
            target={{ entityType: 'project', ref: { project: projectId } }}
            onOpenEntity={onOpenEntity}
          />
        ))}
        <span className="cfab-integration-card__type-tag">{integration.type}</span>
      </div>
      {integration.description && <p className="cfab-integration-card__description">{integration.description}</p>}
    </div>
  )
}

export default IntegrationCard
