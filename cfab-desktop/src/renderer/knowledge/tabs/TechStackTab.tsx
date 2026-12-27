// Shows the tech stack as markdown: the store has no structured list of technologies (`tech_stack` is one string).
import { FileQuestion } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import { PROJECT_DOCUMENT_HINT } from '../../../shared/projectIndexState'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../../components/shared'
import { useDocument } from '../hooks/useKnowledge'
import { resolveKnowledgeDocFilePath } from '../knowledgeDocPath'

const DOC_PATH = 'tech-stack.md'

export interface TechStackTabProps {
  projectId: string
  onOpenEntity: (ref: EntityRef) => void
}

export function TechStackTab({ projectId, onOpenEntity }: TechStackTabProps) {
  const { data, isLoading } = useDocument(projectId, DOC_PATH)

  if (isLoading && !data) return <MarkdownSkeleton />

  if (!data?.exists || !data.content) {
    return (
      <EmptyState
        icon={FileQuestion}
        message="No tech stack documented"
        hint={PROJECT_DOCUMENT_HINT}
      />
    )
  }

  return (
    <MarkdownViewer
      content={data.content}
      path={resolveKnowledgeDocFilePath(projectId, DOC_PATH)}
      onOpenEntity={onOpenEntity}
    />
  )
}

export default TechStackTab
