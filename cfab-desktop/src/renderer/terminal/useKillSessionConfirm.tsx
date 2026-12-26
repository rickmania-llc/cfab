// The one kill-confirm dialog every session surface shares (navigator,
// drawer, Command Center tiles and zoom, pop-out). The wording lives here
// and nowhere else; each list-owning component holds one instance and
// renders its `dialog`, so there is never a per-row or per-tile dialog.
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
  /** Runs after a confirmed kill resolves -- the surface's own view teardown (close the drawer, close the zoom). */
  onKilled?: (id: string) => void
}

export interface KillSessionConfirmResult {
  requestKill: (session: SessionInfo) => void
  dialog: ReactNode
  isPending: boolean
  /** True while the dialog is on screen. A surface whose own key handling runs ahead of `ConfirmDialog`'s needs this, not `isPending`: a rejected kill leaves the dialog open with `isPending` already back to `false`. */
  isOpen: boolean
  /** Closes the dialog from outside, for a surface that has to stand in for `ConfirmDialog`'s own Escape handling. No-op while a kill is in flight, mirroring the dialog's guard. */
  dismiss: () => void
}

/** Electron re-throws an `invoke` rejection as `Error invoking remote method '<channel>': Error: <message>`; the dialog wants the sentence main wrote, not the transport around it. */
function killErrorMessage(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err)
  return raw.replace(/^Error invoking remote method '[^']*':\s*/, '').replace(/^Error:\s*/, '')
}

export function useKillSessionConfirm(options: KillSessionConfirmOptions = {}): KillSessionConfirmResult {
  const [target, setTarget] = useState<SessionInfo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { kill, isPending } = useKillTerminalSession()

  // A rejected kill keeps the dialog open rather than clearing it under the user -- and now says why: main rejects a
  // kill whose process outlived both signals, and a console line the user never sees left the dialog looking wedged.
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
