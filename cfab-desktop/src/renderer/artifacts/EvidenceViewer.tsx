// A run's evidence folder, read from its index: each case's screenshots, observations and logs.
import { useState } from 'react'
import { ChevronDown, ChevronRight, FileQuestion } from 'lucide-react'
import { asArray, asNumber, asObject, asString } from '../../shared/guards'
import { EVIDENCE_INDEX, type RunArtifactScope } from '../../shared/runArtifacts'
import { EmptyState, MarkdownSkeleton } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useRunArtifact } from './useRunArtifact'
import { EvidenceChip } from './EvidenceChip'
import { JsonView } from './JsonView'
import { isEvidenceImage } from './evidenceUrl'
import { openEntity } from '../workbench/openEntity'
import './artifacts.css'

interface EvidenceEntry {
  caseId: string
  path: string
  kind: string
  caption: string | null
  pass: number | null
  rerun: number | null
  source: string | null
}

function parseIndex(raw: string): EvidenceEntry[] | null {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  const index = asObject(parsed)
  if (!index || !Array.isArray(index.entries)) return null
  const entries: EvidenceEntry[] = []
  for (const item of asArray(index.entries)) {
    const entry = asObject(item)
    const path = asString(entry?.path)
    if (!entry || !path) continue
    entries.push({
      caseId: asString(entry.case) ?? 'unknown case',
      path,
      kind: asString(entry.kind) ?? (isEvidenceImage(path) ? 'screenshot' : 'file'),
      caption: asString(entry.caption),
      pass: asNumber(entry.pass),
      rerun: asNumber(entry.rerun),
      source: asString(entry.source)
    })
  }
  return entries
}

function EvidenceText({ runId, scope, path }: { runId: string; scope: RunArtifactScope; path: string }) {
  const { data, isLoading } = useRunArtifact(runId, path, scope)
  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists) return <span className="cfab-evidence-missing">missing</span>
  return <pre className="cfab-artifact-text">{data.content}</pre>
}

function EvidenceRow({
  runId,
  scope,
  entry,
  focused
}: {
  runId: string
  scope: RunArtifactScope
  entry: EvidenceEntry
  focused: boolean
}) {
  const [expanded, setExpanded] = useState(focused)
  const isImage = isEvidenceImage(entry.path)
  const origin = entry.rerun !== null ? `rerun ${entry.rerun}` : entry.pass !== null ? `pass ${entry.pass}` : null
  return (
    <li className={cx('cfab-evidence-row', focused && 'cfab-evidence-row--focused')}>
      <div className="cfab-evidence-row__meta">
        <span className="cfab-evidence-row__kind">{entry.kind}</span>
        {entry.caption && <span>{entry.caption}</span>}
        {origin && <span className="cfab-evidence-row__muted">{origin}</span>}
        {entry.source && <span className="cfab-evidence-row__muted">{entry.source}</span>}
      </div>
      {isImage ? (
        <EvidenceChip runId={runId} scope={scope} path={entry.path} caption={entry.caption ?? undefined} onOpenEntity={openEntity} />
      ) : (
        <>
          <button type="button" className="cfab-evidence-row__toggle" onClick={() => setExpanded((value) => !value)}>
            {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
            {entry.path}
          </button>
          {expanded && <EvidenceText runId={runId} scope={scope} path={entry.path} />}
        </>
      )}
    </li>
  )
}

export interface EvidenceViewerProps {
  runId: string
  scope: RunArtifactScope
  /** An evidence file to open and highlight, e.g. from a link in the test report. */
  focus?: string
}

export function EvidenceViewer({ runId, scope, focus }: EvidenceViewerProps) {
  const { data, isLoading } = useRunArtifact(runId, EVIDENCE_INDEX, scope)
  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists) return <EmptyState icon={FileQuestion} message="This run has no evidence index" />

  const entries = parseIndex(data.content)
  if (!entries) return <JsonView raw={data.content} note="Unrecognised shape — shown as JSON" />
  if (entries.length === 0) return <EmptyState icon={FileQuestion} message="The evidence index lists no files" />

  const byCase = new Map<string, EvidenceEntry[]>()
  for (const entry of entries) {
    byCase.set(entry.caseId, [...(byCase.get(entry.caseId) ?? []), entry])
  }

  return (
    <div className="cfab-evidence-viewer">
      {[...byCase.entries()].map(([caseId, caseEntries]) => (
        <section key={caseId} className="cfab-evidence-case">
          <h3 className="cfab-evidence-case__title">{caseId}</h3>
          <ul className="cfab-evidence-case__list">
            {caseEntries.map((entry) => (
              <EvidenceRow key={entry.path} runId={runId} scope={scope} entry={entry} focused={entry.path === focus} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

export default EvidenceViewer
