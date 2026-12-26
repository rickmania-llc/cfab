// useCliCapabilities -- a small shared fetch-once wrapper over
// `cli.capabilities()` (D:5 R5's capability probe). Not part of any domain's
// ui-port frozen hook surface -- originally authored under
// `knowledge/hooks/` for D:10's own gating helper (R1's Archive), PROMOTED
// here (d11-planning-panels R1) since a second domain now needs the exact
// same probe verbatim (Unarchive/feature-archive/feature-status-set, per
// the RD's CLI Verb Audit) -- mirrors this feature's `openDocument.ts`/
// `queryRegistry.ts` promotion precedent rather than a second copy. Fetched
// once per mount (capability availability is a binary-install-time fact,
// not a live watcher-driven feed -- no `useTopic` subscription is
// appropriate here).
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
