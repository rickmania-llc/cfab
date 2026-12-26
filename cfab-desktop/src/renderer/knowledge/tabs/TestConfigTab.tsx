// The project's test configuration, edited from the CLI's own view of the file: its state, base token and
// testing summary come from `show test-config`, and a malformed or invalid file is shown, never overwritten.
import { useState } from 'react'
import { AlertTriangle, Loader2, Save } from 'lucide-react'
import type { TestConfig, TestConfigView } from '../../../shared/types/knowledge'
import { ConfirmDialog, EmptyState, toastCliError, toastCliSuccess } from '../../components/shared'
import { cx } from '../../components/shared/classNames'
import { CliCommandError, toCliToast } from '../../cliError'
import { useTestConfigView, useUpdateTestConfig } from '../hooks/useKnowledge'
import {
  asCheck,
  buildSavePayload,
  CHECK_LABELS,
  cloneDraft,
  emptyConfig,
  patchCheck as patchDraftCheck,
  refusalTarget,
  trackPlaceholders,
  type CheckKey,
  type CheckReading,
  type RefusalTarget
} from './testConfigModel'
import { ListedFilesEditor } from './ListedFilesEditor'
import { TracksEditor } from './TracksEditor'
import './testConfigTab.css'

const CHECK_GROUPS: ReadonlyArray<{ title: string; description: string; muted?: boolean; checks: readonly CheckKey[] }> = [
  {
    title: 'Code checks',
    description: 'Execute, QC, triage and the testing-phase fixer run these.',
    checks: ['lint', 'type_check', 'unit_tests']
  },
  {
    title: 'Testing phase',
    description: 'Deploys and runs the manual test plan on a track.',
    checks: ['deploy', 'e2e']
  },
  {
    title: 'Not read by the factory today',
    description: 'The file must still carry these keys.',
    muted: true,
    checks: ['smoke_test', 'manual']
  }
]

const STATE_LABELS: Record<string, string> = {
  configured: 'configured',
  not_configured: 'not configured',
  missing: 'missing'
}

const INSTRUCTIONS_PLACEHOLDER =
  'Leave blank to let the agent auto-discover from package.json / pyproject.toml. Or describe how to run this check.'

interface Draft {
  projectId: string
  config: TestConfig
  /** The base token of the view the draft was taken from; a missing file's is `none`. */
  baseToken: string
}

export interface TestConfigTabProps {
  projectId: string
}

function startingConfig(view: TestConfigView): TestConfig {
  return view.state === 'missing' || !view.config ? emptyConfig() : cloneDraft(view.config)
}

