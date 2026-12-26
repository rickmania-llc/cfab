import { useState } from 'react'
import type { EpicImportApplyExtra, EpicImportItemRow, EpicImportPreviewData } from '../../../shared/types/bundle'
import { BundlePasswordForm } from '../../knowledge/bundle/BundlePasswordForm'
import { DialogFrame } from '../../knowledge/bundle/DialogFrame'
import {
  asEpicImportApplyExtra,
  asEpicImportPreviewData,
  isEpicContent,
  previewContent
} from '../../knowledge/bundle/bundleModel'
import { useBundlePreview } from '../../knowledge/bundle/useBundlePreview'
import '../../knowledge/bundle/bundle.css'

export interface EpicImportDialogProps {
  file: string
  onClose: () => void
}

type ApplyPhase = 'idle' | 'applying' | 'done'

interface Outcome {
  statuses: Record<string, string>
  extra: EpicImportApplyExtra | null
}

/** Previews an epic bundle against the store and applies it with --replace-all; routing reads the raw payload, before the epic narrowing could reject a knowledge preview. */
export function EpicImportDialog({ file, onClose }: EpicImportDialogProps) {
  const bundle = useBundlePreview(file)
  const [applyPhase, setApplyPhase] = useState<ApplyPhase>('idle')
  const [error, setError] = useState<string | null>(null)
  const [alreadyApplied, setAlreadyApplied] = useState(false)
  const [outcome, setOutcome] = useState<Outcome | null>(null)

  const otherKind = bundle.data !== null && !isEpicContent(previewContent(bundle.data))
  const preview = otherKind ? null : asEpicImportPreviewData(bundle.data)
  const previewError =
    bundle.error ?? (bundle.phase === 'preview' && !otherKind && !preview ? 'The bundle could not be previewed' : null)
  const phase = applyPhase === 'idle' ? bundle.phase : applyPhase
  const blocked = (preview?.blocked_by_runs.length ?? 0) > 0
  const busy = phase === 'loading' || phase === 'applying'

  async function apply(): Promise<void> {
    setApplyPhase('applying')
    setError(null)
    setAlreadyApplied(false)
    const secret = preview?.encrypted && bundle.password ? { password: bundle.password } : {}
    const response = await window.cfab.cli.mutate('import apply', { file, mode: 'replace-all', ...secret })
    if (response.ok) {
      setOutcome({ statuses: response.statuses ?? {}, extra: asEpicImportApplyExtra(response.extra) })
      setApplyPhase('done')
      return
    }
    setError(response.message ?? 'The import failed')
    setAlreadyApplied(response.details?.committed === true)
    setApplyPhase('idle')
  }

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
        {!otherKind && (
          <button
            type="button"
            className="cfab-dialog__btn cfab-dialog__btn--primary"
            onClick={() => void apply()}
            disabled={busy || !preview || blocked}
            title={blocked ? 'A factory run is running on a bundled feature' : undefined}
          >
            {phase === 'applying' ? 'Importing…' : 'Import'}
          </button>
        )}
      </>
    )

  return (
    <DialogFrame title="Import epic" busy={busy} wide onClose={onClose} actions={actions}>
      <div className="cfab-bundle-dialog__muted cfab-bundle-dialog__mono">{file}</div>
      {phase === 'loading' && <div>Reading the bundle…</div>}
      {phase === 'password' && <BundlePasswordForm preview={bundle} />}
      {phase === 'preview' && otherKind && (
        <div className="cfab-bundle-dialog__warning">
          This is a knowledge bundle. Import it from the knowledge navigator's Import…
        </div>
      )}
      {phase === 'done' && outcome ? (
        <EpicImportOutcome outcome={outcome} slug={preview?.epic.slug ?? ''} />
      ) : (
        preview && <EpicPreview preview={preview} />
      )}
      {(error ?? previewError) && <div className="cfab-bundle-dialog__error">{error ?? previewError}</div>}
      {alreadyApplied && (
        <div className="cfab-bundle-dialog__warning">
          Already applied: the epic is in place, but a later step failed.
        </div>
      )}
    </DialogFrame>
  )
}

