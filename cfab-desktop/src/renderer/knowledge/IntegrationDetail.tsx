// An integration's document tab. An integration names no components, so "Involved components" lists every component
// of its projects, as plain pills because a component has no path to open.
import { FileQuestion, Link2 } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../components/shared'
import { useIntegration, useProject } from './hooks/useKnowledge'
import { IntegrationCard } from './IntegrationCard'
import './integrationDetail.css'

export interface IntegrationDetailProps {
  integrationId: string
  onOpenEntity: (ref: EntityRef) => void
}

export function IntegrationDetail({ integrationId, onOpenEntity }: IntegrationDetailProps) {
  const { data: integration, isLoading } = useIntegration(integrationId)

  if (isLoading && !integration) return <MarkdownSkeleton />

  if (!integration) {
    return (
      <EmptyState
        icon={Link2}
        message="Integration not found"
        hint="It may have been removed from the knowledge layer."
      />
    )
  }

  return (
    <div className="cfab-integration-detail">
      <IntegrationCard integration={integration} onOpenEntity={onOpenEntity} />
      <InvolvedComponents projectIds={integration.projects} />
      <div className="cfab-integration-detail__body">
        {!integration.content ? (
          <EmptyState icon={FileQuestion} message="No integration document content" />
        ) : (
          <MarkdownViewer content={integration.content} onOpenEntity={onOpenEntity} />
        )}
      </div>
    </div>
  )
}

function ProjectComponentPills({ projectId }: { projectId: string }) {
  const { data: project } = useProject(projectId)
  const components = project?.components ?? []
  return (
    <>
      {components.map((component) => (
        <span
          key={`${projectId}:${component.name}`}
          className="cfab-component-pill"
          title={`${project?.name ?? projectId} · ${component.technology}`}
        >
          {component.name}
        </span>
      ))}
    </>
  )
}

function InvolvedComponents({ projectIds }: { projectIds: readonly string[] }) {
  if (projectIds.length === 0) return null
  return (
    <div className="cfab-integration-detail__components">
      <div className="cfab-integration-detail__components-label">Involved components</div>
      <div className="cfab-integration-detail__components-list">
        {projectIds.map((id) => (
          <ProjectComponentPills key={id} projectId={id} />
        ))}
      </div>
    </div>
  )
}

export default IntegrationDetail
