// The list of project source roots to browse. The caller loads the projects and resolves the chosen path.
import type { ProjectSummary } from '../../shared/types/knowledge'
import { cx } from '../components/shared/classNames'
import './code.css'

export interface RootPickerProps {
  projects: readonly ProjectSummary[]
  selectedProjectId: string | undefined
  onSelect: (projectId: string) => void
}

export function RootPicker({ projects, selectedProjectId, onSelect }: RootPickerProps) {
  return (
    <div className="cfab-root-picker" role="listbox" aria-label="Project source roots">
      {projects.map((project) => (
        <button
          key={project.id}
          type="button"
          role="option"
          aria-selected={project.id === selectedProjectId}
          className={cx(
            'cfab-root-picker__row',
            project.id === selectedProjectId && 'cfab-root-picker__row--selected'
          )}
          onClick={() => onSelect(project.id)}
        >
          <span className="cfab-root-picker__name">{project.display_name}</span>
          <span className="cfab-root-picker__path">{project.path}</span>
        </button>
      ))}
    </div>
  )
}

export default RootPicker