function EpicPreview({ preview }: { preview: EpicImportPreviewData }) {
  const { epic } = preview
  const localName = epic.local?.name ?? epic.slug
  const archived = epic.local?.status === 'archived' ? ' (archived)' : ''
  return (
    <>
      <div className="cfab-bundle-dialog__section">
        {epic.action === 'create'
          ? `New epic ${epic.name} will be created${archived}`
          : `Into existing epic ${localName}; its name, description and status are kept${archived}`}
      </div>
      <ItemTable
        title="Feature"
        rows={preview.features}
        notes={(slug) => {
          const row = preview.features.find((f) => f.slug === slug)
          return row && row.blocked_by_runs.length > 0 ? `Blocked by running ${row.blocked_by_runs.join(', ')}` : null
        }}
      />
      <ItemTable
        title="Quest"
        rows={preview.quests}
        notes={(slug) => {
          const row = preview.quests.find((q) => q.slug === slug)
          return row && row.local_referenced_by.length > 0 ? `also used by ${row.local_referenced_by.join(', ')}` : null
        }}
      />
      {preview.blocked_by_runs.length > 0 && (
        <div className="cfab-bundle-dialog__section">
          <div className="cfab-bundle-dialog__warning">
            Import is blocked while a factory run is running on a bundled feature:{' '}
            {preview.blocked_by_runs.map((b) => `${b.feature} (${b.run_id})`).join(', ')}.
          </div>
          {preview.blocked_by_runs.map((b) => (
            <div key={b.run_id} className="cfab-bundle-dialog__muted">
              A stale record is cleared with <span className="cfab-bundle-dialog__mono">cfab run cancel {b.run_id}</span>
            </div>
          ))}
        </div>
      )}
    </>
  )
}

function ItemTable({
  title,
  rows,
  notes
}: {
  title: string
  rows: EpicImportItemRow[]
  notes: (slug: string) => string | null
}) {
  if (rows.length === 0) return null
  return (
    <table className="cfab-bundle-table">
      <thead>
        <tr>
          <th>{title}</th>
          <th>Action</th>
          <th>Status</th>
          <th>Incoming</th>
          <th>Local</th>
          <th>Notes</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const note = notes(row.slug)
          return (
            <tr key={row.slug}>
              <td>
                {row.name} <span className="cfab-bundle-dialog__muted">{row.slug}</span>
              </td>
              <td>
                <span className="cfab-bundle-badge">{row.action}</span>
              </td>
              <td>{row.status}</td>
              <td>{row.incoming_updated_at ?? '—'}</td>
              <td>{row.local_updated_at ?? '—'}</td>
              <td>
                {row.local_newer && <div className="cfab-bundle-dialog__warning">local copy is newer</div>}
                {note && <div className="cfab-bundle-dialog__muted">{note}</div>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function EpicImportOutcome({ outcome, slug }: { outcome: Outcome; slug: string }) {
  const { statuses, extra } = outcome
  const status = statuses[slug] ?? Object.values(statuses)[0]
  const describe = (items: Record<string, string>): string =>
    Object.entries(items)
      .map(([item, action]) => `${item} ${action}`)
      .join(', ') || 'none'
  return (
    <div className="cfab-bundle-dialog__section">
      <div className="cfab-bundle-dialog__section-title">{status === 'created' ? 'Created' : 'Updated'}</div>
      {extra && (
        <>
          <div>Features: {describe(extra.features)}</div>
          <div>Quests: {describe(extra.quests)}</div>
          {extra.local_features_updated.length > 0 && (
            <div>Local features updated: {extra.local_features_updated.join(', ')}</div>
          )}
          {extra.back_refs_removed.length > 0 && (
            <div>
              Back-references removed:{' '}
              {extra.back_refs_removed.map((ref) => `${ref.feature} from ${ref.quest}`).join(', ')}
            </div>
          )}
          {extra.warnings.map((warning) => (
            <div key={warning} className="cfab-bundle-dialog__warning">
              {warning}
            </div>
          ))}
          {extra.hint && <div className="cfab-bundle-dialog__muted">{extra.hint}</div>}
        </>
      )}
    </div>
  )
}

export default EpicImportDialog
