// One evidence file: a lazy thumbnail that opens full size for a screenshot, a chip into the evidence viewer for text.
import { useEffect, useState } from 'react'
import { FileText, ImageOff, X } from 'lucide-react'
import type { RunArtifactScope } from '../../shared/runArtifacts'
import type { EntityRef } from '../../shared/entity'
import { evidenceImageUrl, isEvidenceImage } from './evidenceUrl'
import './artifacts.css'

function FullSizeImage({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  useEffect(() => {
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="cfab-evidence-lightbox" role="dialog" aria-label={alt} onClick={onClose}>
      <button type="button" className="cfab-evidence-lightbox__close" aria-label="Close" onClick={onClose}>
        <X size={16} />
      </button>
      <img src={src} alt={alt} className="cfab-evidence-lightbox__image" onClick={(event) => event.stopPropagation()} />
    </div>
  )
}

export interface EvidenceChipProps {
  runId: string
  scope: RunArtifactScope
  /** Run-relative, e.g. `evidence/M-1/p1-01-total.png`. */
  path: string
  caption?: string
  /** Opens a text file in the evidence viewer; omitted, a text chip is inert. */
  onOpenEntity?: (ref: EntityRef) => void
}

export function EvidenceChip({ runId, scope, path, caption, onOpenEntity }: EvidenceChipProps) {
  const [open, setOpen] = useState(false)
  const [missing, setMissing] = useState(false)
  const fileName = path.split('/').pop() ?? path
  const label = caption || fileName

  if (!isEvidenceImage(path)) {
    return (
      <button
        type="button"
        className="cfab-evidence-chip cfab-evidence-chip--text"
        title={path}
        onClick={() =>
          onOpenEntity?.({
            entityType: 'run-artifact',
            ref: { run: runId, name: path, ...(scope.kind === 'mirror' ? { mirror: { epic: scope.epic, feature: scope.feature } } : {}) }
          })
        }
      >
        <FileText size={12} />
        {label}
      </button>
    )
  }

  if (missing) {
    return (
      <span className="cfab-evidence-chip cfab-evidence-chip--missing" title={path}>
        <ImageOff size={12} />
        {label} (missing)
      </span>
    )
  }

  const src = evidenceImageUrl(scope, runId, path)
  return (
    <>
      <button type="button" className="cfab-evidence-thumb" title={path} onClick={() => setOpen(true)}>
        <img src={src} alt={label} loading="lazy" width={96} onError={() => setMissing(true)} />
        <span className="cfab-evidence-thumb__caption">{label}</span>
      </button>
      {open && <FullSizeImage src={src} alt={label} onClose={() => setOpen(false)} />}
    </>
  )
}

export default EvidenceChip
