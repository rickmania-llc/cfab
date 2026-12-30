import { useMemo, useState } from 'react'
import type {
  BundleAction,
  ImportApplyArgs,
  ImportApplyExtra,
  ImportIntegrationRow,
  ImportPartialFailure,
  ImportProjectRow,
  KnowledgeImportPreviewData
} from '../../../shared/types/bundle'
import { BundlePasswordForm } from './BundlePasswordForm'
import { DialogFrame } from './DialogFrame'
import {
  asImportApplyExtra,
  asImportPreviewData,
  asPartialFailure,
  buildImportDecisions,
  hasBacklogs,
  integrationBlockedBy,
  isEpicContent,
  previewContent,
  type ChosenRow
} from './bundleModel'
import { useBundlePreview } from './useBundlePreview'
import './bundle.css'

export interface ImportDialogProps {
  file: string
  onClose: () => void
}

type ApplyPhase = 'idle' | 'applying' | 'done'

interface Outcome {
  statuses: Record<string, string>
  extra: ImportApplyExtra | null
}

/** Previews a bundle against the store, lets the user choose per item, and applies the choice. */
export function ImportDialog({ file, onClose }: ImportDialogProps) {
  const bundle = useBundlePreview(file)
  const [applyPhase, setApplyPhase] = useState<ApplyPhase>('idle')
  const [projectActions, setProjectActions] = useState<Record<string, BundleAction>>({})
  const [integrationActions, setIntegrationActions] = useState<Record<string, BundleAction>>({})
  const [planningReplace, setPlanningReplace] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [partial, setPartial] = useState<ImportPartialFailure | null>(null)
  const [outcome, setOutcome] = useState<Outcome | null>(null)

  // The kind is checked on the raw payload, because an epic preview fails the knowledge narrowing.
  const epicBundle = bundle.data !== null && isEpicContent(previewContent(bundle.data))
  // Replace all would overwrite the local backlogs, which this dialog neither shows nor asks about.
  const backlogBundle = bundle.data !== null && hasBacklogs(previewContent(bundle.data))
  const refused = epicBundle || backlogBundle
  const preview: KnowledgeImportPreviewData | null = useMemo(
    () => (refused ? null : asImportPreviewData(bundle.data)),
    [refused, bundle.data]
  )
  const previewError =
    bundle.error ?? (bundle.phase === 'preview' && !refused && !preview ? 'The bundle could not be previewed' : null)
  const phase = applyPhase === 'idle' ? bundle.phase : applyPhase

  const projectRows: ChosenRow<ImportProjectRow>[] = useMemo(
    () => (preview?.projects ?? []).map((row) => ({ row, action: projectActions[row.id] ?? row.default_action })),
    [preview, projectActions]
  )
  const integrationRows: ChosenRow<ImportIntegrationRow>[] = useMemo(
    () => (preview?.integrations ?? []).map((row) => ({ row, action: integrationActions[row.id] ?? row.default_action })),
    [preview, integrationActions]
  )
  const planningBlocked = (preview?.planning?.blocked_by_runs.length ?? 0) > 0
  // Replace all also replaces planning, so it waits for the planning checkbox the user sees beside it.
  const replaceAllAwaitsPlanning = Boolean(preview?.planning) && !planningReplace
  const replaceAllTitle = planningBlocked
    ? 'A factory run is running, so planning cannot be replaced'
    : replaceAllAwaitsPlanning
      ? 'Check Replace my planning data to replace everything, planning included'
      : undefined

  async function apply(mode: ImportApplyArgs['mode']): Promise<void> {
    setApplyPhase('applying')
    setError(null)
    setPartial(null)
    const secret = preview?.encrypted && bundle.password ? { password: bundle.password } : {}
    const args: ImportApplyArgs =
      mode === 'decisions'
        ? {
            file,
            mode,
            decisions: buildImportDecisions(
              { projects: projectRows, integrations: integrationRows },
              planningReplace && !planningBlocked
            ),
            ...secret
          }
        : { file, mode, ...secret }
    const response = await window.cfab.cli.mutate('import apply', args)
    if (response.ok) {
      setOutcome({ statuses: response.statuses ?? {}, extra: asImportApplyExtra(response.extra) })
      setApplyPhase('done')
      return
    }
    setError(response.message ?? 'The import failed')
    setPartial(asPartialFailure(response.details))
    setApplyPhase('idle')
  }

  const busy = phase === 'loading' || phase === 'applying'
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
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          onClick={() => void apply('replace-all')}
          disabled={busy || !preview || planningBlocked || replaceAllAwaitsPlanning}
          title={replaceAllTitle}
        >
          Replace all
        </button>
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--primary"
          onClick={() => void apply('decisions')}
          disabled={busy || !preview}
        >
          {phase === 'applying' ? 'Applying…' : 'Apply'}
        </button>
      </>
    )

  return (
    <DialogFrame title="Import knowledge" busy={busy} wide onClose={onClose} actions={actions}>
      <div className="cfab-bundle-dialog__muted cfab-bundle-dialog__mono">{file}</div>
      {phase === 'loading' && <div>Reading the bundle…</div>}
      {phase === 'password' && <BundlePasswordForm preview={bundle} />}
      {phase === 'preview' && epicBundle && (
        <div className="cfab-bundle-dialog__warning">
          This is an epic bundle. Import it from the planning board's Import…
        </div>
      )}
      {phase === 'preview' && backlogBundle && (
        <div className="cfab-bundle-dialog__warning">
          This bundle includes backlogs, which cannot be imported here yet. In a terminal, run cfab import on this file with
          --preview to see what it holds, then with --replace-all to replace your knowledge, planning and backlogs.
        </div>
      )}
      {phase === 'done' && outcome ? (
        <ImportOutcome outcome={outcome} />
      ) : (
        preview && (
          <>
            <ProjectTable
              rows={projectRows}
              onChange={(id, action) => setProjectActions((current) => ({ ...current, [id]: action }))}
            />
            <IntegrationTable
              rows={integrationRows}
              projectRows={projectRows}
              onChange={(id, action) => setIntegrationActions((current) => ({ ...current, [id]: action }))}
            />
            {preview.planning && (
              <div className="cfab-bundle-dialog__section">
                <div className="cfab-bundle-dialog__section-title">Planning</div>
                <div>
                  Bundle: {preview.planning.incoming_epics} epics (latest {preview.planning.incoming_latest_updated_at ?? 'unknown'}).
                  This store: {preview.planning.local_epics} epics (latest {preview.planning.local_latest_updated_at ?? 'unknown'}).
                </div>
                {preview.planning.local_only_epics.length > 0 && (
                  <div className="cfab-bundle-dialog__warning">
                    Replacing planning removes these local epics:{' '}
                    {preview.planning.local_only_epics.map((epic) => epic.name || epic.slug).join(', ')}
                  </div>
                )}
                <label className="cfab-bundle-dialog__check">
                  <input
                    type="checkbox"
                    checked={planningReplace && !planningBlocked}
                    disabled={planningBlocked}
                    onChange={(e) => setPlanningReplace(e.target.checked)}
                  />
                  <span>Replace my planning data</span>
                </label>
                {planningBlocked && (
                  <div className="cfab-bundle-dialog__warning">
                    Blocked while these factory runs are running: {preview.planning.blocked_by_runs.join(', ')}
                  </div>
                )}
              </div>
            )}
          </>
        )
      )}
      {(error ?? previewError) && <div className="cfab-bundle-dialog__error">{error ?? previewError}</div>}
      {partial && <PartialFailure partial={partial} />}
    </DialogFrame>
  )
}

