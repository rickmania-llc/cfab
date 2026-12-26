import { useMemo, useState } from 'react'
import type { Integration, ProjectSummary } from '../../../shared/types/knowledge'
import type { ExportData, ResidueItem } from '../../../shared/types/bundle'
import { DialogFrame } from './DialogFrame'
import { PasswordOnce } from './PasswordOnce'
import {
  ZIP_FILTERS,
  asExportData,
  defaultExportFileName,
  formatBytes,
  integrationInclusion,
  residueFromDetails
} from './bundleModel'
import './bundle.css'

export interface ExportDialogProps {
  projects: ProjectSummary[]
  integrations: Integration[]
  onClose: () => void
}

type Phase = 'form' | 'running' | 'residue' | 'done'

/** Picks projects (and optionally planning), saves a bundle through `cfab export`, and summarises the result. */
export function ExportDialog({ projects, integrations, onClose }: ExportDialogProps) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set(projects.filter((p) => !p.archived).map((p) => p.id)))
  const [includePlanning, setIncludePlanning] = useState(false)
  const [encrypt, setEncrypt] = useState(false)
  const [phase, setPhase] = useState<Phase>('form')
  const [out, setOut] = useState<string | null>(null)
  const [residue, setResidue] = useState<ResidueItem[]>([])
  const [result, setResult] = useState<ExportData | null>(null)
  const [error, setError] = useState<string | null>(null)

  const inclusion = useMemo(() => integrationInclusion(integrations, selected), [integrations, selected])
  const canExport = (selected.size > 0 || includePlanning) && phase === 'form'

  function toggle(id: string): void {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function selectAll(): void {
    setSelected(new Set(projects.map((p) => p.id)))
  }

  async function run(path: string, allowResidue: boolean): Promise<void> {
    setPhase('running')
    setError(null)
    const response = await window.cfab.cli.mutate('export', {
      projects: projects.filter((p) => selected.has(p.id)).map((p) => p.id),
      includePlanning,
      out: path,
      allowResidue,
      encrypt
    })
    if (response.ok) {
      setResult(asExportData(response.data))
      setPhase('done')
      return
    }
    const found = response.code === 'VALIDATION_ERROR' ? residueFromDetails(response.details) : null
    if (found) {
      setResidue(found)
      setPhase('residue')
      return
    }
    setError(response.message ?? 'Export failed')
    setPhase('form')
  }

  async function handleExport(): Promise<void> {
    const path = await window.cfab.cli.pickSaveFile({
      title: 'Export knowledge bundle',
      defaultPath: defaultExportFileName(),
      filters: ZIP_FILTERS
    })
    if (!path) return
    setOut(path)
    await run(path, false)
  }

  const busy = phase === 'running'
  const actions =
    phase === 'done' ? (
      <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" onClick={onClose}>
        Close
      </button>
    ) : (
      <>
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--cancel" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        {phase === 'residue' ? (
          <button
            type="button"
            className="cfab-dialog__btn cfab-dialog__btn--primary"
            onClick={() => out && void run(out, true)}
          >
            Export anyway
          </button>
        ) : (
          <button
            type="button"
            className="cfab-dialog__btn cfab-dialog__btn--primary"
            onClick={() => void handleExport()}
            disabled={!canExport}
          >
            {busy ? 'Exporting…' : 'Export'}
          </button>
        )}
      </>
    )

  return (
    <DialogFrame title="Export knowledge" busy={busy} onClose={onClose} actions={actions}>
      {phase === 'done' && result ? (
        <ExportSummary result={result} />
      ) : phase === 'residue' ? (
        <ResidueList residue={residue} />
      ) : (
        <>
          <div className="cfab-bundle-dialog__section">
            <div className="cfab-bundle-dialog__section-title">
              Projects{' '}
              <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" onClick={selectAll}>
                Select all
              </button>
            </div>
            <ul className="cfab-bundle-dialog__list">
              {projects.map((project) => (
                <li key={project.id}>
                  <label className="cfab-bundle-dialog__check">
                    <input type="checkbox" checked={selected.has(project.id)} onChange={() => toggle(project.id)} />
                    <span>{project.display_name || project.id}</span>
                    {project.archived && <span className="cfab-bundle-dialog__muted">archived</span>}
                  </label>
                </li>
              ))}
            </ul>
          </div>
          <label className="cfab-bundle-dialog__check">
            <input type="checkbox" checked={includePlanning} onChange={(e) => setIncludePlanning(e.target.checked)} />
            <span>Include planning data</span>
          </label>
          <label className="cfab-bundle-dialog__check">
            <input type="checkbox" checked={encrypt} onChange={(e) => setEncrypt(e.target.checked)} />
            <span>Encrypt with a password</span>
          </label>
          <div className="cfab-bundle-dialog__muted">
            {inclusion.included.length > 0
              ? `Integrations included: ${inclusion.included.join(', ')}.`
              : 'No integrations will be included.'}
            {inclusion.excluded.length > 0 &&
              ` Excluded (not every participant selected): ${inclusion.excluded.map((e) => e.id).join(', ')}.`}
          </div>
          {error && <div className="cfab-bundle-dialog__error">{error}</div>}
        </>
      )}
    </DialogFrame>
  )
}

function ResidueList({ residue }: { residue: ResidueItem[] }) {
  return (
    <div className="cfab-bundle-dialog__section">
      <div className="cfab-bundle-dialog__warning">
        These absolute paths map to no registered project and would be exported as they are:
      </div>
      <ul className="cfab-bundle-dialog__list">
        {residue.map((item, index) => (
          <li key={`${item.file}:${item.line}:${index}`} className="cfab-bundle-dialog__mono">
            {item.file}:{item.line} — {item.path}
          </li>
        ))}
      </ul>
    </div>
  )
}

function ExportSummary({ result }: { result: ExportData }) {
  return (
    <div className="cfab-bundle-dialog__section">
      {result.encrypted && result.password && <PasswordOnce password={result.password} />}
      <div>
        Saved <span className="cfab-bundle-dialog__mono">{result.out}</span> ({formatBytes(result.bytes_uncompressed)}{' '}
        uncompressed).
      </div>
      <div>Projects: {result.projects.map((p) => `${p.id} (${p.files} files)`).join(', ') || 'none'}</div>
      <div>Integrations: {result.integrations_included.join(', ') || 'none'}</div>
      <div>Planning: {result.planning ? `${result.planning.epic_count} epics` : 'not included'}</div>
      <div>Paths rewritten: {result.rewrites_total}</div>
      {result.warnings.map((warning) => (
        <div key={warning} className="cfab-bundle-dialog__warning">
          {warning}
        </div>
      ))}
    </div>
  )
}

export default ExportDialog
