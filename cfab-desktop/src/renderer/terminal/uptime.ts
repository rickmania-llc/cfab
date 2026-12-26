// uptime (RD d9-terminal-dock R5/R6) -- the live-ticking uptime/duration
// helper shared by `TerminalStatusRow` (a session's own uptime, R5) and
// `agents/SessionRow` (uptime + idle duration, R6), so both format
// durations identically.
import { useEffect, useState } from 'react'

export function formatDuration(fromMs: number, nowMs: number): string {
  const totalSeconds = Math.max(0, Math.floor((nowMs - fromMs) / 1000))
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return `${hours}h${minutes}m`
  if (minutes > 0) return `${minutes}m${seconds}s`
  return `${seconds}s`
}

/** Live-ticking `Date.now()`, re-rendered once per second -- just enough resolution for an uptime/idle-duration display, never a per-100ms timer. */
export function useNowTick(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])
  return now
}
