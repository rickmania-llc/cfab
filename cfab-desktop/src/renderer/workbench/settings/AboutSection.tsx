// The About panel: version details, setup status with Set up now, Repair and Check again, and the prerequisites.
// Its state is SystemInfo from the main process, never the settings form, so it is never dirty.
import { useState } from 'react'
import type { PrerequisiteName, SystemInfo } from '../../../shared/types/system'
import { ConfirmDialog, toast } from '../../components/shared'
import type { SettingsSectionContext } from './sectionRegistry'
import { buildAboutCopyText, cliSourceText, pathCliFlagText, phaseText, prerequisitesChecked, shortCommit } from '../../../shared/aboutText'

const PREREQUISITES: Array<{ name: PrerequisiteName; label: string; without: string }> = [
  { name: 'claude', label: 'Claude Code', without: 'Claude Code sessions cannot start without it.' },
  { name: 'codex', label: 'Codex', without: 'Codex sessions cannot start without it.' },
  { name: 'agy', label: 'Antigravity (agy)', without: 'Antigravity sessions cannot start without it.' },
  { name: 'git', label: 'git', without: 'Code views, diffs and factory runs do not work without it.' },
  { name: 'python3', label: 'python3', without: 'Factory run bookkeeping does not work without it.' }
]

function VersionBlock({ info }: { info: SystemInfo }) {
  const { product, cli } = info
  const flag = pathCliFlagText(info)

  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(buildAboutCopyText(info))
      toast({ message: 'Copied the About details', variant: 'success' })
    } catch {
      toast({ message: 'Could not copy to the clipboard', variant: 'error' })
    }
  }

  return (
    <fieldset className="cfab-settings-dialog__group">
      <legend className="cfab-settings-dialog__label">CFAB Desktop</legend>
      <dl className="cfab-about__rows">
        <dt>Version</dt>
        <dd>{product.version}</dd>
        <dt>Commit</dt>
        <dd title={product.commit ?? undefined}>{shortCommit(product.commit) ?? 'none'}</dd>
        <dt>Build date</dt>
        <dd>{product.builtAt ?? 'none'}</dd>
        <dt>CLI</dt>
        <dd title={cli.executable}>
          {cli.version ?? 'unknown'}, {cliSourceText(info)}
        </dd>
        {flag && (
          <dd className="cfab-about__flag" role="note">
            {flag}
          </dd>
        )}
      </dl>
      <div className="cfab-about__actions">
        <button type="button" className="cfab-dialog__btn" onClick={() => void copy()}>
          Copy
        </button>
      </div>
    </fieldset>
  )
}

function SetupBlock({ info }: { info: SystemInfo }) {
  const [pending, setPending] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const { setup } = info
  const busy = pending || setup.phase === 'checking' || setup.phase === 'running'
  const canSetUp = ['never_set_up', 'held', 'failed', 'unknown'].includes(setup.phase)
  const canRepair = setup.phase === 'drifted'

  async function run(allowInFlight: boolean): Promise<void> {
    setPending(true)
    try {
      const result = await window.cfab.system.runSetup({ allowInFlight })
      if (result.refused) setConfirming(true)
      else if (!result.ok) toast({ message: result.info.setup.message ?? 'Setup failed', variant: 'error' })
      else toast({ message: 'CFAB is set up for this account.', variant: 'success' })
    } finally {
      setPending(false)
    }
  }

  function start(): void {
    if (setup.inFlightRuns.length > 0) setConfirming(true)
    else void run(false)
  }

  async function recheck(): Promise<void> {
    setPending(true)
    try {
      await window.cfab.system.recheck()
    } finally {
      setPending(false)
    }
  }

  const record = setup.record
  return (
    <fieldset className="cfab-settings-dialog__group">
      <legend className="cfab-settings-dialog__label">Setup</legend>
      <p className="cfab-about__status">{phaseText(info)}</p>
      <dl className="cfab-about__rows">
        {record?.deployedAt && (
          <>
            <dt>Last set up</dt>
            <dd>
              {record.deployedAt}
              {record.origin && ` from ${record.origin === 'checkout' ? 'a checkout' : 'a package'}`}
              {shortCommit(record.commit) && ` (${shortCommit(record.commit)})`}
            </dd>
          </>
        )}
        {setup.differences.length > 0 && (
          <>
            <dt>Differences</dt>
            <dd>{setup.differences.length === 1 ? '1 file differs' : `${setup.differences.length} files differ`}</dd>
          </>
        )}
        {setup.blockers.length > 0 && (
          <>
            <dt>Blocked by</dt>
            <dd>{setup.blockers.join('; ')}</dd>
          </>
        )}
        {setup.inFlightRuns.length > 0 && (
          <>
            <dt>Runs in flight</dt>
            <dd>{setup.inFlightRuns.join(', ')}</dd>
          </>
        )}
        {setup.lastRun && (
          <>
            <dt>Last run</dt>
            <dd>
              {setup.lastRun.at} ({setup.lastRun.automatic ? 'at launch' : 'by hand'}):{' '}
              {setup.lastRun.ok
                ? `${setup.lastRun.written} written, ${setup.lastRun.removed} removed`
                : setup.lastRun.message ?? 'failed'}
            </dd>
          </>
        )}
        {setup.message && !setup.lastRun?.message && (
          <>
            <dt>Detail</dt>
            <dd>{setup.message}</dd>
          </>
        )}
      </dl>
      <div className="cfab-about__actions">
        {canSetUp && (
          <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={busy} onClick={start}>
            Set up now
          </button>
        )}
        {canRepair && (
          <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={busy} onClick={start}>
            Repair
          </button>
        )}
        <button type="button" className="cfab-dialog__btn" disabled={busy} onClick={() => void recheck()}>
          Check again
        </button>
      </div>
      <ConfirmDialog
        title="Factory runs are in flight"
        message={`Setup replaces deployed files while these runs are in flight: ${setup.inFlightRuns.join(', ')}. Set up anyway?`}
        confirmLabel="Set up anyway"
        isOpen={confirming}
        isPending={pending}
        variant="default"
        onConfirm={() => {
          setConfirming(false)
          void run(true)
        }}
        onClose={() => setConfirming(false)}
      />
    </fieldset>
  )
}

function PrerequisitesBlock({ info }: { info: SystemInfo }) {
  const checked = prerequisitesChecked(info)
  return (
    <fieldset className="cfab-settings-dialog__group">
      <legend className="cfab-settings-dialog__label">Prerequisites</legend>
      <dl className="cfab-about__rows">
        {PREREQUISITES.map(({ name, label, without }) => {
          const entry = info.prerequisites[name]
          return (
            <div key={name} className="cfab-about__row">
              <dt>{label}</dt>
              <dd>
                {!checked ? 'Not checked' : entry.present ? entry.path ?? 'present' : `Missing. ${without}`}
              </dd>
            </div>
          )
        })}
      </dl>
    </fieldset>
  )
}

export function AboutSection({ system }: SettingsSectionContext) {
  if (!system) {
    return <div className="cfab-settings-dialog__section">Loading…</div>
  }
  return (
    <div className="cfab-settings-dialog__section">
      {system.attention.length > 0 && (
        <div className="cfab-settings-dialog__warning" role="status">
          {system.attention.join(' ')}
        </div>
      )}
      <VersionBlock info={system} />
      <SetupBlock info={system} />
      <PrerequisitesBlock info={system} />
    </div>
  )
}
