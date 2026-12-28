import { useState } from 'react'
import type { ReopenResult } from '../../shared/ipc'
import { toast } from '../components/shared/useToast'
import { likelyViewSize } from '../terminal/likelySize'

export interface Reopen {
  /** The sessions that run again. */
  reopen: (ids: string[]) => Promise<ReopenResult[]>
  isPending: boolean
  /** Why a bot did not start again, by its ID. */
  reasons: Record<string, string>
}

export function useReopen(): Reopen {
  const [pending, setPending] = useState(0)
  const [reasons, setReasons] = useState<Record<string, string>>({})

  async function reopen(ids: string[]): Promise<ReopenResult[]> {
    setPending((count) => count + 1)
    setReasons({})
    try {
      const results = await window.cfab.sessions.reopen(ids, likelyViewSize())
      setReasons(Object.fromEntries(results.flatMap(({ id, reason }) => (reason ? [[id, reason]] : []))))
      for (const { note } of results) if (note) toast(note)
      return results.filter(({ session }) => session !== undefined)
    } catch (error) {
      console.error('[bots] reopening failed:', error)
      return []
    } finally {
      setPending((count) => count - 1)
    }
  }

  return { reopen, isPending: pending > 0, reasons }
}
