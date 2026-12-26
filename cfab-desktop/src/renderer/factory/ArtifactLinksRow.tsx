// The run's artifacts as chips, in chip order, with every other file under "More (n)" so nothing is hidden.
import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { ChevronDown } from 'lucide-react'
import { ContextMenu, EntityChip, type ContextMenuItem } from '../components/shared'
import { openEntity } from '../workbench/openEntity'
import type { EntityRef } from '../../shared/entity'
import { artifactLabel, orderArtifacts, runArtifactPath, viewerFor, type RunArtifact } from '../../shared/runArtifacts'
import './runMonitor.css'

// The diff keeps its own ref, so its chip carries the diff icon and opens the diff review as it always has.
function targetOf(runId: string, artifact: RunArtifact, legacy: boolean): EntityRef {
  if (viewerFor(artifact.kind, artifact.name) === 'diff') {
    return { entityType: 'diff', ref: { diffArtifactPath: runArtifactPath(runId, artifact.name), runRef: runId } }
  }
  const ref = { run: runId, name: artifact.name, kind: artifact.kind }
  return { entityType: 'run-artifact', ref: legacy ? { ...ref, legacy: true } : ref }
}

export interface ArtifactLinksRowProps {
  runId: string
  artifacts: readonly RunArtifact[]
  /** A legacy run with no artifacts map, whose report panels keep their old ids and report-type labels. */
  legacy?: boolean
}

export function ArtifactLinksRow({ runId, artifacts, legacy = false }: ArtifactLinksRowProps) {
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  if (artifacts.length === 0) return null
  const { chips, more } = orderArtifacts(artifacts)

  function openMore(event: ReactMouseEvent<HTMLButtonElement>): void {
    const rect = event.currentTarget.getBoundingClientRect()
    setMenu({ x: rect.left, y: rect.bottom + 2 })
  }

  const moreItems: ContextMenuItem[] = more.map((artifact) => ({
    label: artifactLabel(artifact.kind, artifact.name),
    action: () => openEntity(targetOf(runId, artifact, legacy))
  }))

  return (
    <div className="cfab-artifact-links-row">
      {chips.map((artifact) => (
        <EntityChip
          key={artifact.name}
          target={targetOf(runId, artifact, legacy)}
          label={artifactLabel(artifact.kind, artifact.name)}
          onOpenEntity={openEntity}
        />
      ))}
      {more.length > 0 && (
        <button type="button" className="cfab-artifact-links-row__more" onClick={openMore}>
          More ({more.length})
          <ChevronDown size={12} />
        </button>
      )}
      {menu && <ContextMenu items={moreItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}
    </div>
  )
}

export default ArtifactLinksRow
