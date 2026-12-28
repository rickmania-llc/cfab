import type { SessionInfo } from '../../shared/ipc'
import { useNowTick } from './uptime'
import { useViewState } from './viewStore'
import { longDuration, shortPath, sizeText } from '../../shared/bots/botText'
import './terminal.css'

export interface TerminalStatusRowProps {
  session: SessionInfo
}

export function TerminalStatusRow({ session }: TerminalStatusRowProps) {
  const now = useNowTick()
  const { size } = useViewState(session.id)
  const defaultsSave = session.defaultsSave

  return (
    <div className="cfab-terminal-status-row">
      <span className="cfab-terminal-status-row__cwd" title={session.cwd}>
        {shortPath(session.cwd, window.cfab.home)}
      </span>
      <span className="cfab-terminal-status-row__uptime">{longDuration(now - session.spawnedAt)}</span>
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
      {size && (
        <span className="cfab-terminal-status-row__size">{sizeText(size.cols, size.rows, session.openElsewhere > 0)}</span>
      )}
    </div>
  )
}

export default TerminalStatusRow
