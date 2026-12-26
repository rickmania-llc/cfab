// OverviewTab PORT (RD d10-knowledge-panels R2) -- a `useDocument(projectId,
// 'overview.md')` -> `MarkdownViewer`, gated on `!data?.exists || !data.
// content` -> the `FileQuestion` empty state. Preserves the hardcoded
// relative-path string + the `exists:false` gate verbatim (RD R2/R6 Notes).
import { FileQuestion } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import { PROJECT_DOCUMENT_HINT } from '../../../shared/projectIndexState'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../../components/shared'
import { useDocument } from '../hooks/useKnowledge'
import { resolveKnowledgeDocFilePath } from '../knowledgeDocPath'

const DOC_PATH = 'overview.md'

export interface OverviewTabProps {
  projectId: string
  onOpenEntity: (ref: EntityRef) => void
}

export function OverviewTab({ projectId, onOpenEntity }: OverviewTabProps) {
  const { data, isLoading } = useDocument(projectId, DOC_PATH)

  if (isLoading && !data) return <MarkdownSkeleton />

  if (!data?.exists || !data.content) {
    return (
      <EmptyState
        icon={FileQuestion}
        message="No overview documented"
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

export default OverviewTab
