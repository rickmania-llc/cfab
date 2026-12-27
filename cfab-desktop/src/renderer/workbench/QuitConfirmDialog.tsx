// Asks before quitting while sessions are alive: main sends `quit:requested`, and confirming kills every session
// and quits.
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
