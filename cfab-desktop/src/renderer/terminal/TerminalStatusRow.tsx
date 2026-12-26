// TerminalStatusRow (RD d9-terminal-dock R5, component-catalog §7.2; the R4
// staged-hint host). A slim per-terminal row: cwd, the attached EntityChip
// (D:8 -- consumed, never redefined), and a live-ticking uptime; also the
// "press Enter to run" staged-command hint (R4) -- presentation only, the
// mechanics (visible-not-executed, no trailing newline) are entirely D:6's.
import type { SessionInfo } from '../../shared/ipc'
import { EntityChip } from '../components/shared'
import { attachmentToEntityRef } from './attachmentToEntityRef'
import { openEntity } from '../workbench/openEntity'
import { formatDuration, useNowTick } from './uptime'
import './terminal.css'

// `EntityChip`'s `onOpenEntity` binding (handoff D9: "no router, ever" --
// internal Dockview navigation only) now goes straight through the shared
// `openEntity` dispatcher (`workbench/openEntity.ts`) instead of a local
// no-position `addPanel` call. RD d11-planning-panels' own follow-on note
// (recorded post-D:10 execution) flags this file's PREVIOUS local `openEntity`
// as a known carried-over placement bug: a bare `addPanel` with no `position`
// lands the document in whatever GROUP is currently active -- the left
// navigator dock, right after a chip click there -- squeezing `epic-detail`
// to dock width instead of opening it as a center document. Switched here
// because D:11 takes ownership of `epic-detail`'s real implementation this
// same feature; every other entity type this row's chip might carry now
// routes through the shared dispatcher too (rather than degrading to a
// silent no-op for anything but `epic`).

export interface TerminalStatusRowProps {
  session: SessionInfo
}

export function TerminalStatusRow({ session }: TerminalStatusRowProps) {
  const now = useNowTick()
  const entityRef = attachmentToEntityRef(session.attachment)
  const defaultsSave = session.defaultsSave

  return (
    <div className="cfab-terminal-status-row">
      <span className="cfab-terminal-status-row__cwd" title={session.cwd}>
        {session.cwd}
      </span>
      {entityRef && (
        <EntityChip target={entityRef} onOpenEntity={openEntity} className="cfab-terminal-status-row__chip" />
      )}
      <span className="cfab-terminal-status-row__uptime">{formatDuration(session.spawnedAt, now)}</span>
      {session.launchStartup?.state === 'queued-at-launch' && (
        <span className="cfab-terminal-status-row__hint">initial request queued</span>
      )}
      {session.launchStartup?.state === 'delivery-unknown' && (
        <span className="cfab-terminal-status-row__hint">delivery not confirmed — check terminal</span>
      )}
      {defaultsSave?.status === 'failed' && (
        <button
          type="button"
          className="cfab-terminal-status-row__retry"
          title={defaultsSave.message}
          onClick={() => {
            void window.cfab.agentLaunch.retryDefaultsSave({
              launchRequestId: session.launchMetadata!.requestId,
              expectedSettingsRevision: defaultsSave.expectedSettingsRevision
            }).catch((error: unknown) => console.error('[settings] defaults retry failed:', error))
          }}
        >
          Defaults not saved — retry
        </button>
      )}
      {session.launchWarnings?.map((warning) => (
        <span key={warning} className="cfab-terminal-status-row__hint" title={warning}>
          created with warning — check launch details
        </span>
      ))}
    </div>
  )
}

export default TerminalStatusRow
