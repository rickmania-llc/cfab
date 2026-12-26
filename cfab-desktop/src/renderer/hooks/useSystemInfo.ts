// The app's SystemInfo, kept current by `system:changed`, and the one setup notice a launch may show.
import { useEffect, useState } from 'react'
import type { SystemInfo } from '../../shared/types/system'
import { toast } from '../components/shared'

export function useSystemInfo(): SystemInfo | null {
  const [info, setInfo] = useState<SystemInfo | null>(null)
  useEffect(() => {
    let cancelled = false
    let pushed = false
    const off = window.cfab.events.on('system:changed', (next) => {
      pushed = true
      setInfo(next)
    })
    // A push that lands first is newer than the answer to this request.
    void window.cfab.system
      .getInfo()
      .then((current) => {
        if (!cancelled && !pushed) setInfo(current)
      })
      .catch(() => {})
    return () => {
      cancelled = true
      off()
    }
  }, [])
  return info
}

export function isSettled(info: SystemInfo): boolean {
  return info.setup.phase !== 'checking' && info.setup.phase !== 'running'
}

// Module-level so a remount within the same window cannot repeat the notice.
let launchNoticeShown = false

/** After the launch's first check and any automatic run: a success toast, or one warning listing the attention. */
export function useSetupLaunchNotice(): void {
  const info = useSystemInfo()
  useEffect(() => {
    if (launchNoticeShown || !info || !isSettled(info)) return
    launchNoticeShown = true
    const run = info.setup.lastRun
    if (run?.automatic && run.ok) {
      toast({ message: 'CFAB is now set up for this account.', variant: 'success' })
    } else if (info.attention.length > 0) {
      toast({ message: `${info.attention.join(' ')} See Settings, About.`, variant: 'warning', durationMs: 12_000 })
    }
  }, [info])
}
