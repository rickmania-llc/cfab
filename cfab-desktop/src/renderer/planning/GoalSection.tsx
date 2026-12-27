// No `path` is passed, so relative links in the goal are not resolved against the quest's folder.
import { FileQuestion } from 'lucide-react'
import type { Quest } from '../../shared/types/planning'
import { EmptyState, MarkdownViewer } from '../components/shared'
import './questDetail.css'

export interface GoalSectionProps {
  quest: Quest
}

export function GoalSection({ quest }: GoalSectionProps) {
  const content = quest.goal_content?.trim()

  if (!content) {
    return <EmptyState icon={FileQuestion} message="No goal documented yet" />
  }

  return (
    <div className="cfab-goal-section">
      <MarkdownViewer content={content} />
    </div>
  )
}

export default GoalSection
