// Opens one run artifact in the viewer its kind calls for, from the run dir or the feature's mirror.
import { FileQuestion } from 'lucide-react'
import type { RunArtifactScope } from '../../shared/runArtifacts'
import {
  artifactStorePath,
  EVIDENCE_DIR,
  EVIDENCE_INDEX,
  kindOf,
  viewerFor,
  type ArtifactViewer
} from '../../shared/runArtifacts'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../components/shared'
import { openEntity } from '../workbench/openEntity'
import { useRunArtifact } from './useRunArtifact'
import { JsonView } from './JsonView'
import { TextView } from './TextView'
import { EvidenceViewer } from './EvidenceViewer'
import { TolerantJsonView } from './TolerantJsonView'
import { FindingsViewer } from './FindingsViewer'
import { E2eResultsViewer } from './E2eResultsViewer'
import { acceptFindings } from './artifactShapes'
import './artifacts.css'

export interface RunArtifactDocumentProps {
  runId: string
  name: string
  scope: RunArtifactScope
  /** The run dir's own kind for this file; mirror listings fall back to the file-name table. */
  kind?: string
}

export function RunArtifactDocument({ runId, name, scope, kind }: RunArtifactDocumentProps) {
  const resolvedKind = kind ?? kindOf(name)
  const viewer = viewerFor(resolvedKind, name)
  if (viewer === 'e2e-results') return <E2eResultsViewer runId={runId} scope={scope} />
  if (viewer === 'evidence') {
    const focus = name.startsWith(EVIDENCE_DIR) && name !== EVIDENCE_INDEX ? name : undefined
    return <EvidenceViewer runId={runId} scope={scope} focus={focus} />
  }
  return <ArtifactContent runId={runId} name={name} scope={scope} viewer={viewer} />
}

function ArtifactContent({
  runId,
  name,
  scope,
  viewer
}: {
  runId: string
  name: string
  scope: RunArtifactScope
  viewer: ArtifactViewer
}) {
  const { data, isLoading } = useRunArtifact(runId, name, scope)
  const path = artifactStorePath(scope, runId, name)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists) {
    return <EmptyState icon={FileQuestion} message={`${name} was not found`} hint={path} />
  }

  switch (viewer) {
    case 'markdown':
    case 'diff':
      return <MarkdownViewer content={data.content} path={path} onOpenEntity={openEntity} />
    case 'findings':
      return (
        <TolerantJsonView raw={data.content} accept={acceptFindings} render={(doc) => <FindingsViewer document={doc} />} />
      )
    case 'json':
      return <JsonView raw={data.content} />
    default:
      return <TextView content={data.content} />
  }
}

export default RunArtifactDocument
