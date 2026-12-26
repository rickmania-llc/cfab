// RootPicker (RD d13-code-panels R1, component-catalog §8.1) -- enumerates
// CLI-resolved project source roots and lets the user pick one to browse.
// Enumeration is the CALLER's concern (`CodeNavigator` owns the single
// `useProjects()` subscription and passes the list down -- avoids two
// independent, redundant fetch+watch-subscribe instances of the exact same
// `knowledge/*`-backed list within one panel); label format matches the
// RD's own worked example verbatim (`meridian-sync — ~/dev/…`). Resolving
// the SELECTED root's authoritative absolute path + on-disk existence goes
// through the C5 one-call joiner (`store.resolveSourceRoot`) once a project
// id is picked here -- that happens in `CodeNavigator.tsx`; this component's
// own job is labeled selection only.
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
