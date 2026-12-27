import type { SessionInfo } from '../../shared/ipc'
import { EntityChip } from '../components/shared'
import { attachmentToEntityRef } from './attachmentToEntityRef'
import { openEntity } from '../workbench/openEntity'
import { formatDuration, useNowTick } from './uptime'
import './terminal.css'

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