export function TestConfigTab({ projectId }: TestConfigTabProps) {
  const { data: view, isLoading } = useTestConfigView(projectId)
  const { updateTestConfig, isPending } = useUpdateTestConfig()
  const [draftState, setDraftState] = useState<Draft | null>(null)
  const [refusal, setRefusal] = useState<{ projectId: string; target: RefusalTarget } | null>(null)
  const [staleOpen, setStaleOpen] = useState(false)
  const [lastSave, setLastSave] = useState<{ projectId: string; before: string; after: string; config: TestConfig } | null>(
    null
  )
  const draft = draftState?.projectId === projectId ? draftState : null
  const highlight = refusal?.projectId === projectId ? refusal.target : null

  if (isLoading && !view) {
    return (
      <div className="cfab-test-config__loading">
        <Loader2 size={16} className="cfab-select-list__status-icon--spin" aria-hidden="true" />
        Loading test configuration...
      </div>
    )
  }

  if (!view || view.state === 'unavailable') {
    return (
      <EmptyState
        icon={AlertTriangle}
        message="The test configuration could not be read"
        hint={view?.error ?? 'The cfab CLI did not answer.'}
      />
    )
  }

  if (view.state === 'invalid') {
    return (
      <div className="cfab-test-config">
        <h2 className="cfab-test-config__title">Test Configuration</h2>
        <div className="cfab-test-config__invalid" role="alert">
          <div className="cfab-test-config__invalid-title">
            <AlertTriangle size={14} /> test-config.json is not valid
          </div>
          <pre className="cfab-test-config__invalid-error">{view.error ?? 'The file could not be parsed.'}</pre>
          <p>
            Fix the file by hand, then check it with <code>cfab show test-config {projectId}</code>. It is shown read-only
            here and cannot be saved until it parses.
          </p>
        </div>
      </div>
    )
  }

  const viewToken = view.token ?? 'none'
  // Until the view catches up with our own save, what that save wrote, and the token it returned, are the file.
  const saved = lastSave?.projectId === projectId && lastSave.before === viewToken ? lastSave : null
  const freshToken = saved ? saved.after : viewToken
  const config = draft?.config ?? (saved ? cloneDraft(saved.config) : startingConfig(view))
  const baseToken = draft?.baseToken ?? freshToken

  function patchCheck(key: CheckKey, patch: { enabled?: boolean; instructions?: string }): void {
    setDraftState({ projectId, config: patchDraftCheck(config, key, patch), baseToken })
  }

  // A refusal keeps the draft and outlines the field the CLI named, so the user can fix it in place.
  async function handleSave(): Promise<void> {
    const savedDraft = draft
    const payload = buildSavePayload(config)
    try {
      const { token } = await updateTestConfig(projectId, payload, baseToken)
      setLastSave(token ? { projectId, before: viewToken, after: token, config: payload } : null)
      // Edits typed while the write ran are kept, now based on the file this save wrote.
      setDraftState((current) => {
        if (current === savedDraft) return null
        return current && token && current.projectId === projectId ? { ...current, baseToken: token } : current
      })
      setRefusal(null)
      toastCliSuccess('Test configuration saved')
    } catch (err) {
      if (err instanceof CliCommandError && err.details?.reason === 'stale_base_token') {
        setStaleOpen(true)
        return
      }
      const target = err instanceof CliCommandError ? refusalTarget(err.details) : null
      setRefusal(target ? { projectId, target } : null)
      toastCliError(toCliToast(err))
    }
  }

  return (
    <div className="cfab-test-config">
      <h2 className="cfab-test-config__title">Test Configuration</h2>
      <StateLine view={view} />
      <p className="cfab-test-config__intro">
        Configure which quality checks factory runs execute for this project, and how to run them.
      </p>
      {draft && draft.baseToken !== freshToken && (
        <div className="cfab-test-config__changed" role="status">
          <AlertTriangle size={13} /> Changed on disk since you started editing.
          <button
            type="button"
            className="cfab-test-config__changed-reload"
            onClick={() => {
              setDraftState(null)
              setRefusal(null)
            }}
          >
            Reload from disk
          </button>
        </div>
      )}
      {view.state === 'missing' && (
        <p className="cfab-test-config__notice">
          This project has no test-config.json yet. Saving creates it from the settings below.
        </p>
      )}

      {CHECK_GROUPS.map((group) => (
        <CheckGroup
          key={group.title}
          title={group.title}
          description={group.description}
          muted={group.muted}
          checks={group.checks}
          config={config}
          highlight={highlight}
          onPatch={patchCheck}
        />
      ))}

      <TracksEditor
        projectId={projectId}
        config={config}
        highlight={highlight}
        onChange={(next) => setDraftState({ projectId, config: next, baseToken })}
      />

      <ListedFilesEditor
        config={config}
        highlight={highlight}
        onChange={(next) => setDraftState({ projectId, config: next, baseToken })}
      />

      <ConfirmDialog
        isOpen={staleOpen}
        isPending={false}
        title="The file changed on disk since you started editing"
        message="Reload from disk to drop your edits and see the file as it is now, or keep editing: saving stays refused until you reload."
        confirmLabel="Reload from disk"
        cancelLabel="Keep editing"
        variant="default"
        onConfirm={() => {
          setStaleOpen(false)
          setDraftState(null)
          setRefusal(null)
        }}
        onClose={() => setStaleOpen(false)}
      />

      <div className="cfab-test-config__save-bar">
        <button type="button" className="cfab-test-config__save" disabled={isPending} onClick={() => void handleSave()}>
          {isPending ? <Loader2 size={13} className="cfab-select-list__status-icon--spin" /> : <Save size={13} />}
          {isPending ? 'Saving...' : 'Save'}
        </button>
      </div>
    </div>
  )
}