function ActionSelect({ value, onChange }: { value: BundleAction; onChange: (action: BundleAction) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value as BundleAction)} aria-label="Replace or skip">
      <option value="replace">Replace</option>
      <option value="skip">Skip</option>
    </select>
  )
}

function ProjectTable({
  rows,
  onChange
}: {
  rows: ChosenRow<ImportProjectRow>[]
  onChange: (id: string, action: BundleAction) => void
}) {
  if (rows.length === 0) return null
  return (
    <table className="cfab-bundle-table">
      <thead>
        <tr>
          <th>Project</th>
          <th>Class</th>
          <th>Incoming</th>
          <th>Local</th>
          <th>Notes</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ row, action }) => (
          <tr key={row.id}>
            <td>
              {row.name} <span className="cfab-bundle-dialog__muted">{row.id}</span>
            </td>
            <td>
              <span className="cfab-bundle-badge">{row.class}</span>
            </td>
            <td>{describeSide(row.incoming)}</td>
            <td>{row.local ? describeSide(row.local) : '—'}</td>
            <td>
              {row.warnings.includes('remote_mismatch') && (
                <div className="cfab-bundle-dialog__warning">Different git remote</div>
              )}
              <div className="cfab-bundle-dialog__muted">
                {row.local_resolution?.exists ? 'resolves locally' : 'not found locally'}
              </div>
            </td>
            <td>
              <ActionSelect value={action} onChange={(next) => onChange(row.id, next)} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function IntegrationTable({
  rows,
  projectRows,
  onChange
}: {
  rows: ChosenRow<ImportIntegrationRow>[]
  projectRows: ChosenRow<ImportProjectRow>[]
  onChange: (id: string, action: BundleAction) => void
}) {
  if (rows.length === 0) return null
  return (
    <table className="cfab-bundle-table">
      <thead>
        <tr>
          <th>Integration</th>
          <th>Class</th>
          <th>Incoming</th>
          <th>Local</th>
          <th>Notes</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ row, action }) => {
          const blocked = integrationBlockedBy(row, projectRows)
          return (
            <tr key={row.id}>
              <td>
                {row.id} <span className="cfab-bundle-dialog__muted">{row.projects.join(', ')}</span>
              </td>
              <td>
                <span className="cfab-bundle-badge">{row.class}</span>
              </td>
              <td>{row.incoming.updated_at ?? row.incoming.documented_at ?? '—'}</td>
              <td>{row.local ? (row.local.updated_at ?? row.local.documented_at ?? '—') : '—'}</td>
              <td>
                {blocked.length > 0 && (
                  <div className="cfab-bundle-dialog__warning">Blocked: needs {blocked.join(', ')}</div>
                )}
              </td>
              <td>
                <ActionSelect value={action} onChange={(next) => onChange(row.id, next)} />
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function describeSide(side: { indexed_at: string | null; git_commit: string | null; branch: string | null }): string {
  const commit = side.git_commit ? side.git_commit.slice(0, 8) : 'no commit'
  return `${side.indexed_at ?? 'never indexed'} · ${commit} · ${side.branch ?? 'no branch'}`
}

function ImportOutcome({ outcome }: { outcome: Outcome }) {
  const { statuses, extra } = outcome
  return (
    <div className="cfab-bundle-dialog__section">
      <div className="cfab-bundle-dialog__section-title">Projects</div>
      <ul className="cfab-bundle-dialog__list">
        {Object.entries(statuses).map(([id, status]) => (
          <li key={id}>
            {id}: {status}
          </li>
        ))}
      </ul>
      {extra && (
        <>
          {Object.keys(extra.integrations).length > 0 && (
            <>
              <div className="cfab-bundle-dialog__section-title">Integrations</div>
              <ul className="cfab-bundle-dialog__list">
                {Object.entries(extra.integrations).map(([id, status]) => (
                  <li key={id}>
                    {id}: {status}
                    {extra.blocked_by[id] && ` (needs ${extra.blocked_by[id].join(', ')})`}
                  </li>
                ))}
              </ul>
            </>
          )}
          <div>Planning: {extra.planning ?? 'not in the bundle'}</div>
          {extra.unresolved_locally.length > 0 && (
            <div className="cfab-bundle-dialog__warning">
              Not found locally (use Locate… on the project): {extra.unresolved_locally.join(', ')}
            </div>
          )}
          {extra.hint && <div className="cfab-bundle-dialog__muted">{extra.hint}</div>}
        </>
      )}
    </div>
  )
}

function PartialFailure({ partial }: { partial: ImportPartialFailure }) {
  const list = (items: string[]): string => (items.length > 0 ? items.join(', ') : 'none')
  return (
    <div className="cfab-bundle-dialog__section">
      <div>
        Applied: projects {list(partial.committed.projects)}; integrations {list(partial.committed.integrations)}; planning{' '}
        {partial.committed.planning ? 'replaced' : 'not replaced'}.
      </div>
      <div className="cfab-bundle-dialog__warning">
        Failed: {partial.failed.kind} {partial.failed.id} — {partial.failed.message}
      </div>
      <div>
        Not applied: projects {list(partial.not_applied.projects)}; integrations {list(partial.not_applied.integrations)};
        planning {partial.not_applied.planning ? 'not replaced' : 'not requested'}.
      </div>
    </div>
  )
}

export default ImportDialog
