// What is left of the subscriptions, which limits the user wants to see, and the time that both are told from.
import { useEffect, useState } from 'react'
import type { UsageView } from '../../shared/usage'

const TICK_MS = 30_000
const NOTHING: UsageView = { readings: [], isChecking: false }

export function useUsage(): { view: UsageView; hidden: string[]; now: number } {
  const [view, setView] = useState(NOTHING)
  const [hidden, setHidden] = useState<string[]>([])
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    let cancelled = false
    let pushed = false
    const offs = [
      window.cfab.events.on('usage:changed', (next) => {
        pushed = true
        setView(next)
        setNow(Date.now())
      }),
      window.cfab.events.on('settings:changed', (settings) => setHidden(settings.usage.hidden))
    ]
    // A push that lands first is newer than the answer to this request.
    void window.cfab.usage.get().then((current) => { if (!cancelled && !pushed) setView(current) }).catch(() => {})
    void window.cfab.settings.get().then((settings) => { if (!cancelled) setHidden(settings.usage.hidden) }).catch(() => {})
    const interval = setInterval(() => setNow(Date.now()), TICK_MS)
    return () => {
      cancelled = true
      clearInterval(interval)
      for (const off of offs) off()
    }
  }, [])

  return { view, hidden, now }
}
