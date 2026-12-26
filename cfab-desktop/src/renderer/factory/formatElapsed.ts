// formatElapsed (RD d12-factory-panels R2 -- lifted verbatim from SOURCE
// `RunDetailPane.tsx` L34-44, "Examples: '2m 30s', '1h 15m', '45s'").
// Shared by RunRow/RunHeader/PhaseTimingTable/RunDetailPane rather than
// duplicated per-file.
export function formatElapsed(ms: number): string {
  if (ms < 1000) return '<1s'
  const totalSeconds = Math.floor(ms / 1000)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return `${hours}h ${minutes}m`
  if (minutes > 0) return `${minutes}m ${seconds}s`
  return `${seconds}s`
}

/** An ISO time as local HH:MM; the raw string when it does not parse. */
export function formatClock(iso: string): string {
  const time = Date.parse(iso)
  if (Number.isNaN(time)) return iso
  return new Date(time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
}
