// A project on the knowledge board. "Update" shows only while the project is stale or being updated.
import type { KeyboardEvent, MouseEvent } from 'react'
import { CheckCircle, Circle, CircleDashed, Database, Folder, GitBranch, Loader2, XCircle, type LucideIcon } from 'lucide-react'
import type { ProjectSummary } from '../../shared/types/knowledge'
import type { EntityRef } from '../../shared/entity'
import { cx } from '../components/shared/classNames'
import { isNotIndexed, offersUpdate, projectStatusDisplay, type ProjectStatusTone } from '../../shared/projectIndexState'
import { BotFaces } from '../bots/BotFaces'
import { useBotsOn } from '../planning/planningSessions'
import { useStaleness } from './hooks/useKnowledge'
import type { ProjectCounts } from '../../shared/backlogShapes'
import { CardBacklog } from '../backlog/BacklogCounts'
import { openBacklog } from '../workbench/openEntity'
import { StalenessBadge } from './StalenessBadge'
import './knowledgeBoard.css'

export interface ProjectCardProps {
  project: ProjectSummary
  /** The board computes it from the list of bots. */
  isUpdating: boolean
  /** Read once for all cards. */
  backlog: ProjectCounts | undefined
  onUpdate: () => void
  onOpenEntity: (ref: EntityRef) => void
}

const TONE_PILL: Record<ProjectStatusTone, { className: string; icon: LucideIcon }> = {
  success: { className: 'cfab-planning-pill--green', icon: CheckCircle },
  active: { className: 'cfab-knowledge-project-card__status--active', icon: Circle },
  neutral: { className: 'cfab-knowledge-project-card__status--neutral', icon: CircleDashed },
  error: { className: 'cfab-knowledge-project-card__status--error', icon: XCircle }
}

export function ProjectCard({ project, isUpdating, backlog, onUpdate, onOpenEntity }: ProjectCardProps) {
  const { data: staleness, isLoading: stalenessLoading } = useStaleness(project.id)

  const bots = useBotsOn({ kind: 'project', project: project.id })
  const display = projectStatusDisplay(project.status)
  const pill = TONE_PILL[display.tone]
  const PillIcon = pill.icon
  const notIndexed = isNotIndexed(project.status)
  const showUpdate = offersUpdate(project.status, staleness?.status, isUpdating)

  function handleOpen(): void {
    onOpenEntity({ entityType: 'project', ref: { project: project.id } })
  }

  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter') handleOpen()
  }

  function handleUpdate(event: MouseEvent): void {
    event.stopPropagation()
    if (!isUpdating) onUpdate()
  }

  return (
    <div role="button" tabIndex={0} className="cfab-knowledge-project-card" onClick={handleOpen} onKeyDown={handleKeyDown}>
      <div className="cfab-knowledge-project-card__header">
        <h3 className="cfab-knowledge-project-card__name">{project.display_name}</h3>
        <span
          className={cx('cfab-planning-pill', 'cfab-knowledge-project-card__status', pill.className)}
          title={display.tooltip}
        >
          <PillIcon size={12} aria-hidden="true" />
          {display.label}
        </span>
      </div>

      <div className="cfab-knowledge-project-card__row" title={project.path}>
        <Folder size={13} aria-hidden="true" />
        <span className="cfab-knowledge-project-card__truncate">{project.path}</span>
      </div>

      <div className="cfab-knowledge-project-card__row">
        <GitBranch size={13} aria-hidden="true" />
        <span className="cfab-knowledge-project-card__truncate">{project.branch}</span>
        {project.git_commit && (
          <code className="cfab-knowledge-project-card__sha" title={project.git_commit}>
            {project.git_commit.slice(0, 8)}
          </code>
        )}
      </div>

      <div className="cfab-knowledge-project-card__row">
        <StalenessBadge staleness={staleness} isLoading={stalenessLoading} />
        {staleness && staleness.stale_system_count > 0 && staleness.total_system_count > 0 && (
          <span className="cfab-knowledge-project-card__stale-systems">
            {staleness.stale_system_count}/{staleness.total_system_count} systems stale
          </span>
        )}
      </div>

      {project.indexed_at && (
        <div className="cfab-knowledge-project-card__indexed">
          Indexed: {new Date(project.indexed_at).toLocaleDateString()}
        </div>
      )}

      <CardBacklog counts={backlog} name={project.display_name} onOpen={() => openBacklog(project.id)} />

      <div className="cfab-knowledge-project-card__footer">
        {notIndexed && isUpdating ? (
          <span className="cfab-knowledge-project-card__update" aria-busy="true">
            <Loader2 size={12} className="cfab-select-list__status-icon--spin" aria-hidden="true" />
            Indexing...
          </span>
        ) : showUpdate ? (
          <button type="button" className="cfab-knowledge-project-card__update" disabled={isUpdating} onClick={handleUpdate}>
            {isUpdating ? (
              <Loader2 size={12} className="cfab-select-list__status-icon--spin" aria-hidden="true" />
            ) : (
              <Database size={12} aria-hidden="true" />
            )}
            {isUpdating ? 'Updating...' : 'Update'}
          </button>
        ) : (
          <span />
        )}
        <BotFaces bots={bots} work={{ kind: 'project', project: project.id }} />
        <span className="cfab-card-view">View →</span>
      </div>
    </div>
  )
}

export default ProjectCard
