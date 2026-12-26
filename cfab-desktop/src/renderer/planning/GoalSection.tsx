// GoalSection (RD d11-planning-panels R5 -- PORT of the quest goal text
// block). Renders `Quest.goal_summary` (a one-line excerpt) above
// `Quest.goal_content` (the full markdown body) -- both are embedded quest
// fields (`store.getQuest`), never a separate artifact file, so the
// `MarkdownViewer` here carries no `path` (no LiveReloadBar, no store-link
// resolution for an inline body with no file of its own -- degrades
// gracefully per that component's own contract).
import { FileQuestion } from 'lucide-react'
import type { Quest } from '../../shared/types/planning'
import { EmptyState, MarkdownViewer } from '../components/shared'
import './questDetail.css'

export interface GoalSectionProps {
  quest: Quest
}

export function GoalSection({ quest }: GoalSectionProps) {
  const content = quest.goal_content?.trim()

  // `goal_summary` renders in quest-detail's page header (web parity) --
  // this tab carries only the full goal.md body.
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
