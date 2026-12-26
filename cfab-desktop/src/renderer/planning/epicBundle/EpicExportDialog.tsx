import { useMemo, useState } from 'react'
import type { EpicExportData } from '../../../shared/types/bundle'
import type { EpicSelectionData, EpicSummary } from '../../../shared/types/planning'
import { StatusBadge } from '../../components/shared'
import { DialogFrame } from '../../knowledge/bundle/DialogFrame'
import { PasswordOnce } from '../../knowledge/bundle/PasswordOnce'
import { ZIP_FILTERS, asEpicExportData, defaultEpicExportFileName, formatBytes } from '../../knowledge/bundle/bundleModel'
import { useEpicExportData } from '../hooks/usePlanning'
import { epicSelection } from './epicSelection'
import '../../knowledge/bundle/bundle.css'

export interface EpicExportDialogProps {
  epic: EpicSummary
  onClose: () => void
}

type Phase = 'form' | 'running' | 'done'

function toggled(set: ReadonlySet<string>, slug: string): Set<string> {
  const next = new Set(set)
  if (next.has(slug)) next.delete(slug)
  else next.add(slug)
  return next
}

/** Picks features and quests of one epic, saves them through `cfab export --epic`, and summarises the bundle. */
export function EpicExportDialog({ epic, onClose }: EpicExportDialogProps) {
  const { data } = useEpicExportData(epic.slug)
  const [features, setFeatures] = useState<Set<string>>(() => new Set())
  const [quests, setQuests] = useState<Set<string>>(() => new Set())
  const [encrypt, setEncrypt] = useState(false)
  const [phase, setPhase] = useState<Phase>('form')
  const [result, setResult] = useState<EpicExportData | null>(null)
  const [error, setError] = useState<string | null>(null)

  const selection = useMemo(() => (data ? epicSelection(data, features, quests) : null), [data, features, quests])
  const nameOf = useMemo(() => new Map((data?.features ?? []).map((f) => [f.slug, f.name])), [data])
  const busy = phase === 'running'
  const canExport =
    phase === 'form' && selection !== null && selection.missingQuests.length === 0 && (features.size > 0 || quests.size > 0)

  async function handleExport(selected: EpicSelectionData): Promise<void> {
    const out = await window.cfab.cli.pickSaveFile({
      title: 'Export epic bundle',
      defaultPath: defaultEpicExportFileName(epic.slug),
      filters: ZIP_FILTERS
    })
    if (!out) return
    setPhase('running')
    setError(null)
    const response = await window.cfab.cli.mutate('export', {
      kind: 'epic',
      epic: epic.slug,
      features: selected.features.map((f) => f.slug).filter((slug) => features.has(slug)),
      quests: selected.quests.map((q) => q.slug).filter((slug) => quests.has(slug)),
      out,
      encrypt
    })
    const exported = response.ok ? asEpicExportData(response.data) : null
    if (exported) {
      setResult(exported)
      setPhase('done')
      return
    }
    setError(response.ok ? 'The export finished but its summary could not be read' : (response.message ?? 'Export failed'))
    setPhase('form')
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
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--primary"
          onClick={() => data && void handleExport(data)}
          disabled={!canExport}
        >
          {busy ? 'Exporting…' : 'Export'}
        </button>
      </>
    )

  return (
    <DialogFrame title={`Export epic ${epic.name}`} busy={busy} onClose={onClose} actions={actions}>
      {phase === 'done' && result ? (
        <EpicExportSummary result={result} />
      ) : !data || !selection ? (
        <div className="cfab-bundle-dialog__muted">Loading the epic…</div>
      ) : (
        <>
          <div className="cfab-bundle-dialog__section">
            <div className="cfab-bundle-dialog__section-title">
              Features{' '}
              <button
                type="button"
                className="cfab-dialog__btn cfab-dialog__btn--secondary"
                onClick={() => setFeatures(new Set(data.features.map((f) => f.slug)))}
              >
                Select all
              </button>
            </div>
            {data.features.length === 0 && <div className="cfab-bundle-dialog__muted">This epic has no features.</div>}
            <ul className="cfab-bundle-dialog__list">
              {data.features.map((feature) => (
                <li key={feature.slug}>
                  <label className="cfab-bundle-dialog__check">
                    <input
                      type="checkbox"
                      checked={features.has(feature.slug)}
                      onChange={() => setFeatures((current) => toggled(current, feature.slug))}
                    />
                    <span>{feature.name}</span>
                    <StatusBadge status={feature.status} type="feature" />
                  </label>
                  {(selection.unselectedDependencies.get(feature.slug) ?? []).map((dependency) => (
                    <div key={dependency} className="cfab-bundle-dialog__muted">
                      depends on {nameOf.get(dependency) ?? dependency} (not selected)
                    </div>
                  ))}
                </li>
              ))}
            </ul>
          </div>
          <div className="cfab-bundle-dialog__section">
            <div className="cfab-bundle-dialog__section-title">Quests</div>
            {data.quests.length === 0 && <div className="cfab-bundle-dialog__muted">This epic has no quests.</div>}
            <ul className="cfab-bundle-dialog__list">
              {data.quests.map((quest) => {
                const requiredBy = selection.locked.get(quest.slug)
                return (
                  <li key={quest.slug}>
                    <label className="cfab-bundle-dialog__check">
                      <input
                        type="checkbox"
                        checked={requiredBy !== undefined || quests.has(quest.slug)}
                        disabled={requiredBy !== undefined}
                        onChange={() => setQuests((current) => toggled(current, quest.slug))}
                      />
                      <span>{quest.name}</span>
                      {requiredBy && (
                        <span className="cfab-bundle-dialog__muted">
                          required by {requiredBy.map((slug) => nameOf.get(slug) ?? slug).join(', ')}
                        </span>
                      )}
                    </label>
                  </li>
                )
              })}
            </ul>
          </div>
          <label className="cfab-bundle-dialog__check">
            <input type="checkbox" checked={encrypt} onChange={(e) => setEncrypt(e.target.checked)} />
            <span>Encrypt with a password</span>
          </label>
          {selection.missingQuests.map((missing) => (
            <div key={missing.feature} className="cfab-bundle-dialog__error">
              {nameOf.get(missing.feature) ?? missing.feature} needs {missing.quests.join(', ')}, which this epic does not
              hold, so it cannot be exported.
            </div>
          ))}
          {error && <div className="cfab-bundle-dialog__error">{error}</div>}
        </>
      )}
    </DialogFrame>
  )
}

function EpicExportSummary({ result }: { result: EpicExportData }) {
  const added = new Set(result.quests_added)
  return (
    <div className="cfab-bundle-dialog__section">
      {result.encrypted && result.password && <PasswordOnce password={result.password} />}
      <div>
        Saved <span className="cfab-bundle-dialog__mono">{result.out}</span> ({formatBytes(result.bytes_uncompressed)}{' '}
        uncompressed).
      </div>
      <div>Features: {result.features.map((f) => `${f.slug} (${f.files} files)`).join(', ') || 'none'}</div>
      <div>
        Quests:{' '}
        {result.quests.map((q) => `${q.slug} (${q.files} files)${added.has(q.slug) ? ' added' : ''}`).join(', ') || 'none'}
      </div>
      {result.depends_on_not_selected.map((note) => (
        <div key={note.feature} className="cfab-bundle-dialog__muted">
          {note.feature} depends on {note.depends_on.join(', ')} (not exported)
        </div>
      ))}
      {result.warnings.map((warning) => (
        <div key={warning} className="cfab-bundle-dialog__warning">
          {warning}
        </div>
      ))}
    </div>
  )
}

export default EpicExportDialog
