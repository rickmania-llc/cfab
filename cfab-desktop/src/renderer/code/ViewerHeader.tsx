// The code viewer's header: a path breadcrumb whose segments reveal themselves in the navigator's tree, a badge when
// the file is shown at a git ref, the language, the read-only lock and the file-changed pulse.
import { GitBranch, Lock } from 'lucide-react'
import { breadcrumbSegments } from './sourcePath'
import { FileChangedIndicator } from './FileChangedIndicator'
import './code.css'

export interface ViewerHeaderProps {
  relPath: string
  /** The Monaco-inferred language's display name (e.g. "TypeScript"), `undefined` until the model resolves one. */
  languageLabel?: string
  /** `useCodeFile`'s `reloadToken` -- drives the `FileChangedIndicator` pulse. */
  pulseKey: number
  /** The git ref the file is shown at; omitted for the working copy. */
  refLabel?: string
  /** Reveals a breadcrumb's folder or file in the navigator; omitted, the breadcrumb is plain text. */
  onRevealPath?: (relPath: string) => void
}

export function ViewerHeader({ relPath, languageLabel, pulseKey, refLabel, onRevealPath }: ViewerHeaderProps) {
  const segments = breadcrumbSegments(relPath)

  return (
    <div className="cfab-viewer-header">
      <div className="cfab-viewer-header__breadcrumb" title={relPath}>
        {segments.map((segment, index) => (
          <span key={index} className="cfab-viewer-header__crumb">
            {index > 0 && <span className="cfab-viewer-header__separator">›</span>}
            {onRevealPath ? (
              <button
                type="button"
                className="cfab-viewer-header__crumb-button"
                title="Reveal in the file tree"
                onClick={() => onRevealPath(segments.slice(0, index + 1).join('/'))}
              >
                {segment}
              </button>
            ) : (
              segment
            )}
          </span>
        ))}
      </div>
      <div className="cfab-viewer-header__meta">
        <FileChangedIndicator pulseKey={pulseKey} />
        {refLabel && (
          <span className="cfab-viewer-header__ref" title={`As of ${refLabel}, not the working copy`}>
            <GitBranch size={11} aria-hidden="true" />
            {refLabel}
          </span>
        )}
        {languageLabel && <span className="cfab-viewer-header__language">{languageLabel}</span>}
        <span className="cfab-viewer-header__lock" title="Read-only" aria-label="Read-only">
          <Lock size={12} />
        </span>
      </div>
    </div>
  )
}

export default ViewerHeader
