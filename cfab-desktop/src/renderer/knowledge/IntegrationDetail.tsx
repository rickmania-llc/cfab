// IntegrationDetail PORT (RD d10-knowledge-panels R4; PORT of
// `IntegrationsList`/`IntegrationCard`/`IntegrationDetail`, router-free).
// `IntegrationCard` as the header summary + a `MarkdownViewer` body
// (`IntegrationDetail extends Integration {content}` via `useIntegration`)
// + an "Involved components" `EntityChip` row.
//
// Router-free (R7 severance): the verified `useNavigate` in the port's
// `IntegrationCard`/`IntegrationDetail` is gone -- every cross-link opens via
// the injected `onOpenEntity`, never `navigate('/knowledge/{projectId}')`.
// The web `IntegrationsList` in-place master-detail (`selectedId` state) is
// retired in favor of tab-open (this panel opens directly as a center tab,
// reached from the navigator's Integrations section, R1).
//
// "Involved components" data-model note: `Integration` carries no explicit
// component linkage -- rendered here as the union of both projects' own
// `components[]` (via `useProject`), the closest available approximation.
// `ComponentInfo` carries no `path` field, so these render as inert labeled
// pills (never a fabricated EntityChip target) rather than force a
// misleading click target -- a documented data-model gap, not an omission.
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
