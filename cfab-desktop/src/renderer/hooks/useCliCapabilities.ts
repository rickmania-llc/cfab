// Reads `cli.capabilities()` once per mount: which verbs exist is fixed by the installed binary, so nothing watches it.
import { useEffect, useState } from 'react'
import type { VerbCapabilityMap } from '../../shared/types/cli'

export interface UseCliCapabilitiesResult {
  capabilities: VerbCapabilityMap | null
  isLoading: boolean
}

export function useCliCapabilities(): UseCliCapabilitiesResult {
  const [capabilities, setCapabilities] = useState<VerbCapabilityMap | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    window.cfab.cli
      .capabilities()
      .then((result) => {
        if (!cancelled) setCapabilities(result)
      })
      .catch(() => {
        if (!cancelled) setCapabilities(null)
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  return { capabilities, isLoading }
}
