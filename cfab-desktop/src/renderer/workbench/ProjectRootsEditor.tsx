// Presentational editor for the cfab CLI's project roots. They live in the CLI's
// machine-local config, not the app's Settings, so SettingsDialog loads and saves them.
import { useState } from 'react'
import { ArrowDown, ArrowUp, FolderPlus, Trash2 } from 'lucide-react'
import { toast, toastCliError } from '../components/shared'

export interface ProjectRootsEditorProps {
  roots: string[]
  /** Expansion of each root loaded from the CLI; roots added here are already absolute. */
  expandedRoots: Record<string, string>
  configPath: string
  warnings: string[]
  loadError: string | null
  disabled: boolean
  onChange: (roots: string[]) => void
}

function moved(roots: string[], from: number, to: number): string[] {
  const next = [...roots]
  const [entry] = next.splice(from, 1)
  next.splice(to, 0, entry)
  return next
}

export function ProjectRootsEditor({ roots, expandedRoots, configPath, warnings, loadError, disabled, onChange }: ProjectRootsEditorProps) {
  const [isPicking, setIsPicking] = useState(false)

  async function handleAdd(): Promise<void> {
    setIsPicking(true)
    try {
      const directory = await window.cfab.cli.pickDirectory({ title: 'Add project root' })
      if (!directory) return
      const existing = roots.find((root) => (expandedRoots[root] ?? root) === directory)
      if (existing) {
        toast(existing === directory ? `${directory} is already a project root` : `${directory} is already a project root (as ${existing})`)
        return
      }
      onChange([...roots, directory])
    } catch (err) {
      toastCliError({ message: err instanceof Error ? err.message : String(err) })
    } finally {
      setIsPicking(false)
    }
  }

  return (
    <fieldset className="cfab-settings-dialog__group">
      <legend className="cfab-settings-dialog__label">Project roots</legend>
      <p className="cfab-settings-dialog__help">
        Directories searched, in order, for each project&apos;s repo folder on this machine. With none set, your home
        directory is searched.
      </p>
      {loadError ? (
        <p className="cfab-settings-dialog__warning" role="alert">
          Could not read project roots: {loadError}
        </p>
      ) : (
        <ol className="cfab-settings-dialog__roots">
          {roots.map((root, index) => (
            <li key={root} className="cfab-settings-dialog__root">
              <span className="cfab-settings-dialog__root-path" title={root}>
                {root}
              </span>
              <button
                type="button"
                aria-label={`Move ${root} up`}
                disabled={disabled || index === 0}
                onClick={() => onChange(moved(roots, index, index - 1))}
              >
                <ArrowUp size={12} />
              </button>
              <button
                type="button"
                aria-label={`Move ${root} down`}
                disabled={disabled || index === roots.length - 1}
                onClick={() => onChange(moved(roots, index, index + 1))}
              >
                <ArrowDown size={12} />
              </button>
              <button
                type="button"
                aria-label={`Remove ${root}`}
                disabled={disabled}
                onClick={() => onChange(roots.filter((_, i) => i !== index))}
              >
                <Trash2 size={12} />
              </button>
            </li>
          ))}
        </ol>
      )}
      {warnings.length > 0 && (
        <p className="cfab-settings-dialog__warning" role="alert">
          {warnings.join(' ')}
        </p>
      )}
      <button
        type="button"
        className="cfab-dialog__btn cfab-dialog__btn--secondary"
        disabled={disabled || isPicking || loadError !== null}
        onClick={() => void handleAdd()}
      >
        <FolderPlus size={12} aria-hidden="true" /> Add root…
      </button>
      {configPath && (
        <p className="cfab-settings-dialog__help">
          Stored in <code>{configPath}</code> (this machine only; independent of the cfab directory override).
        </p>
      )}
    </fieldset>
  )
}

export default ProjectRootsEditor