// Every word here comes from the CLI's state and testing summary; nothing is derived in the desktop.
function StateLine({ view }: { view: TestConfigView }) {
  const testing = view.testing
  const tracks = testing?.tracks?.map((track) => track.label || track.id).filter(Boolean) ?? []
  const sentence = !testing
    ? null
    : testing.applies
      ? `Runs can be tested on: ${tracks.length > 0 ? tracks.join(', ') : 'none'}`
      : testing.reason && testing.verdict
        ? `${testing.reason}: the test verdict will be ${testing.verdict}`
        : null
  const autoDiscovered = view.state === 'missing' || view.state === 'not_configured'
  return (
    <div className="cfab-test-config__state">
      <span className={cx('cfab-mini-badge', view.state === 'configured' ? 'cfab-mini-badge--success' : 'cfab-mini-badge--neutral')}>
        {STATE_LABELS[view.state] ?? view.state}
      </span>
      {sentence && <span>{sentence}</span>}
      {autoDiscovered && <span className="cfab-test-config__state-note">lint, type check and unit tests are auto-discovered</span>}
    </div>
  )
}

function checkWarning(reading: CheckReading): string | null {
  if (reading.state === 'missing') return 'Missing from the file: it is saved as off with no instructions.'
  if (reading.state === 'invalid') return 'Not a valid check: it is replaced with the values shown here when you save.'
  return null
}

function CheckGroup({
  title,
  description,
  muted,
  checks,
  config,
  highlight,
  onPatch
}: {
  title: string
  description: string
  muted?: boolean
  checks: readonly CheckKey[]
  config: TestConfig
  highlight: RefusalTarget | null
  onPatch: (key: CheckKey, patch: { enabled?: boolean; instructions?: string }) => void
}) {
  return (
    <div className="cfab-test-config__group">
      <div className={cx('cfab-test-config__group-header', muted && 'cfab-test-config__group-header--muted')}>
        <span className="cfab-test-config__group-title">{title}</span>
        <span className="cfab-test-config__group-description">{description}</span>
      </div>
      <div className="cfab-test-config__checks">
        {checks.map((key) => {
          const check = asCheck(config[key])
          const warning = checkWarning(check)
          const toggleId = `cfab-test-config-${key}`
          const refused = highlight?.key === key
          const showInstructions = check.enabled || check.instructions.length > 0
          const placeholders = key === 'deploy' || key === 'e2e' ? trackPlaceholders(config) : []
          return (
            <div
              key={key}
              className={cx(
                'cfab-test-config__check',
                warning && 'cfab-test-config__check--warning',
                refused && !highlight?.field && 'cfab-test-config__refused'
              )}
            >
              <div className="cfab-test-config__check-row">
                <label htmlFor={toggleId} className="cfab-test-config__check-label">
                  {CHECK_LABELS[key]}
                </label>
                <button
                  id={toggleId}
                  type="button"
                  role="switch"
                  aria-checked={check.enabled}
                  className={cx(
                    'cfab-test-config__toggle',
                    check.enabled && 'cfab-test-config__toggle--on',
                    refused && highlight?.field === 'enabled' && 'cfab-test-config__refused'
                  )}
                  onClick={() => onPatch(key, { enabled: !check.enabled })}
                >
                  <span className="cfab-test-config__toggle-knob" />
                </button>
              </div>
              {warning && (
                <p className="cfab-test-config__warning">
                  <AlertTriangle size={12} /> {warning}
                </p>
              )}
              {showInstructions && (
                <textarea
                  rows={3}
                  className={cx(
                    'cfab-test-config__instructions',
                    refused && highlight?.field === 'instructions' && 'cfab-test-config__refused'
                  )}
                  placeholder={INSTRUCTIONS_PLACEHOLDER}
                  value={check.instructions}
                  onChange={(event) => onPatch(key, { instructions: event.target.value })}
                />
              )}
              {showInstructions && placeholders.length > 0 && (
                <ul className="cfab-test-config__placeholders">
                  {placeholders.map((track) => (
                    <li key={track.label}>
                      <span className="cfab-test-config__placeholders-track">{track.label}:</span>{' '}
                      {track.names.length > 0 ? track.names.map((name) => `{${name}}`).join(' ') : 'no values'}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default TestConfigTab
