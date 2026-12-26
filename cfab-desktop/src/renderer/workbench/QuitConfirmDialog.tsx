// R-A1 (d16-desktop-punch-list): the D:8 `ConfirmDialog`'s quit-flow
// receiver. Mounted once at the app root (`App.tsx`, mirrors
// `useNotificationNavigate`'s mount-once-at-root shape). Listens for
// `quit:requested` (pushed by `main/index.ts`'s `before-quit` handler when
// >=1 session is alive) and renders the shared `ConfirmDialog`; on confirm
// it calls `window.cfab.app.confirmQuit()` (kills every session, then
// main re-issues `app.quit()`); on cancel/close it just dismisses -- the
// app keeps running, sessions keep running, nothing else happens.
import { useEffect, useState } from 'react'
import { ConfirmDialog } from '../components/shared'

export function QuitConfirmDialog() {
  const [aliveSessionCount, setAliveSessionCount] = useState<number | null>(null)
  const [isPending, setIsPending] = useState(false)

  useEffect(() => {
    return window.cfab.events.on('quit:requested', (payload) => {
      setAliveSessionCount(payload.aliveSessionCount)
    })
  }, [])

  const handleConfirm = (): void => {
    setIsPending(true)
    void window.cfab.app.confirmQuit().finally(() => {
      setIsPending(false)
      setAliveSessionCount(null)
    })
  }

  const handleClose = (): void => {
    if (isPending) return
    setAliveSessionCount(null)
  }

  const count = aliveSessionCount ?? 0

  return (
    <ConfirmDialog
      title="Quit CFAB?"
      message={`${count} session${count === 1 ? '' : 's'} running -- quit anyway? All running sessions will be terminated.`}
      confirmLabel="Quit"
      cancelLabel="Cancel"
      isOpen={aliveSessionCount !== null}
      isPending={isPending}
      variant="destructive"
      onConfirm={handleConfirm}
      onClose={handleClose}
    />
  )
}

export default QuitConfirmDialog
