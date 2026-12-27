// The kill-confirm dialog of every session surface. A list-owning component holds one instance and renders its
// `dialog`, rather than one per row or tile.
import { useCallback, useState, type ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { ConfirmDialog } from '../components/shared'
import { useKillTerminalSession } from '../hooks/useTerminal'
import { sessionLabel } from './sessionLabel'

export const KILL_SESSION_MESSAGE = 'The running process will be terminated immediately.'

export function killSessionTitle(session: SessionInfo): string {
  return `Kill session ${sessionLabel(session)}?`
}

export interface KillSessionConfirmOptions {
  /** Runs after a confirmed kill, for the surface's own teardown (close the drawer or the zoom). */
  onKilled?: (id: string) => void
}

export interface KillSessionConfirmResult {
  requestKill: (session: SessionInfo) => void
  dialog: ReactNode
  isPending: boolean
  /** Unlike `isPending`, stays true after a rejected kill; for surfaces that handle keys ahead of the dialog. */
  isOpen: boolean
  /** For a surface that stands in for the dialog's Escape handling; a no-op while a kill is in flight. */
  dismiss: () => void
}

/** Strips the wrapper Electron puts around an `invoke` rejection, leaving the message main wrote. */
function killErrorMessage(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err)
  return raw.replace(/^Error invoking remote method '[^']*':\s*/, '').replace(/^Error:\s*/, '')
}

export function useKillSessionConfirm(options: KillSessionConfirmOptions = {}): KillSessionConfirmResult {
  const [target, setTarget] = useState<SessionInfo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { kill, isPending } = useKillTerminalSession()

  // A rejected kill keeps the dialog open and says why; main rejects when the process outlives both signals.
  async function handleConfirm(): Promise<void> {
    if (!target) return
    const { id } = target
    setError(null)
    try {
      await kill(id)
    } catch (err) {
      console.error('[terminal] kill failed:', err)
      setError(killErrorMessage(err))
      return
    }
    setTarget(null)
    options.onKilled?.(id)
  }

  const dismiss = useCallback((): void => {
    if (isPending) return
    setTarget(null)
    setError(null)
  }, [isPending])

  const dialog = (
    <ConfirmDialog
      isOpen={target !== null}
      isPending={isPending}
      title={target ? killSessionTitle(target) : ''}
      message={
        <>
          {KILL_SESSION_MESSAGE}
          {error !== null && (
            <div className="cfab-dialog__error" role="alert">
              {error}
            </div>
          )}
        </>
      }
      confirmLabel="Kill"
      variant="destructive"
      onConfirm={() => void handleConfirm()}
      onClose={dismiss}
    />
  )

  return {
    requestKill: (session) => {
      setError(null)
      setTarget(session)
    },
    dialog,
    isPending,
    isOpen: target !== null,
    dismiss
  }
}
