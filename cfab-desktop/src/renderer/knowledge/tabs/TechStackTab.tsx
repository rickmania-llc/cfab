// TechStackTab PORT, SHIPPED AS THE MARKDOWN PORT (RD d10-knowledge-panels
// R2; grail Rec #3 / Decision 1). A `useDocument(projectId, 'tech-stack.md')`
// -> `MarkdownViewer`, same `exists:false` gate as `OverviewTab`. The
// component-catalog §4.2 grouped stack-card grid (language/framework/infra)
// is explicitly OUT OF SCOPE -- it needs a NEW structured StoreReader field
// (D:3) this feature does not invent (`Project.tech_stack` is a plain
// string, Decision 1). Do not silently expand this into structured-data
// work.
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
