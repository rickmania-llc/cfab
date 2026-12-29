import { useEffect, useState } from 'react'
import { useWorkbenchStore } from './workbenchStore'

/** Stands until it is closed, also after the app was started again. */
export function NotificationNotice() {
  const [isStanding, setIsStanding] = useState(false)
  const openSettings = useWorkbenchStore((state) => state.openSettings)

  useEffect(() => {
    void window.cfab.settings.get().then((settings) => setIsStanding(settings.notificationNotice)).catch(() => {})
    return window.cfab.events.on('settings:changed', (settings) => setIsStanding(settings.notificationNotice))
  }, [])

  if (!isStanding) return null
  return (
    <div className="cfab-workbench-notice" role="status">
      <span>CFAB now also tells you when a run finishes or pauses.</span>
      <button type="button" onClick={() => openSettings('notifications')}>Settings</button>
      <button type="button" onClick={() => void window.cfab.settings.set({ notificationNotice: false })}>OK</button>
    </div>
  )
}
