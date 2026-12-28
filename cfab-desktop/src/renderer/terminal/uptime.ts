import { useEffect, useState } from 'react'

/** `Date.now()`, updated once a second. */
export function useNowTick(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])
  return now
}
