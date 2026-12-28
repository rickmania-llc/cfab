import { RotateCcw } from 'lucide-react'
import { CONVERSATION_UNKNOWN } from '../../shared/bots/botText'
import type { SessionInfo } from '../../shared/ipc'
import { useReopen } from './useReopen'

/** Below the last picture of a bot that a helper held. */
export function ReopenBar({ session }: { session: SessionInfo }) {
  const { reopen, isPending, reasons } = useReopen()
  return (
    <div className="cfab-terminal-exited-bar cfab-reopen-bar" role="status">
      <span>{reasons[session.id] ?? (session.canReopen ? 'The conversation is kept.' : CONVERSATION_UNKNOWN)}</span>
      {session.canReopen && (
        <button type="button" className="cfab-terminal-exited-bar__btn" disabled={isPending} onClick={() => void reopen([session.id])}>
          <RotateCcw size={12} /> Reopen
        </button>
      )}
    </div>
  )
}
